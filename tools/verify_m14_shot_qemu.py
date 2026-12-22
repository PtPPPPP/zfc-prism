"""M14.1 regression for the DSC_8129..8131 settings, simulated queue and modes."""
import json
import struct
import tempfile
from hashlib import sha256
from pathlib import Path

from build_m14 import ROOT, OUT
import verify_m13_qemu as ui
from shutter_samples import wav


def main():
    blob = (OUT/"WL.PAT").read_bytes()
    info = json.loads((OUT/"static.json").read_bytes())
    assert sha256(blob).hexdigest() == info["sha256"]
    work = Path(tempfile.mkdtemp(prefix="m14-shot-", dir=ROOT.parent/"zfc-qemu/.local"))
    disk = work/"boot.img"
    ui._create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fs = ui.Fat32Disk(disk)
    ref = OUT.parent/"camera-baseline/m14-r1-20261222"
    cfg = struct.pack("<4I",0x31444e53,4,4,0xcebfb128)
    source = ref/"SHUTTER/2.WAV"
    raw = source.read_bytes() if source.exists() else wav([10,-50]*4160)
    fs.mkdir_and_write("ZFC","SNDCFG.BIN",cfg)
    entry = fs._find_entry(fs.root_clus,"ZFC")[2]
    fs.root_clus = struct.unpack_from("<H",entry,26)[0] | (struct.unpack_from("<H",entry,20)[0]<<16)
    fs.mkdir_and_write("SHUTTER","2.WAV",raw)
    s = ui.display_session.Session(work.name+"/sound",firmware_image=ui.RESIDENT,
            sd_image=disk,sd_snapshot=False,fresh=True,icount_shift=6,
            device_env={"Z30_PATCHED_EG_SHA256":ui.RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    jobs = []
    def read(addr):
        return int.from_bytes(s.remote.memory(addr,4),"little")

    def capture(remote,r):
        pc,a,b = (int(r[k],16) for k in ("r15","r0","r1"))
        if pc==0x10197ddc and a in (0x188c,0x46c):
            ret = mode if a==0x188c else silent
        elif pc==0x10096d38 and a==0x418001e:
            jobs.append((b,read(b)))
            ret = 1
        else:
            return {}
        regs = bytearray.fromhex(remote.command("g"))
        struct.pack_into("<I",regs,0,ret)
        struct.pack_into("<I",regs,60,int(r["r14"],16)&~1)
        assert remote.command("G"+regs.hex())=="OK"
        return {}

    try:
        s.run_to(ui.INIT_SLEEP_PC,seconds=90)
        cell,base=ui.wait_for_autonomous_load(s,ui.ZfcLoaderConfig(),label="m14-shot",max_polls=80)
        assert cell==1
        fn={k:base+v for k,v in info["sound"].items()}
        st=fn["state"]
        assert (read(st),read(st+4),read(st+12))==(4,4,199680)
        for mode,silent in [(0,0),(0,1),(1,0)]:
            r=s.input(fn["sound_trigger"],[st],observe=[0x10197ddc,0x10096d38],capture=capture)
            assert int(r["registers"]["r0"],16)==1-mode
            if mode==0:
                job,rec=jobs[-1]
                assert read(rec+32)==fn["callback"]|1
                s.input(fn["callback"],[0x4180023,("scratch",0)],payload=struct.pack("<II",18,0))
                s.input(0x1020da86,[rec])
                s.input(0x1020da86,[job])
        assert len(jobs)==2
        s.input(ui.CLEAR_BLOCKER_FN,[])
        s.run_for(1)
        s.input(ui.START_APP_FN,[ui.APPMENU_OBJ,1])
        s.run_for(2)
        ui.press_key(s,ui.KEY_LEFT)
        for _ in range(10):
            if (read(0xc1836624+20)>>16)+(read(0xc1836624+24)&65535)==7:
                break
            ui.press_key(s,ui.KEY_DOWN)
        for key in (ui.KEY_RIGHT,ui.KEY_DOWN,ui.KEY_DOWN,ui.KEY_RIGHT):
            ui.press_key(s,key)
        frame=s.frame("slot2-after-shot")
    finally:
        s.close()
    fs=ui.Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG").startswith(b"S=01\r\n")
    assert fs.read_file("ZFC","SNDCFG.BIN")==cfg
    diag=struct.unpack("<16I",fs.read_file("ZFC","SNDDIAG.BIN"))
    assert diag[1]==3 and diag[4]==diag[9]==2 and diag[12:14]==(4,199680),diag
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    result=dict(passed=True,sha256=info["sha256"],scenarios=[dict(boot="S=01",frame=str(frame),
        slot=2,pcm_bytes=diag[13],card_wav=source.exists(),simulated_modes_and_queue=True,
        efcs=1,silent=1,video=0,unmodeled=0,copy_reject=0)])
    (OUT/"shot.json").write_text(json.dumps(result,indent=2)+"\n")


if __name__=="__main__":
    main()
