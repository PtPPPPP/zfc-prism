"""Find ARM / Thumb CPACR, NSACR and VFP control transfers in the archived images.
These are aligned encoding candidates only. Classify using the reachable instruction state.
"""
from hashlib import sha256
from pathlib import Path
import re
import struct
import json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/phase4'


def scan(image,origin):
    targets={0xe010f50:'CPACR write',0xe110f50:'CPACR read',
             0xe010f51:'NSACR write',0xe110f51:'NSACR read',
             0xee80a10:'FPEXC write',0xef80a10:'FPEXC read',
             0xee10a10:'FPSCR write',0xef10a10:'FPSCR read',
             0xef70a10:'MVFR0 read',0xef60a10:'MVFR1 read',0xe100f10:'MIDR read'}
    found={key:[] for key in targets.values()}
    for match in re.finditer(rb'[\x10\x50\x51]',image):
        k=match.start()
        for thumb in (False,True):
            off=k-2 if thumb else k
            if off<0 or off%(2 if thumb else 4) or off+4>len(image):
                continue
            a,b=struct.unpack_from('<HH',image,off)
            if thumb:
                a,b=b,a
                if b>>12!=14:
                    continue
            if b>>12==15:
                continue
            name=targets.get(((b&4095)<<16)|(a&4095))
            if name:
                found[name].append(dict(address=hex(origin+off),reg=a>>12,
                                       mode='T32' if thumb else 'A32',condition=b>>12))
    return found


def main():
    nor=(ROOT/'outputs/diag/NORBOOT.BIN').read_bytes()
    eg=(ROOT.parent/'zfc-qemu/.local/firmware/eg1985_018100.bi').read_bytes()
    assert sha256(nor).hexdigest()=='4d560f9be5cd2ab4b9a2d2a61849fa18ac2a41edd6a7edc274177788e50d31d4'
    assert sha256(eg).hexdigest()=='cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3'
    results=dict(nor=scan(nor,0x10000000),eg=scan(eg,0x10020000))
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/'access.json').write_text(json.dumps(results,indent=2)+'\n')
    print(results)

if __name__=='__main__':
    main()
