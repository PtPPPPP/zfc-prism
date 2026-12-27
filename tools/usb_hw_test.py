"""Reusable non-destructive USB-C PTP hardware test runner for Nikon Z fc.

Uses official libgphoto2 APIs via tools/usb_hw_probe.c (compiled into gitignored
outputs/.cache/usb_hw_probe). Never deletes files from the camera and never
sends undocumented vendor commands.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROBE_SRC = ROOT / "tools" / "usb_hw_probe.c"
PROBE_BIN = ROOT / "outputs" / ".cache" / "usb_hw_probe"
NIKON_ZFC_USB_ID = "04b0:044f"
MOTION_MARKERS = (b"MotionPhoto", b"MicroVideo", b"SEFT", b"ftypmp42", b"ftypisom", b"GCamera")


def latency_summary(values: list[float]) -> dict | None:
    if not values:
        return None
    s = sorted(values)
    p95_idx = min(len(s) - 1, int(round(0.95 * (len(s) - 1))))
    return {
        "count": len(s),
        "min_ms": round(s[0], 1),
        "median_ms": round(statistics.median(s), 1),
        "p95_ms": round(s[p95_idx], 1),
        "max_ms": round(s[-1], 1),
    }


def color_stats_from_rgb(raw: bytes | bytearray) -> dict:
    mv = memoryview(raw)
    n = len(mv) // 3
    if n <= 0:
        return {"error": "empty rgb buffer"}
    luma_sum = 0.0
    luma_sq = 0.0
    chroma_sum = 0.0
    sat_sum = 0.0
    chroma_hist = [0] * 256
    for i in range(0, n * 3, 3):
        r = mv[i]
        g = mv[i + 1]
        b = mv[i + 2]
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b
        luma_sum += y
        luma_sq += y * y
        mx = r if r >= g and r >= b else (g if g >= b else b)
        mn = r if r <= g and r <= b else (g if g <= b else b)
        c = mx - mn
        chroma_sum += c
        chroma_hist[c] += 1
        if mx > 0:
            sat_sum += c / mx
    mean_luma = luma_sum / n
    var_luma = max(0.0, luma_sq / n - mean_luma * mean_luma)
    p95_target = int(round(0.95 * (n - 1)))
    acc = 0
    p95_chroma = 0
    for val, cnt in enumerate(chroma_hist):
        acc += cnt
        if acc > p95_target:
            p95_chroma = val
            break
    return {
        "mean_luma": round(mean_luma, 2),
        "std_luma": round(var_luma ** 0.5, 2),
        "mean_chroma": round(chroma_sum / n, 2),
        "p95_chroma": round(float(p95_chroma), 2),
        "mean_sat": round(sat_sum / n, 4),
    }


def detect_grey_drops(
    base_colors: list[dict],
    af_items: list[tuple[str, dict]],
    drop_ratio: float = 0.30,
) -> list[dict]:
    base_vals = [c["mean_chroma"] for c in base_colors if "mean_chroma" in c]
    if not base_vals:
        return []
    base_mean = statistics.mean(base_vals)
    if base_mean <= 0.0:
        return []
    threshold = base_mean * (1.0 - drop_ratio)
    drops = []
    for name, c in af_items:
        val = c.get("mean_chroma")
        if val is not None and val < threshold:
            drops.append({
                "file": name,
                "mean_chroma": val,
                "base_mean_chroma": round(base_mean, 2),
                "drop_pct": round((1.0 - val / base_mean) * 100.0, 1),
            })
    return drops


def ffprobe_info(path: Path) -> dict:
    pr = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height,pix_fmt",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True,
    )
    if pr.returncode != 0 or not pr.stdout.strip():
        return {}
    streams = json.loads(pr.stdout).get("streams", [])
    return streams[0] if streams else {}


def image_color_stats(path: Path, max_w: int = 320) -> dict:
    pr = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(path),
            "-vf", f"scale='min({max_w},iw)':-1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
    )
    if pr.returncode != 0 or not pr.stdout:
        return {"error": pr.stderr.decode("utf-8", "replace")[:200]}
    return color_stats_from_rgb(pr.stdout)


def scan_jpeg(path: Path) -> dict:
    data = path.read_bytes()
    return {
        "file": path.name,
        "bytes": len(data),
        "ffprobe": ffprobe_info(path),
        "motion_photo_or_seft": any(m in data for m in MOTION_MARKERS),
        "xmp_crop": (b"crs:Crop" in data or b"HasCrop" in data),
        "color": image_color_stats(path),
    }


def compile_probe(src: Path = PROBE_SRC, out_bin: Path = PROBE_BIN) -> Path:
    out_bin.parent.mkdir(parents=True, exist_ok=True)
    if not out_bin.exists() or out_bin.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(
            ["gcc", "-O2", "-Wall", "-Werror", "-std=c11",
             str(src), "-o", str(out_bin), "-lgphoto2", "-lgphoto2_port"],
            check=True,
        )
    return out_bin


def detect_zfc() -> bool:
    pr = subprocess.run(["lsusb"], capture_output=True, text=True)
    return NIKON_ZFC_USB_ID in pr.stdout.lower()


def release_gvfs_mounts() -> list[str]:
    unmounted: list[str] = []
    pr = subprocess.run(["gio", "mount", "-l"], capture_output=True, text=True)
    for line in pr.stdout.splitlines():
        if "gphoto2://" in line and "NIKON" in line:
            uri = line.split("gphoto2://", 1)[1].strip()
            target = "gphoto2://" + uri
            res = subprocess.run(["gio", "mount", "-u", target], capture_output=True, text=True)
            if res.returncode == 0:
                unmounted.append(target)
    return unmounted


def analyze_output(out_dir: Path, log_text: str) -> dict:
    base_dts = [float(m) for m in re.findall(r"LV_BASE \d+ ok dt=([0-9.]+)ms", log_text)]
    af_dts = [float(m) for m in re.findall(r"LV_AF \d+_\d+ ok dt=([0-9.]+)ms", log_text)]
    zfc_vis_match = re.search(r"ZFC_VISIBLE=(\d+)", log_text)
    zfc_visible = bool(int(zfc_vis_match.group(1))) if zfc_vis_match else False
    widgets = dict(re.findall(r"^WIDGET ([^=]+)=(.*)$", log_text, flags=re.M))
    captures_log = [
        {"index": int(idx), "rc": int(rc), "dt_ms": float(dt), "path": path}
        for idx, rc, dt, path in re.findall(
            r"^CAPTURE (\d+) rc=(-?\d+) \([^)]*\) dt=([0-9.]+)ms path=(\S*)",
            log_text, flags=re.M,
        )
    ]

    lv_base = [scan_jpeg(p) for p in sorted((out_dir / "lv").glob("base_*.jpg"))]
    lv_af = [scan_jpeg(p) for p in sorted((out_dir / "lv").glob("af*.jpg"))]
    captured = [scan_jpeg(p) for p in sorted((out_dir / "captured").glob("*")) if p.is_file()]
    base_colors = [x["color"] for x in lv_base]
    af_items = [(x["file"], x["color"]) for x in lv_af]
    base_chroma = [c["mean_chroma"] for c in base_colors if "mean_chroma" in c]
    af_chroma = [c["mean_chroma"] for _, c in af_items if "mean_chroma" in c]

    return {
        "transport": "usb-ptp",
        "evf_visual_verified": False,
        "zfc_dir_visible_over_ptp": zfc_visible,
        "widgets": widgets,
        "lv_base_frames": len(lv_base),
        "lv_af_frames": len(lv_af),
        "lv_base_latency": latency_summary(base_dts),
        "lv_af_latency": latency_summary(af_dts),
        "lv_base_chroma": {
            "mean": round(statistics.mean(base_chroma), 2) if base_chroma else None,
            "min": round(min(base_chroma), 2) if base_chroma else None,
            "max": round(max(base_chroma), 2) if base_chroma else None,
        },
        "lv_af_chroma": {
            "mean": round(statistics.mean(af_chroma), 2) if af_chroma else None,
            "min": round(min(af_chroma), 2) if af_chroma else None,
            "max": round(max(af_chroma), 2) if af_chroma else None,
        },
        "af_grey_drops_gt30pct": detect_grey_drops(base_colors, af_items, drop_ratio=0.30),
        "captures_log": captures_log,
        "captured": captured,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "outputs/phase4/live-photo/usb-test")
    ap.add_argument("--lv-frames", type=int, default=15)
    ap.add_argument("--af-cycles", type=int, default=3)
    ap.add_argument("--af-hold-ms", type=int, default=400)
    ap.add_argument("--capture", type=int, default=0)
    ap.add_argument("--no-unmount-gvfs", action="store_true")
    args = ap.parse_args()

    if not detect_zfc():
        print(f"ERROR: Nikon Z fc ({NIKON_ZFC_USB_ID}) not found via lsusb.", file=sys.stderr)
        return 1
    if not args.no_unmount_gvfs:
        release_gvfs_mounts()

    out_dir = args.out_dir
    (out_dir / "lv").mkdir(parents=True, exist_ok=True)
    (out_dir / "captured").mkdir(parents=True, exist_ok=True)
    # Remove stale frames from an earlier run in the same output folder.
    for old in (out_dir / "lv").glob("*.jpg"):
        old.unlink()
    for old in (out_dir / "captured").glob("*"):
        if old.is_file():
            old.unlink()

    probe_bin = compile_probe()
    cmd = [
        str(probe_bin),
        "--out-dir", str(out_dir),
        "--lv-frames", str(args.lv_frames),
        "--af-cycles", str(args.af_cycles),
        "--af-hold-ms", str(args.af_hold_ms),
        "--capture", str(args.capture),
        "--list-widgets",
        "--list-root",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    log_text = res.stdout + (("\n" + res.stderr) if res.stderr else "")
    (out_dir / "probe.log").write_text(log_text)
    if res.returncode != 0:
        print(log_text, file=sys.stderr)
        return res.returncode

    report = analyze_output(out_dir, log_text)
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
