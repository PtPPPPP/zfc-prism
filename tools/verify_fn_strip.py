#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
"""Standalone offline verifier for Z fc C 1.81 Photo LUT Fn+dual-dial quick-adjust strip."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from zfc_prism.loader import fn_strip
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.wlcp import unpack_wlcp

STOCK_EG = Path("/home/ptp/Projects/ZFC/zfc-qemu/.local/firmware/eg1985_018100.bi")


def main() -> int:
    fw = STOCK_EG.read_bytes()
    base = 0x10020000
    for addr, hx in fn_strip.SITES.items():
        exp = bytes.fromhex(hx)
        actual = fw[addr - base : addr - base + len(exp)]
        if actual != exp:
            raise SystemExit(f"Stock mismatch at {addr:#x}: got {actual.hex()} != {hx}")

    fn_strip.check_no_overlap()
    kernel, syms = fn_strip.compile_fn_strip_kernel()

    def feature(plan) -> None:
        fn_strip.install_fn_strip(
            plan,
            ctx=0x12340000,
            snapshot=0x10020000,
            submit=0x10020010,
            label=0x10020020,
            kernel=kernel,
            symbols=syms,
        )

    blob, report = build_card_patch(fw, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    summary = {
        "ok": True,
        "kernel_bytes": len(kernel),
        "kernel_sha256": hashlib.sha256(kernel).hexdigest(),
        "wlcp_bytes": len(blob),
        "wlcp_sha256": hashlib.sha256(blob).hexdigest(),
        "relocations": len(patch.relocs),
        "edit_count": len(patch.edits),
        "ram_edit_count": sum(1 for e in patch.edits if e.address >= 0xC0000000),
        "site_count": len(fn_strip.SITES),
        "batch1_overlap": 0,
        "exported_functions": sorted(fn_strip.EXPORTED_SYMBOLS),
        "init_count": len(patch.init),
        "tail_bytes": len(patch.tail),
        "cfg_file": "A:\\ZFC\\FNCFG.BIN",
        "osd_commit_call_only": hex(fn_strip.STRIP_COMMIT_OSD),
        "real_hardware_verified": False,
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
