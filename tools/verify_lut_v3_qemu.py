"""Virtual cards only. Inject timestamps at the stamp boundary, never modify the patch."""
import json
import struct
import tempfile
from hashlib import sha256
from pathlib import Path

from build_lut_v3 import build, OUT
from verify_lut_bench_control import controls
from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                     _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from verify_wlcp_qemu import (LANGUAGES, PROP_SET_FN, PROP_GET_FN, PROP_LANGUAGE_ID, UI_LANG_SYNC_FN,
                              CLEAR_BLOCKER_FN, START_APP_FN, APPMENU_OBJ, NAV_SEQUENCE, MENU_KEY_FN, KEY_LEFT)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.wlcp import LINK_BASE



class Clock:
    """Deterministic host fixture. Tag 43 = fourth LUT group, eighth row checkpoints."""
    def __init__(self, timeout):
        self.time = 2**32 - 100
        self.tags = []
        self.timeout = timeout

    def capture(self, remote, regs):
        tag = int(regs["r4"],16)
        self.tags.append(tag)
        step = 50
        if tag >= 16 and tag%8 == 3:
            step = 50 if tag==19 else 200
        if self.timeout and tag == 43 and self.tags.count(tag) == 9:
            step += 18500
        self.time += step
        addr = int(regs["r13"],16)
        assert remote.command(f"M{addr:x},8:"+struct.pack("<Q",self.time).hex())=="OK"
        return {"tag":tag,"synthetic_us":self.time}


def run(out,blob,plan,lang,lang_id,profile,control=False):
    label=lang+"-"+profile
    disk=out/(label+".img")
    _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
    cfg=ZfcLoaderConfig()
    s=display_session.Session(f"{out.name}/{label}",firmware_image=RESIDENT,sd_image=disk,
        sd_snapshot=False,fresh=True,icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    clock=Clock(profile=="timeout")
    changes=None
    try:
        s.run_to(INIT_SLEEP_PC,seconds=90)
        cell,base=wait_for_autonomous_load(s,cfg,label=label,max_polls=80)
        assert cell==1
        info={k:v+base-LINK_BASE for k,v in plan.features["bench"].items()}
        if control:
            changes=controls(s,info)
        s.input(PROP_SET_FN,[PROP_LANGUAGE_ID,lang_id])
        assert int(s.input(PROP_GET_FN,[PROP_LANGUAGE_ID])["registers"]["r0"],16)==lang_id
        s.input(UI_LANG_SYNC_FN,[])
        s.input(CLEAR_BLOCKER_FN,[])
        s.run_for(1)
        s.input(START_APP_FN,[APPMENU_OBJ,1])
        s.run_for(3)
        for name,event in NAV_SEQUENCE:
            if name=="open_fw_version" and profile!="native":
                options=dict(observe=[info["stamp"]],capture=clock.capture,seconds=90)
                s.input(MENU_KEY_FN,[event],**options)
                # Navigation can finish synchronously or post a menu event.
                if not int.from_bytes(s.remote.memory(cfg.page0_record+32,4),"little") in (
                        0x6B030000,0x70000008):
                    s.run_to(0x100531bc,**options)
            else:
                s.input(MENU_KEY_FN,[event])
            s.run_for(0.8)
        s.run_for(1)
        png=s.frame("v3")
        er=int.from_bytes(s.remote.memory(cfg.page0_record+32,4),"little")
        record=s.remote.memory(info["record"],256)
        for k,path in (("photo",OUT/"photo.nv16"),("lut33",OUT/"nonlinear-hard.nv33")):
            original=path.read_bytes()
            assert all(s.remote.memory(info[k]+i,len(original[i:i+1024]))==original[i:i+1024]
                       for i in range(0,len(original),1024))
        assert int.from_bytes(s.remote.memory(cfg.cell_addr,4),"little")==1
        # Check that the stock UI processes a subsequent key and leaves the page.
        s.input(MENU_KEY_FN,[KEY_LEFT])
        s.run_for(1)
        leave=s.frame("leave")
        assert leave.read_bytes()!=png.read_bytes()
        assert s.remote.memory(info["record"],256)==record
        assert int.from_bytes(s.remote.memory(cfg.page0_record+32,4),"little")==er
        print(label,hex(er),len(clock.tags),"exit OK",flush=True)
    finally:
        s.close()
    fs=Fat32Disk(disk)
    log=fs.read_file("ZFC","WL.LOG")
    data=fs.read_file("ZFC","LBCPU.BIN")
    print("log:",log,"size:",len(data or b""),flush=True)
    assert fs.read_file("ZFC","WL.PAT")==blob and data==record
    (s.out/"LBCPU.BIN").write_bytes(data)
    (s.out/"WL.LOG").write_bytes(log)
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    assert log.startswith(b"S=01\r\nB3 M=") and len(log)==308
    from read_lut_v3 import parse, log_line
    result=parse(data)
    assert log==b"S=01\r\n"+log_line(result)
    assert int(result["er"],16)==er and result["lut65_base"]==hex(info["lut"])
    if profile!="native":
        assert len(clock.tags)==(175 if clock.timeout else 184)
        assert result["cpu_cal_us"]==400 and result["prep_us"]==1750
        assert result["mask"]==(8 if clock.timeout else 0)
        assert [x["rows_done"] for x in result["groups"]]==[120,120,120,72 if clock.timeout else 120,120,120,120]
        assert [x["us"] for x in result["groups"]]==[750,3000,3000,20300 if clock.timeout else 3000,3000,3000,3000]
        assert [x["clean_us"] for x in result["groups"]]==[50,50,50,0 if clock.timeout else 50,50,50,50]
    else:
        assert result["mask"] and not result["mask"] & 0x7800000
    return dict(label=label,scope="synthetic QEMU",clock=profile,stamp_count=len(clock.tags),
                menu_sha256=sha256(png.read_bytes()).hexdigest(),changes=changes,cell=cell,
                exit_sha256=sha256(leave.read_bytes()).hexdigest(),
                copy_reject=0,unmodeled=0,log=log.decode(),data_sha256=sha256(data).hexdigest(),
                result=result)


def main():
    blob,plan,_=build()
    out=Path(tempfile.mkdtemp(prefix="lb3-",dir=QEMU/".local"))
    print(out,flush=True)
    rows=[]
    for lang,ident,profile in [("en",4,"success"),("zh_hans",26,"timeout"),
                               *((a,b,"native") for a,b in LANGUAGES)]:
        rows.append(run(out,blob,plan,lang,ident,profile,control=profile=="success"))
    assert len({r["menu_sha256"] for r in rows[-3:]})==3
    report=dict(wlcp_sha256=sha256(blob).hexdigest(),boots=rows)
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    (OUT/"qemu-path.txt").write_text(str(out)+"\n")
    (OUT/"qemu.json").write_bytes((out/"summary.json").read_bytes())


if __name__=="__main__":
    main()
