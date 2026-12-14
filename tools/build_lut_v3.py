"""Build only a review .wlcp, never install a card or change the resident."""
from hashlib import sha256
import json
from pathlib import Path
from nv33_verify import compile_text

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import build_card_patch, DEFAULT_RESIDENT_ID
from zfc_prism.loader.lut_benchmark_v3 import install_v3, PAGE
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import LINK_BASE, CHECK_BASES, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase3/lut-bench-v3"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
TARGET = OUT / "CPU640-v3.wlcp"


def compile_kernel():
    OUT.mkdir(exist_ok=True, parents=True)
    raw,offsets,_ = compile_text(["nv65.c","nv65.S","nv33.c","nv33.S","nv65_v2.S",
                                  "nv33_copy.S","nv33_bench.c"], "lb3_main")
    return raw,{k:v for k,v in offsets.items() if k.startswith(("lb","nv"))}


def build():
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest()=="cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT/"outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident,dict(size=len(stock),sha256="4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7")).passed
    kernel, symbols = compile_kernel()
    table = (OUT.parent/"lut-bench/nonlinear.nv65").read_bytes()
    small=(OUT/"nonlinear-hard.nv33").read_bytes()
    photo=(OUT/"photo.nv16").read_bytes()
    def feature(plan):
        install_v3(plan,kernel,symbols,table,small,photo)
    blob,_ = build_card_patch(stock,features=[feature])
    patch = unpack_wlcp(blob,expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob)-24 <= 0x200000
    assert not patch.init and [e.address for e in patch.edits]==[PAGE]
    for base in (*CHECK_BASES,LINK_BASE):
        plan = Plan(stock,tail_base=base,card=True)
        feature(plan)
        assert relocate(patch.tail,patch.relocs,base-LINK_BASE)==bytes(plan.tail)
        e=patch.edits[0]
        assert relocate(e.replacement,e.relocs,base-LINK_BASE)==plan.edits[0].replacement
        spans={}
        for addr,n,thumb,name in plan.code_spans:
            ins=disassemble(bytes(plan.tail[addr-base:addr-base+n]),addr,thumb=thumb)
            spans[name]=dict(bytes=n,instructions=len(ins))
    info=dict(bytes=len(blob),sha256=sha256(blob).hexdigest(),spans=spans,
              kernel_sha256=sha256(kernel).hexdigest(),bases=[*CHECK_BASES,LINK_BASE],
              relocations=len(patch.relocs),symbols=symbols)
    (OUT/"static.json").write_text(json.dumps(info,indent=2)+"\n")
    TARGET.write_bytes(blob)
    return blob,plan,feature


if __name__=="__main__":
    build()
    print((OUT/"static.json").read_text())
