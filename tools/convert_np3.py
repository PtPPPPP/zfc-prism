#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Z fc Prism contributors
"""CLI wrapper to inspect Direct-ISP .YF4 files or convert Nikon .NP3 presets.

Uses the optional local read-only checkout at .local/wonder-lantern-z30/ when present
to convert .NP3 -> 1 KiB Direct-ISP .YF4 compatible with A:\\ZFC\\NP3\\B01..16.YF4.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zfc_prism.host.np3_yf4 import parse_direct_isp_yf4


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Validate and inspect a Direct-ISP .YF4 file")
    p_ins.add_argument("yf4", type=Path)

    p_conv = sub.add_parser("convert", help="Convert .NP3 to 1 KiB Direct-ISP .YF4 via local Z30 converter")
    p_conv.add_argument("np3", type=Path)
    p_conv.add_argument("out_yf4", type=Path)
    p_conv.add_argument("--name", default="", help="Optional ASCII title (max 31 chars)")

    args = ap.parse_args()
    if args.cmd == "inspect":
        info = parse_direct_isp_yf4(args.yf4.read_bytes())
        print(json.dumps(info, indent=2))
        return 0

    z30_src = ROOT / ".local/wonder-lantern-z30/src"
    if not z30_src.exists():
        print("Local Z30 converter not found at .local/wonder-lantern-z30/src", file=sys.stderr)
        return 2
    sys.path.insert(0, str(z30_src))
    from z30_extensions.host.cloud_np3.service import convert_np3_to_yf4  # type: ignore

    info = convert_np3_to_yf4(args.np3, args.out_yf4, title=args.name)
    yf4 = args.out_yf4.read_bytes()
    print(json.dumps({"out": str(args.out_yf4), "bytes": len(yf4), "convert": info, **parse_direct_isp_yf4(yf4)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
