"""Validate one fixed CPU640 result. This record never proves device visibility."""
import argparse
import json
from pathlib import Path
from zfc_prism.loader.lut_benchmark import decode

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        result = decode(args.file.read_bytes())
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
