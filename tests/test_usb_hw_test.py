"""Offline tests for the reusable USB-C PTP hardware test harness."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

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


LOG = """SAMPLE_PLAN base=1 af=1 window=400ms
LV_BASE 00 ok dt=12.5ms bytes=3
AF_CYCLE 0 drive rc=0 (OK) dt=130.3ms
LV_AF 0_0 ok dt=19.2ms bytes=3 offset=0.2ms
LV_AF 0_1 ok dt=15.5ms bytes=3 offset=200.1ms
LV_AF 0_2 ok dt=16.0ms bytes=3 offset=400.1ms
"""


@pytest.fixture
def run(tmp_path, monkeypatch):
    folder = uht.new_run_dir(tmp_path)
    for name in ("base_00", "af0_0", "af0_1", "af0_2"):
        (folder / "lv" / (name + ".jpg")).write_bytes(b"\xcc\x34\x23")
    (folder / "lv" / "af3_0.jpg").write_bytes(b"\x80" * 3)  # unrelated grey frame
    monkeypatch.setattr(uht, "image_color_stats", lambda path: uht.color_stats_from_rgb(path.read_bytes()))
    return folder


def test_replay_limits_samples_to_successful_transfers(run):
    r = uht.analyze_output(run, LOG)
    assert r["af_observation"] == "no_drop_in_samples"
    assert [s["offset_ms"] for s in r["af_samples"]] == [0.2, 200.1, 400.1]
    assert r["af_drives"][0]["dt_ms"] == 130.3
    assert r["lv_af_frames"] == 3 and not r["evf_visual_verified"]
    assert r["zfc_dir_visible_over_ptp"] is None
    (run / "lv" / "af0_0.jpg").write_bytes(b"\x80" * 3)
    r = uht.analyze_output(run, LOG)
    assert r["af_observation"] == "drop_detected"
    assert r["af_grey_drops_gt30pct"][0]["file"] == "af0_0.jpg"
    (run / "lv" / "af0_0.jpg").write_bytes(b"\x80" * 2)
    r = uht.analyze_output(run, LOG)
    assert r["af_observation"] == "partial" and r["unusable_files"] == ["af0_0.jpg"]


@pytest.mark.parametrize("log,expected", [
    ("", "insufficient_data"),
    (LOG.replace("rc=0", "rc=-1"), "insufficient_data"),
    (LOG.replace("0_2 ok", "0_1 ok"), "partial"),
    (LOG.replace("af=1", "af=2"), "partial"),
    (LOG.replace("0_2 ok", "0_2 ERR"), "partial"),
    (LOG.replace("0_1 ok", "0_9 ok"), "partial"),
    (LOG.replace("00 ok", "00 ERR"), "insufficient_data"),
])
def test_failed_or_repeated_af_is_not_a_clean_sample(run, log, expected):
    assert uht.analyze_output(run, log)["af_observation"] == expected


def test_old_logs_and_non_destructive_run_dir(run):
    old = "\n".join(s.split(" offset=")[0] for s in LOG.splitlines()[1:])
    report = uht.analyze_output(run, old)
    assert report["sample_plan"] is None
    assert report["lv_af_frames"] == 3 and report["af_samples"][0]["offset_ms"] is None
    (run / "captured" / "cap1_DSC_0001.JPG").write_bytes(b"existing")
    assert uht.analyze_output(run, old)["captured"] == []
    new = uht.new_run_dir(run)
    assert new.parent == run and new.name.startswith("run-")
    assert not list((new / "lv").iterdir())
    assert (run / "captured" / "cap1_DSC_0001.JPG").read_bytes() == b"existing"


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="Requires FFmpeg")
def test_replay_cli_real_jpeg_no_usb_or_writes(tmp_path, monkeypatch, capsys):
    def jpeg(color):
        return subprocess.check_output([
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=64x64",
            "-frames:v", "1", "-f", "mjpeg", "-",
        ])

    red, grey = jpeg("red"), jpeg("gray")
    folder = uht.new_run_dir(tmp_path)
    frames = (("base_00", red), ("af0_0", grey), ("af0_1", red), ("af0_2", red))
    for key, data in frames:
        (folder / "lv" / f"{key}.jpg").write_bytes(data)
    log = LOG.replace("bytes=3", "bytes={}").format(*(len(data) for _, data in frames))
    # Marker text in a still image must never qualify as a verified MP4.
    data = red + b"SEFT"
    (folder / "captured" / "cap1_DSC_0001.JPG").write_bytes(data)
    log += "CAPTURE 1 rc=0 (OK) dt=1.0ms path=/dcim/DSC_0001.JPG\n"
    log += f"DOWNLOADED path=/dcim/DSC_0001.JPG bytes={len(data)} dst=example\n"
    (folder / "probe.log").write_text(log, encoding="utf-8")
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    monkeypatch.setattr(uht, "detect_zfc", lambda: pytest.fail("must not access USB"))
    assert uht.main(["--analyze-dir", str(folder)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["af_observation"] == "drop_detected"
    assert [d["file"] for d in report["af_grey_drops_gt30pct"]] == ["af0_0.jpg"]
    assert report["captured"][0]["motion_photo_or_seft"]
    assert report["captured"][0]["motion_structure"]["kind"] == "jpeg"
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
