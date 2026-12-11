import json
import struct

import pytest

from zfc_prism.cli import main
from zfc_prism.diagnostics import NOR_BOOT_SIZE


@pytest.fixture
def capture(tmp_path):
    nor = tmp_path / "NORBOOT.BIN"
    diag = tmp_path / "DIAG.TXT"
    nor.write_bytes(struct.pack("<II", 1, 2) + bytes(NOR_BOOT_SIZE - 8))
    diag.write_bytes(b"IMU=01\r\nIMU_WORD=00770001\r\nCPU=00000002\r\n"
                     b"BL0=00000001\r\nBL1=00000002\r\nDUMP=00020000\r\n")
    return nor, diag


def test_analyze_matched_pair_and_dump_alone(capture, capsys):
    nor, diag = capture
    args = ["analyze-nor", "--nor", str(nor)]
    assert main(args) == 0
    assert "diag" not in json.loads(capsys.readouterr().out)
    assert main(args + ["--diag", str(diag)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["is_blank"] is False
    assert report["diag"]["consistent"] is True
    assert report["diag"]["errors"] == []


@pytest.mark.parametrize(("old", "new", "field"), [
    ("00020000", "00010000", "DUMP"),
    ("BL0=00000001", "BL0=01000000", "BL0"),
    ("BL1=00000002", "BL1=02000000", "BL1"),
    ("00770001", "00770000", "IMU"),
    ("CPU=00000002", "", "CPU"),
])
def test_analyze_reports_inconsistency(capture, capsys, old, new, field):
    nor, diag = capture
    diag.write_text(diag.read_text().replace(old, new))
    assert main(["analyze-nor", "--nor", str(nor), "--diag", str(diag)]) == 1
    detail = json.loads(capsys.readouterr().out)["diag"]
    assert detail["consistent"] is False
    assert any(field in error for error in detail["errors"])


@pytest.mark.parametrize("bad_line", ["IMU=01", "DUMP=broken", "CPU"])
def test_analyze_rejects_ambiguous_or_malformed_log(capture, capsys, bad_line):
    nor, diag = capture
    diag.write_text(diag.read_text() + bad_line)
    assert main(["analyze-nor", "--nor", str(nor), "--diag", str(diag)]) == 2
    assert "DIAG.TXT" in capsys.readouterr().err


def test_analyze_rejects_short_dump(capture, capsys):
    nor, _ = capture
    nor.write_bytes(bytes(16))
    assert main(["analyze-nor", "--nor", str(nor)]) == 2
    assert "16" in capsys.readouterr().err
