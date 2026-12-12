"""Platform constants and checked stock-image reader for Nikon Z fc C 1.81."""

from __future__ import annotations

import binascii
import hashlib
import struct
from dataclasses import dataclass

MODEL = "Nikon Z fc"
FIRMWARE = "C 1.81"
CONTAINER_NAME = "Z_fc_0181.bin"
CONTAINER_SIZE = 35_578_974
CONTAINER_SHA256 = "e4cd838a215c113659416983b31dbdba8896591caacf7309170d4cc3c60bd1b6"

EG_MODULE_PREFIX = "eg1985"
UPDATE_FILENAME = "EG198581.BIN"

BASE = 0x10020000
STOCK_EG_SIZE = 35_021_690
STOCK_EG_SHA256 = "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"

# Conservative offline ceiling until exact Z fc EG Flash Bank limit is verified via NOR/BootLoader.
DEFAULT_MAX_CAPACITY = 0x02600000  # ~38 MiB (39,845,888 B)

# Resident-loader placement. Disassembly confirms the real reset vector at 0x10020000
# (`b #0x1002bc88`) enables the L1 page table at 0x10030000, `0x10020270` copies it to RAM
# `0xC2A44000`, `0x10119af2(0/1)` copies `0x10000000..0x106FFFFF` to DRAM `0xCC400000..0xCCAFFFFF`,
# and `0x10119a38` preserves all lower 20 attribute bits (`XN=0`). Thus `0x1002D900..0x10030000`
# is 9,984 B of genuine zero linker padding right before the 16 KiB-aligned L1 page table
# (whereas `0x106FD1AC` sits inside a section 0x106 UI alpha-mask/bitmap table).
# Both hook branches stay well within +/-16 MiB (`0x100531BC` ~146 KiB; `0x104D047E` ~4.8 MiB).
RESIDENT_CAVE_BASE = 0x1002D900
RESIDENT_CAVE_END = 0x10030000
RESIDENT_CAVE_SIZE = RESIDENT_CAVE_END - RESIDENT_CAVE_BASE  # 9,984 B

SCATTER_DESCRIPTOR_OFFSET = 0x14000
EXPECTED_SCATTER_RAM_BASE = 0xC1800000


def sha256(data: bytes) -> str:
    """Return lowercase hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def crc16_ccitt(data: bytes) -> int:
    """Compute Nikon CRC-16/CCITT-FALSE (poly 0x1021, init 0, no reflection/xorout)."""
    return binascii.crc_hqx(data, 0)


@dataclass(frozen=True)
class ScatterInfo:
    source: int
    destination: int
    length: int
    entry: int


class StockImage:
    """Read-only accessor for a verified Nikon Z fc C 1.81 EG module (or test image)."""

    def __init__(self, data: bytes, *, strict: bool = True, base: int = BASE):
        self.data = bytes(data)
        self.base = base
        self.strict = strict
        if len(self.data) < 4 or crc16_ccitt(self.data) != 0:
            raise ValueError("Invalid EG module CRC-16 residue (expected 0x0000)")
        if strict:
            if len(self.data) != STOCK_EG_SIZE or sha256(self.data) != STOCK_EG_SHA256:
                raise ValueError(
                    "Requires the unmodified Z fc C 1.81 EG module "
                    f"(size={STOCK_EG_SIZE}, sha256={STOCK_EG_SHA256}), not the outer container"
                )
        self.scatter: ScatterInfo | None = self._try_read_scatter()

    def _try_read_scatter(self) -> ScatterInfo | None:
        if len(self.data) - 2 < SCATTER_DESCRIPTOR_OFFSET + 16:
            return None
        src, dst, length, entry = struct.unpack_from("<4I", self.data, SCATTER_DESCRIPTOR_OFFSET)
        if (
            dst == EXPECTED_SCATTER_RAM_BASE
            and 0 < length <= 0x01000000
            and self.base <= src
            and src + length <= self.base + len(self.data) - 2
        ):
            return ScatterInfo(source=src, destination=dst, length=length, entry=entry)
        return None

    def rom(self, address: int, size: int = 1) -> int:
        """Translate a ROM VA or initialized-scatter RAM VA into a ROM VA inside EG."""
        if size < 0:
            raise ValueError("Negative read size")
        sc = self.scatter
        if sc is not None and sc.destination <= address < sc.destination + sc.length:
            if address + size > sc.destination + sc.length:
                raise ValueError("Read crosses initialized-data scatter mapping")
            return sc.source + (address - sc.destination)
        if self.base <= address and address + size <= self.base + len(self.data) - 2:
            return address
        raise ValueError(f"Address {address:#x}+{size} is outside stock EG payload or scatter data")

    def read(self, address: int, size: int) -> bytes:
        offset = self.rom(address, size) - self.base
        if offset < 0 or offset + size > len(self.data) - 2:
            raise ValueError(f"Read offset {offset:#x}+{size} outside stock payload")
        return self.data[offset : offset + size]

    def words(self, address: int, count: int) -> tuple[int, ...]:
        if count < 0:
            raise ValueError("Negative word count")
        return struct.unpack("<" + "I" * count, self.read(address, count * 4))
