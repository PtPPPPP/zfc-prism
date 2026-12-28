"""Run the real Live Photo C kernel with synthetic frame events, without a Nikon image.

This exercises the kernel and media format only. The original tests still check
the firmware windows, native queue, instruction replays and full card package.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest
import test_live_photo as live_sim

from test_live_photo import (
    Camera, DST_JPG, DST_JPG_NEXT, FULL, HALF, LIVE, PRE_MODE, RESULT,
    SRC_JPG, TAIL, synthetic_media,
)
from zfc_prism.loader import live_photo as lp
from test_view_offline import menu_kernel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import zfc_check

SHOT = live_sim.LivePhotoTests.SHOT


@pytest.fixture(scope="module")
def runtime():
    built = lp.compile_kernel()
    kernel = bytearray(built["code"])
    assert len(kernel) < 0x10000

    def append(data):
        address = TAIL + len(kernel)
        kernel.extend(data)
        return address

    probe, cfg, log = (append(p) for p in (lp.PROBE_PATH, lp.CFG_PATH, lp.LOG_PATH))
    parts = [word for s in lp.XMP for word in (append(s.encode("ascii")), len(s))]
    state = TAIL + 0x10000
    assert TAIL + len(kernel) <= state
    kernel.extend(bytes(state - TAIL - len(kernel)))
    # No native call sites or firmware data. The simulated driver delivers
    # encoder and frame events directly to the corresponding C functions.
    kernel.extend(struct.pack("<16I", 0, probe, cfg, PRE_MODE, *parts, 0, 0))
    f = dict(state=state, cfg_path=cfg, log_path=log, fields=built["fields"],
             functions={k: TAIL + off for k, off in built["functions"].items()})
    return dict(plan=None, kernel=bytes(kernel), f=f, **synthetic_media())


def shoot(runtime, script=SHOT, *, until=9000, **options):
    c = Camera(script, runtime=runtime, **options)
    c.call(c.f["functions"]["lp_init"], c.state, c.f["cfg_path"], PRE_MODE, check_abi=True)
    assert c.call(c.f["functions"]["lp_select"], c.state, LIVE, check_abi=True) == 1
    c.ticks(until)
    assert c.finish() == []
    assert c.files[SRC_JPG] == runtime["jpeg"]
    return c


def export_log(c):
    c.byte(0xC180FFE4, 1)
    assert c.call(c.f["functions"]["lp_export"], c.state, c.f["log_path"], check_abi=True) == 1
    return c.files[r"A:\ZFC\LPLOG.BIN"]


def test_quick_full_press_records_reason_once_without_starting_encoder(runtime):
    c = shoot(runtime, ((1100, HALF), (1240, HALF | FULL), (1540, 0)), until=1800)
    assert (c.fed, c.exits, c.field("sessions")) == (0, 0, 0)
    assert c.field("result") == RESULT["short"]
    log = export_log(c)
    assert struct.unpack_from("<II", log, 88) == (1, 1)
    _, kind, _, result, *_ = struct.unpack_from("<8I", log, 128)
    assert (kind, result) == (10, RESULT["short"])
    assert DST_JPG not in c.files


def test_trace_export_retains_previous_log_while_writer_is_busy(runtime):
    c = shoot(runtime, ((1100, HALF | FULL), (1300, 0)), until=1500)
    previous = export_log(c)
    c.set("trace", 0)  # reserved entry with publication still pending
    assert c.call(c.f["functions"]["lp_export"], c.state, c.f["log_path"], check_abi=True) == 0
    assert c.files[r"A:\ZFC\LPLOG.BIN"] == previous and not c.open
    c.set("trace", 1)
    assert export_log(c) == previous


@pytest.mark.parametrize("options,reason", [
    ({"photo_id": None}, "no_jpeg"),
    ({"write_limit": 1024}, "write"),
    ({"card_ready": 0}, "not_ready"),
])
def test_failed_shot_does_not_leave_a_broken_live_photo(runtime, options, reason):
    c = shoot(runtime, **options)
    assert c.field("result") == RESULT[reason]
    assert DST_JPG not in c.files
    assert c.call(c.f["functions"]["lp_status"], c.state) == 3 + RESULT[reason]


def test_live_kernel_saves_a_separate_copy(runtime, tmp_path: Path):
    c = shoot(runtime, beat=(2, 2, 1, 2, 1))
    assert c.field("result") == RESULT["saved"]
    assert c.field("saved") == 1 and c.field("real") >= 10
    assert c.files[DST_JPG].endswith(b"SEFT")
    assert DST_JPG_NEXT not in c.files
    log = zfc_check.parse_log("LPLOG.BIN", export_log(c))
    assert log["saved"] == 1 and log["events"][-1]["kind"] == 10
    jpg = tmp_path / "LVP_0123.JPG"
    jpg.write_bytes(c.files[DST_JPG])
    clip = tmp_path / "实况.mp4"
    result = zfc_check.inspect_photo(jpg, decode=True, extract=clip)
    assert result["decoded_frames"] == c.field("clip_count")
    assert result["frames"] == result["decoded_frames"] and 2800 <= result["duration_ms"] <= 3100
    assert (result["width"], result["height"]) == (1632, 1088)
    assert clip.stat().st_size == result["video_bytes"] > 0
    assert clip.read_bytes() == c.files[DST_JPG][-result["video_bytes"]-32:-32]
    assert live_sim._decode_rgb24(c.files[DST_JPG]) == runtime["pixels"]
    with pytest.raises(FileExistsError):
        zfc_check.inspect_photo(jpg, extract=clip)
    assert jpg.read_bytes() == c.files[DST_JPG]
    original = jpg.read_bytes()
    start = len(original) - 32 - result["video_bytes"]
    corrupt_indexes = []
    for tag, offset in ((b"stsz", 12), (b"stts", 8), (b"stss", 12), (b"stco", 12), (b"mdhd", 16)):
        pos = original.rindex(tag) + offset
        corrupt_indexes.append(original[:pos] + bytes(4) + original[pos+4:])
    for broken in (*corrupt_indexes, original[:-1], original[:start], original[:-4] + b"SEFX",
                   original[:start] + bytes(4) + original[start+4:],
                   original.replace(b"MotionPhoto_Data", b"MotionPhoto_Bad!"),
                   original.replace(b'video/mp4', b'video/mp1')):
        jpg.write_bytes(broken)
        with pytest.raises(ValueError):
            zfc_check.inspect_photo(jpg, extract=tmp_path / "bad.mp4")
        assert not (tmp_path / "bad.mp4").exists()


def test_displaced_keyframe_uses_next_idr_and_keeps_real_timing(runtime):
    # One extra IDR at the beginning moves all later random access points.
    # A fixed 15-frame estimate must not drop a decodable shot.
    shifted = dict(runtime, units=[runtime["units"][0], *runtime["units"]])
    c = shoot(shifted)
    assert c.field("result") == RESULT["saved"]
    first, count = c.field("clip_first"), c.field("clip_count")
    assert first > 1 and first % 15 == 1 and count >= 10
    assert first + count == c.field("real")
    assert zfc_check.parse_log("LPLOG.BIN", export_log(c))["skipped_before_idr"] == 1
    live_sim.LivePhotoTests().check_file(c.files[DST_JPG], count, first, runtime=shifted)


def test_no_idr_in_selected_window_never_creates_an_undecodable_copy(runtime):
    no_key = dict(runtime, units=[runtime["units"][0]] + [runtime["units"][1]] * 149)
    c = shoot(no_key)
    assert c.field("result") == RESULT["clip"] and DST_JPG not in c.files
    assert zfc_check.parse_log("LPLOG.BIN", export_log(c))["no_idr"]


@pytest.mark.parametrize("remaining", [9, 10])
def test_idr_recovery_requires_a_minimum_decodable_suffix(runtime, remaining):
    # SHOT supplies 90 real input frames. The only IDR inside the copy
    # window has exactly 9 or 10 frames left, including the IDR itself.
    units = runtime["units"]
    first = 90 - remaining
    stream = dict(runtime, units=[units[0]] + [units[1]] * (first - 1) + units)
    c = shoot(stream)
    assert c.field("real") == 90
    if remaining < 10:
        assert c.field("result") == RESULT["clip"] and DST_JPG not in c.files
    else:
        assert c.field("result") == RESULT["saved"]
        assert c.field("clip_first") == first and c.field("clip_count") == remaining
        live_sim.LivePhotoTests().check_file(c.files[DST_JPG], remaining, first, runtime=stream)


class Menu:
    """Invoke compiled menu actions and the real LP kernel in one Unicorn VM."""

    BASE, BOX, TABLE, TEXT = 0x21000000, 0xC3540000, 0xC3541000, 0xC3550000
    CAP, ROOT, STATUS, LUT = 966, 955, 974, 960

    def __init__(self, runtime):
        raw, self.symbols = menu_kernel()
        c = self.camera = Camera(runtime=runtime)
        c.u.mem_map(self.BASE, 0x10000)
        c.u.mem_write(self.BASE, raw)
        c.byte(0xC180FFE4, 1)
        c.call(c.f["functions"]["lp_init"], c.state, c.f["cfg_path"], PRE_MODE)
        self.labels = {}
        self.lang = 0
        c.put(self.BOX, 1, self.BOX + 0x800, 0, self.BOX + 0x900)
        c.put(self.BOX + 24, 0x100F0001, 0x100F0005)
        c.put(self.BOX + 0x800 + 144, self.BOX + 0xC00)
        c.put(self.BOX + 0xC00 + 344, 0x100F0005)  # recipe.assigned
        c.put(self.BOX + 96, self.TABLE)
        c.put(self.BOX + 104, *range(100, 108), *range(200, 208))
        c.put(self.TABLE, *(self.TEXT + i * 64 for i in range(345)))
        c.put(self.TABLE + 256 * 4, PRE_MODE)
        c.put(self.TABLE + 274 * 4, self.BOX + 0xA00)
        c.put(self.TABLE + 304 * 4, c.state, c.f["functions"]["lp_select"] | 1,
              c.f["functions"]["lp_status"] | 1)
        c.put(self.TABLE + 317 * 4, c.f["functions"]["lp_export"] | 1, c.f["log_path"])
        c.put(self.BOX + 896 + 4, self.BOX + 0xB00)
        c.u.mem_write(self.BOX + 0xB00, b"A:\\ZFC\\VIEWLOG.BIN\0")
        c.put(self.BOX + 896 + 68, self.BOX + 0x2000)
        c.put(self.BOX + 896 + 104, self.BOX + 0x5000)
        c.calls.update({
            0x1045D964: lambda key: self.lang,
            0x1044CEC2: self.put_text, 0x1044CF1E: self.put_text,
            0x10454BAA: c.nothing, 0x10456D90: c.nothing, 0x1044BF70: c.nothing,
            0x100F0000: lambda box: 0x434C0001, 0x100F0004: c.nothing,
            0x103370AE: lambda obj, path: c.put(obj, path),
            0x103370B2: self.open_file,
        })

    def open_file(self, obj, flags, arg):
        c = self.camera
        c.put(obj + 8, c.file_open(c.get(obj), flags))
        return 0x04370080

    def put_text(self, pointer, slot, style):
        self.labels[slot] = ((pointer - self.TEXT) // 64, style)

    def read(self, page, row, *, press=False):
        c = self.camera
        obj = self.BOX + {self.ROOT: 240, self.CAP: 1424, self.STATUS: 384, self.LUT: 288}[page]
        if press:
            c.put(obj, page << 16)
            c.u.mem_write(obj + 22, struct.pack("<2H", row, 0))
            c.call(self.BASE + self.symbols["zfc_menu_action"], self.BOX, obj, 0, check_abi=True)
        else:
            c.call(self.BASE + self.symbols["zfc_menu_fill_page"], self.BOX, page, 0, check_abi=True)
        return self.labels[200 + row]


def test_compiled_menu_reports_conflict_and_failed_persistence(runtime):
    m = Menu(runtime)
    c = m.camera
    assert m.read(m.CAP, 7) == (309, 0)
    c.put(PRE_MODE, 1)
    assert m.read(m.CAP, 7, press=True) == (319, 0)
    assert c.field("mode") == 0 and c.get(PRE_MODE) == 1
    c.put(PRE_MODE, 0)
    c.options["cfg_write_fail"] = True
    assert m.read(m.CAP, 7, press=True) == (24, 0)
    assert c.field("mode") == 0
    c.options["cfg_write_fail"] = False
    assert m.read(m.CAP, 7, press=True) == (311, 0)
    assert m.read(m.ROOT, 6, press=True) == (321, 0) and c.get(PRE_MODE) == 0
    assert m.read(m.CAP, 7, press=True) == (313, 0)
    assert c.field("mode") == LIVE and c.files[r"A:\ZFC\LPV.BIN"] == live_sim._cfg_bytes(LIVE)
    for result in range(3, 12):
        c.set("result", result)
        assert m.read(m.CAP, 7) == (327 + (result - 3) * 2, 0)
    m.lang = 26
    c.set("result", RESULT["short"])
    assert m.read(m.CAP, 7) == (338, 59)
    c.put(m.TABLE + 338 * 4, 0)
    assert m.read(m.CAP, 7) == (337, 0)
    assert c.u.mem_read(m.BOX + 497, 1)[0] == 0x7F
    c.set("hold", 1)
    assert m.read(m.CAP, 7) == (316, 59)


def test_explicit_export_retries_both_files_and_reports_short_write(runtime):
    m = Menu(runtime)
    c = m.camera
    path = r"A:\ZFC\VIEWLOG.BIN"
    c.options["write_limit"] = 100
    assert m.read(m.STATUS, 4, press=True) == (24, 0)
    assert len(c.files[path]) == 96
    c.options["write_limit"] = None
    c.put(m.BOX + 896 + 72, 123)
    assert m.read(m.STATUS, 4, press=True) == (16, 0)
    assert struct.unpack_from("<I", c.files[path], 32)[0] == 123
    assert len(c.files[r"A:\ZFC\LPLOG.BIN"]) == 2176 and not c.open
    c.calls[0x100F0000] = lambda box: 0x434C0400
    assert m.read(m.STATUS, 4, press=True) == (24, 0)
    assert m.read(m.LUT, 4, press=True) == (24, 0)
    c.calls[0x100F0000] = lambda box: 0x434C0000
    c.put(m.BOX + 896 + 72, 456)
    assert m.read(m.LUT, 4, press=True) == (16, 0)
    assert struct.unpack_from("<I", c.files[path], 32)[0] == 456
