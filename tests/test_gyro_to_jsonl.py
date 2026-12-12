"""Indexed, mixed-endian GYRO.BIN conversion on a synthetic CFR timeline."""
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "gyro_to_jsonl.py"


def record(i):
    return struct.pack("<I", i) + struct.pack(">6h", 8192, -8192, i, -16384, 1, i)


def run(tmp_path, data, *opts):
    source = tmp_path / "GYRO.BIN"
    source.write_bytes(data)
    out = tmp_path / "capture.jsonl"
    proc = subprocess.run([sys.executable, TOOL, source, out, "--sample-rate", "60000/1001",
                           "--frame-rate", "30000/1001", "--frames", "2", *opts],
                          capture_output=True, text=True)
    return proc, out


def test_mixed_endian_units_and_frame_boundary(tmp_path):
    data = b"".join(record(i) for i in range(4))
    proc, out = run(tmp_path, data, "--readout-us", "7000")
    assert proc.returncode == 0, proc.stderr
    first, second = map(json.loads, out.read_text().splitlines())
    assert first["protocolVersion"] == 1 and "header" not in second
    frames = [first["frame"], second["frame"]]
    assert [len(f["imu"]) for f in frames] == [2, 2]
    assert frames[1]["frameNumber"] == 2
    sample = frames[1]["imu"][0]
    assert sample["sampleTimestampUs"] == frames[1]["startTimestampUs"] == pytest.approx(1e6 * 1001/30000)
    assert frames[1]["endTimestampUs"] - sample["sampleTimestampUs"] == pytest.approx(7000)
    assert [sample[k] for k in ("accelerometerX", "accelerometerY", "accelerometerZ",
                                "gyroscopeX", "gyroscopeY", "gyroscopeZ")] == pytest.approx(
        [9.80665, -9.80665, 2 * 9.80665/8192, -500, 1000/32768, 2000/32768])
    previous = out.read_bytes()
    assert run(tmp_path, record(0))[0].returncode != 0
    assert out.read_bytes() == previous


@pytest.mark.parametrize("data,opts,error", [
    (b"", [], "Empty"), (record(0) + b"x", [], "Truncated"),
    (record(0) + record(0), [], "sequence"), (record(0) + record(2), [], "sequence"),
    (record(0)[:4] + b"\x80\x00" + record(0)[6:], [], "sensor word"),
    (record(0), ["--sample-rate", "0"], "positive"),
    (record(0), ["--offset-us", "1000000"], "beyond"),
])
def test_invalid_capture_does_not_publish(tmp_path, data, opts, error):
    proc, out = run(tmp_path, data, *opts)
    assert proc.returncode != 0 and error in proc.stderr
    assert not out.exists()


def test_clocked_capture_preserves_irregular_intervals_and_64bit_carry(tmp_path):
    source, out = tmp_path / "GYRO.TS6", tmp_path / "gyro.jsonl"
    origin = 2**32 - 7
    times = [origin, origin + 13, origin + 40009]
    def data(stamps):
        return b"".join(struct.pack("<Q", t) + record(i)[4:] for i, t in enumerate(stamps))
    source.write_bytes(data(times))
    cmd = [sys.executable, TOOL, source, out, "--frame-rate", "25", "--frames", "2", "--offset-us", "5"]
    subprocess.run(cmd, check=True)
    frames = [json.loads(row)["frame"] for row in out.read_text().splitlines()]
    assert [[s["sampleTimestampUs"] for s in f["imu"]] for f in frames] == [[5, 18], [40014]]
    out.unlink()
    source.write_bytes(data([origin, origin]))
    proc = subprocess.run(cmd, text=True, capture_output=True)
    assert proc.returncode and "Clock must increase" in proc.stderr and not out.exists()
