"""The host must not silently trust an empty JPO2 header with a nonempty body."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from zfc_prism.loader.photo_observer import HEADER, RECORD, decode_observations

SCRIPT = Path(__file__).resolve().parents[1] / "tools/check_photo_observer.py"
EMPTY = HEADER.pack(b"JPO2", RECORD.size, 0, 0)
SURFACE = RECORD.pack(100, 0x3000, 257, 1620, 1080, 1664, 1664, 0x400000, 0x5BA000)
EXIF = RECORD.pack(110, 0x3100, 513, 1620, 0, 0, 0, 0, 0)


def run(path, *args):
    return subprocess.run([sys.executable, SCRIPT, path, *args], capture_output=True, text=True)


def test_explicit_recovery(tmp_path):
    path = tmp_path / "JP3_02.BIN"
    raw = EMPTY + SURFACE + EXIF
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="length"):
        decode_observations(raw)
    assert run(path).returncode == 2
    proc = run(path, "--recover-er", "4A360802")
    assert proc.returncode == 3, proc.stderr
    result = json.loads(proc.stdout)
    assert result["integrity"] == "unverified_candidates" and result["lost"] is None
    assert (result["stored_count"], result["inferred_count"], result["source_mask"]) == (0, 2, 6)
    assert result["records"][0]["gap_in_stride0_units"] == 1088
    assert path.read_bytes() == raw


@pytest.mark.parametrize("code,body", [
    ("4A360902", EMPTY + SURFACE + EXIF),
    ("4A370802", EMPTY + SURFACE + EXIF),
    ("4A360803", EMPTY + SURFACE + EXIF),
    ("4A360802", EMPTY + SURFACE + EXIF[:-1]),
    ("4A360802", EMPTY + EXIF + SURFACE),
    ("4A360802", HEADER.pack(b"JPO2", 40, 0, 1) + SURFACE + EXIF),
    ("4A360802", EMPTY + bytes(40) + EXIF),
    ("4A360802", EMPTY + SURFACE[:-4] + bytes(4) + EXIF),
])
def test_bad_recovery_rejected(tmp_path, code, body):
    path = tmp_path / "JP3_02.BIN"
    path.write_bytes(body)
    proc = run(path, "--recover-er", code)
    assert proc.returncode == 2 and not proc.stdout and "error:" in proc.stderr
    assert path.read_bytes() == body
