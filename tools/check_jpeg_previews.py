"""Audit the primary JPEG and every embedded preview in a Z fc L/M still."""
import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image

from dma640_jpeg import dimensions

PREVIEWS = ((160, 120), (640, 424), (1620, 1080))


def audit(path: Path) -> dict:
    data = path.read_bytes()
    offset = data.find(b"\xff\xd8\xff")
    streams = []
    while offset >= 0:
        size = dimensions(data, offset)
        if size:
            with Image.open(BytesIO(data[offset:])) as im:
                if im.size != size:
                    raise ValueError("JPEG frame dimensions disagree")
                width, height = size
                count = peak = 0
                for y in range(0, height, 128):
                    band = im.crop((0, y, width, min(y+128, height))).convert("RGB")
                    delta = np.ptp(np.asarray(band), axis=2)
                    count += int(np.count_nonzero(delta))
                    peak = max(peak, int(delta.max()))
                streams.append(dict(size=size, offset=offset, pixels=width*height,
                                    non_neutral_pixels=count, max_channel_difference=peak))
        offset = data.find(b"\xff\xd8\xff", offset+3)
    if not streams or streams[0]["offset"] != 0:
        raise ValueError("Missing primary JPEG")
    complete = Counter(s["size"] for s in streams[1:]) == Counter(PREVIEWS)
    return dict(file=path.name, sha256=sha256(data).hexdigest(), streams=streams,
                complete=complete, all_neutral=all(not s["non_neutral_pixels"] for s in streams))


def compare_luts(path: Path, streams: list[dict], directory: Path) -> dict:
    """Rank one extra NV65 pass in either direction, not the original shot slot."""
    from read_m9 import LUT65_BYTES, eval_nv65_pair

    data = path.read_bytes()
    tables = {p.stem: memoryview(p.read_bytes()) for p in sorted(directory.glob("LUT[0-9][0-9].BIN"))}
    if not tables or any(len(t) != LUT65_BYTES for t in tables.values()):
        raise ValueError(f"Missing or malformed NV65 tables in {directory}")

    def samples(offset):
        with Image.open(BytesIO(data[offset:])) as im:
            im.draft("YCbCr", im.size)
            if im.size == (160, 120):
                im = im.crop((0, 7, 160, 113))  # 3:2 image inside a 4:3 thumbnail
            # Average before evaluating to reduce JPEG block and registration noise.
            return np.asarray(im.convert("YCbCr").resize((96, 64)), dtype=np.int32).reshape(-1, 3)

    def error(a, b):
        return round(float(np.abs(a-b).mean()), 3)

    def rank(src, dst):
        # Duplicate luma to model each averaged sample as a constant NV16 pair.
        y, u, v = src.astype(np.uint32).T
        packed = (y*257 | u << 16 | v << 24).tolist()
        scores = {}
        for name, table in tables.items():
            out = np.fromiter((eval_nv65_pair(table, word) for word in packed), np.uint32)
            values = np.stack([out & 255, (out >> 16) & 255, out >> 24], axis=1)
            scores[name] = error(values.astype(np.int32), dst)
        return dict(sorted(scores.items(), key=lambda item: item[1]))

    main = samples(0)
    result = {}
    for stream in streams[1:]:
        preview = samples(stream["offset"])
        result["%dx%d" % tuple(stream["size"])] = dict(
            direct=error(main, preview),
            preview_to_main=rank(preview, main),
            main_to_preview=rank(main, preview),
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photos", type=Path, nargs="+")
    parser.add_argument("--expect-bw", action="store_true",
                        help="Require exact neutral chroma for preset 07 on every JPEG stream")
    parser.add_argument("--compare-luts", type=Path, metavar="DIR",
                        help="Compare 96x64 YCbCr MAE for one extra pass of each LUTxx.BIN")
    args = parser.parse_args()
    results = [audit(path) for path in args.photos]
    if args.compare_luts:
        for path, result in zip(args.photos, results):
            result["ycbcr_mae"] = compare_luts(path, result["streams"], args.compare_luts)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return int(any(not r["complete"] or (args.expect_bw and not r["all_neutral"]) for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
