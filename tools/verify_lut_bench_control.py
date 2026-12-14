"""Extra deterministic QEMU clock profile. Timings are not hardware measurements."""
from pathlib import Path
import json
import struct
import tempfile
from verify_lut_bench import (build, OUT, SHA, LINK_BASE, decode, RESIDENT, RESIDENT_SHA, QEMU,
    INIT_SLEEP_PC, Fat32Disk, _create_mbr_fat32_image, display_session, wait_for_autonomous_load,
    ZfcLoaderConfig)
from verify_photo_observer_qemu import (CLEAR_BLOCKER_FN, START_APP_FN, APPMENU_OBJ,
                                       NAV_SEQUENCE, MENU_KEY_FN)
from verify_photo_stage_qemu import sample


def controls(guest,info):
    table=(OUT/"identity.nv65").read_bytes()
    cfg=ZfcLoaderConfig()
    alloc=int(guest.input(cfg.pool_alloc,[len(table)+2048,0])["registers"]["r0"],16)
    assert alloc
    try:
        job=(alloc+63)&~63
        src,dst,lut=job+64,job+512,job+1024
        def put(addr,data):
            for i in range(0,len(data),1024):
                part=data[i:i+1024]
                assert guest.remote.command(f"M{addr+i:x},{len(part):x}:"+part.hex())=="OK"
        put(lut,table)
        source=sample()
        put(src,source)
        changes=[]
        for ptr in (lut,info["lut"]):
            put(job,struct.pack("<8I",src,src+192,dst,dst+192,192,192,192,0))
            for expected in [1,0]:
                rc=guest.input(info["code"],[ptr,len(table),job])["registers"]["r0"]
                assert int(rc,16)==expected
            output=guest.remote.memory(dst,384)
            assert guest.remote.memory(src,384)==source
            changes.append(sum(a!=b for a,b in zip(output,source,strict=True)))
        assert changes==[0,349]
        return changes
    finally:
        guest.input(cfg.pool_free,[alloc])


def main():
    blob,plan=build()
    out=Path(tempfile.mkdtemp(prefix="lb-control-",dir=QEMU/".local"))
    print(out,flush=True)
    disk=out/"boot.img"
    _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
    cfg=ZfcLoaderConfig()
    guest=display_session.Session(f"{out.name}/boot",firmware_image=RESIDENT,sd_image=disk,
            sd_snapshot=False,fresh=True,icount_shift=1,
            device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    try:
        guest.run_to(INIT_SLEEP_PC,seconds=90)
        _,base=wait_for_autonomous_load(guest,cfg,label="LB",max_polls=80)
        info={k:v+base-LINK_BASE for k,v in plan.features["bench"].items()}
        changes=controls(guest,info)
        print("identity / nonlinear",changes,flush=True)
        guest.input(CLEAR_BLOCKER_FN,[])
        guest.run_for(1)
        guest.input(START_APP_FN,[APPMENU_OBJ,1])
        guest.run_for(3)
        for name,event in NAV_SEQUENCE:
            guest.input(MENU_KEY_FN,[event])
            guest.run_for(0.8)
        guest.run_for(2)
        guest.frame("bench")
        er=int.from_bytes(guest.remote.memory(cfg.page0_record+32,4),"little")
        record=guest.remote.memory(info["record"],64)
        print(hex(er),record.hex(),flush=True)
    finally:
        guest.close()
    fs=Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG")==b"S=01\r\n" and fs.read_file("ZFC","WL.PAT")==blob
    log=(guest.out/"devices.log").read_text(errors="replace")
    assert all(key not in log for key in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    data=fs.read_file("ZFC","LBCPU.BIN")
    assert record==data
    result=decode(data)
    assert result["er"]==f"{er:08X}"
    (out/"LBCPU.BIN").write_bytes(data)
    (out/"summary.json").write_text(json.dumps(dict(scope="synthetic QEMU icount_shift=1",
        sha256=SHA(blob),changes=changes,synthetic=result),indent=2)+"\n")


if __name__=="__main__":
    main()
