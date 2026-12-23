#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Z fc Prism contributors
"""Safe SD-card deployer for verified Z fc WL.PAT and Direct-ISP .YF4 presets.

Safety checks:
- Refuses any mount whose block-device UUID is not exactly 5AD1-6B03 (never touches /dev/sdb1).
- Archives previous ZFC/WL.PAT, ZFC/WL.LOG, and diagnostic BINs into --archive-dir.
- Isolates previous on-card ZFC/WL.PAT -> WL.XXP and ZFC/WL.LOG -> WL.XXL.
- Validates every .YF4 preset with parse_direct_isp_yf4 before copying to ZFC/NP3/.
- Verifies every written file with byte-for-byte cmp + SHA-256 and preserves all user files.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zfc_prism.host.np3_yf4 import parse_direct_isp_yf4

EXPECTED_UUID = "5AD1-6B03"
PRESERVED_ENTRIES = (
    "LUT01.BIN", "LUT02.BIN", "LUT03.BIN", "LUT04.BIN",
    "LUT05.BIN", "LUT06.BIN", "LUT07.BIN", "LUT08.BIN",
    "LVL01.BIN", "LVL02.BIN", "LVL03.BIN", "LVL04.BIN",
    "LVL05.BIN", "LVL06.BIN", "LVL07.BIN", "LVL08.BIN",
    "LUTNAM.BIN", "LUTCFG.BIN", "SNDCFG.BIN", "VIEWCFG.BIN",
    "SHUTTER", "SHUTTER.WAV",
)


def find_sd_mount(expected_uuid: str) -> tuple[str, Path]:
    res = subprocess.run(
        ["lsblk", "-J", "-o", "PATH,UUID,LABEL,MOUNTPOINT"],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(res.stdout)

    def walk(nodes):
        for n in nodes:
            yield n
            for c in n.get("children", ()):
                yield from walk([c])

    matches = [n for n in walk(data.get("blockdevices", ())) if (n.get("uuid") or "").upper() == expected_uuid.upper()]
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly 1 device with UUID {expected_uuid}, found {matches}")
    dev = matches[0]
    path = dev.get("path") or ""
    if path == "/dev/sdb1":
        raise RuntimeError("Refusing to touch /dev/sdb1")
    mp = dev.get("mountpoint")
    if not mp:
        raise RuntimeError(f"Device {path} (UUID {expected_uuid}) is not mounted")
    return path, Path(mp)


def next_backup_num(zfc_dir: Path) -> int:
    used = set()
    for p in zfc_dir.iterdir():
        m = re.fullmatch(r"WL\.(\d\d)[PL]", p.name.upper())
        if m:
            used.add(int(m.group(1)))
    return max(used, default=0) + 1


def file_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def verify_copy(src: Path, dst: Path) -> str:
    a, b = src.read_bytes(), dst.read_bytes()
    if a != b:
        raise RuntimeError(f"Byte mismatch after copy: {dst} != {src}")
    return sha256(b).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--wl-pat", type=Path, required=True)
    ap.add_argument("--np3-dir", type=Path, default=None)
    ap.add_argument("--archive-dir", type=Path, required=True)
    ap.add_argument("--uuid", default=EXPECTED_UUID)
    ap.add_argument("--unmount", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.uuid.upper() != EXPECTED_UUID:
        raise SystemExit(f"Refusing non-test SD UUID: {args.uuid} (expected {EXPECTED_UUID})")

    wl_pat = args.wl_pat.resolve()
    if not wl_pat.exists():
        raise SystemExit(f"Missing WL.PAT: {wl_pat}")

    dev_path, mount = find_sd_mount(EXPECTED_UUID)
    zfc_dir = mount / "ZFC"
    if not zfc_dir.is_dir():
        raise SystemExit(f"Missing ZFC directory on {mount}")

    # Snapshot preserved user files before touching anything.
    before_hashes = {}
    for name in PRESERVED_ENTRIES:
        p = zfc_dir / name
        if p.is_file():
            before_hashes[name] = file_sha256(p)
        elif p.is_dir():
            before_hashes[name] = f"dir:{len(list(p.iterdir()))}"

    # Validate optional NP3 .YF4 files before touching the card.
    np3_files: list[tuple[Path, dict]] = []
    if args.np3_dir is not None:
        if not args.np3_dir.is_dir():
            raise SystemExit(f"Missing --np3-dir: {args.np3_dir}")
        for p in sorted(args.np3_dir.glob("B??.YF4")):
            if not re.fullmatch(r"B(0[1-9]|1[0-6])\.YF4", p.name):
                raise SystemExit(f"Invalid 8.3 NP3 filename: {p.name}")
            info = parse_direct_isp_yf4(p.read_bytes())
            np3_files.append((p, info))

    bnum = next_backup_num(zfc_dir)
    bak_pat = f"WL.{bnum:02d}P"
    bak_log = f"WL.{bnum:02d}L"

    summary = {
        "device": dev_path,
        "mount": str(mount),
        "uuid": EXPECTED_UUID,
        "new_wl_pat": str(wl_pat),
        "new_wl_pat_bytes": wl_pat.stat().st_size,
        "new_wl_pat_sha256": file_sha256(wl_pat),
        "backup_pat": bak_pat,
        "backup_log": bak_log,
        "np3_count": len(np3_files),
        "np3_files": [{"name": p.name, "title": info.get("name", ""), "bytes": p.stat().st_size} for p, info in np3_files],
        "preserved_checked": sorted(before_hashes),
        "dry_run": args.dry_run,
    }
    if args.dry_run:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    # 1) Archive existing WL.PAT, WL.LOG, and diagnostic BINs locally.
    args.archive_dir.mkdir(parents=True, exist_ok=True)
    archived = []
    for name in ("WL.PAT", "WL.LOG", "M9.BIN", "M11K.BIN", "LVREF.BIN", "VIEWLOG.BIN", "VIEWCFG.BIN", "FXCFG.BIN", "SNDCFG.BIN"):
        src = zfc_dir / name
        if src.is_file():
            shutil.copy2(src, args.archive_dir / name)
            archived.append(name)
    summary["archived_locally"] = archived

    # 2) Isolate previous WL.PAT / WL.LOG on the card.
    cur_pat = zfc_dir / "WL.PAT"
    cur_log = zfc_dir / "WL.LOG"
    if cur_pat.is_file():
        shutil.move(str(cur_pat), str(zfc_dir / bak_pat))
    if cur_log.is_file():
        shutil.move(str(cur_log), str(zfc_dir / bak_log))

    # 3) Copy & verify new WL.PAT.
    dst_pat = zfc_dir / "WL.PAT"
    shutil.copy2(wl_pat, dst_pat)
    summary["verified_wl_pat_sha256"] = verify_copy(wl_pat, dst_pat)

    # 4) Copy & verify NP3 Direct-ISP .YF4 presets.
    if np3_files:
        np3_dst = zfc_dir / "NP3"
        np3_dst.mkdir(exist_ok=True)
        verified_np3 = []
        for src, info in np3_files:
            dst = np3_dst / src.name
            shutil.copy2(src, dst)
            h = verify_copy(src, dst)
            verified_np3.append({"name": src.name, "title": info.get("name", ""), "bytes": dst.stat().st_size, "sha256": h})
        summary["verified_np3"] = verified_np3

    # 5) Re-check preserved user files.
    for name, before in before_hashes.items():
        p = zfc_dir / name
        after = file_sha256(p) if p.is_file() else (f"dir:{len(list(p.iterdir()))}" if p.is_dir() else "MISSING")
        if after != before:
            raise RuntimeError(f"Preserved entry changed: {name} ({before} -> {after})")

    subprocess.run(["sync"], check=True)
    unmounted = False
    if args.unmount:
        um = subprocess.run(["udisksctl", "unmount", "-b", dev_path], capture_output=True, text=True)
        if um.returncode != 0:
            um2 = subprocess.run(["umount", str(mount)], capture_output=True, text=True)
            if um2.returncode != 0:
                raise RuntimeError(f"Failed to unmount {dev_path}: {um.stderr or um2.stderr}")
        unmounted = True
    summary["unmounted"] = unmounted
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
