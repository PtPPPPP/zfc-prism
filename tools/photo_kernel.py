"""Build the relocatable Thumb photo kernel for offline card verification."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build_kernel(work):
    # Link at two bases. Identical text and a fixed entry offset are required for SD relocation.
    images = []
    for base in (0x10000, 0x20000):
        elf, raw = work / f"kernel-{base:x}.elf", work / f"kernel-{base:x}.bin"
        subprocess.run(["arm-none-eabi-gcc", "-mcpu=cortex-a9", "-mthumb", "-O2", "-ffreestanding",
                        "-fno-jump-tables", "-ffunction-sections", "-nostdlib", "-Wall", "-Wextra", "-Werror",
                        f"-Wl,--gc-sections,--build-id=none,-Ttext={base:#x},-e,apply_lut17_nv16_full601",
                        ROOT / "src/media/samples.c", ROOT / "src/media/photo_lut.c", "-o", elf], check=True)
        symbols = subprocess.check_output(["arm-none-eabi-nm", elf], text=True)
        entry = next(int(row.split()[0], 16) for row in symbols.splitlines() if row.endswith(" T apply_lut17_nv16_full601"))
        subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, raw], check=True)
        images.append((raw.read_bytes(), entry-base))
    assert images[0] == images[1]
    return images[0]
