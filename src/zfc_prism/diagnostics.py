"""Read-only analysis of a Z fc NOR dump and its companion diagnostic log."""

from __future__ import annotations

import hashlib
import re
import struct
import zlib

NOR_BOOT_BASE = 0x10000000
NOR_BOOT_SIZE = 0x20000


def inspect_vector_header(data: bytes) -> dict:
    """Check the little-endian exception vector layout observed in the C 1.81 dump."""
    # Seven ARM literal loads point to adjacent words at offsets 0x20..0x38.
    # The last vector returns directly. No load address is assumed for the ROM.
    if len(data) < 0x3c:
        raise ValueError("Truncated NOR vector header")
    words = struct.unpack_from("<8I", data)
    if words != (0xe59ff018,) * 7 + (0xe25ef004,):
        return {"matches_layout": False, "target_offsets": []}
    targets = struct.unpack_from("<7I", data, 0x20)
    return {
        "matches_layout": True,
        "target_offsets": [hex(target) for target in targets],
        "aligned_in_dump": all(target % 4 == 0 and target + 4 <= len(data)
                               for target in targets),
    }


def parse_diag_text(diag_text: str) -> dict[str, int]:
    """Parse KEY=HEX lines emitted by DIAG.TXT into integer values."""
    out: dict[str, int] = {}
    for number, line in enumerate(diag_text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        match = re.fullmatch(r"([A-Za-z_][A-Za-z_0-9]*)\s*=\s*([0-9a-fA-F]+)", line)
        if not match:
            raise ValueError(f"Invalid DIAG.TXT entry at line {number}")
        key, value = match.groups()
        if key in out:
            raise ValueError(f"Duplicate DIAG.TXT field {key} at line {number}")
        out[key] = int(value, 16)
    return out


def analyze_nor_boot(nor_bytes: bytes, diag_text: str | None = None) -> dict:
    """Inspect a 128 KiB NORBOOT.BIN dump (and optional DIAG.TXT) for SAPP recovery analysis."""
    if len(nor_bytes) != NOR_BOOT_SIZE:
        raise ValueError(f"Expected {NOR_BOOT_SIZE} bytes for NORBOOT.BIN, got {len(nor_bytes)}")

    is_all_ff = nor_bytes == b"\xff" * NOR_BOOT_SIZE
    is_all_zero = nor_bytes == b"\x00" * NOR_BOOT_SIZE
    vectors = [hex(w) for w in struct.unpack_from("<8I", nor_bytes, 0)]

    markers = ("DSC", "BOOT", "SAPP", ".BIN", "NOR", "ERR", "SD")
    strings: list[dict[str, str]] = []
    for m in re.finditer(rb"[ -~]{4,}", nor_bytes):
        s = m.group(0).decode("ascii", "replace")
        up = s.upper()
        if any(tok in up for tok in markers):
            strings.append({"va": hex(NOR_BOOT_BASE + m.start()), "text": s})

    gpio_literals: list[dict[str, str]] = []
    seen_gpio: set[tuple[int, int]] = set()
    for off in range(0, len(nor_bytes) - 3, 4):
        w = struct.unpack_from("<I", nor_bytes, off)[0]
        if 0x04280000 <= w <= 0x0428FFFF:
            key = (off, w)
            if key not in seen_gpio:
                seen_gpio.add(key)
                gpio_literals.append({"va": hex(NOR_BOOT_BASE + off), "mmio": hex(w)})

    sapp_hits: list[str] = []
    pos = 0
    while True:
        idx = nor_bytes.find(b"SAPP", pos)
        if idx < 0:
            break
        sapp_hits.append(hex(NOR_BOOT_BASE + idx))
        pos = idx + 1

    report: dict = {
        "size": len(nor_bytes),
        "sha256": hashlib.sha256(nor_bytes).hexdigest(),
        "crc32": hex(zlib.crc32(nor_bytes) & 0xFFFFFFFF),
        "is_blank": is_all_ff or is_all_zero,
        "vectors": vectors,
        "vector_header": inspect_vector_header(nor_bytes),
        "has_dsc_bootloader_banner": any(
            item["text"].startswith("*** DSC BootLoader <Ver.") for item in strings
        ),
        "sapp_marker_vas": sapp_hits,
        "gpio_mmio_literals": gpio_literals[:64],
        "has_gpio_0428201c": any(int(item["mmio"], 16) == 0x0428201C for item in gpio_literals),
        "strings": strings[:80],
    }

    if diag_text is not None:
        parsed = parse_diag_text(diag_text)
        errors = []
        for key in ("IMU", "IMU_WORD", "CPU", "BL0", "BL1", "DUMP"):
            if key not in parsed:
                errors.append(f"Missing DIAG.TXT field {key}")
        first_word, second_word = struct.unpack_from("<II", nor_bytes)
        expected = {"DUMP": len(nor_bytes), "BL0": first_word, "BL1": second_word}
        if "IMU_WORD" in parsed:
            expected["IMU"] = parsed["IMU_WORD"] & 0xff
        for key, value in expected.items():
            if key in parsed and parsed[key] != value:
                errors.append(f"{key}: logged {parsed[key]:#x}, expected {value:#x}")
        imu_sel = parsed.get("IMU")
        if imu_sel == 1:
            imu_desc = "ICM-42605 selector (6-axis IMU configuration)"
        elif imu_sel == 0:
            imu_desc = "3-axis accelerometer @ 0x1D (no gyroscope)"
        else:
            imu_desc = f"Unknown IMU selector value: {imu_sel!r}"
        report["diag"] = {
            "consistent": not errors,
            "errors": errors,
            "raw": {k: hex(v) for k, v in parsed.items()},
            "imu_selector": imu_sel,
            "imu_description": imu_desc,
            "dump_bytes": parsed.get("DUMP"),
            "cpu_count": parsed.get("CPU"),
        }
    return report
