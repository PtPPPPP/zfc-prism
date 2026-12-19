"""Build and statically verify M9 (multi-shot M-size NV65 LUT loaded from A:\\ZFC\\LUT65.BIN)."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.loader.m9 import SITES, install
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase4/m9"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
TARGET = OUT / "M9.wlcp"
RESIDENT_SHA = "4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7"


def compile_text(files, symbol, out=OUT, *, adaptive=False, ml=False):
    versions = []
    for base in (0x10000, 0x20000):
        elf = out / f"{symbol}-{base:x}.elf"
        subprocess.run(
            [
                "arm-none-eabi-gcc",
                "-mcpu=cortex-a9",
                "-mthumb",
                *(["-DM9_ADAPTIVE"] if adaptive else []),
                *(["-DM10", "-Wl,-u,ml_worker"] if ml else []),
                "-mfloat-abi=soft",
                "-O2",
                "-ffunction-sections",
                "-ffreestanding",
                "-fno-strict-aliasing",
                "-nostdlib",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-Wl,--gc-sections,-u,m9_init,-u,m9_done,-u,m9_bind,-u,m9_start,-u,m9_export,--build-id=none,-Ttext={base:#x},-e,{symbol}",
                *(ROOT / "src/media" / f for f in files),
                *([ROOT / "src/media/nv65_adaptive.S"] if adaptive else []),
                *([ROOT / "src/media/ml_row.S"] if ml else []),
                "-o",
                elf,
            ],
            check=True,
        )
        binfile = elf.with_suffix(".bin")
        subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, binfile], check=True)
        raw = binfile.read_bytes()
        symbols = subprocess.check_output(["arm-none-eabi-nm", "-S", elf], text=True)
        assert "__aeabi" not in symbols, f"Unexpected __aeabi helper in symbols: {symbols}"
        offsets = {s[-1]: int(s[0], 16) - base for s in map(str.split, symbols.splitlines()) if s[-2] == "T"}
        assert not any(i.mnemonic.startswith(("v", "sdiv", "udiv")) for i in disassemble(raw, base))
        versions.append((raw, offsets))
    assert versions[0] == versions[1]
    return versions[0]


def build(out=None, *, adaptive=False, ml=False):
    adaptive = ml or adaptive
    if out is None:
        out = OUT.with_name("m10") if ml else OUT.with_name("m9-adaptive") if adaptive else OUT
    out.mkdir(exist_ok=True, parents=True)
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest() == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT / "outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed

    kernel, symbols = compile_text(["m9.c", "nv65.S", "nv65_v2.S", "m8_row.S", "dma640_clean.S"], "m9_call", out, adaptive=adaptive, ml=ml)

    def feature(plan):
        install(plan, kernel, symbols)

    blob, _ = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob) - 24 <= 0x200000
    assert patch.init and [e.address for e in patch.edits] == SITES

    spans = {}
    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        assert relocate(patch.tail, patch.relocs, base - LINK_BASE) == bytes(plan.tail)
        for e, edit in zip(patch.edits, plan.edits, strict=True):
            assert relocate(e.replacement, e.relocs, base - LINK_BASE) == edit.replacement
        spans = {}
        for addr, n, thumb, name in plan.code_spans:
            ins = disassemble(bytes(plan.tail[addr - base : addr - base + n]), addr, thumb=thumb)
            spans[name] = dict(bytes=n, instructions=len(ins))

    info = dict(
        bytes=len(blob),
        sha256=sha256(blob).hexdigest(),
        kernel_sha256=sha256(kernel).hexdigest(),
        kernel_bytes=len(kernel),
        bases=[*CHECK_BASES, LINK_BASE],
        relocations=len(patch.relocs),
        init_count=len(patch.init),
        sites=[hex(a) for a in SITES],
        spans=spans,
        symbols=symbols,
        emulation_offsets={k: v - LINK_BASE for k, v in plan.features["m9"].items()},
    )
    (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
    (out / ("M10.wlcp" if ml else "M9.wlcp")).write_bytes(blob)
    return blob, plan, feature


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adaptive", action="store_true")
    parser.add_argument("--m10", action="store_true")
    args = parser.parse_args()
    folder = OUT.with_name("m10") if args.m10 else OUT.with_name("m9-adaptive") if args.adaptive else OUT
    build(folder, adaptive=args.adaptive, ml=args.m10)
    print((folder / "static.json").read_text())
