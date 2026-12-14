"""Compare a strided Thumb RGB24 frame with the host LUT on decoded JPEG pixels."""
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

from zfc_prism.verify.unicorn_emu import UnicornHarness

ROOT = Path(__file__).resolve().parents[1]
CODE, TABLE, FRAME, DESC = 0x10000, 0x20000, 0x30008, 0x40000


@pytest.fixture(scope="module")
def thumb(tmp_path_factory):
    if not shutil.which("arm-none-eabi-gcc"):
        pytest.skip("Requires the ARM cross compiler")
    out = tmp_path_factory.mktemp("photo-lut")
    elf = out / "kernels.elf"
    subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-a9", "-mthumb", "-O2", "-ffreestanding",
                    "-nostdlib", "-Wall", "-Wextra", "-Werror", "-Wl,--build-id=none,-Ttext=0x10000,-e,apply_lut17_rgb24",
                    ROOT / "src/media/samples.c", ROOT / "src/media/photo_lut.c", "-o", elf], check=True)
    symbols = subprocess.check_output(["arm-none-eabi-nm", elf], text=True)
    entries = {line.split()[2]: int(line.split()[0], 16) for line in symbols.splitlines()
               if " T apply_lut17_" in line}
    raw = out / "text"
    subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, raw], check=True)
    return entries, raw.read_bytes()


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", *args])


@pytest.mark.parametrize("grade", ["identity", "nonlinear"])
def test_strided_photo_matches_host(thumb, tmp_path, grade, record_property):
    if not shutil.which("ffmpeg"):
        pytest.skip("Requires FFmpeg")
    width, height = 23, 17
    row = 3 * width
    pixels = bytes(v for y in range(height) for x in range(width)
                   for v in ((x*11 + y*7) % 256, (y*17) % 256, ((x ^ y)*19) % 256))
    ppm = tmp_path / "source.ppm"
    header = f"P6\n{width} {height}\n255\n".encode()
    ppm.write_bytes(header + pixels)
    jpeg = tmp_path / "source.jpg"
    ffmpeg("-i", ppm, "-pix_fmt", "yuvj422p", "-threads", "1", jpeg)
    decoded = ffmpeg("-i", jpeg, "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "pipe:1")
    assert len(decoded) == len(pixels)
    ppm.write_bytes(header + decoded)
    cube = tmp_path / "grade.cube"
    def node(r, g, b):
        return (r,g,b) if grade == "identity" else (b,min(r,g),r)
    cube.write_text("LUT_3D_SIZE 2\n" + "".join("%d %d %d\n" % node(r,g,b)
                    for b in range(2) for g in range(2) for r in range(2)))
    grid, png = tmp_path / "lut.rgb8", tmp_path / "expected.png"
    tool = [sys.executable, ROOT / "tools/preview_lut.py"]
    subprocess.run([*tool, "pack", cube, grid], check=True)
    subprocess.run([*tool, "render", ppm, cube, png], check=True)
    expected = ffmpeg("-i", png, "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "pipe:1")
    entries, code = thumb
    entry = entries["apply_lut17_rgb24"]
    emu = UnicornHarness()
    emu.write(CODE, code)
    table = grid.read_bytes()
    emu.write(TABLE, table)
    pad = b"stride!"
    stride = row + len(pad)
    memory = pad.join(decoded[i:i+row] for i in range(0, len(decoded), row))
    guard = bytes([0xCA]) * 8
    emu.write(FRAME - 8, guard + memory + guard)
    emu.write(DESC, struct.pack("<5I", FRAME, len(memory), width, height, stride))
    assert emu.call_thumb(entry, (TABLE, len(table), DESC)).r0 == 1
    result = emu.read(FRAME, len(memory))
    rgb = b"".join(result[y*stride:y*stride+row] for y in range(height))
    assert all(result[y*stride+row:(y+1)*stride] == pad for y in range(height-1))
    assert emu.read(FRAME-8, 8) == emu.read(FRAME+len(memory), 8) == guard
    assert emu.read(TABLE, len(table)) == table
    error = max(abs(v-e) for v,e in zip(rgb, expected, strict=True))
    changed = sum(rgb[i:i+3] != decoded[i:i+3] for i in range(0, len(rgb), 3))
    record_property("max_rgb8_error", error)
    record_property("changed_pixels", changed)
    assert error <= 1
    if grade == "identity":
        assert max(abs(v-e) for v,e in zip(rgb, decoded, strict=True)) <= 1
    else:
        assert changed > width*height//2


@pytest.mark.parametrize("length,width,height,stride,table_size", [
    (20, 3, 2, 12, 14739), (18, 3, 2, 8, 14739), (30, 0, 2, 12, 14739),
    (30, 1, 0, 12, 14739), (30, 0x80000001, 1, 12, 14739),
    (30, 1, 0x80000001, 12, 14739), (30, 3, 2, 12, 14738),
])
def test_invalid_frame_is_untouched(thumb, length, width, height, stride, table_size):
    entries, code = thumb
    entry = entries["apply_lut17_rgb24"]
    emu = UnicornHarness()
    emu.write(CODE, code)
    before = bytes(range(30))
    emu.write(FRAME, before)
    emu.write(DESC, struct.pack("<5I", FRAME, length, width, height, stride))
    assert emu.call_thumb(entry, (TABLE, table_size, DESC)).r0 == 0
    assert emu.read(FRAME, len(before)) == before


@pytest.mark.parametrize("grade", ["identity", "nonlinear"])
def test_full601_nv16_candidate(thumb, grade):
    y = bytes([0, 255, 45, 125, 67, 185, 84, 134, 201, 207])
    c = bytes([16, 240, 168, 146, 204, 147, 117, 98, 218, 33, 70])
    check_nv16(thumb, grade, y, c, 4, 2, 6, 7)


@pytest.mark.parametrize("grade", ["identity", "nonlinear"])
@pytest.mark.parametrize("shot,digest", [
    (7908, "d92c3ba072e262916688e72109f798deaa19d08642f33c1dc197f075c12fc236"),
    (7909, "664e11549c40b1af60231d1db6775a0c3930c9d9e4f6f13f3a964dbc10f4521d"),
], ids=["7908", "7909"])
def test_jp5_offline(thumb, grade, record_property, shot, digest):
    """Run only on private copies of isolated pairs. BT.601 remains a hypothesis."""
    from zfc_prism.loader.photo_samples import decode_grid
    import hashlib
    path = ROOT / f"outputs/phase3/camera-baseline/observer-v5-{shot}/JP5_01.BIN"
    if not path.exists():
        pytest.skip(f"Requires local JP5 capture from DSC_{shot}")
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest
    capture = decode_grid(data)
    assert not capture["lost"]
    grid = capture["sample"]["grid"]
    y = bytes(v for pair in grid for v in pair[:2])
    c = bytes(v for pair in grid for v in pair[2:])
    changed = check_nv16(thumb, grade, y, c, 24, 8, 24, 24)
    record_property("changed_bytes", changed)
    assert (changed > 0) == (grade == "nonlinear")


def check_nv16(thumb, grade, y, c, width, height, ys, cs_stride):
    entries, code = thumb
    emu = UnicornHarness()
    emu.write(CODE, code)
    yptr, cptr = FRAME, FRAME+0x1000
    emu.write(yptr, y)
    emu.write(cptr, c)
    frame = (yptr, cptr, len(y), len(c), width, height, ys, cs_stride)
    emu.write(DESC, struct.pack("<8I", *frame))
    def transform(r, g, b):
        return (r, g, b) if grade == "identity" else (b, min(r, g), r)
    table = bytes(round(v * 255/16) for b in range(17) for g in range(17) for r in range(17)
                  for v in transform(r, g, b))
    emu.write(TABLE, table)
    assert emu.call_thumb(entries["apply_lut17_nv16_full601"], (TABLE, len(table), DESC), max_insns=1_000_000).r0 == 1
    actual_y, actual_c = emu.read(yptr, len(y)), emu.read(cptr, len(c))
    for row in range(height-1):
        for plane, original, stride in ((actual_y, y, ys), (actual_c, c, cs_stride)):
            pad = slice(row*stride+width, (row+1)*stride)
            assert plane[pad] == original[pad]
    if grade == "identity":
        assert (actual_y, actual_c) == (y,c)
        return 0
    # Independent floating-point BT.601 conversion and a two-pixel chroma average.
    for row, x in ((r, x) for r in range(height) for x in range(0, width, 2)):
        iy, ic = row*ys+x, row*cs_stride+x
        cs = []
        for j in (0,1):
            yy, cb, cr = y[iy+j], c[ic]-128, c[ic+1]-128
            rgb = (yy+1.402*cr, yy-0.344136*cb-0.714136*cr, yy+1.772*cb)
            r,g,b = transform(*(min(255,max(0,v)) for v in rgb))
            lum = .299*r + .587*g + .114*b
            assert abs(actual_y[iy+j] - lum) <= 2
            cs.append((128 + (b-lum)/1.772, 128 + (r-lum)/1.402))
        for k in (0,1):
            assert abs(actual_c[ic+k] - (cs[0][k]+cs[1][k])/2) <= 2
    return sum(a != b for a,b in zip(y+c, actual_y+actual_c, strict=True))



@pytest.mark.parametrize("frame", [
    (FRAME, FRAME+32, 10, 10, 3, 2, 4, 4),
    (FRAME, FRAME+32, 10, 9, 4, 2, 6, 6),
    (FRAME, FRAME+5, 10, 10, 4, 2, 6, 6),
    (FRAME, 0xfffffffc, 10, 10, 4, 2, 6, 6),
])
def test_unusable_nv16_planes_untouched(thumb, frame):
    entries, code = thumb
    emu = UnicornHarness()
    emu.write(CODE, code)
    memory = bytes(range(64))
    emu.write(FRAME, memory)
    emu.write(DESC, struct.pack("<8I", *frame))
    assert emu.call_thumb(entries["apply_lut17_nv16_full601"], (TABLE, 14739, DESC)).r0 == 0
    assert emu.read(FRAME, 64) == memory
