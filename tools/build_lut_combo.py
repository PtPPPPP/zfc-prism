"""Build and statically verify unified M9 + LV1 combo WLCP module (outputs/phase4/combo/COMBO.wlcp)."""
from hashlib import sha256
import json
from pathlib import Path

from build_lv_lut import compile_text as compile_lv1
from build_m9 import compile_text as compile_m9

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.loader.lut_combo import SITES, install_combo
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase4/combo"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
RESIDENT_SHA = "4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7"


def build(out=OUT):
    out.mkdir(exist_ok=True, parents=True)
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest() == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT / "outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed

    m9_kernel, m9_symbols = compile_m9(["m9.c", "nv65.S", "nv65_v2.S", "m8_row.S", "dma640_clean.S"], "m9_call", out)
    lv_kernel, lv_symbols = compile_lv1(["lv_lut.c", "dma640_clean.S"], "lv_hook", out)

    def feature(plan):
        install_combo(plan, m9_kernel, m9_symbols, lv_kernel, lv_symbols)

    blob, _ = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob) - 24 <= 0x200000
    assert len(patch.init) == 2 and [e.address for e in patch.edits] == SITES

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

    combo_m = plan.features["lut_combo"]
    info = dict(
        bytes=len(blob),
        sha256=sha256(blob).hexdigest(),
        m9_kernel_sha256=sha256(m9_kernel).hexdigest(),
        lv_kernel_sha256=sha256(lv_kernel).hexdigest(),
        bases=[*CHECK_BASES, LINK_BASE],
        relocations=len(patch.relocs),
        init_count=len(patch.init),
        sites=[hex(a) for a in SITES],
        spans=spans,
        emulation_offsets={
            "m9": {k: v - LINK_BASE for k, v in combo_m["m9"].items()},
            "lv_lut": {k: v - LINK_BASE for k, v in combo_m["lv_lut"].items()},
            "page_entry": combo_m["page_entry"] - LINK_BASE,
        },
    )
    (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
    (out / "COMBO.wlcp").write_bytes(blob)
    return blob, plan, feature


if __name__ == "__main__":
    build()
    print((OUT / "static.json").read_text())
