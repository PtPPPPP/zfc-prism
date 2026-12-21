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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photos", type=Path, nargs="+")
    parser.add_argument("--expect-bw", action="store_true",
                        help="Require exact neutral chroma for preset 07 on every JPEG stream")
    args = parser.parse_args()
    results = [audit(path) for path in args.photos]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return int(any(not r["complete"] or (args.expect_bw and not r["all_neutral"]) for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
