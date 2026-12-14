"""Build only a review .wlcp, never install a card or change the resident."""
from hashlib import sha256
import json
from pathlib import Path
import struct
from build_dma640_v2 import compile_text

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import build_card_patch, DEFAULT_RESIDENT_ID
from zfc_prism.loader.dma640_v3 import install, PAGE, SITE
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import LINK_BASE, CHECK_BASES, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase3/dma640-v3"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
TARGET = OUT / "DMA640-v3.wlcp"


def cinema65():
    """Full-range NV16 nodes, Y fastest. Smooth split tone with neutral endpoints."""
    import numpy as np
    header=b"".join(struct.pack("<4H",*(sum(65**j for j in range(3)
        if ((i>>(2*j))&3)>=k) for k in (1,2,3)),0) for i in range(64))
    v,u,y=np.indices((65,65,65),dtype=float)*4
    t=np.minimum(y,255)/255
    luma=6+244*(t+0.83*t*(1-t)*(2*t-1))
    # Blue-green shadows, amber highlights, taper to black and white.
    tone=4*t*(1-t)*np.tanh(5*(t-.5))
    cb=128+1.04*(u-128)-.17*(v-128)-25*tone
    cr=128+.17*(u-128)+1.04*(v-128)+29*tone
    a,b,c=np.floor(np.clip([luma,cb,cr],0,255)+.5).astype("<u4")
    return header+((a<<22)|(c<<11)|b).tobytes()


def build():
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest()=="cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT/"outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident,dict(size=len(stock),sha256="4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7")).passed
    OUT.mkdir(exist_ok=True, parents=True)
    kernel, symbols, _ = compile_text(["nv65.c","nv65.S","nv65_v2.S","dma640_v3.c","dma640_v3.S","dma640_clean.S"],"dma_stripes",OUT)
    table = cinema65()
    def feature(plan):
        install(plan,kernel,symbols,table)
    blob,_ = build_card_patch(stock,features=[feature])
    patch = unpack_wlcp(blob,expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob)-24 <= 0x200000
    assert not patch.init and [e.address for e in patch.edits]==[SITE,PAGE]
    for base in (*CHECK_BASES,LINK_BASE):
        plan = Plan(stock,tail_base=base,card=True)
        feature(plan)
        assert relocate(patch.tail,patch.relocs,base-LINK_BASE)==bytes(plan.tail)
        for e,edit in zip(patch.edits,plan.edits,strict=True):
            assert relocate(e.replacement,e.relocs,base-LINK_BASE)==edit.replacement
        spans={}
        for addr,n,thumb,name in plan.code_spans:
            ins=disassemble(bytes(plan.tail[addr-base:addr-base+n]),addr,thumb=thumb)
            spans[name]=dict(bytes=n,instructions=len(ins))
    info=dict(table_sha256=sha256(table).hexdigest(),bytes=len(blob),sha256=sha256(blob).hexdigest(),spans=spans,
              kernel_sha256=sha256(kernel).hexdigest(),bases=[*CHECK_BASES,LINK_BASE],
              relocations=len(patch.relocs),symbols=symbols)
    info["emulation_offsets"]={k:v-LINK_BASE for k,v in (plan.features["dma"]|plan.features["routines"]).items()}
    (OUT/"static.json").write_text(json.dumps(info,indent=2)+"\n")
    TARGET.write_bytes(blob)
    return blob,plan,feature


if __name__=="__main__":
    build()
    print((OUT/"static.json").read_text())
