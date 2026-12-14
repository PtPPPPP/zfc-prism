"""QEMU-only boot with the loader's second allocation forced to return NULL."""
from pathlib import Path
from hashlib import sha256
import json
import struct
import tempfile
from verify_dma640_v3_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                               _create_mbr_fat32_image, display_session, ZfcLoaderConfig)
from verify_wlcp_qemu import MOUNT_SD_SLOT_FN
from build_dma640_v3 import OUT,TARGET
from zfc_prism.assembly import assemble,invoke
from zfc_prism.wlcp import unpack_wlcp


def main():
    blob=TARGET.read_bytes()
    patch=unpack_wlcp(blob)
    cfg=ZfcLoaderConfig()
    out=Path(tempfile.mkdtemp(prefix="dma640-v3-oom-",dir=QEMU/".local"))
    disk=out/"oom.img"
    _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
    resident=RESIDENT.read_bytes()
    assert sha256(resident).hexdigest()==RESIDENT_SHA
    seq=assemble(invoke(cfg.pool_alloc)+"mov r7,r0; cmp r7,#0;",0x10020000)
    assert resident.count(seq)==1
    blx=0x10020000+resident.index(seq)+8
    s=display_session.Session(f"{out.name}/oom",firmware_image=RESIDENT,sd_image=disk,
        sd_snapshot=False,fresh=True,icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    print(out,flush=True)
    try:
        s.run_to(INIT_SLEEP_PC,seconds=90)
        s.run_for(2)
        assert int(s.input(MOUNT_SD_SLOT_FN,[0],seconds=30)["registers"]["r0"],16)==0
        s.run_to(blx,seconds=90)
        reg=bytearray.fromhex(s.remote.command("g"))
        size=int.from_bytes(reg[:4],"little")
        assert size==len(patch.tail)+65536 and s.remote.memory(blx,2)==bytes.fromhex("e047")
        # Model the NULL return in the paused virtual CPU. No guest code edits.
        struct.pack_into("<I",reg,0,0)
        struct.pack_into("<I",reg,60,blx+2)
        assert s.remote.command("G"+reg.hex())=="OK"
        for _ in range(20):
            s.run_for(1)
            if s.remote.memory(cfg.page0_record+4,4)==struct.pack("<I",2):
                break
        assert struct.unpack("<3I",s.remote.memory(cfg.page0_record+4,12))==(2,0,10)
        for e in patch.edits:
            assert s.remote.memory(e.address,len(e.expected))==e.expected
    finally:
        s.close()
    fs=Fat32Disk(disk)
    log=fs.read_file("ZFC","WL.LOG")
    print(size,log,flush=True)
    assert log==b"S=0A\r\n" and fs.read_file("ZFC","WL.PAT")==blob
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    result=dict(wlcp_sha256=sha256(blob).hexdigest(),scope="QEMU synthetic allocation failure",
                request=size,cell=10,allocation=0,stock_sites=[hex(e.address) for e in patch.edits],
                log=log.decode(),copy_reject=0,unmodeled=0)
    (OUT/"oom.json").write_text(json.dumps(result,indent=2)+"\n")


if __name__=="__main__":
    main()
