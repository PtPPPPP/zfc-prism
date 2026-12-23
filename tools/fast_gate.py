"""Single-command fast verification gate for Z fc SD-card modules (L1 + L2 + L3).

Avoids redundant full-suite pytest, repeated MMU checks, and unrequested review ZIPs.
Usage:
    python3 tools/fast_gate.py m11
    python3 tools/fast_gate.py m10
    python3 tools/fast_gate.py combo
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

PROFILES = {
    "m14-shot": {
        "build": ["/usr/bin/python3", "tools/build_m14.py"],
        "pytest": ["tests/test_m14.py::test_efcs_saved_slot2_and_silent"],
        "qemu": ["/usr/bin/python3", "tools/verify_m14_shot_qemu.py"],
        "static_json": "outputs/phase4/m14/static.json",
        "qemu_json": "outputs/phase4/m14/shot.json",
    },
    "m16": {
        "build": ["/usr/bin/python3", "tools/build_m16.py"],
        "pytest": ["tests/test_m16.py", "tests/test_m15.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m16_qemu.py"],
        "static_json": "outputs/phase4/m16/static.json",
        "qemu_json": "outputs/phase4/m16/qemu.json",
    },
    "m15": {
        "build": ["/usr/bin/python3", "tools/build_m15.py"],
        "pytest": ["tests/test_m15.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m15_qemu.py"],
        "static_json": "outputs/phase4/m15/static.json",
        "qemu_json": "outputs/phase4/m15/qemu.json",
    },
    "m14": {
        "build": ["/usr/bin/python3", "tools/build_m14.py"],
        "pytest": ["tests/test_m14.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m14_qemu.py"],
        "static_json": "outputs/phase4/m14/static.json",
        "qemu_json": "outputs/phase4/m14/qemu.json",
    },
    "m13": {
        "build": ["/usr/bin/python3", "tools/build_m13.py"],
        "pytest": ["tests/test_m13.py", "tests/test_m11.py", "tests/test_m9.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m13_qemu.py"],
        "static_json": "outputs/phase4/m13/static.json",
        "qemu_json": "outputs/phase4/m13/qemu.json",
    },
    "m11": {
        "build": ["/usr/bin/python3", "tools/build_m11.py"],
        "pytest": ["tests/test_m11.py", "tests/test_m9.py", "tests/test_lut_combo.py", "tests/test_lv_lut.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m11_qemu.py"],
        "static_json": "outputs/phase4/m11/static.json",
        "qemu_json": "outputs/phase4/m11/qemu.json",
    },
    "m10": {
        "build": ["/usr/bin/python3", "tools/build_m9.py", "--m10"],
        "pytest": ["tests/test_m9.py", "tests/test_lut_combo.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m9_qemu.py", "--m10"],
        "static_json": "outputs/phase4/m10/static.json",
        "qemu_json": "outputs/phase4/m10/qemu-complete.json",
    },
    "combo": {
        "build": ["/usr/bin/python3", "tools/build_lut_combo.py"],
        "pytest": ["tests/test_lut_combo.py", "tests/test_m9.py", "tests/test_lv_lut.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_lut_combo_qemu.py"],
        "static_json": "outputs/phase4/combo/static.json",
        "qemu_json": "outputs/phase4/combo/qemu.json",
    },
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", choices=sorted(PROFILES))
    ap.add_argument("--skip-qemu", action="store_true", help="Run L1 + L2 only for rapid iteration")
    args = ap.parse_args()

    prof = PROFILES[args.target]
    env = os.environ.copy()
    env["PATH"] = f"{ROOT.parent / 'zfc-qemu/.local/photo-toolchain/usr/bin'}:{ROOT / '.venv/bin'}:{env.get('PATH', '')}"
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{ROOT / 'tools'}:{ROOT / '.venv/lib/python3.12/site-packages'}:/usr/lib/python3/dist-packages"

    def run(step: str, cmd: list[str]) -> None:
        res = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
        if res.returncode != 0:
            print(json.dumps({"target": args.target, "failed_step": step, "rc": res.returncode, "stderr": res.stderr[-1500:], "stdout": res.stdout[-1500:]}, indent=2))
            raise SystemExit(res.returncode)

    run("L1_build", prof["build"])
    run("L2_pytest", ["/usr/bin/python3", "-m", "pytest", "-q", *prof["pytest"]])
    if not args.skip_qemu:
        run("L3_qemu", prof["qemu"])

    static_info = json.loads((ROOT / prof["static_json"]).read_text())
    out = {
        "target": args.target,
        "passed": True,
        "bytes": static_info["bytes"],
        "sha256": static_info["sha256"],
        "l2_tests": prof["pytest"],
        "l3_ran": not args.skip_qemu,
    }
    if not args.skip_qemu and (ROOT / prof["qemu_json"]).exists():
        q = json.loads((ROOT / prof["qemu_json"]).read_text())
        out["qemu_scenarios"] = len(q.get("scenarios", []))
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
