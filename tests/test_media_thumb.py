"""Build and exercise the buffer transforms independently of a camera or firmware image."""
from itertools import permutations
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from zfc_prism.assembly import disassemble
from zfc_prism.verify.unicorn_emu import UnicornHarness

SOURCE = Path(__file__).resolve().parents[1] / "src/media/samples.c"
CODE, DATA, PIXEL, OUT = 0x10000, 0x20000, 0x30000, 0x40000


@pytest.fixture(scope="module")
def kernels(tmp_path_factory):
    if not shutil.which("arm-none-eabi-gcc"):
        pytest.skip("ARM cross compiler required for media kernels")
    work = tmp_path_factory.mktemp("media-thumb")
    obj = work / "samples.o"
    subprocess.run(["arm-none-eabi-gcc", "-std=c11", "-O2", "-mthumb", "-mcpu=cortex-a9",
                    "-ffreestanding", "-ffunction-sections", "-fno-jump-tables",
                    "-Wall", "-Wextra", "-Werror", "-c", str(SOURCE), "-o", str(obj)], check=True)
    result = {}
    for name in ("decode_gyro_xyz", "apply_lut17"):
        section = ".text." + name
        relocs = subprocess.check_output(["arm-none-eabi-objdump", "-r", "-j", section, obj], text=True)
        assert "R_ARM_" not in relocs
        binary = work / name
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", section, obj, binary], check=True)
        code = binary.read_bytes()
        assert code and disassemble(code, CODE, thumb=True)
        result[name] = code
    return result


def test_thumb_signed_sensor_packet(kernels):
    h = UnicornHarness()
    h.write(CODE, kernels["decode_gyro_xyz"])
    h.write(DATA, struct.pack(">hhh", -32768, 32767, -73))
    h.write(OUT, bytes(12))
    assert h.call_thumb(CODE, (DATA, 5, OUT)).r0 == 0
    assert h.read(OUT, 12) == bytes(12)
    assert h.call_thumb(CODE, (DATA, 6, OUT)).r0 == 1
    assert struct.unpack("<iii", h.read(OUT, 12)) == (-32768, 32767, -73)


def test_thumb_lut17(kernels):
    h = UnicornHarness()
    h.write(CODE, kernels["apply_lut17"])
    # Swap red and blue and invert green. This reveals incorrect cube strides.
    table = bytes(ch for b in range(17) for g in range(17) for r in range(17)
                  for ch in (round(b * 255 / 16), round((16 - g) * 255 / 16), round(r * 255 / 16)))
    h.write(DATA, table)
    h.write(OUT, b"abc")
    h.write(PIXEL, bytes(3))
    assert h.call_thumb(CODE, (DATA, len(table) - 1, PIXEL, OUT)).r0 == 0
    assert h.read(OUT, 3) == b"abc"
    for pixel in [(0, 0, 0), (255, 255, 255), (0, 255, 128), *permutations((3, 129, 242))]:
        h.write(PIXEL, bytes(pixel))
        assert h.call_thumb(CODE, (DATA, len(table), PIXEL, OUT)).r0 == 1
        expected = (pixel[2], 255 - pixel[1], pixel[0])
        assert all(abs(a - b) <= 1 for a, b in zip(h.read(OUT, 3), expected))

    # One bright upper corner in the first cell. Tetrahedral interpolation
    # gives its vertex a weight equal to the smallest of the three fractions.
    corner = bytearray(len(table))
    start = 3 * (1 + 17 + 17 * 17)
    corner[start:start + 3] = bytes([255, 255, 255])
    h.write(DATA, bytes(corner))
    for pixel in permutations((2, 6, 10)):
        h.write(PIXEL, bytes(pixel))
        assert h.call_thumb(CODE, (DATA, len(table), PIXEL, OUT)).r0 == 1
        assert h.read(OUT, 3) == bytes([32, 32, 32])
