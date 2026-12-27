# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Build and statically verify standalone Z fc C 1.81 Live Photo WLCP v2 module."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from build_m13 import FIRMWARE, build as build_menu
from build_m18 import compile_kernel as compile_m18
from zfc_prism.assembly import disassemble
from zfc_prism.loader import imu_embed as imu, live_photo as lp
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/live-photo"


def _check_non_shared_overlap(stock: bytes) -> None:
    """Verify all 8 non-LEAVE hooks have zero overlap with existing full-build hooks."""
    # Collect existing edits from batch3/full + m18 (skipping m17's LEAVE which is Phase 2 chained).
    full = build_menu(sound=True, view=True, fx=True, capture=True, recipe=True, feature_only=True)
    gyro_code, gyro_symbols, _ = compile_m18(out=OUT)

    def gyro(plan):
        imu.install(plan, gyro_code, gyro_symbols)

    ref = Plan(stock, tail_base=LINK_BASE, card=True)
    full(ref)
    gyro(ref)
    existing = [(ref.image.base + e.offset, len(e.expected)) for e in ref.edits]
    for site, raw_hex in lp.SITES.items():
        if site == lp.LEAVE:
            continue
        length = len(bytes.fromhex(raw_hex))
        for ea, elen in existing:
            if site < ea + elen and ea < site + length:
                raise ValueError(f"Live Photo hook {site:#x} overlaps existing edit {ea:#x} ({elen} B)")


def build() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    stock = FIRMWARE.read_bytes()
    lp.check(stock)
    compiled = lp.compile_kernel(out=OUT)

    # Check overlap against existing full + gyro hooks (LEAVE is planned Phase 2 chain with M17).
    _check_non_shared_overlap(stock)

    def feature(plan):
        lp.install(plan, compiled, alone=True, pre_mode_ptr=0)

    blob, _ = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(patch.edits) == len(lp.SITES), len(patch.edits)
    assert len(patch.init) == 1, len(patch.init)
    assert len(blob) < 1024 * 1024, len(blob)

    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        assert relocate(patch.tail, patch.relocs, base - LINK_BASE) == bytes(plan.tail)
        assert [base + fn for fn in patch.init] == plan.init_functions
        for e, linked in zip(patch.edits, plan.edits, strict=True):
            assert e.address == plan.image.base + linked.offset
            assert e.expected == linked.expected
            assert relocate(e.replacement, e.relocs, base - LINK_BASE) == linked.replacement
        for addr, size, thumb, name in plan.code_spans:
            imu.audit(disassemble(plan.tail[addr - base:addr - base + size], addr, thumb=thumb))
        assert plan.features["live_photo"]["state"] % 64 == 0

    meta = plan.features["live_photo"]
    offsets = {
        "state": meta["state"] - LINK_BASE,
        "callback": meta["callback"] - LINK_BASE,
        "cfg_path": meta["cfg_path"] - LINK_BASE,
        "probe_path": meta["probe_path"] - LINK_BASE,
        "boot": meta["boot"] - LINK_BASE,
        **{k: v - LINK_BASE for k, v in meta["functions"].items()},
    }
    info = dict(
        bytes=len(blob),
        sha256=sha256(blob).hexdigest(),
        kernel_bytes=len(compiled["code"]),
        instructions=compiled["instructions"],
        edit_count=len(patch.edits),
        relocations=len(patch.relocs),
        offsets=offsets,
        fields=compiled["fields"],
        revision=compiled["revision"],
        vfp=0,
        bic_sp=0,
        overlap=0,
        shared_phase2=["LEAVE@0x100a6f10"],
        camera_verified=False,
    )
    (OUT / "WL.PAT").write_bytes(blob)
    (OUT / "static.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps({k: v for k, v in info.items() if k != "fields"}, indent=2))
    return info


if __name__ == "__main__":
    build()
