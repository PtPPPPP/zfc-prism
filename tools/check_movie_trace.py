"""Inspect a local MOV/MP4 and optionally compare a synchronized observer export."""
import argparse
from bisect import bisect_right
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

EVENTS = {"capture_begin", "record_start", "frame", "mux_entry", "imu_new_sample",
          "record_stop", "file_close", "capture_end"}


def movie_reference(movie):
    with movie.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    probe = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", "mov"]
    def inspect(*options):
        return json.loads(subprocess.check_output([*probe, *options, "-of", "json", "-i", str(movie)]))
    streams = inspect("-show_entries", "stream=index,codec_type,codec_tag_string,time_base:stream_disposition=attached_pic")["streams"]
    videos = [s for s in streams if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]]
    if len(videos) != 1:
        raise ValueError("Expected exactly one primary video stream")
    video, = videos
    frames = inspect("-select_streams", str(video["index"]), "-show_frames", "-show_entries", "frame=pts")
    pts = [int(frame["pts"]) for frame in frames["frames"]]
    if not pts or any(b <= a for a, b in zip(pts, pts[1:])):
        raise ValueError("Missing or non-increasing video presentation timestamps")
    if Fraction(video["time_base"]) <= 0:
        raise ValueError("Invalid video time base")
    return dict(movie_sha256=digest.hexdigest(), track_tags=[s["codec_tag_string"] for s in streams],
                frame_count=len(pts), time_base=video["time_base"], frame_pts=pts)


def native_trace_layout(path):
    """Check C 1.81 TRACE.BIN framing. Its event semantics and clip binding are unknown."""
    with path.open("rb") as src:
        header = src.read(8)
        if len(header) != 8:
            raise ValueError("Truncated native trace header")
        magic, tasks = struct.unpack("<II", header)
        if magic != 0x78ace109 or tasks > 512:
            raise ValueError("Unrecognized C 1.81 native trace header")
        table = src.read(tasks * 12)
        if len(table) < tasks * 12:
            raise ValueError("Truncated task table")
        digest = hashlib.sha256(header + table)
        remaining = 0
        for block in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(block)
            remaining += len(block)
    records, partial = divmod(remaining, 16)
    if partial:
        raise ValueError("Partial native trace record")
    return dict(result="native_layout_only", sha256=digest.hexdigest(),
                task_count=tasks, record_count=records, clip_binding="unknown",
                event_mapping="unknown")


def check(reference, trace):
    if trace.get("movie_sha256") != reference["movie_sha256"]:
        raise ValueError("Trace and movie hashes differ")
    if trace.get("source") not in ("synthetic", "qemu", "camera"):
        raise ValueError("Trace source must be declared")
    if trace.get("clock_unit") != "us" or trace.get("clock_domain") != "shared":
        raise ValueError("A shared microsecond clock is required")
    if type(trace.get("lost_events")) is not int or trace["lost_events"] < 0:
        raise ValueError("Missing loss accounting")
    rows = trace["events"]
    kinds = Counter()
    stamps = {}
    previous = -1
    for row in rows:
        kind, t = row["event"], row["t_us"]
        if kind not in EVENTS or type(t) is not int or t < previous or t < 0:
            raise ValueError("Invalid event or non-monotonic shared clock")
        previous = t
        kinds[kind] += 1
        if kind == "frame" and (type(row.get("frame")) is not int or row["frame"] != kinds[kind]):
            raise ValueError("Independent video frame IDs must be consecutive from 1")
        stamps.setdefault(kind, []).append(t)

    report = dict(source=trace["source"], lost_events=trace["lost_events"], counts=dict(kinds),
                  result="inconclusive")
    boundaries = ("capture_begin", "record_start", "record_stop", "file_close", "capture_end")
    if trace["lost_events"] or any(kinds[k] != 1 for k in boundaries):
        return dict(report, reason="missing, repeated or lost recording boundaries/events")
    begin, start, stop, close, end = (stamps[k][0] for k in boundaries)
    starts = stamps.get("frame", [])
    if (rows[0]["event"] != "capture_begin" or rows[-1]["event"] != "capture_end" or
            not begin <= start < stop <= close <= end or len(starts) != reference["frame_count"] or
            len(starts) < 2 or not start <= starts[0] < starts[-1] < stop or
            any(b <= a for a, b in zip(starts, starts[1:]))):
        return dict(report, reason="incomplete clip coverage or independent frame reference")
    # Exclude events before the first frame and at/after stop from the frame counts.
    hits = [0] * len(starts)
    before = after = 0
    for t in stamps.get("mux_entry", []):
        if t < starts[0]:
            before += 1
        elif t >= stop:
            after += 1
        else:
            hits[bisect_right(starts, t) - 1] += 1
    sensor = [t for t in stamps.get("imu_new_sample", []) if start <= t < stop]
    scale = Fraction(reference["time_base"]) * 1_000_000
    pts = reference["frame_pts"]
    residual = [float((p - pts[0]) * scale - (t - starts[0])) for p, t in zip(pts, starts)]
    return dict(report, result=("one_hit_per_observed_window" if all(n == 1 for n in hits)
                                and before == after == 0 else "different_hit_pattern"),
                mux_hits_per_window=hits, hits_before_first_frame=before, hits_at_or_after_stop=after,
                imu_new_sample_count_during_recording=len(sensor), stop_to_close_us=close-stop,
                max_relative_pts_to_frame_difference_us=max(map(abs, residual)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--native-trace", type=Path, help="Optional stock TRACE.BIN, framing only")
    inputs.add_argument("--trace", type=Path, help="Optional independent observer JSON file")
    args = parser.parse_args()
    try:
        ref = movie_reference(args.movie)
        if args.trace:
            result = check(ref, json.loads(args.trace.read_text()))
        elif args.native_trace:
            result = native_trace_layout(args.native_trace)
        else:
            result = {"result": "movie_only", "reason": "No internal event observation supplied"}
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    json.dump(dict(movie=ref, observation=result), sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
