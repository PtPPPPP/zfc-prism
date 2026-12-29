# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Build and statically verify standalone Z fc C 1.81 Live Photo WLCP v2 module."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from build_batch3 import B3
from build_m13 import FIRMWARE, build as build_menu
from build_m17 import ENTRY as PRE_ENTRY
from build_m18 import compile_kernel as compile_m18
from zfc_prism.assembly import disassemble
from zfc_prism.loader import batch3 as b3, imu_embed as imu, live_photo as lp, precapture as pre
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/live-photo"
OSD_SITE = 0x1032402E


def _audit_profile(stock: bytes, features: list, expected_edits: int, out: Path, extra_info: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    blob, _ = build_card_patch(stock, features=features)
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(patch.edits) == expected_edits, (out.name, len(patch.edits), expected_edits)
    assert len(blob) < 896 * 1024, (out.name, len(blob))
    edits_by_addr = {e.address: e.expected for e in patch.edits}
    assert len(edits_by_addr) == len(patch.edits), "duplicate hook address"
    sites = sorted(edits_by_addr)
    assert all(a + len(edits_by_addr[a]) <= b for a, b in zip(sites, sites[1:])), "overlapping edits"

    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        for feature in features:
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
    if "precapture" in plan.features:
        offsets["pre_state"] = plan.features["precapture"]["state"] - LINK_BASE
        offsets["pre_mode"] = plan.features["precapture"]["state"] - LINK_BASE
    if "menu_framework" in plan.features:
        offsets["menu_box"] = plan.features["menu_framework"]["menu_box"] - LINK_BASE
    if "batch3" in plan.features:
        offsets["b3_state"] = plan.features["batch3"]["state"] - LINK_BASE
    if "imu_embed" in plan.features:
        offsets["imu_state"] = plan.features["imu_embed"]["state"] - LINK_BASE

    info = dict(
        bytes=len(blob),
        sha256=sha256(blob).hexdigest(),
        edit_count=len(patch.edits),
        relocations=len(patch.relocs),
        init_count=len(patch.init),
        offsets=offsets,
        fields=extra_info["fields"],
        kernel_bytes=extra_info["kernel_bytes"],
        instructions=extra_info["instructions"],
        revision=extra_info["revision"],
        vfp=0,
        bic_sp=0,
        overlap=0,
        missing_glyphs=0,
        camera_verified=False,
    )
    if "shared_hooks" in extra_info:
        info["shared_hooks"] = extra_info["shared_hooks"]
    (out / "WL.PAT").write_bytes(blob)
    (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
    print(out, info["bytes"], info["sha256"], info["edit_count"])
    return info


def build() -> tuple[dict, dict]:
    OUT.mkdir(parents=True, exist_ok=True)
    stock = FIRMWARE.read_bytes()
    lp.check(stock)
    pre.check(stock)
    b3.check(stock)
    compiled = lp.compile_kernel(out=OUT)
    pc = compile_m18("precapture", PRE_ENTRY, OUT)
    b3_kernel, b3_sym, _ = compile_m18("batch3", B3, OUT)
    gyro_code, gyro_symbols, _ = compile_m18(out=OUT)
    full = build_menu(
        pre=True, batch3=True, live_photo=True,
        sound=True, view=True, fx=True, capture=True, recipe=True, feature_only=True,
    )

    extra = dict(
        fields=compiled["fields"],
        kernel_bytes=len(compiled["code"]),
        instructions=compiled["instructions"],
        revision=compiled["revision"],
    )

    # 1. Standalone Live Photo package (9 edits).
    standalone = _audit_profile(
        stock,
        [lambda p: lp.install(p, compiled, alone=True, pre_mode_ptr=0)],
        len(lp.SITES),
        OUT,
        {**extra, "shared_hooks": []},
    )

    # 2. Full all-in-one combo (batch3 with-full 84 edits + 8 new LP edits = 92).
    def lp_install_combo(plan):
        lp.install(plan, compiled, alone=False, defer_boot=True)

    def pre_install_combo(plan):
        pre.install(plan, *pc[:2])

    def lp_wire_combo(plan):
        lp_f = plan.features["live_photo"]
        pre_f = plan.features["precapture"]
        plan.put(lp_f["state"] + 12, struct.pack("<I", pre_f["state"]))
        if "view" in plan.features and "view_export" in plan.features["view"]:
            v = plan.features["view"]
            plan.put(lp_f["state"] + lp_f["fields"]["view_ptr"], struct.pack("<I", v["state"]))
            plan.put(lp_f["state"] + lp_f["fields"]["view_export_fn"], struct.pack("<I", v["view_export"] | 1))
        # Run lp_init AFTER pc_boot so M17 PRECFG.BIN is loaded before mutual exclusion check.
        plan.on_load(lp_f["boot"])

    def b3_install_combo(plan):
        b3.install(plan, b3_kernel, b3_sym, None)

    def gyro_install_combo(plan):
        imu.install(plan, gyro_code, gyro_symbols)

    expected_combo = 73 + 2 + 5 + len(b3.SITES) + (len(lp.SITES) - 1)
    combo = _audit_profile(
        stock,
        [lp_install_combo, pre_install_combo, lp_wire_combo, b3_install_combo, full, gyro_install_combo],
        expected_combo,
        OUT / "with-full",
        {**extra, "shared_hooks": [f"LEAVE@{lp.LEAVE:#x}", f"OSD@{OSD_SITE:#x}"]},
    )
    return standalone, combo


if __name__ == "__main__":
    build()
