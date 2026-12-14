"""Build only a review .wlcp, never install a card or change the resident."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import build_card_patch, DEFAULT_RESIDENT_ID
from zfc_prism.loader.lut_benchmark_v2 import install_v2, PAGE
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import LINK_BASE, CHECK_BASES, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase3/lut-bench-v2"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
TARGET = OUT / "CPU640-v2.wlcp"


def compile_kernel():
    OUT.mkdir(exist_ok=True, parents=True)
    versions = []
    for base in (0x10000, 0x20000):
        elf = OUT / f"lb2-{base:x}.elf"
        raw = elf.with_suffix(".bin")
        subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-a9", "-mthumb",
                        "-mfloat-abi=soft", "-O2", "-fno-strict-aliasing", "-ffreestanding",
                        "-Wall", "-Wextra", "-Werror", "-nostdlib",
                        f"-Wl,--build-id=none,-Ttext={base:#x},-e,lb2_main",
                        *(ROOT/"src/media"/f for f in ("nv65.c","nv65.S","nv65_v2.S","nv65_v2.c")),
                        "-o",elf],check=True)
        subprocess.run(["arm-none-eabi-objcopy","-j",".text","-O","binary",elf,raw],check=True)
        symbols = subprocess.check_output(["arm-none-eabi-nm",elf],text=True)
        assert "__aeabi" not in symbols
        offsets = {s[2]:int(s[0],16)-base for s in map(str.split,symbols.splitlines())
                   if len(s)==3 and s[1]=="T" and s[2].startswith("lb2_")}
        binary = raw.read_bytes()
        assert not any(i.mnemonic.startswith(("v","sdiv","udiv")) for i in disassemble(binary,base))
        versions.append((binary,offsets))
    assert versions[0] == versions[1]
    return versions[0]


def build():
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest()=="cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT/"outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident,dict(size=len(stock),sha256="4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7")).passed
    kernel, symbols = compile_kernel()
    table = (OUT.parent/"lut-bench/nonlinear.nv65").read_bytes()
    def feature(plan):
        install_v2(plan,kernel,symbols,table)
    blob,_ = build_card_patch(stock,features=[feature])
    patch = unpack_wlcp(blob,expected_resident_id=DEFAULT_RESIDENT_ID)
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
