"""Compare an original JPEG to the JP5 capture from the same shot."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from zfc_prism.photo_compare import compare, native_jpeg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("jpeg", type=Path)
    args = parser.parse_args()
    try:
        data = args.capture.read_bytes()
        result = compare(data, native_jpeg(args.jpeg))
        result["capture_sha256"] = hashlib.sha256(data).hexdigest()
        result["jpeg_sha256"] = hashlib.sha256(args.jpeg.read_bytes()).hexdigest()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    if not all(result[k]["candidate"] for k in ("luma", "chroma")):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
