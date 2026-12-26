"""Synthetic offline clips and independent readers for M18 L2/L3."""
from functools import lru_cache
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys

from build_m18 import OUT, ROOT

READER = ROOT / ".local/wonder-lantern-z30/research/imu_embedding/imu_embedding_track.py"
PROTO = Path(os.environ.get("GYROFLOW_PROTO") or ROOT / "outputs/phase3/lut-bench-v3/gyroflow.proto")
MOVFS, IMU, CFG, META, FRAME = 0xC4000000, 0xC4002000, 0xC4003000, 0xC4004000, 0xC4008000
HOLDER, ROOT_IMU, REC = 0xC1810F14, 0xC1807DDC, 0xC18CA7F0
CLIP = r"A:\DCIM\DSC_0001"
START = 10_000_000


def load_py(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache
def message_type():
    subprocess.run(["protoc", "-I", PROTO.parent, f"--python_out={OUT}", PROTO], check=True)
    return load_py(OUT / "gyroflow_pb2.py").Main


@lru_cache
def movie(n, rate=30000, ext="mov"):
    path = OUT / f"synthetic-{rate}-{n}.{ext}"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=teal:s=640x360:r={rate}/1001", "-frames:v", str(n),
                    "-c:v", "mpeg4", "-threads", "1", path], check=True)
    return path.read_bytes()


def probe(path, n):
    frames = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                     "-count_frames", "-show_entries", "stream=nb_read_frames",
                                     "-of", "csv=p=0", path], text=True)
    assert int(frames) == n


def verify_movie(path, original, n):
    """Check both movie headers, including every original trak and all Main messages."""
    data = path.read_bytes()
    assert data[:len(original)] == original
    probe(path, n)
    report = subprocess.check_output([sys.executable, READER, path], text=True)
    path.with_suffix(".txt").write_text(report)
    reader = load_py(READER)
    clip = reader.Clip(path)
    assert not clip.bad and not clip.outside and clip.video_frames == clip.track["n"] == n
    assert clip.top[-2][:2] == (b"mdat", len(original)) and clip.top[-2][3] == 16
    kind, at, size, hs = clip.top[-1]
    assert kind == b"moov" and at + size == len(data)
    assert b"gpmd" in clip.trak and b"GyroflowTelemetry" in clip.trak
    tracks = [clip.moov[a:a+s] for t, a, s, _ in reader.boxes_in(clip.moov, 8, len(clip.moov)) if t == b"trak"]
    assert tracks and all(track in data[at:] for track in tracks)
    assert clip.track["off"] == len(original) + 16
    slot = clip.track["slot"]
    assert len(original) + 16 + slot * n == at
    messages = [message_type().FromString(data[i:i+slot]) for i in range(len(original)+16, at, slot)]
    assert all(m.magic_string == "GyroflowProtobuf" and m.protocol_version == 1 for m in messages)
    header = messages[0].header
    assert (header.camera.camera_brand, header.camera.camera_model, header.camera.firmware_version,
            header.camera.imu_orientation) == ("Nikon", "Z fc", "C1.81 ZfcPrism", "XYZ")
    assert header.clip.imu_sample_rate == 200
    assert [m.frame.frame_number for m in messages] == list(range(1, n+1))
    starts = [m.frame.start_timestamp_us for m in messages]
    samples = [s for m in messages for s in m.frame.imu]
    stamps = [s.sample_timestamp_us for s in samples]
    for seq in (starts, stamps):
        assert len(seq) > 1 and all(a < b for a, b in zip(seq, seq[1:]))
    return header.clip, [m.frame for m in messages], samples
