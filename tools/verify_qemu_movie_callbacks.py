"""Count C 1.81 sample-helper entries in TCG during a separately clocked fixture."""
import argparse
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from check_movie_trace import movie_reference
from replay_movie_callbacks import HEADER, ROOT, SAMPLE, STOCK, STOCK_EG_SHA256, load_packets

QEMU = ROOT.parent / "zfc-qemu/.build/build/qemu-system-arm"
MARKERS = ("window_open", "window_done", "clip_stop")
FREQ = 48_000_000


def records(log):
    for block in log.split("Trace ")[1:]:
        line, _, registers = block.partition("\n")
        pc = int(line.split("[", 1)[1].split("/")[1], 16)
        values = dict(re.findall(r"\b(R\d\d)=([0-9a-fA-F]+)", registers))
        yield pc, [int(values[k], 16) for k in ("R00", "R01", "R02")]


def run_case(work, packets, ref, delay):
    scale = Fraction(ref["time_base"]) * FREQ
    origin_pts = packets[0]["pts"]
    def ticks(pts):
        return round((pts - origin_pts) * scale)
    stop_ticks = ticks(packets[-1]["pts"] + packets[-1]["duration"])
    (work / "profile.h").write_text(
        f"#define FRAME_COUNT {len(packets)}\n#define STOP_TICKS {stop_ticks}ULL\n" +
        "static const struct { uint64_t ticks; unsigned size, duration, key; } profile[] = {\n" +
        "".join(f"  {{{ticks(p['pts'])}ULL, {p['size']}, {p['duration']}, {int(p['key'])}}},\n"
                for p in packets) + "};\n")
    (work / "start.S").write_text(
        ".syntax unified\n.arm\n.text\n.global _start\n_start:\n"
        "ldr sp, =0x403ff000\nb guest_main\n" +
        "".join(f".global {m}\n{m}: bx lr\n" for m in MARKERS))
    subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-a15", "-marm", "-mfloat-abi=soft",
                    "-ffreestanding", "-fno-builtin", "-nostdlib", "-O2", "-Wall", "-Werror",
                    f"-DDELAY_ONE={int(delay)}", "-I.", "-Wl,--build-id=none,-Ttext=0x40010000,-e,_start",
                    "start.S", ROOT / "tests/qemu_movie_callback_guest.c", "-o", "fixture.elf"], cwd=work, check=True)
    nm = subprocess.check_output(["arm-none-eabi-nm", "fixture.elf"], cwd=work, text=True)
    points = {int(addr, 16): label for addr, label in re.findall(r"^(\w+) T (\w+)$", nm, re.M) if label in MARKERS}
    assert len(points) == len(MARKERS)
    points.update({SAMPLE: "sample", HEADER: "header"})
    filt = ",".join(f"0x{pc:x}+1" for pc in points)
    args = [str(QEMU), "-M", "nikon-z30-display", "-bios", str(STOCK), "-smp", "1",
            "-accel", "tcg,thread=single", "-icount", "shift=7,align=off,sleep=off",
            "-display", "none", "-monitor", "none", "-serial", "none", "-semihosting-config", "enable=on,target=native",
            "-device", "loader,file=fixture.elf,cpu-num=0", "-d", "exec,cpu,nochain",
            "-dfilter", filt, "-D", "tcg.log"]
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith(("Z30_", "ZFC_ICM42605_"))}
    with (work / "devices.log").open("wb") as log:
        subprocess.run(args, cwd=work, env=clean_env, stdout=log, stderr=log, timeout=60, check=True)
    devices = (work / "devices.log").read_text()
    alerts = {k: devices.count(k) for k in ("Z30_LAB_UNMODELED", "Z30_COPY_REJECT")}
    assert not any(alerts.values())
    windows = []
    observed = []
    stopped = False
    stop = None
    active = None
    for pc, (a, b, c) in records((work / "tcg.log").read_text()):
        kind = points[pc]
        stamp = b | (c << 32)
        if kind == "window_open":
            assert active is None and not stopped and a == len(windows) + 1
            active = dict(frame=a, open_ticks=stamp, samples=[])
            windows.append(active)
        elif kind == "sample":
            assert active is not None and not stopped
            active["samples"].append(len(observed) + 1)
            observed.append((b, c))
        elif kind == "window_done":
            assert active is not None and active["frame"] == a and stamp >= active["open_ticks"]
            active["done_ticks"] = stamp
            active = None
        elif kind == "clip_stop":
            assert active is None and not stopped and a == len(packets)
            stopped, stop = True, stamp
        else:
            raise AssertionError("Unexpected header-builder entry during the sample fixture")
    assert stopped and len(windows) == len(packets)
    assert observed == [(p["size"], p["duration"]) for p in packets]
    for i, w in enumerate(windows):
        end = windows[i+1]["open_ticks"] if i+1 < len(windows) else stop
        assert w["done_ticks"] < end
    unusual = {w["frame"]: len(w["samples"]) for w in windows if len(w["samples"]) != 1}
    midpoint = len(packets)//2 + 1
    assert unusual == ({midpoint: 0, midpoint+1: 2} if delay else {})
    origin = windows[0]["open_ticks"]
    return dict(input="PTS-paced synthetic frame source", timebase_hz=FREQ, observed_vcpus=1,
                trace="external QEMU TCG entries, callback time bracketed by fixture counter reads",
                frame_windows=len(windows), sample_hits=len(observed), old_header_hits=0,
                abnormal_windows=unusual, alerts=alerts, stop_ticks=stop, frames=windows,
                max_bracket_us=max(w["done_ticks"]-w["open_ticks"] for w in windows)/48,
                max_relative_frame_marker_error_us=max(abs(w["open_ticks"]-origin-ticks(p["pts"]))
                                                       for w,p in zip(windows, packets))/48)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    args = parser.parse_args()
    assert hashlib.sha256(STOCK.read_bytes()).hexdigest() == STOCK_EG_SHA256
    ref = movie_reference(args.movie)
    packets = load_packets(args.movie, ref)
    if len(packets) < 4:
        parser.error("At least four frames are needed for the delay control")
    out = Path(tempfile.mkdtemp(prefix="movie-callbacks-", dir=QEMU.parents[2]/".local"))
    report = dict(movie_sha256=ref["movie_sha256"], eg_sha256=STOCK_EG_SHA256,
                  qemu_sha256=hashlib.sha256(QEMU.read_bytes()).hexdigest(),
                  stock_camera_recording_observed=False, cases={})
    for label, delay in (("on_time",False), ("delayed_one_frame",True)):
        case = out/label
        case.mkdir()
        report["cases"][label] = run_case(case, packets, ref, delay)
    path = out / "summary.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(path)


if __name__ == "__main__":
    main()
