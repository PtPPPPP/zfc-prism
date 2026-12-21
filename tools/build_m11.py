"""Build and statically verify M11 (multi-slot selector + M10 dual-core L/M + LV1 liveview)."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.loader.lut_combo import LV1_SOURCES, M9_SOURCES, compile_thumb_kernel
from zfc_prism.loader.m11 import M11_SOURCES, SITES, install_m11
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/m11"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
RESIDENT_SHA = "4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7"


def build(out: Path = OUT):
    out.mkdir(exist_ok=True, parents=True)
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest() == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT / "outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed

    media_dir = ROOT / "src/media"
    m9_kernel, m9_symbols = compile_thumb_kernel(
        media_dir,
        M9_SOURCES,
        "m9_call",
        ("m9_init", "m9_done", "m9_bind", "m9_start", "m9_export"),
        adaptive=True,
        ml=True,
    )
    lv_kernel, lv_symbols = compile_thumb_kernel(
        media_dir, LV1_SOURCES, "lv_hook", ("lv_init", "lv_hook", "lv_export")
    )
    m11_kernel, m11_symbols = compile_thumb_kernel(
        media_dir,
        M11_SOURCES,
        "m11_init",
        ("m11_init", "m11_register_widget", "m11_page_open", "m11_on_key"),
    )

    def feature(plan):
        install_m11(plan, m9_kernel, m9_symbols, lv_kernel, lv_symbols, m11_kernel, m11_symbols)

    blob, _ = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob) - 24 <= 0x200000, f"M11 blob too large: {len(blob) - 24} > {0x200000}"
    assert len(patch.init) == 1 and [e.address for e in patch.edits] == SITES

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

    m11_m = plan.features["m11"]
    info = dict(
        bytes=len(blob),
        tail_bytes=len(blob) - 24,
        spare_bytes=0x200000 - (len(blob) - 24),
        sha256=sha256(blob).hexdigest(),
        m9_kernel_bytes=len(m9_kernel),
        m9_kernel_sha256=sha256(m9_kernel).hexdigest(),
        lv_kernel_bytes=len(lv_kernel),
        lv_kernel_sha256=sha256(lv_kernel).hexdigest(),
        m11_kernel_bytes=len(m11_kernel),
        m11_kernel_sha256=sha256(m11_kernel).hexdigest(),
        bases=[*CHECK_BASES, LINK_BASE],
        relocations=len(patch.relocs),
        init_count=len(patch.init),
        sites=[hex(a) for a in SITES],
        spans=spans,
        m11_symbols=m11_symbols,
        emulation_offsets={
            "m9": {k: v - LINK_BASE for k, v in m11_m["m9"].items()},
            "lv_lut": {k: v - LINK_BASE for k, v in m11_m["lv_lut"].items()},
            "sel": {k: v - LINK_BASE for k, v in m11_m["sel"].items()},
        },
    )
    (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
    (out / "M11.wlcp").write_bytes(blob)
    return blob, plan, feature


if __name__ == "__main__":
    build()
    print((OUT / "static.json").read_text())
