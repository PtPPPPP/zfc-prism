import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "check_movie_trace.py"
spec = importlib.util.spec_from_file_location("check_movie_trace", TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture
def reference():
    return dict(movie_sha256="a" * 64, frame_count=3, time_base="1/1000", frame_pts=[100, 140, 200])


def fixture(hits=(1010, 41010, 101010)):
    events = [("capture_begin", 100), ("record_start", 900), ("imu_new_sample", 1100),
              ("record_stop", 140000), ("file_close", 145000), ("capture_end", 146000)]
    rows = [dict(event=k, t_us=t) for k, t in events]
    rows.extend(dict(event="frame", t_us=t, frame=i) for i, t in enumerate((1000, 41000, 101000), 1))
    rows.extend(dict(event="mux_entry", t_us=t) for t in hits)
    return dict(movie_sha256="a"*64, source="synthetic", clock_domain="shared", clock_unit="us",
                lost_events=0, events=sorted(rows, key=lambda row: row["t_us"]))


def test_irregular_intervals_nonzero_pts(reference):
    report = tool.check(reference, fixture())
    assert report["result"] == "one_hit_per_observed_window"
    assert report["source"] == "synthetic"
    assert report["imu_new_sample_count_during_recording"] == 1
    assert report["stop_to_close_us"] == 5000 and report["max_relative_pts_to_frame_difference_us"] == 0


@pytest.mark.parametrize("hits,counts,late", [
    ((1010, 1011, 101010), [2, 0, 1], 0), ((140010, 140020, 140030), [0, 0, 0], 3),
    ((), [0, 0, 0], 0)])
def test_totals_do_not_establish_frame_cadence(reference, hits, counts, late):
    report = tool.check(reference, fixture(hits))
    assert report["result"] == "different_hit_pattern"
    assert report["mux_hits_per_window"] == counts and report["hits_at_or_after_stop"] == late


def test_incomplete_mismatched_or_unclocked(reference):
    trace = fixture()
    assert tool.check(reference, dict(trace, lost_events=1))["result"] == "inconclusive"
    assert tool.check(reference, dict(trace, events=trace["events"][:-1]))["result"] == "inconclusive"
    with pytest.raises(ValueError, match="hash"):
        tool.check(reference, dict(trace, movie_sha256="b"*64))
    with pytest.raises(ValueError, match="clock"):
        tool.check(reference, dict(trace, clock_domain="unbound"))


def test_readonly_movie_reference(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe required")
    movie = tmp_path / "test.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=32x32:rate=25",
                    "-frames:v", "3", "-c:v", "mpeg4", str(movie)], check=True)
    before = hashlib.sha256(movie.read_bytes()).hexdigest()
    ref = tool.movie_reference(movie)
    assert before == ref["movie_sha256"] == hashlib.sha256(movie.read_bytes()).hexdigest()
    assert ref["frame_count"] == len(ref["frame_pts"]) == 3


def test_native_framing_does_not_infer_movie_events(tmp_path):
    import struct
    path = tmp_path / "TRACE.BIN"
    header = struct.pack("<II", 0x78ace109, 1)
    path.write_bytes(header + bytes(12) + bytes(32))
    r = tool.native_trace_layout(path)
    assert (r["task_count"], r["record_count"]) == (1, 2)
    assert r["result"] == "native_layout_only" and r["clip_binding"] == "unknown"
    for invalid in (b"", bytes(8), struct.pack("<II", 0x78ace109, 513),
                    header + bytes(11), header + bytes(13)):
        path.write_bytes(invalid)
        with pytest.raises(ValueError):
            tool.native_trace_layout(path)


def test_local_stock_trace_export_with_wrapped_synthetic_ring(tmp_path):
    """Execute the stock file serializer offline with RAM-only file and task fixtures."""
    import struct
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
    from zfc_prism.platform.zfc_181 import BASE, STOCK_EG_SHA256
    from zfc_prism.verify.unicorn_emu import UnicornHarness
    image = TOOL.parents[2] / "zfc-qemu/.local/firmware/eg1985_018100.bi"
    if not image.is_file():
        pytest.skip("Local C 1.81 stock EG is required")
    data = image.read_bytes()
    assert hashlib.sha256(data).hexdigest() == STOCK_EG_SHA256
    emu = UnicornHarness()
    writer = 0x1023e51c
    emu.write(writer, data[writer-BASE:0x1023e660-BASE])
    ring = 0xc2100000
    emu.write(0xc18004b4, struct.pack("<4I", 48, ring, 5, 1))
    emu.write(ring, bytes([3])*16 + bytes([4])*16 + bytes([2])*16)
    emu.write(0xc18ebb00, struct.pack("<I", 0xc2000000))
    emu.map_region(0xc2000000, 512 * 0xd8)
    emu.map_region(0xc1cca0d4, 0x1808)
    output = bytearray()

    def mock_file(uc, addr, *_args):
        r0, r1, r2, r3 = (uc.reg_read(r) for r in
                           (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if addr == 0x102c63d4:
            assert bytes(uc.mem_read(r0, 13)) == b"A:\\TRACE.BIN\x00"
            uc.reg_write(UC_ARM_REG_R0, 5)
        elif addr == 0x1019890c:
            uc.mem_write(r0, bytes(r1))
        elif addr == 0x102c647a:
            assert r0 == 5
            if r2:
                output.extend(uc.mem_read(r1, r2))
            uc.mem_write(r3, struct.pack("<I", r2))
            uc.reg_write(UC_ARM_REG_R0, 0)

    for addr in (0x102c63d4, 0x1019890c, 0x10204460, 0x102c647a, 0x102c63fe):
        emu.write(addr, b"\x70\x47")
        emu._uc.hook_add(UC_HOOK_CODE, mock_file, begin=addr, end=addr)
    emu.call_thumb(writer)
    assert output == struct.pack("<II", 0x78ace109, 0) + b"".join(bytes([i])*16 for i in (2, 3, 4))
    file = tmp_path / "TRACE.BIN"
    file.write_bytes(output)
    assert tool.native_trace_layout(file)["record_count"] == 3
