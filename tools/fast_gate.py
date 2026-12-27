"""Single-command fast verification gate for Z fc SD-card modules (L1 + L2 + L3).

Avoids redundant full-suite pytest, repeated MMU checks, and unrequested review ZIPs.
Usage:
    python3 tools/fast_gate.py m18
    python3 tools/fast_gate.py batch1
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
    "live-photo": {
        "build": ["/usr/bin/python3", "tools/build_live_photo.py"],
        "pytest": ["tests/test_live_photo.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_live_photo_qemu.py"],
        "static_json": "outputs/phase4/live-photo/static.json",
        "qemu_json": "outputs/phase4/live-photo/qemu.json",
    },
    "batch3": {
        "build": ["/usr/bin/python3", "tools/build_batch3.py"],
        "pytest": ["tests/test_batch3_portrait_af.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_batch3_qemu.py"],
        "static_json": "outputs/phase4/batch3/static.json",
        "qemu_json": "outputs/phase4/batch3/qemu.json",
    },
    "m17": {
        "build": ["/usr/bin/python3", "tools/build_m17.py"],
        "pytest": ["tests/test_m17_precapture.py", "tests/test_m17_xmp_crop.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m17_qemu.py"],
        "static_json": "outputs/phase4/m17/static.json",
        "qemu_json": "outputs/phase4/m17/qemu.json",
    },
    "m18": {
        "build": ["/usr/bin/python3", "tools/build_m18.py", "--both"],
        "pytest": ["tests/test_m18_gyro.py", "tests/test_m18_video_curves.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_m18_qemu.py"],
        "static_json": "outputs/phase4/m18/static.json",
        "qemu_json": "outputs/phase4/m18/qemu.json",
    },
    "m14-shot": {
        "build": ["/usr/bin/python3", "tools/build_m14.py"],
        "pytest": ["tests/test_m14.py::test_efcs_saved_slot2_and_silent"],
        "qemu": ["/usr/bin/python3", "tools/verify_m14_shot_qemu.py"],
        "static_json": "outputs/phase4/m14/static.json",
        "qemu_json": "outputs/phase4/m14/shot.json",
    },
    "fn-lut": {
        "build": ["/usr/bin/python3", "tools/build_fn_lut.py"],
        "pytest": ["tests/test_fn_recipe.py", "tests/test_fn_strip.py", "tests/test_batch1.py", "tests/test_m16.py", "tests/test_m15.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_fn_lut_qemu.py"],
        "static_json": "outputs/phase4/fn-lut/static.json",
        "qemu_json": "outputs/phase4/fn-lut/qemu.json",
    },
    "batch1": {
        "build": ["/usr/bin/python3", "tools/build_batch1.py"],
        "pytest": ["tests/test_batch1.py", "tests/test_m16.py", "tests/test_m15.py"],
        "qemu": ["/usr/bin/python3", "tools/verify_batch1_qemu.py"],
        "static_json": "outputs/phase4/batch1/static.json",
        "qemu_json": "outputs/phase4/batch1/qemu.json",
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
    if args.target == "fn-lut":
        env["ZFC_BATCH_PROFILE"] = "fn-lut"
    env["PATH"] = f"{ROOT.parent / 'zfc-qemu/.local/photo-toolchain/usr/bin'}:{ROOT / '.venv/bin'}:{env.get('PATH', '')}"
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{ROOT / 'tools'}:{ROOT / '.venv/lib/python3.12/site-packages'}:/usr/lib/python3/dist-packages"

    def run(step: str, cmd: list[str]) -> str:
        res = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
        if res.returncode != 0:
            print(json.dumps({"target": args.target, "failed_step": step, "rc": res.returncode, "stderr": res.stderr[-4000:], "stdout": res.stdout[-1500:]}, indent=2))
            raise SystemExit(res.returncode)
        return res.stdout.strip()

    run("L1_build", prof["build"])
    l2 = run("L2_pytest", ["/usr/bin/python3", "-m", "pytest", "-q", *prof["pytest"]])
    if args.target == "m18":
        assert "passed" in l2 and "skipped" not in l2
        run("PC_video", ["/usr/bin/python3", "tools/pc_sim_m16.py", "--video-dir",
                         "outputs/phase4/m18/np3", "--out-dir", "outputs/phase4/m18"])
    if not args.skip_qemu:
        run("L3_qemu", prof["qemu"])

    static_info = json.loads((ROOT / prof["static_json"]).read_text())
    out = {
        "target": args.target,
        **({"backend_only": True} if static_info.get("backend_only") else {}),
        "passed": True,
        "bytes": static_info["bytes"],
        "sha256": static_info["sha256"],
        "l2_tests": prof["pytest"],
        "l2_result": l2.splitlines()[-1],
        "l3_ran": not args.skip_qemu,
    }
    if args.target == "live-photo":
        combo = json.loads((ROOT / "outputs/phase4/live-photo/with-full/static.json").read_text())
        assert "passed" in l2 and "skipped" not in l2
        for build in (static_info, combo):
            assert build["overlap"] == build["missing_glyphs"] == build["bic_sp"] == build["vfp"] == 0
        out.update(camera_verified=False, combo_sha256=combo["sha256"], combo_bytes=combo["bytes"],
                   combo_edits=combo["edit_count"])
        if not args.skip_qemu:
            q = json.loads((ROOT / prof["qemu_json"]).read_text())
            assert q["passed"] and q["combo_sha256"] == combo["sha256"]
            for case in q["scenarios"]:
                assert case["wl_log"] == "S=01" and case["unmodeled"] == case["copy_reject"] == 0
            out["cold_boots"] = q["scenarios"]
    if args.target in ("m17", "batch3"):
        combo = json.loads((ROOT / f"outputs/phase4/{args.target}/with-full/static.json").read_text())
        assert "passed" in l2 and "skipped" not in l2
        for build in (static_info, combo):
            assert build["overlap"] == build["missing_glyphs"] == build["bic_sp"] == build["vfp"] == 0
        out.update(camera_verified=False, combo_sha256=combo["sha256"], combo_bytes=combo["bytes"])
        if not args.skip_qemu:
            q = json.loads((ROOT / prof["qemu_json"]).read_text())
            assert q["passed"] and q["persistent"]
            for case, build in zip(q["scenarios"], (static_info, static_info, combo), strict=True):
                assert case["sha256"] == build["sha256"] and case["wl_log"] == "S=01"
                assert case["unmodeled"] == case["copy_reject"] == 0
            out["cold_boots"] = q["scenarios"]
    if args.target == "m18":
        combo = json.loads((ROOT / "outputs/phase4/m18/with-fn-lut/static.json").read_text())
        for build, edits in ((static_info, 2), (combo, 75)):
            assert build["edit_count"] == edits and build["fn_edits"] == 73
            assert build["vfp"] == build["bic_sp"] == build["fn_overlap"] == 0
        out.update(camera_verified=False, vfp=static_info["vfp"], bic_sp=static_info["bic_sp"],
                   fn_overlap=static_info["fn_overlap"], combo_sha256=combo["sha256"], combo_bytes=combo["bytes"])
        if not args.skip_qemu:
            assert (ROOT / prof["qemu_json"]).is_file()
    if not args.skip_qemu and (ROOT / prof["qemu_json"]).exists():
        q = json.loads((ROOT / prof["qemu_json"]).read_text())
        if args.target == "m18":
            assert q["passed"] and q["scenarios"][1]["mipu_inject_restore"]
            for case, build in zip(q["scenarios"], (static_info, combo), strict=True):
                assert case["sha256"] == build["sha256"] and case["bytes"] == build["bytes"]
                assert case["unmodeled"] == case["copy_reject"] == 0
                assert case["temp_deleted"] and case["wl_log"] == "S=01"
                assert case["frames"] == 24 and case["imu_samples"] == 160
            out["cold_boots"] = q["scenarios"]
        if args.target == "fn-lut":
            assert q["fn_strip_tested"] and q["recipe_switch"] and q["bad_candidate_preserved"]
            assert q["unmodeled"] == q["copy_reject"] == 0
            assert q["missing_fallback"] and q["stock_override"]
            out.update(fn_inputs=q["fn_inputs"], fn_property_restore=q["fn_property_restore"],
                       native_fn_events_verified=q["native_fn_events_verified"],
                       lcd_evf_pixels_verified=q["lcd_evf_pixels_verified"])
        if args.target in ("batch1", "fn-lut"):
            assert q["passed"] and q["sha256"] == static_info["sha256"]
            assert q["bytes"] == static_info["bytes"] and q["cold_restore"]
            out.update(unmodeled=q["unmodeled"], copy_reject=q["copy_reject"])
        out["qemu_scenarios"] = len(q.get("scenarios", []))
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
