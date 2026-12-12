"""Convert GYRO.BIN (indices) or GYRO.TS6 (microseconds) to Gyroflow v1 JSONL on a modeled CFR frame timeline."""
import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import struct
import tempfile

# Bank 0 values used by the gyro card: 0x4f=0x27 (±1000 °/s), 0x50=0x47 (±4 g).
GYRO_DPS_PER_COUNT = 1000 / 32768
ACCEL_MS2_PER_COUNT = 4 * 9.80665 / 32768


def convert(source, output, *, sample_rate, frame_rate, frames, offset_us=0, readout_us=0):
    clocked = source.suffix.upper() == ".TS6"
    if clocked and sample_rate is not None:
        raise ValueError("TS6 records already contain sampling times; omit --sample-rate")
    if not clocked and sample_rate is None:
        raise ValueError("Indexed records require an explicit --sample-rate")
    if min(frame_rate, frames) <= 0 or (sample_rate is not None and sample_rate <= 0):
        raise ValueError("Rates and frame count must be positive")
    frame_period = Fraction(1_000_000) / frame_rate
    if not 0 <= readout_us <= frame_period:
        raise ValueError("Readout time must fit within one frame")
    sample_period = None if clocked else Fraction(1_000_000) / sample_rate
    prefix_size = 8 if clocked else 4
    record_size = prefix_size + 12
    origin = previous = None
    with source.open("rb") as src, tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        result = Path(tmp) / "capture.jsonl"
        raw = src.read(record_size)
        if not raw:
            raise ValueError("Empty gyro capture")
        index = 0
        with result.open("w", encoding="utf-8") as dst:
            for frame_index in range(frames):
                start = frame_index * frame_period
                samples = []
                while raw:
                    if len(raw) != record_size:
                        raise ValueError(f"Truncated record {index}")
                    if clocked:
                        stamp, = struct.unpack_from("<Q", raw)
                        if origin is None:
                            origin = stamp
                        if previous is not None and stamp <= previous:
                            raise ValueError(f"Clock must increase at record {index}")
                        time_us = offset_us + (stamp - origin)
                    else:
                        if struct.unpack_from("<I", raw)[0] != index:
                            raise ValueError(f"Expected contiguous sequence number {index}")
                        time_us = offset_us + index * sample_period
                    if time_us < 0:
                        raise ValueError("First sample precedes the supplied clip timeline")
                    if time_us >= start + frame_period:
                        break
                    ax, ay, az, gx, gy, gz = struct.unpack_from(">6h", raw, prefix_size)
                    if -32768 in (ax, ay, az, gx, gy, gz):
                        raise ValueError(f"Invalid ICM-42605 sensor word at record {index}")
                    samples.append(dict(sampleTimestampUs=float(time_us),
                                        accelerometerX=ax * ACCEL_MS2_PER_COUNT,
                                        accelerometerY=ay * ACCEL_MS2_PER_COUNT,
                                        accelerometerZ=az * ACCEL_MS2_PER_COUNT,
                                        gyroscopeX=gx * GYRO_DPS_PER_COUNT,
                                        gyroscopeY=gy * GYRO_DPS_PER_COUNT,
                                        gyroscopeZ=gz * GYRO_DPS_PER_COUNT))
                    if clocked:
                        previous = stamp
                    index += 1
                    raw = src.read(record_size)
                row = dict(magicString="GyroflowProtobuf", protocolVersion=1,
                           frame=dict(frameNumber=frame_index + 1, startTimestampUs=float(start),
                                      endTimestampUs=float(start + readout_us), imu=samples))
                if frame_index == 0:
                    row["header"] = dict(camera=dict(cameraModel="Z fc (modeled timeline)"),
                                         clip=dict(fileFrameRate=float(frame_rate)))
                dst.write(json.dumps(row, allow_nan=False) + "\n")
            if raw:
                raise ValueError("Samples extend beyond the supplied clip timeline")
        os.link(result, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sample-rate", type=Fraction, help="Assumed samples per second (indexed records only)")
    parser.add_argument("--frame-rate", type=Fraction, required=True, help="CFR frames per second")
    parser.add_argument("--frames", type=int, required=True, help="Number of video frames")
    parser.add_argument("--offset-us", type=Fraction, default=0, help="First sample on the modeled timeline")
    parser.add_argument("--readout-us", type=Fraction, default=0, help="Modeled first-to-last row interval")
    try:
        convert(**vars(parser.parse_args()))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
