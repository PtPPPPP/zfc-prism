"""Read C 1.81 translation descriptors from a paused virtual CPU only."""
from pathlib import Path
from hashlib import sha256
import json
import struct
import tempfile

from build_m8 import TARGET, OUT, FIRMWARE
from verify_m8_qemu import (QEMU,RESIDENT,RESIDENT_SHA,INIT_SLEEP_PC,Fat32Disk,
    _create_mbr_fat32_image,display_session,wait_for_autonomous_load,ZfcLoaderConfig)
from verify_photo_mmu_qemu import registers, COPY
from zfc_prism.wlcp import unpack_wlcp


def main():
    blob=TARGET.read_bytes()
    out=Path(tempfile.mkdtemp(prefix="m8-v2-mmu-",dir=QEMU/".local"))
    disk=out/"menu.img"
    _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
    s=display_session.Session(f"{out.name}/boot",firmware_image=RESIDENT,sd_image=disk,
        sd_snapshot=False,fresh=True,icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    try:
        s.run_to(INIT_SLEEP_PC,seconds=90)
        cell,base=wait_for_autonomous_load(s,ZfcLoaderConfig(),label="m8-v2-mmu",max_polls=80)
        assert cell==1
        table=struct.unpack("<4096I",s.remote.memory(COPY,16384))
        regs=registers(s.remote)
        # Exercise the stock range predicate only, never the global cache service.
        predicate={}
        for ptr in [0xef56a800,0xf1cd6800,0xf4442800,0xf6bae800,base+69120]:
            predicate[hex(ptr)]=int(s.input(0x1021558a,[ptr])['registers']['r0'],16)
        print("stock maintenance predicates",predicate)
    finally:
        s.close()
    assert int(regs["TTBR0_S"],16)&~0x3fff==COPY and int(regs["TTBCR_S"],16)==0
    assert int(regs["SCTLR_EL1_S"],16)&0x10000005==5
    assert Fat32Disk(disk).read_file("ZFC","WL.LOG")==b"S=01\r\n"
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    stock=FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest()=="cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    rom=struct.unpack_from("<4096I",stock,0x10000)
    def scan(entries):
        assert all((x&3)==0 or ((x&3)==2 and not x&0x40000) for x in entries)
        result={}
        for pool,start in ((8,0xef56a800),(9,0xf6bae800)):
            stop=start+3*0x276c000
            sections=range(start>>20,((stop-1)>>20)+1)
            assert all(entries[i]==((i<<20)|0x14422) for i in sections)
            aliases=[(hex(i<<20),hex(x)) for i,x in enumerate(entries)
                     if x&3==2 and x>>20 in sections and i!=x>>20]
            assert not aliases
            result[pool]=dict(start=hex(start),stop_exclusive=hex(stop),sections=len(sections),
                              low="0x14422",identity=True,aliases=aliases)
        return result
    pools=scan(rom)
    assert scan(table)==pools
    result=dict(wlcp_sha256=sha256(blob).hexdigest(),stock_sha256=sha256(stock).hexdigest(),
                pools=pools,rom_matches_boot_for_pools=True,virtual_registers=regs,stock_cache_predicate=predicate,
                log="S=01\r\n",unmodeled=0,copy_reject=0)
    (OUT/"mmu.json").write_text(json.dumps(result,indent=2)+"\n")
    print(pools)


if __name__=="__main__":
    main()
