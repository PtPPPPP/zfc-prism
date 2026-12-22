"""One M15 cold boot with a real menu path and simulated focal length."""
from hashlib import sha256
import json
import struct
import tempfile
from pathlib import Path

from build_m15 import ROOT, OUT
import verify_m13_qemu as ui



def main():
    blob = (OUT / "WL.PAT").read_bytes()
    info = json.loads((OUT/"static.json").read_text())
    assert sha256(blob).hexdigest() == info["sha256"]
    work = Path(tempfile.mkdtemp(prefix="m15-", dir=ROOT.parent/"zfc-qemu/.local"))
    disk = work/"boot.img"
    ui._create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fs = ui.Fat32Disk(disk)
    fs.mkdir_and_write("ZFC", "LUTCFG.BIN", ui.pack_lut_cfg(0, 0))
    s = ui.display_session.Session(work.name+"/view", firmware_image=ui.RESIDENT,
            sd_image=disk, sd_snapshot=False, fresh=True, icount_shift=6,
            device_env={"Z30_PATCHED_EG_SHA256":ui.RESIDENT_SHA,
                        "Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    frames = []
    def frame(name):
        frames.append(str(s.frame(name)))

    def key(event):
        ui.press_key(s,event,wait=0.6)

    def read(addr,n=4):
        return int.from_bytes(s.remote.memory(addr,n),"little")


    try:
        s.run_to(ui.INIT_SLEEP_PC, seconds=90)
        cell,base = ui.wait_for_autonomous_load(s,ui.ZfcLoaderConfig(),label="m14",max_polls=80)
        assert cell==1
        menu = base+info["offsets"]["menu_box"]
        fn = {k:base+v for k,v in info["view"].items()}
        state = fn["state"]
        assert read(menu)==1 and read(state+12)==12
        s.input(fn["view_focal"],[state,505])
        assert read(state+44)==505
        s.input(ui.PROP_SET_FN,[ui.PROP_LANGUAGE_ID,26])
        s.input(ui.UI_LANG_SYNC_FN,[])
        s.input(ui.CLEAR_BLOCKER_FN,[])
        s.run_for(1)
        s.input(ui.START_APP_FN,[ui.APPMENU_OBJ,1])
        s.run_for(2)
        key(ui.KEY_LEFT)
        for _ in range(10):
            if read(0xc1836624+22,2)+read(0xc1836624+24,2)==7:
                break
            key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        frame("root")
        for _ in range(3):
            key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        frame("view")
        assert read(menu+834,2)==963 and read(menu+844)
        for _ in range(3):
            key(ui.KEY_DOWN)
            key(ui.KEY_RIGHT)
        frame("settings")
        assert read(state+8)==0x301 and read(state+12)==15
        assert read(0xc182a3f0)==0xfff and read(state+32)==1
    finally:
        s.close()
    fs = ui.Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG").startswith(b"S=01\r\n")
    cfg = struct.unpack("<4I", fs.read_file("ZFC","VIEWCFG.BIN"))
    assert cfg[:3]==(0x31574556,1,1) and cfg[3]&65535==0x202
    dev = (s.out/"devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    result = dict(passed=True, sha256=info["sha256"], scenarios=[dict(
        boot="S=01", page=963, frames=frames, simulated_mm10=505,
        zebra=1, threshold=235, histogram_mask=15, unmodeled=0, copy_reject=0)])
    (OUT/"qemu.json").write_text(json.dumps(result,indent=2)+"\n")


if __name__=="__main__":
    main()
