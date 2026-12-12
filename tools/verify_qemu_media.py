"""Exercise ICM-42605 I²C and both LUTs in a standalone ARM guest on the display board."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from preview_lut import pack_lut17

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 64, 48
SAMPLES = [(0, 0, 0), (1234, -5678, 30000), (-32768, 32767, -1), (73, -91, 417)]
ACCEL = [(0, 0, 8192), (-7, 8000, 2048), (8192, -1, 0), (-1, 2, -8192)]
AXIS_ROTATIONS = [(0, 0, 0), (1234, 0, 0), (0, -5678, 0), (0, 0, 417)]


def build_guest(work):
    frame = bytes(channel for y in range(HEIGHT) for x in range(WIDTH)
                  for channel in (255*x//(WIDTH-1), 255*y//(HEIGHT-1), (3*x+5*y) % 256))
    (work / "frame.rgb").write_bytes(frame)
    for name in ("identity", "grade"):
        cube = work / f"{name}.cube"
        rows = []
        for b, g, r in itertools.product(range(2), repeat=3):
            rgb = (r, g, b) if name == "identity" else (b, min(r, g), r)
            rows.append(" ".join(map(str, rgb)))
        cube.write_text("LUT_3D_SIZE 2\n" + "\n".join(rows) + "\n")
        pack_lut17(cube, work / f"{name}.rgb")
    startup = work / "start.S"
    startup.write_text("""
        .syntax unified
        .arm
        .text
        .global _start
    _start:
        ldr sp, =0x403ff000
        b guest_main
        .section .rodata
    """ + "".join(f'.global {name}\n{name}:\n.incbin "{name}.rgb"\n'
                  for name in ("frame", "identity", "grade")))
    subprocess.run([
        "arm-none-eabi-gcc", "-mcpu=cortex-a9", "-marm", "-mfloat-abi=soft", "-O2",
        "-ffreestanding", "-fno-builtin", "-nostdlib", "-Wall", "-Wextra", "-Werror",
        "-Wl,--build-id=none,-Ttext=0x40010000,-e,_start", startup, ROOT / "tests/qemu_media_guest.c",
        ROOT / "src/media/samples.c", "-o", "guest.elf",
    ], cwd=work, check=True)
    return frame


def run_guest(qemu, work, trace=None, six_axis=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("Z30_", "ZFC_ICM42605_"))}
    if trace is not None:
        env["ZFC_ICM42605_TRACE6" if six_axis else "ZFC_ICM42605_TRACE"] = str(trace)
        env["ZFC_ICM42605_BUS"] = "1"
    args = [qemu, "-M", "nikon-z30-display", "-smp", "1", "-accel", "tcg,thread=single",
            "-display", "none", "-monitor", "none", "-serial", "none", "-icount", "shift=2",
            "-semihosting-config", "enable=on,target=native", "-device", "loader,file=guest.elf,cpu-num=0"]
    proc = subprocess.run(args, cwd=work, env=env, capture_output=True, timeout=30)
    log = proc.stderr.decode(errors="replace")
    if proc.returncode or "Z30_LAB_UNMODELED" in log or "Z30_COPY_REJECT" in log:
        raise RuntimeError(f"guest exit {proc.returncode}\n{log[-3500:]}")
    return log


def write_png(path, rgb):
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-video_size", f"{WIDTH}x{HEIGHT}", "-i", "pipe:0", "-frames:v", "1", "-threads", "1", path,
    ], input=rgb, check=True)


def verify(qemu, out):
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        frame = build_guest(work)
        run_guest(qemu, work)
        assert (work / "absent").read_bytes() == b"NACK"
        trace = work / "gyro.bin"
        trace.write_bytes(b"".join(struct.pack(">hhh", *sample) for sample in SAMPLES))
        run_guest(qemu, work, trace)
        decoded = list(struct.iter_unpack("<iii", (work / "guest.xyz").read_bytes()))
        assert decoded == SAMPLES + [SAMPLES[-1]]
        assert list(struct.iter_unpack("<iii", (work / "accel.xyz").read_bytes())) == [(-32768,) * 3] * 5
        for name in ("guest.xyz", "accel.xyz", "neutral.rgb", "test.rgb"):
            (work / name).unlink()
        trace = work / "six-axis.bin"
        trace.write_bytes(b"".join(struct.pack(">6h", *a, *g) for a, g in zip(ACCEL, AXIS_ROTATIONS)))
        log = run_guest(qemu, work, trace, six_axis=True)
        decoded = list(struct.iter_unpack("<iii", (work / "guest.xyz").read_bytes()))
        accel = list(struct.iter_unpack("<iii", (work / "accel.xyz").read_bytes()))
        assert decoded == AXIS_ROTATIONS + [AXIS_ROTATIONS[-1]]
        assert accel == ACCEL + [ACCEL[-1]]
        actual_id = (work / "neutral.rgb").read_bytes()
        actual_test = (work / "test.rgb").read_bytes()
        assert len(actual_test) == len(actual_id) == len(frame)
        difference = bytes(abs(a-b) for a, b in zip(actual_test, actual_id))
        expected = bytes(channel for r, g, b in struct.iter_unpack("BBB", frame)
                         for channel in (b, min(r, g), r))
        id_err = max(abs(a-b) for a, b in zip(frame, actual_id))
        grade_err = max(abs(a-b) for a, b in zip(expected, actual_test))
        changes = sum(a != b for a, b in zip(struct.iter_unpack("BBB", actual_id),
                                               struct.iter_unpack("BBB", actual_test)))
        assert id_err == 0 and grade_err == 0 and changes > 0
        results = dict(width=WIDTH, height=HEIGHT, input_sha256=hashlib.sha256(frame).hexdigest(),
                       identity_sha256=hashlib.sha256(actual_id).hexdigest(),
                       test_sha256=hashlib.sha256(actual_test).hexdigest(), changed_pixels=changes,
                       max_channel_difference=max(difference),
                       identity_max_error=id_err, test_max_error=grade_err, input_xyz=AXIS_ROTATIONS,
                       guest_xyz=decoded, input_accel_xyz=ACCEL, guest_accel_xyz=accel,
                       legacy_gyro_trace_verified=True, unmodeled=log.count("Z30_LAB_UNMODELED"),
                       copy_reject=log.count("Z30_COPY_REJECT"), sensor_disabled="NACK",
                       qemu_sha256=hashlib.sha256(qemu.read_bytes()).hexdigest())
        out.mkdir(exist_ok=True, parents=True)
        for name, rgb in (("input", frame), ("identity", actual_id), ("test", actual_test),
                          ("absolute-difference", difference)):
            write_png(out / f"{name}.png", rgb)
        (out / "report.json").write_text(json.dumps(results, indent=2) + "\n")
        print(json.dumps(results))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--qemu", type=Path, default=ROOT.parent / "zfc-qemu/.build/build/qemu-system-arm")
    ap.add_argument("--out", type=Path, default=ROOT / "outputs/phase3/qemu-media")
    args = ap.parse_args()
    verify(args.qemu.resolve(), args.out)
