"""Build only a review .wlcp, never install a card or change the resident."""
from hashlib import sha256
import json
from pathlib import Path
import struct
from build_dma640_v3 import cinema65
import subprocess

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import build_card_patch, DEFAULT_RESIDENT_ID
from zfc_prism.loader.m8 import install,SITES
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import LINK_BASE, CHECK_BASES, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase4/m8-v2"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
TARGET = OUT / "M8-v2.wlcp"


def compile_text(files,symbol,out=OUT):
    versions=[]
    for base in (0x10000,0x20000):
        elf=out/f"{symbol}-{base:x}.elf"
        subprocess.run(["arm-none-eabi-gcc","-mcpu=cortex-a9","-mthumb","-mfloat-abi=soft",
            "-O2","-ffunction-sections","-ffreestanding","-fno-strict-aliasing","-nostdlib","-Wall","-Wextra","-Werror",
            f"-Wl,--gc-sections,-u,m8_done,-u,m8_bind,-u,m8_start,-u,m8_export,--build-id=none,-Ttext={base:#x},-e,{symbol}",
            *(ROOT/"src/media"/f for f in files),"-o",elf],check=True)
        binfile=elf.with_suffix(".bin")
        subprocess.run(["arm-none-eabi-objcopy","-j",".text","-O","binary",elf,binfile],check=True)
        raw=binfile.read_bytes()
        symbols=subprocess.check_output(["arm-none-eabi-nm","-S",elf],text=True)
        assert "__aeabi" not in symbols
        offsets={s[-1]:int(s[0],16)-base for s in map(str.split,symbols.splitlines()) if s[-2]=="T"}
        lengths={s[-1]:int(s[1],16) for s in map(str.split,symbols.splitlines()) if len(s)==4 and s[2]=="T"}
        assert not any(i.mnemonic.startswith(("v","sdiv","udiv")) for i in disassemble(raw,base))
        versions.append((raw,offsets,lengths))
    assert versions[0]==versions[1]
    return versions[0]


def build():
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest()=="cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT/"outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident,dict(size=len(stock),sha256="4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7")).passed
    OUT.mkdir(exist_ok=True, parents=True)
    kernel, symbols, _ = compile_text(["m8.c","nv65.S","nv65_v2.S","m8_row.S","dma640_clean.S"],"m8_call",OUT)
    table = cinema65()
    def feature(plan):
        install(plan,kernel,symbols,table)
    blob,_ = build_card_patch(stock,features=[feature])
    patch = unpack_wlcp(blob,expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob)-24 <= 0x200000
    assert not patch.init and [e.address for e in patch.edits]==SITES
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
    info["emulation_offsets"]={k:v-LINK_BASE for k,v in plan.features["m8"].items()}
    (OUT/"static.json").write_text(json.dumps(info,indent=2)+"\n")
    TARGET.write_bytes(blob)
    return blob,plan,feature


if __name__=="__main__":
    build()
    print((OUT/"static.json").read_text())
