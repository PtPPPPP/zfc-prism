"""Offline tests for the reusable USB-C PTP hardware test harness."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import usb_hw_test as uht


def test_probe_compiles_cleanly(tmp_path: Path):
    out_bin = tmp_path / "usb_hw_probe"
    res = subprocess.run(
        [
            "gcc", "-O2", "-Wall", "-Werror", "-std=c11",
            str(ROOT / "tools" / "usb_hw_probe.c"),
            "-o", str(out_bin),
            "-lgphoto2", "-lgphoto2_port",
        ],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    assert out_bin.is_file()
    help_res = subprocess.run([str(out_bin), "--help"], capture_output=True, text=True)
    assert help_res.returncode == 0
    assert "--lv-frames" in help_res.stdout


def test_cli_help_exits_zero():
    res = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "usb_hw_test.py"), "--help"],
        capture_output=True, text=True,
    )
    assert res.returncode == 0
    assert "--af-cycles" in res.stdout


def test_grey_drop_and_latency_stats():
    vivid = bytes((200, 120, 60)) * (16 * 16)
    slight = bytes((195, 122, 65)) * (16 * 16)
    grey = bytes((128, 128, 128)) * (16 * 16)

    base_stats = [uht.color_stats_from_rgb(vivid)]
    af_items = [
        ("af0_0.jpg", uht.color_stats_from_rgb(slight)),
        ("af0_1.jpg", uht.color_stats_from_rgb(grey)),
    ]
    drops = uht.detect_grey_drops(base_stats, af_items, drop_ratio=0.30)
    assert len(drops) == 1
    assert drops[0]["file"] == "af0_1.jpg"
    assert drops[0]["drop_pct"] == 100.0

    # Consistent vivid frames produce zero grey drops.
    assert uht.detect_grey_drops(base_stats, [("af1_0.jpg", uht.color_stats_from_rgb(slight))]) == []

    lat = uht.latency_summary([10.0, 20.0, 25.0, 30.0, 200.0])
    assert lat == {"count": 5, "min_ms": 10.0, "median_ms": 25.0, "p95_ms": 200.0, "max_ms": 200.0}
    assert uht.latency_summary([]) is None
