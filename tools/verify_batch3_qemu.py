"""Three cold boots, real menu/config I/O and bad-checksum fallback."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import tempfile

from build_m13 import QEMU_TELEMETRY, RESIDENT_SHA
from build_batch3 import OUT
from verify_m16_qemu import ui, _check_no_missing_glyphs_strict
from verify_m18_qemu import QEMU, Fat32Disk, _create_mbr_fat32_image
from zfc_prism.loader.batch3 import SITES
from zfc_prism.wlcp import unpack_wlcp, LINK_BASE, relocate


def boot(work, disk, name, out, expected):
    info=json.loads((out/"static.json").read_text())
    blob=(out/"WL.PAT").read_bytes()
    assert sha256(blob).hexdigest()==info["sha256"]
    s=ui.display_session.Session(work.name+"/"+name, firmware_image=QEMU_TELEMETRY,
            sd_image=disk, sd_snapshot=False, fresh=True, icount_shift=6,
            device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    try:
        s.run_to(ui.INIT_SLEEP_PC,seconds=90)
        _,base=ui.wait_for_autonomous_load(s,ui.ZfcLoaderConfig(),label=name,max_polls=80)
        f={k:base+v for k,v in info["offsets"].items()}
        read=lambda addr,n=4: int.from_bytes(s.remote.memory(addr,n),"little")
        assert read(f["menu_box"])==1 and read(f["state"],16)==expected
        for e in unpack_wlcp(blob).edits:
            if e.address in SITES or e.address in (0x101b806e,0x10219842,0x1015d40a):
                assert s.remote.memory(e.address,len(e.expected))==relocate(e.replacement,e.relocs,base-LINK_BASE)

        def screenshot(label):
            frame=Path(s.frame(label))
            shutil.copyfile(frame,out/frame.name)
            _check_no_missing_glyphs_strict(frame)

        if name!="restore":
            s.input(ui.PROP_SET_FN,[ui.PROP_LANGUAGE_ID,26])
            s.input(ui.UI_LANG_SYNC_FN,[])
            s.input(ui.CLEAR_BLOCKER_FN,[])
            s.run_for(1)
            s.input(ui.START_APP_FN,[ui.APPMENU_OBJ,1])
            s.run_for(2)
            ui.press_key(s,ui.KEY_LEFT)
            for _ in range(10):
                if read(0xc1836624+22,2)+read(0xc1836624+24,2)==7:
                    break
                ui.press_key(s,ui.KEY_DOWN)
            ui.press_key(s,ui.KEY_RIGHT)
            screenshot("root")
            if name=="menu":
                ui.press_key(s,ui.KEY_RIGHT)
                assert read(f["state"])==1
                ui.press_key(s,ui.KEY_DOWN)
            else:
                assert read(base+info["imu_state"])==1
                for _ in range(4):
                    ui.press_key(s,ui.KEY_DOWN)
                ui.press_key(s,ui.KEY_RIGHT)
                screenshot("effects")
                ui.press_key(s,ui.KEY_LEFT)
                for _ in range(3):
                    ui.press_key(s,ui.KEY_DOWN)
            ui.press_key(s,ui.KEY_RIGHT)
            screenshot("focus")
            assert read(f["page"]+2,2)==967
            if name=="menu":
                ui.press_key(s,ui.KEY_RIGHT)
                assert read(f["state"]+4)==1
            else:
                assert read(f["state"],16)==0
                assert read(f["page"]+40)==read(f["page"]+48)
    finally:
        s.close()
    dev=(s.out/"devices.log").read_text(errors="replace")
    unmodeled,reject=dev.count("Z30_LAB_UNMODELED"),dev.count("Z30_COPY_REJECT")
    assert unmodeled==reject==0
    fs=Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG").startswith(b"S=01\r\n")
    if name!="full":
        cfg=fs.read_file("ZFC","B3CFG.BIN")
        assert len(cfg)==32 and cfg[:28]==struct.pack("<7I",0x46433342,1,1,1,0,0,0)
    return dict(name=name,sha256=info["sha256"],wl_log="S=01",
                unmodeled=unmodeled,copy_reject=reject,initial_mode=expected)


def main():
    with tempfile.TemporaryDirectory(prefix="batch3-",dir=QEMU/".local") as tmp:
        work=Path(tmp)
        disk=work/"single.img"
        _create_mbr_fat32_image(disk,"ZFC","WL.PAT",(OUT/"WL.PAT").read_bytes())
        cases=[boot(work,disk,"menu",OUT,0),boot(work,disk,"restore",OUT,0x100000001)]
        out=OUT/"with-full"
        disk=work/"full.img"
        _create_mbr_fat32_image(disk,"ZFC","WL.PAT",(out/"WL.PAT").read_bytes())
        # Valid magic and mode, deliberately wrong checksum.
        Fat32Disk(disk).mkdir_and_write("ZFC","B3CFG.BIN",struct.pack("<8I",0x46433342,1,3,1,1,1,0,0))
        cases.append(boot(work,disk,"full",out,0))
    result=dict(passed=True,camera_verified=False,scenarios=cases,persistent=True,
                injected=["virtual keys", "language", "invalid checksum"])
    (OUT/"qemu.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result)


if __name__=="__main__":
    main()
