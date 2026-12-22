"""Single cold boot with native menu/SD. Simulate acceptance at the audio queue."""
from hashlib import sha256
import json
import struct
import tempfile
from pathlib import Path

from build_m14 import ROOT, OUT
import verify_m13_qemu as ui
from shutter_samples import wav


def main():
    blob = (OUT / "WL.PAT").read_bytes()
    info = json.loads((OUT/"static.json").read_text())
    assert sha256(blob).hexdigest() == info["sha256"]
    work = Path(tempfile.mkdtemp(prefix="m14-", dir=ROOT.parent/"zfc-qemu/.local"))
    disk = work/"boot.img"
    ui._create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fs = ui.Fat32Disk(disk)
    source = [-32000, 200, 0, 32000]*80
    fs.mkdir_and_write("ZFC", "SHUTTER.WAV", wav(source))
    fs.mkdir_and_write("ZFC", "LUTCFG.BIN", ui.pack_lut_cfg(0, 0))
    s = ui.display_session.Session(work.name+"/sound", firmware_image=ui.RESIDENT,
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
        fn = {k:base+v for k,v in info["sound"].items()}
        state = fn["state"]
        assert read(menu)==1 and read(state)==0 and read(state+4)==4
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
        key(ui.KEY_DOWN)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        frame("sound")
        assert read(menu+512+2,2)==962 and read(menu+512+12)
        key(ui.KEY_RIGHT)
        assert read(state)==1 and not read(state+12)
        frame("stock")
        key(ui.KEY_RIGHT)
        assert read(state)==2 and read(state+12)==len(source)*24
        pcm=read(state+16)+17344
        assert s.remote.memory(pcm,96)==struct.pack("<48h",*(v for v in source[:4] for _ in range(12)))
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        assert read(state+4)==5 and read(state+28)==1
        assert s.remote.memory(pcm,96)==struct.pack("<48h",*(v for v in (-32768,250,0,32767) for _ in range(12)))
        frame("volume")
        jobs=[]
        def capture(remote,r):
            if int(r["r0"],16)!=0x0418001e:
                return {}
            job=int(r["r1"],16)
            rec=read(job)
            jobs.append((job,rec))
            # Accept and retain the record in the harness, without starting speaker DMA.
            regs=bytearray.fromhex(remote.command("g"))
            struct.pack_into("<I",regs,0,1)
            struct.pack_into("<I",regs,60,int(r["r14"],16)&~1)
            assert remote.command("G"+regs.hex())=="OK"
            return {}

        key(ui.KEY_DOWN)
        s.input(ui.MENU_KEY_FN,[ui.KEY_RIGHT],observe=[0x10096d38],capture=capture)
        s.input(ui.MENU_KEY_FN,[ui.KEY_RELEASE])
        s.run_for(.5)
        assert len(jobs)==1 and read(state+8)==1, (jobs,read(state+24))
        job,rec=jobs[0]
        assert read(rec+28)==18 and read(rec+32)==fn["callback"]|1
        s.input(fn["callback"],[0x4180023,("scratch",0)],payload=struct.pack("<II",18,0))
        assert read(state+8)==0
        s.input(0x1020da86,[rec])
        s.input(0x1020da86,[job])
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        assert read(state+12)==len(source)*24
        for _ in range(3):
            key(ui.KEY_UP)
        key(ui.KEY_RIGHT)
        assert read(state)==3 and read(state+12)==0 and read(state+28)==1
        frame("fallback")
        assert int(s.input(fn["sound_route"],[state,0,1])["registers"]["r0"],16)==2
    finally:
        s.close()
    fs=ui.Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG").startswith(b"S=01\r\n")
    cfg=fs.read_file("ZFC","SNDCFG.BIN")
    assert struct.unpack("<4I",cfg)==(0x31444e53,3,5,0xffffffff^0x31444e53^99^(5<<16))
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    report=dict(sha256=info["sha256"],passed=True,scenarios=[dict(
        page=962,frames=frames,boot="S=01",pcm_bytes=len(source)*24,
        volume=125,queue="simulated acceptance and completion",missing="stock",
        unmodeled=0,copy_reject=0)])
    (OUT/"qemu.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report)


if __name__=="__main__":
    main()
