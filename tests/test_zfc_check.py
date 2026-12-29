"""Offline card inspection tests. No Nikon files or card reader required."""
import json
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import zfc_check as check


def words(values):
    return struct.pack(f"<{len(values)}I", *values)


def config(magic, mode):
    return words([magic, mode, 0, 0, 0, 0, 0, 0xFFFFFFFF - magic - mode])


def view_data(status=None):
    w = [0] * 24
    w[0], w[8], w[11], w[16], w[23] = 0x32574556, 122, 12 << 8, 1, 1
    if status is not None:
        w[16] = 3
        w.extend([12, 1 << 24, 0x11, 30 << 16, 960 | (480 << 16), 3, 0x35A5F200, status])
    return words(w)


def lp_data(seq=75, mask=0x2002):
    w = [0] * 544
    w[:7] = [0x314C504C, 1, 2176, 2, 2, 0, 4]
    w[20:24] = [7, 1, 75, 64]
    for i in range(63):
        w[32 + i*8:40 + i*8] = [i+12, 1, i * 10, 0, 0, 0, 0, 0]
    w[-8:] = [seq, 2, 9630, (1 << 24) | mask, 2, 9, 0, 0]
    w[31] = check._checksum(w[:31] + w[32:])
    return words(w)


@pytest.mark.parametrize("status", [None, 1, 2, 3, 4, 5])
def test_viewlog_both_lengths_and_status(tmp_path, status):
    (tmp_path / "VIEWLOG.BIN").write_bytes(view_data(status))
    report = check.inspect_path(tmp_path)
    assert not report["errors"]
    v = report["logs"]["VIEWLOG.BIN"]
    assert v["crop_hits"] == 12 and v["fail_stage"] == 0 and v["mask"] == "XPAN"
    if status is not None:
        assert v["evf"]["rect"] == [0, 30, 960, 480] and v["evf"]["status"] == status
        assert check.EVF[status] in check.format_report(report)
    else:
        assert v["evf"] is None and "96 字节" in check.format_report(report)


def test_refused_shot_old_config_and_invalid_log_are_distinct(tmp_path):
    folder = tmp_path / "ZFC"
    folder.mkdir()
    (folder / "LPLOG.BIN").write_bytes(lp_data())
    (folder / "PRECFG.BIN").write_bytes(config(0x31435057, 0))
    (folder / "LPV.BIN").write_bytes(config(0x3150564C, 1))
    (folder / "VIEWLOG.BIN").write_bytes(view_data(4)[:-1])
    before = {p: p.read_bytes() for p in folder.iterdir()}
    report = check.inspect_path(tmp_path)
    assert set(report["errors"]) == {"ZFC/VIEWLOG.BIN"}
    assert report["logs"]["LPLOG.BIN"]["blocked"] == ["界面未就绪", "预拍摄未关闭"]
    assert "同一次拍摄" in check.format_report(report)
    assert {p: p.read_bytes() for p in folder.iterdir()} == before


@pytest.mark.parametrize("name,blob", [
    ("LPLOG.BIN", lp_data(seq=74)),  # valid checksum, torn ring record
    ("LPLOG.BIN", lp_data()[:-1] + b"\xff"),
    ("LPLOG.BIN", lp_data() + b"\0"),
    ("VIEWLOG.BIN", view_data(7)),
    ("VIEWLOG.BIN", bytes(96)),
    ("LPV.BIN", config(0x3150564C, 3)),
    ("PRECFG.BIN", config(0x31435057, 0)[:-4] + bytes(4)),
    ("VIEWCFG.BIN", bytes(16)),
    ("FXCFG.BIN", bytes(64)),
])
def test_invalid_files_fail_closed(name, blob):
    with pytest.raises(ValueError):
        check.parse_log(name, blob)


def test_view_fx_and_probe_settings(tmp_path, capsys):
    a, b = 0x010101, 0x010100
    (tmp_path / "VIEWCFG.BIN").write_bytes(words([0x32574556, a, b, 0xA55A5AA5 ^ a ^ (b << 7)]))
    fx = [0x31435846, 1, 0, 0, 0, 0, 3, 1, 0, 0, 4, 0, 0, 0, 0]
    (tmp_path / "FXCFG.BIN").write_bytes(words([*fx, check._checksum(fx)]))
    (tmp_path / "LPV.BIN").write_bytes(config(0x3150564C, 1))
    assert check.main([str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["logs"]["VIEWCFG.BIN"]["scope"] == "RGB"
    text = check.format_report(report)
    assert "不生成实况副本" in text and "04 档" in text


def test_legacy_view_config_respects_camera_defaults():
    cfg = 2 | (3 << 8)
    data = words([0x31574556, 1, 1, ((0xA55A ^ 1 ^ 16 ^ cfg) << 16) | cfg])
    assert check.parse_log("VIEWCFG.BIN", data) == dict(scope="RGB", mask="关闭", hist=3, legacy=True)
    with pytest.raises(ValueError):
        check.parse_log("VIEWCFG.BIN", data[:-1] + b"\0")


def test_latest_five_only_markers_are_not_a_movie(tmp_path):
    folder = tmp_path / "DCIM" / "102Z_FC_"
    folder.mkdir(parents=True)
    for idx in range(7):
        (folder / f"LVP_{idx:04d}.JPG").write_bytes(b"\xff\xd8\xff\xfe\0\x06SEFT\xff\xd9")
    (folder / "DSC_0001.JPG").write_bytes(b"\xff\xd8\xff\xfe\0\x06SEFT\xff\xd9")
    report = check.inspect_path(tmp_path)
    assert len(report["errors"]) == 5 and not report["photos"]
    assert check.inspect_photo(folder / "DSC_0001.JPG")["kind"] == "jpeg"
    assert not check.inspect_path(folder / "DSC_0001.JPG")["errors"]


def test_no_guess_from_empty_input(tmp_path):
    assert check.main([str(tmp_path)]) == 1
    assert check.main([str(tmp_path / "missing")]) == 2
    assert check.main([str(tmp_path), "--extract", str(tmp_path / "bad.mp4")]) == 2
    assert not list(tmp_path.iterdir())


def test_lplog_decodes_live_gate_telemetry_and_legacy_zero():
    legacy = check.parse_log("LPLOG.BIN", lp_data())
    assert legacy["live_blocked"] == []
    assert legacy["now_ms"] == 0
    assert legacy["view_kind"] == 0 and legacy["ui_phase"] == 0 and legacy["overlay_busy"] == 0
    assert legacy["exported_seq"] == 0

    w = list(struct.unpack("<544I", lp_data()))
    w[27] = (1 << 1) | (1 << 5)
    w[28] = 4321
    w[29] = (0x12 << 8) | (2 << 16) | (1 << 24)
    w[30] = 74
    w[31] = check._checksum(w[:31] + w[32:])
    parsed = check.parse_log("LPLOG.BIN", words(w))
    assert parsed["live_blocked"] == ["界面未就绪", "卡未就绪"]
    assert parsed["now_ms"] == 4321
    assert parsed["view_kind"] == 0x12 and parsed["ui_phase"] == 2 and parsed["overlay_busy"] == 1
    assert parsed["exported_seq"] == 74
    text = check.format_report(dict(logs={"LPLOG.BIN": parsed}, photos=[], errors={}, hints=[]))
    assert "4321 ms" in text and "卡未就绪" in text
