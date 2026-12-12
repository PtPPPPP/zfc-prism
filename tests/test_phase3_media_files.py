"""Round-trip checks for the host-side Phase 3 media formats."""
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def test_lut_preview_and_grid(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    cube = tmp_path / "swap.cube"
    cube.write_text("LUT_3D_SIZE 2\n" + "".join(
        f"{b} {1-g} {r}\n" for b in range(2) for g in range(2) for r in range(2)))
    ppm = tmp_path / "colors.ppm"
    ppm.write_bytes(b"P6\n3 1\n255\n" + bytes([0, 0, 0, 255, 64, 2, 21, 129, 240]))
    png = tmp_path / "preview.png"
    grid = tmp_path / "grid.rgb8"
    subprocess.run([sys.executable, TOOLS / "preview_lut.py", "render", ppm, cube, png], check=True)
    pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-i", png, "-pix_fmt", "rgb24",
                                      "-f", "rawvideo", "pipe:1"])
    expected = bytes([0, 255, 0, 2, 191, 255, 240, 126, 21])
    assert len(pixels) == len(expected)
    assert all(abs(x - y) <= 1 for x, y in zip(pixels, expected))
    subprocess.run([sys.executable, TOOLS / "preview_lut.py", "pack", cube, grid], check=True)
    expected_grid = bytes(ch for b in range(17) for g in range(17) for r in range(17)
                          for ch in (round(b * 255 / 16), round((16-g) * 255 / 16), round(r * 255 / 16)))
    actual = grid.read_bytes()
    assert len(actual) == len(expected_grid)
    assert all(abs(x - y) <= 1 for x, y in zip(actual, expected_grid))


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_packets", "-show_data_hash", "sha256", "-show_entries",
        "stream=index,codec_tag_string,time_base:packet=stream_index,pts,dts,duration,size,pos,data_hash",
        "-of", "json", path,
    ]))


@pytest.mark.parametrize("separate_header", [False, True])
def test_gyro_mov_round_trip(tmp_path, separate_header):
    schema = os.environ.get("GYROFLOW_PROTO")
    if not schema or not all(shutil.which(cmd) for cmd in ("ffprobe", "ffmpeg", "protoc", "MP4Box")):
        pytest.skip("Set GYROFLOW_PROTO and install the host media tools")
    pytest.importorskip("google.protobuf")
    video = tmp_path / "source.mov"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=32x24:rate=3:duration=1",
        "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "mpeg4", "-c:a", "aac", video,
    ], check=True)
    source = video.read_bytes()
    dest = tmp_path / "graded-motion.mov"
    lines = tmp_path / "capture.jsonl"
    messages = []
    for i in range(3):
        frame = {"frameNumber": i + 1, "startTimestampUs": 333333*i, "endTimestampUs": 333333*i+5000,
                 "imu": [{"sampleTimestampUs": 333333*i+1000, "gyroscopeX": i+1, "gyroscopeZ": -2.5}]}
        entry = {"magicString": "GyroflowProtobuf", "protocolVersion": 1, "frame": frame}
        if i == 0:
            entry["header"] = {"camera": {"cameraModel": "Synthetic fixture"}, "clip": {"fileFrameRate": 3}}
        messages.append(json.dumps(entry))
    if separate_header:
        first = json.loads(messages[0])
        first.pop("frame")
        messages = [json.dumps(first)] + [json.dumps({"frame": json.loads(row)["frame"]}) for row in messages]
    lines.write_text("\n".join(messages), encoding="utf-8-sig")
    cmd = [sys.executable, TOOLS / "embed_gyro.py", video, lines, schema, dest]
    subprocess.run(cmd, check=True)
    assert video.read_bytes() == source
    a, b = probe(video), probe(dest)
    assert a["streams"] == b["streams"][:-1]
    motion = b["streams"][-1]
    assert motion["codec_tag_string"] == "gyrf"
    for channel in [0, 1]:
        def stream_packets(info):
            return [{k: v for k, v in p.items() if k != "pos"} for p in info["packets"]
                    if p["stream_index"] == channel]
        assert stream_packets(a) == stream_packets(b)
    data_packets = [p for p in b["packets"] if p["stream_index"] == motion["index"]]
    assert len(data_packets) == 3
    schema = Path(schema).resolve()
    with dest.open("rb") as mov:
        for i, pkt in enumerate(data_packets):
            assert pkt["pts"] * Fraction(motion["time_base"]) == Fraction(i, 3)
            assert pkt["duration"] * Fraction(motion["time_base"]) == Fraction(1, 3)
            mov.seek(int(pkt["pos"]))
            raw = mov.read(int(pkt["size"]))
            decoded = subprocess.check_output(["protoc", f"-I{schema.parent}", "--decode=Main", schema.name],
                                              input=raw).decode()
            assert f"frame_number: {i+1}" in decoded
            assert f"sample_timestamp_us: {333333*i+1000}" in decoded
            assert f"gyroscope_x: {i+1}" in decoded and "gyroscope_z: -2.5" in decoded
            assert ("header {" in decoded) == (i == 0)
    bad = tmp_path / "incomplete.mov"
    lines.write_text(messages[0])
    assert subprocess.run(cmd[:-1] + [bad], capture_output=True).returncode != 0
    assert not bad.exists()
