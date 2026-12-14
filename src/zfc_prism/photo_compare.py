"""Rank JP5 byte layout hypotheses against the decoded primary camera JPEG."""
import json
from pathlib import Path
import subprocess

from .loader.photo_samples import HEIGHT, WIDTH, POINTS, PLANE_BYTES, decode_grid


def native_jpeg(path):
    path = str(Path(path).resolve(strict=True))
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=codec_name,width,height,pix_fmt,color_range", "-of", "json", path]))
    if info["streams"] != [dict(codec_name="mjpeg", width=WIDTH, height=HEIGHT,
                                pix_fmt="yuvj422p", color_range="pc")]:
        raise ValueError(f"Expected a native 5568x3712 full-range 422 JPEG, got {info['streams']}")
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-noautorotate", "-i", path, "-map", "0:v:0",
        "-frames:v", "1", "-pix_fmt", "yuvj422p", "-f", "rawvideo", "pipe:1"])


def rank(candidates, margin, span):
    scores = sorted(candidates.items(), key=lambda pair: pair[1])
    best, error = scores[0]
    gap = scores[1][1] - error
    return dict(candidate=best if span >= 48 and error <= 6 and gap >= margin else None,
                span=span,
                mae={k: round(v, 3) for k, v in scores}, gap=round(gap, 3))


def compare(data, raw):
    report = decode_grid(data)
    if report["lost"] or not report["sample"]:
        raise ValueError("JP5 requires one complete sample without loss")
    if len(raw) != PLANE_BYTES*2:
        raise ValueError("Incorrect decoded JPEG size")
    grid = report["sample"]["grid"]
    y_scores, c_scores = {}, {}
    for level in ("full", "limited"):
        error = 0.
        for (x, y), sample in zip(POINTS, grid, strict=True):
            for j in range(2):
                v = raw[y*WIDTH+x+j]
                error += abs(sample[j] - (v if level == "full" else 16+219*v/255))
        y_scores[level] = error / (2*len(grid))
        for order in ("CbCr", "CrCb"):
            for rows in (1, 2):
                error = 0.
                for (x, y), sample in zip(POINTS, grid, strict=True):
                    for j in range(2):
                        # JPEG is planar 422. A 420 source would map to two JPEG rows.
                        plane = j if order == "CbCr" else 1-j
                        start = PLANE_BYTES + plane*(PLANE_BYTES//2)
                        offset = start + (rows*y*WIDTH+x)//2
                        v = raw[offset]
                        if rows == 2:
                            v = (v+raw[offset+WIDTH//2])/2
                        error += abs(sample[2+j] - (v if level == "full" else 128+224*(v-128)/255))
                c_scores[f"{order}-42{2 if rows == 1 else 0}-{level}"] = error / (2*len(grid))
    # Exploratory thresholds in code values. Never infer DMA ownership or matrix.
    def span(index):
        values = [v for point in grid for v in point[index:index+2]]
        return max(values)-min(values)

    # Minimize over the other variables so that an ambiguous range does
    # not hide clear evidence for the chroma layout (or vice versa).
    layouts, ranges = {}, {}
    for key, score in c_scores.items():
        layout, level = key.rsplit("-", 1)
        layouts[layout] = min(layouts.get(layout, float("inf")), score)
        ranges[level] = min(ranges.get(level, float("inf")), score)
    c_span = span(2)
    layout = rank(layouts, 1.5, c_span)
    levels = rank(ranges, 1.5, c_span)
    if layout["candidate"] == "CbCr-422":
        # Report where the two predictions differ by at least two codes.
        # This subset never overrides the original all-component gate.
        errors, positions = [], set()
        for (x, y), sample in zip(POINTS, grid, strict=True):
            for j in range(2):
                v = raw[PLANE_BYTES + j*(PLANE_BYTES//2) + (y*WIDTH+x)//2]
                limited = 128+224*(v-128)/255
                if abs(v-limited) >= 2:
                    positions.add((x, y))
                    errors.append((abs(sample[2+j]-v), abs(sample[2+j]-limited)))
        levels["separated"] = dict(points=len(positions), components=len(errors),
                                   closer_full=sum(a < b for a, b in errors),
                                   closer_limited=sum(a > b for a, b in errors))
    return dict(points=len(grid), luma=rank(y_scores, 2, span(0)),
                chroma=rank(c_scores, 1.5, c_span), layout=layout, chroma_range=levels)
