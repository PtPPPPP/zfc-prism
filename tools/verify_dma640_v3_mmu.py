"""Read C 1.81 translation descriptors from a paused virtual CPU only."""
from pathlib import Path
from hashlib import sha256
import json
import struct
import tempfile

from build_dma640_v3 import TARGET, OUT
from verify_dma640_v3_qemu import (QEMU,RESIDENT,RESIDENT_SHA,INIT_SLEEP_PC,Fat32Disk,
    _create_mbr_fat32_image,display_session,wait_for_autonomous_load,ZfcLoaderConfig)
from verify_photo_mmu_qemu import registers, COPY
from zfc_prism.wlcp import unpack_wlcp
from dma640_stripes import parse,N,P


def main():
    blob=TARGET.read_bytes()
    out=Path(tempfile.mkdtemp(prefix="dma640-v3-mmu-",dir=QEMU/".local"))
    disk=out/"menu.img"
    _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
    s=display_session.Session(f"{out.name}/boot",firmware_image=RESIDENT,sd_image=disk,
        sd_snapshot=False,fresh=True,icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    try:
        s.run_to(INIT_SLEEP_PC,seconds=90)
        cell,base=wait_for_autonomous_load(s,ZfcLoaderConfig(),label="stripes-mmu",max_polls=80)
        assert cell==1
        table=struct.unpack("<4096I",s.remote.memory(COPY,16384))
        regs=registers(s.remote)
    finally:
        s.close()
    assert int(regs["TTBR0_S"],16)&~0x3fff==COPY and int(regs["TTBCR_S"],16)==0
    assert int(regs["SCTLR_EL1_S"],16)&0x10000005==5
    assert Fat32Disk(disk).read_file("ZFC","WL.LOG")==b"S=01\r\n"
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    cases=json.loads((OUT/"qemu.json").read_text())
    assert cases["wlcp_sha256"]==sha256(blob).hexdigest()
    record=parse(bytes.fromhex(cases["boots"][0]["record"]))
    regions={}
    for key,size in (("src_y",N),("src_uv",N),("dst_y",N),("dst_uv",N),("lut_buf",1099012),
                     ("tmp",2*P)):
        start=record[key]
        end=start+size
        src=key.startswith("src")
        assert src or base<=start<end<=base+len(unpack_wlcp(blob).tail)
        entries=[]
        for i in range(start>>20,((end-1)>>20)+1):
            value=table[i]
            assert value==i<<20 | (0x14422 if src else 0x14426)
            entries.append(hex(value))
        regions[key]=dict(start=hex(start),end_exclusive=hex(end),descriptors=entries)
    aliases=[i for i,d in enumerate(table) if d>>20==0xcea and d&3==2]
    assert aliases==[0x340,0xcea] and table[0x340]==0xcea14426
    report=dict(aliases={hex(i<<20):hex(table[i]) for i in aliases},scope="QEMU secure section table only; no real-camera page attributes measured",
                wlcp_sha256=sha256(blob).hexdigest(),base=hex(base),registers=regs,areas=regions,
                log="S=01",unmodeled=0,copy_reject=0)
    (OUT/"mmu.json").write_text(json.dumps(report,indent=2)+"\n")
    print(out,regions)


if __name__=="__main__":
    main()
