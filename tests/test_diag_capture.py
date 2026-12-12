import json
import struct

import pytest

from zfc_prism.cli import main
from zfc_prism.diagnostics import NOR_BOOT_BASE, NOR_BOOT_SIZE, analyze_nor_boot, inspect_vector_header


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


@pytest.mark.parametrize("fill", [0, 255])
def test_blank_nor_has_no_boot_evidence(fill):
    report = analyze_nor_boot(bytes([fill]) * NOR_BOOT_SIZE)
    assert report["is_blank"]
    assert not report["has_dsc_bootloader_banner"]
    assert not report["has_gpio_0428201c"]
    assert report["sapp_marker_vas"] == []


def test_boot_banner_is_distinct_from_incidental_markers():
    dump = bytearray(NOR_BOOT_SIZE)
    dump[40:44] = b"SAPP"
    struct.pack_into("<I", dump, 64, 0x0428201c)
    report = analyze_nor_boot(dump)
    assert report["sapp_marker_vas"] == [hex(NOR_BOOT_BASE + 40)]
    assert report["has_gpio_0428201c"]
    assert not report["has_dsc_bootloader_banner"]
    banner = b"*** DSC BootLoader <Ver."
    dump[80:80 + len(banner)] = banner
    assert analyze_nor_boot(dump)["has_dsc_bootloader_banner"]


@pytest.mark.parametrize(("endian", "last", "matches", "in_bounds"), [
    ("<", 60, True, True),
    ("<", 61, True, False),
    ("<", 64, True, False),
    (">", 60, False, None),
])
def test_vector_header_synthetic(endian, last, matches, in_bounds):
    # A 64-byte fixture with the last complete instruction starting at 60.
    fixture = struct.pack(endian + "16I", *([0xe59ff018] * 7), 0xe25ef004,
                          *([60] * 6), last, 0)
    header = inspect_vector_header(fixture)
    assert header["matches_layout"] is matches
    assert header.get("aligned_in_dump") is in_bounds
    assert header["target_offsets"] == ([hex(60)] * 6 + [hex(last)] if matches else [])


def test_vector_header_rejects_truncated_literal_table():
    with pytest.raises(ValueError, match="Truncated"):
        inspect_vector_header(bytes(59))
