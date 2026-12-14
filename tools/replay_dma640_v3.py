"""Private offline review of a previously compressed preview, using the shipped worker."""
from hashlib import sha256
import json
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
from build_dma640_v3 import OUT, TARGET
from dma640_stripes import N, W, H, parse
from lut_v3_expected import convert
from read_dma640_v2 import decode, extract
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import unpack_wlcp, LINK_BASE, relocate


def rgb(data):
    return Image.merge("YCbCr",(
        Image.frombytes("L",(W,H),data[:N]),
        *(Image.frombytes("L",(W//2,H),data[N+i::2]).resize((W,H),Image.Resampling.NEAREST)
          for i in (0,1)))).convert("RGB")


def replay(jpeg):
    _,preview=extract(jpeg)
    source=decode(preview)
    blob=TARGET.read_bytes()
    static=json.loads((OUT/"static.json").read_text())
    assert sha256(blob).hexdigest()==static["sha256"]
    m=static["emulation_offsets"]
    patch=unpack_wlcp(blob)
    e=UnicornHarness()
    load=0xc2ba0000
    e.write(load,relocate(patch.tail,patch.relocs,load-LINK_BASE))
    src,p,ref=0xcea00000,0x30001000,0x31000000
    e.write(src,source)
    params=bytearray(184)
    struct.pack_into("<BxHH",params,24,1,W,H)
    struct.pack_into("<4I",params,112,src,src+N,W,W)
    e.write(p,bytes(params))
    now=0
    def host(cpu,pc,size,data):
        nonlocal now
        if pc==0x101d6708:
            now+=100
            e.write(cpu.reg_read(UC_ARM_REG_R0),struct.pack("<Q",now))
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for pc in (0x101d6708,0x1002c1e4):
        e.map_region(pc,4)
        e._uc.hook_add(UC_HOOK_CODE,host,begin=pc,end=pc)
    slot,lut,raw=(load+m[k] for k in ("slot","lut","raw"))
    assert e.call_thumb(load+m["worker"],(p,slot,lut,raw),max_insns=20000000).r0==1
    r=parse(e.read(slot+16,128))
    assert e.read(src,2*N)==source and r["rows"]==424
    out=e.read(r["dst_y"],2*N)
    e.write(ref,bytes(2*N))
    e.write(p,struct.pack("<8I",src,src+N,ref,ref+N,N,N,N,0))
    assert e.call_thumb(load+m["nv65_run"],(lut,1099012,p),max_insns=20000000).r0==1
    assert out==e.read(ref,2*N)==convert(source,e.read(lut,1099012),65)
    board=Image.new("RGB",(1328,516),"#15191f")
    draw=ImageDraw.Draw(board)
    font=ImageFont.truetype("DejaVuSans.ttf",17)
    for x,caption,data in [(16,"01    Archived preview   /   JPEG decode",source),
                           (672,"02    DMA640 v3   /   65³ LUT in Unicorn",out)]:
        board.paste(rgb(data),(x,48))
        draw.text((x,15),caption,fill="#f7f7f7",font=font)
    draw.text((16,483),"OFFLINE SIMULATION    /    640 × 424    /    No camera DMA or JPEG re-encode",
              fill="#e9b784",font=font)
    board.save(OUT/"offline-comparison.png")
    result=dict(scope="offline replay, synthetic clock and Clean service",wlcp_sha256=static["sha256"],
                jpeg_sha256=sha256(jpeg).hexdigest(),out_sha256=sha256(out).hexdigest(),
                changed_bytes=sum(a!=b for a,b in zip(source,out)),verified_bytes=len(out))
    (OUT/"replay.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result)


if __name__=="__main__":
    replay(Path(sys.argv[1]).read_bytes())
