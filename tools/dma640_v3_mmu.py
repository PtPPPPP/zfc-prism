"""Read-only C 1.81 short-descriptor inventory. Emits metadata, no firmware bytes."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

import capstone as cs
from build_dma640_v3 import OUT, ROOT, FIRMWARE


def sctlr_writes(data, base):
    # MCR p15,0,Rt,c1,c0,0. Scan A32 (all conditions) and T32 separately.
    sites=[]
    for thumb in (False,True):
        dis=cs.Cs(cs.CS_ARCH_ARM,cs.CS_MODE_THUMB if thumb else cs.CS_MODE_ARM)
        dis.detail=True
        for m in re.finditer(b'(?=\x10)',data):
            off=m.start()-(2 if thumb else 0)
            if off<0 or off%(2 if thumb else 4) or off+4>len(data):
                continue
            a,b=struct.unpack_from("<HH",data,off)
            if thumb:
                a,b=b,a
            if (a&0xfff)!=0xf10 or (b if thumb else b&0xfff)!=(0xee01 if thumb else 0xe01):
                continue
            for length in range(8,36,2 if thumb else 4):
                start=off+4-length
                seq=list(dis.disasm(data[start:off+4],base+start))
                if not seq or seq[0].mnemonic!="mrc" or seq[-1].address!=base+off:
                    continue
                assert seq[-1].mnemonic=="mcr"
                assert seq[0].op_str==seq[-1].op_str=="p15, #0, r0, c1, c0, #0"
                set_bits=clear_bits=0
                for ins in seq[1:-1]:
                    if ins.mnemonic in ("dsb","isb"):
                        continue
                    op=ins.mnemonic.split(".")[0]
                    assert op in ("orr","bic") and ins.op_str.startswith("r0, r0, #")
                    mask=ins.operands[-1].imm
                    if op=="orr":
                        set_bits|=mask
                    else:
                        clear_bits|=mask
                assert not (set_bits|clear_bits)&(1<<28)
                sites.append(dict(read=hex(base+start),write=hex(base+off),thumb=thumb,
                                  set_mask=hex(set_bits),clear_mask=hex(clear_bits)))
                break
            else:
                sites.append(dict(candidate=hex(base+off), classification="unresolved, no adjacent RMW"))
    return sites


def inspect():
    eg=FIRMWARE.read_bytes()
    nor=(ROOT/"outputs/diag/NORBOOT.BIN").read_bytes()
    assert sha256(eg).hexdigest()=="cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    assert sha256(nor).hexdigest()=="4d560f9be5cd2ab4b9a2d2a61849fa18ac2a41edd6a7edc274177788e50d31d4"
    table=struct.unpack_from("<4096I",eg,0x10030000-0x10020000)
    assert all(d&3==0 or d&0x40003==2 for d in table)
    aliases={hex(i<<20):hex(d) for i,d in enumerate(table) if d&3==2 and d>>20==0xcea}
    assert aliases=={"0x34000000":"0xcea14426","0xcea00000":"0xcea14422"}
    return dict(scope="static C 1.81, TRE inherited on listed paths",aliases=aliases,
                entries=len(table),low20=Counter(hex(d&0xfffff) for d in table),
                nor=sctlr_writes(nor,0x10000000),eg=sctlr_writes(eg,0x10020000))


if __name__=="__main__":
    result=inspect()
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/"rom.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result)
