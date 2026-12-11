"""Command-line interface for zfc-prism."""

from __future__ import annotations

import argparse
import importlib
import json
import pathlib
import shutil
import subprocess
import sys

from .container import extract_eg_from_container
from .diagnostics import analyze_nor_boot
from .recon.probe_eg import run_recon
from .wlcp import unpack_wlcp


def _cmd_verify_env(_args: argparse.Namespace) -> int:
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    required_ok = True
    for mod, role in (
        ("keystone", "Thumb-2/ARM assembler (.[asm])"),
        ("capstone", "Disassembly gate (.[asm])"),
        ("unicorn", "CPU instruction emulation (.[verify])"),
        ("pytest", "Test runner (.[dev])"),
    ):
        try:
            m = importlib.import_module(mod)
            ver = getattr(m, "__version__", "installed")
            print(f"  [OK]      {mod:<10} {ver} -- {role}")
        except ImportError:
            print(f"  [MISSING] {mod:<10} -- {role}")
            required_ok = False

    for cmd, note in (
        ("arm-none-eabi-gcc", "Optional C payload compiler (13.2.1 recommended)"),
        ("wsl", "Windows Subsystem for Linux (for zfc-qemu port)"),
    ):
        found = shutil.which(cmd)
        print(f"  [{'FOUND' if found else 'ABSENT ':7}] {cmd:<18} {found or note}")

    if shutil.which("wsl"):
        try:
            out = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=5)
            distros = out.stdout.decode("utf-16-le", "replace").strip()
            print(f"  WSL distros: {distros or '(none installed yet -- see docs/QEMU-PORTING-PLAN.md)'}")
        except Exception:
            pass

    return 0 if required_ok else 1


def _cmd_recon(args: argparse.Namespace) -> int:
    fw_path = pathlib.Path(args.firmware)
    if not fw_path.exists():
        print(f"Firmware not found: {fw_path}", file=sys.stderr)
        return 2
    tables = pathlib.Path(args.tables) if args.tables else None
    zsamples = pathlib.Path(args.zero_samples) if args.zero_samples else None
    eg = extract_eg_from_container(
        fw_path.read_bytes(),
        tables_path=tables,
        zero_samples_path=zsamples,
        verify_stock_hash=not args.no_hash_check,
    )
    report = run_recon(eg, strict=not args.no_hash_check)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        out_path = pathlib.Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote recon report to {out_path}")
    else:
        print(text)
    return 0


def _cmd_inspect_wlcp(args: argparse.Namespace) -> int:
    blob = pathlib.Path(args.file).read_bytes()
    patch = unpack_wlcp(blob)
    summary = {
        "resident_id": hex(patch.resident_id),
        "link_base": hex(patch.link_base),
        "tail_bytes": len(patch.tail),
        "relocs_count": len(patch.relocs),
        "edits_count": len(patch.edits),
        "init_offsets": [hex(x) for x in patch.init],
        "extra_sections": len(patch.extra),
    }
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_analyze_nor(args: argparse.Namespace) -> int:
    try:
        nor = pathlib.Path(args.nor).read_bytes()
        diag = pathlib.Path(args.diag).read_text(encoding="ascii") if args.diag else None
        report = analyze_nor_boot(nor, diag_text=diag)
    except (OSError, ValueError) as exc:
        print(f"analyze-nor: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if diag is not None and not report["diag"]["consistent"] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zfc-prism", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_env = sub.add_parser("verify-env", help="Check local toolchain and emulation dependencies")
    p_env.set_defaults(func=_cmd_verify_env)

    p_rec = sub.add_parser("recon", help="Run read-only static reconnaissance on Z_fc_0181.bin")
    p_rec.add_argument("--firmware", required=True, help="Path to official Z_fc_0181.bin")
    p_rec.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_rec.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_rec.add_argument("--out", help="Optional output JSON report path")
    p_rec.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_rec.set_defaults(func=_cmd_recon)

    p_wl = sub.add_parser("inspect-wlcp", help="Validate and inspect a WLCP v2 card patch file")
    p_wl.add_argument("file", help="Path to WL.PATCH")
    p_wl.set_defaults(func=_cmd_inspect_wlcp)

    p_an = sub.add_parser("analyze-nor", help="Analyze dumped 128 KiB NORBOOT.BIN (and optional DIAG.TXT)")
    p_an.add_argument("--nor", required=True, help="Path to NORBOOT.BIN (131072 bytes)")
    p_an.add_argument("--diag", help="Optional path to DIAG.TXT")
    p_an.set_defaults(func=_cmd_analyze_nor)

    args = ap.parse_args(argv)
    return args.func(args)
