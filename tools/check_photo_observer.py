"""Inspect a JPEG observation file, optionally comparing dimensions to one camera JPEG."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from zfc_prism.loader.photo_observer import HEADER, LIMIT, RECORD, SOURCES, decode_observations


def recover_candidates(data, name, er):
    """Handle an empty-header mismatch without treating the body as verified."""
    status = re.fullmatch(r"4A([34])([1-9A-F])08([0-9A-F]{2})", er.upper())
    if not status:
        raise ValueError("Expected a V3 or V4 stage 08 ER code with a nonzero source mask")
    version, mask, count = (int(part, 16) for part in status.groups())
    magic = b"JPO2" if version == 3 else b"JPO4"
    if not 1 <= count <= LIMIT or name.upper() != f"JP{version}_{count:02X}.BIN":
        raise ValueError("Filename and ER count disagree")
    if len(data) != HEADER.size + count * RECORD.size:
        raise ValueError("File length and ER count disagree")
    if data[:HEADER.size] != HEADER.pack(magic, RECORD.size, 0, 0):
        raise ValueError("Recovery requires an exact zero-count, zero-loss header")
    # Substitute only the count in a transient parser input, never on disk.
    parsed = decode_observations(HEADER.pack(magic, RECORD.size, count, 0) + data[HEADER.size:])
    observed = 0
    names = {name: key for key, name in SOURCES.items()}
    for row in parsed["records"]:
        observed |= 1 << names[row["source"]]
        if not row["time_us"] or not row["descriptor"] or not row["width"]:
            raise ValueError("Missing required record fields")
        if row["source"] != "exif_width":
            if not all(row[key] for key in ("height", "stride0", "stride1", "plane0", "plane1")):
                raise ValueError("Incomplete surface record")
            if row["plane0"] == row["plane1"]:
                raise ValueError("Coincident surface addresses")
    if observed != mask:
        raise ValueError("Record sources and ER mask disagree")
    parsed.update(lost=None, integrity="unverified_candidates", er=er.upper(), stored_count=0,
                  inferred_count=count, source_mask=mask)
    return parsed


def check(path, jpeg=None, *, recover_er=None):
    data = path.read_bytes()
    result = (recover_candidates(data, path.name, recover_er)
              if recover_er is not None else decode_observations(data))
    result["sha256"] = hashlib.sha256(data).hexdigest()
    if jpeg is not None:
        info = subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height", "-of", "json", str(jpeg.resolve())
        ], text=True)
        streams = json.loads(info)["streams"]
        raw = jpeg.read_bytes()
        if len(streams) != 1 or streams[0]["codec_name"] != "mjpeg" or not raw.startswith(b"\xff\xd8"):
            raise ValueError("Expected a JPEG image")
        image = streams[0]
        image["sha256"] = hashlib.sha256(raw).hexdigest()
        # Many internal surfaces can have identical dimensions. Do not infer provenance.
        image["size_matches_only_1based"] = [
            i for i, row in enumerate(result["records"], 1)
            if all(row.get(k) == image[k] for k in ("width", "height"))
        ]
        result["jpeg"] = image
    for row in result["records"]:
        if row.get("source") == "surface":
            gap = row["plane1"] - row["plane0"]
            row["plane_gap_bytes"] = gap
            if row["stride0"] and gap > 0 and gap % row["stride0"] == 0:
                row["gap_in_stride0_units"] = gap // row["stride0"]
        for field in ("descriptor", "plane0", "plane1"):
            if field in row:
                row[field] = f"0x{row[field]:08X}"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--jpeg", type=Path)
    parser.add_argument("--recover-er", metavar="4A3M08NN",
                        help="Report unverified candidates from an empty header. Returns status 3.")
    args = parser.parse_args()
    try:
        result = check(args.observations, args.jpeg, recover_er=args.recover_er)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    if args.recover_er is not None:
        return 3
    return 1 if result["lost"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
