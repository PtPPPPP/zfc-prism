"""Build and statically verify G1 (recording-lifecycle 6-axis ICM-42605 Gyroflow card)."""
from hashlib import sha256
import json
from pathlib import Path

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.loader.gyro_rec import DEFAULT_I2C_BASE, DEFAULT_MAX_SAMPLES, SITES, compile_g1_kernel, install
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase3/gyro-rec"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
RESIDENT_SHA = "4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7"


def build(out: Path = OUT, *, max_samples: int = DEFAULT_MAX_SAMPLES, i2c_base: int = DEFAULT_I2C_BASE):
    out.mkdir(parents=True, exist_ok=True)
    stock = FIRMWARE.read_bytes()
    assert sha256(stock).hexdigest() == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    resident = (ROOT / "outputs/resident/EG198581.BIN").read_bytes()
    assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed

    kernel, symbols = compile_g1_kernel()

    def feature(plan):
        install(plan, kernel, symbols, max_samples=max_samples, i2c_base=i2c_base)

    blob, plan = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob) - 24 <= 0x200000
    assert len(patch.init) == 1 and [e.address for e in patch.edits] == SITES

    spans = {}
    for base in (*CHECK_BASES, LINK_BASE):
        check_plan = Plan(stock, tail_base=base, card=True)
        feature(check_plan)
        tail = relocate(patch.tail, patch.relocs, base - LINK_BASE)
        assert tail == bytes(check_plan.tail)
        for e, edit in zip(patch.edits, check_plan.edits, strict=True):
            assert relocate(e.replacement, e.relocs, base - LINK_BASE) == edit.replacement
        spans = {}
        for addr, n, thumb, name in check_plan.code_spans:
            ins = disassemble(tail[addr - base : addr - base + n], addr, thumb=thumb)
            spans[name] = dict(bytes=n, instructions=len(ins))

    info = dict(
        bytes=len(blob),
        sha256=sha256(blob).hexdigest(),
        kernel_sha256=sha256(kernel).hexdigest(),
        kernel_bytes=len(kernel),
        max_samples=max_samples,
        i2c_base=hex(i2c_base),
        bases=[*CHECK_BASES, LINK_BASE],
        relocations=len(patch.relocs),
        init_count=len(patch.init),
        sites=[hex(a) for a in SITES],
        spans=spans,
        symbols=symbols,
        emulation_offsets={k: (v - LINK_BASE if isinstance(v, int) and v >= LINK_BASE else v) for k, v in check_plan.features["gyro_rec"].items()},
    )
    (out / "build.json").write_text(json.dumps(info, indent=2) + "\n")
    (out / "G1.wlcp").write_bytes(blob)
    return blob, check_plan, feature, info


if __name__ == "__main__":
    _, _, _, info = build()
    print(json.dumps(info, indent=2))
