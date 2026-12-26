"""Three cold boots, real menu/config I/O and an injected file-task cycle."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from build_m13 import QEMU_TELEMETRY, RESIDENT_SHA
from build_m17 import OUT
from m17_sim import EPOCH, MEDIA, FILLER, SLOT, UNIT, request, words
from verify_m16_qemu import ui, _check_no_missing_glyphs_strict
from verify_m18_qemu import Events, write, QEMU, Fat32Disk, _create_mbr_fat32_image
from zfc_prism.loader.precapture import KEYS, ENTER, LEAVE, SAVE, SITES
from zfc_prism.wlcp import unpack_wlcp, LINK_BASE, relocate


class Capture(Events):
    """Stop at stock continuations. RSP provides notifications and DCF cancellation."""
    def service(self, pc, args):
        if pc == 0x10459c4c:
            assert args[0] == 32
            self.cancelled = True
        return {0x103622c6: 0x4370080, 0x10198112: 1, 0x102b4dc4: 0,
                0x10459c4c: 0, 0x10362356: 0, 0x10459fb0: 0x4370080,
                self.notification: 0}[pc]


def exercise(s, f, measure):
    def call(entry, *args):
        return int(s.input(entry, list(args))["registers"]["r0"],16)

    def read(addr):
        return int.from_bytes(s.remote.memory(addr,4),"little")

    q=f["state"]
    r=(call(0x1020da74,0x20100,0)+63)&~63
    assert r>=0xc2800000 and not read(SLOT)
    ev=Capture(s,r)
    ev.notification=r+0xf000
    ev.cancelled=False
    put=lambda a,b: write(s.remote,a,b)
    put(r,bytes(0xb000))
    jpeg=request(put,r,1)
    s.run_to(0x100531bc)
    ev.word(r+0xc000,0x80000000)
    ev.word(r+0xc004,0)
    ev.run(KEYS,KEYS+8,(),[0]*5+[r+0xc004],r4=r+0xc000)
    assert read(q+16)==0x80000000
    if not measure:
        before=call(0x100cc318,16,UNIT)
        rc=call(f["pc_begin"],q,EPOCH,100,MEDIA)
        assert rc==0, (rc,hex(q),before,read(q))
        assert call(0x100cc318,16,UNIT)==before-12
        assert call(f["pc_track"],q,r+0x8400)==0
    s.run_to(0x100531bc)
    callback,secondary=read(SLOT-12),read(SLOT+4)
    ev.word(SLOT+4,0)
    ev.word(SLOT-12,ev.notification|1)
    try:
        ev.run(ENTER,ENTER+10,(ev.notification,),r4=r)
        ev.word(SLOT,r)
        ev.run(SAVE,SAVE+(8 if measure else 12),(),[0]*5+[r+0x80,0,0],r4=r)
        ev.word(SLOT,0)
        ev.word(r+0x7c,0)
        ev.word(r+0x4b24,0)
        ev.run(LEAVE,LEAVE+10,(ev.notification,),[0]*5+[SLOT-32],r4=r)
    finally:
        ev.word(SLOT-12,callback)
        ev.word(SLOT+4,secondary)
        ev.word(SLOT,0)
    if measure:
        assert read(q+8)==1 and not read(q+168)
        return
    assert read(q+164)==1 and read(q+168)==1
    dest=read(q+232)
    actual=s.remote.memory(dest,len(jpeg))
    assert actual==jpeg[:10]+s.remote.memory(FILLER,4)+jpeg[14:]
    assert call(f["pc_edge"],q,EPOCH,500,0)==0
    assert call(f["pc_end"],q,EPOCH,1,501)==0
    s.run_to(0x100531bc)
    ev.run(f["pc_step"],0x100200ac,
           (0x103622c6,0x10198112,0x102b4dc4,0x10459c4c,0x10362356,0x10459fb0),
           [q,EPOCH,502,MEDIA])
    assert ev.cancelled and call(f["pc_step"],q,EPOCH,503,MEDIA)==6
    assert call(0x100cc318,16,UNIT)==before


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
        assert read(f["menu_box"])==1 and read(f["state"])==expected
        for e in unpack_wlcp(blob).edits:
            if e.address in SITES or e.address in (0x101b806e,0x10219842,0x1015d40a):
                assert s.remote.memory(e.address,len(e.expected))==relocate(e.replacement,e.relocs,base-LINK_BASE)
        area=int(s.input(0x1045d964,[0x403])["registers"]["r0"],16)
        if name=="menu":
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
            for mode in range(3):
                if mode:
                    ui.press_key(s,ui.KEY_RIGHT)
                frame=Path(s.frame(f"pre-{mode}"))
                shutil.copyfile(frame,out/frame.name)
                assert read(f["state"])==mode, (mode,read(f["state"]),hex(base))
                _check_no_missing_glyphs_strict(frame)
                if mode==1:
                    exercise(s,f,True)
        elif name=="restore":
            exercise(s,f,False)
        else:
            assert read(base+info["imu_embed"]["state"])==1
    finally:
        s.close()
    dev=(s.out/"devices.log").read_text(errors="replace")
    unmodeled,reject=dev.count("Z30_LAB_UNMODELED"),dev.count("Z30_COPY_REJECT")
    assert unmodeled==reject==0
    fs=Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG").startswith(b"S=01\r\n")
    if name!="full":
        cfg=fs.read_file("ZFC","PRECFG.BIN")
        assert len(cfg)==32 and cfg[:8]==words(0x31435057,2)
    return dict(name=name,sha256=info["sha256"],wl_log="S=01",area=area,
                unmodeled=unmodeled,copy_reject=reject,initial_mode=expected)


def main():
    with tempfile.TemporaryDirectory(prefix="m17-",dir=QEMU/".local") as tmp:
        work=Path(tmp)
        disk=work/"single.img"
        _create_mbr_fat32_image(disk,"ZFC","WL.PAT",(OUT/"WL.PAT").read_bytes())
        cases=[boot(work,disk,"menu",OUT,0),boot(work,disk,"restore",OUT,2)]
        out=OUT/"with-full"
        disk=work/"full.img"
        _create_mbr_fat32_image(disk,"ZFC","WL.PAT",(out/"WL.PAT").read_bytes())
        # Valid magic and mode, deliberately wrong checksum.
        Fat32Disk(disk).mkdir_and_write("ZFC","PRECFG.BIN",words(0x31435057,3)+bytes(24))
        cases.append(boot(work,disk,"full",out,0))
    result=dict(passed=True,camera_verified=False,scenarios=cases,persistent=True,
                injected=["SW0","stamp","file task","notification","DCF rollback"])
    (OUT/"qemu.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result)


if __name__=="__main__":
    main()
