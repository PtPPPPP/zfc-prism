# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Validator and builder for 1,024-byte Direct-ISP .YF4 Cloud Color (NP3) files.

Matches Z30 host/photo_lut.py binary layout so Z fc C 1.81 reads the exact same
ZYF4 + MP01 (+0x60) + HS01 (+0xF0) + RG01 (+0x200) + optional YS01 (+0x390) blocks.
"""
from __future__ import annotations

import struct

YF4_HEADER_BYTES = 512
YF4_MAGIC = 0x3446595A  # 'ZYF4'
MIPU_BLOCK_OFFSET = 0x60
MIPU_BLOCK_BYTES = 144
MIPU_MAGIC = 0x3130504D  # 'MP01'
MIPU_FLAG_VALID = 1
MIPU_FLAG_BW = 2
MIPU_FLAG_DIRECT_ISP = 4
MIPU_FLAG_RGB65 = 8

HSL_BLOCK_OFFSET = MIPU_BLOCK_OFFSET + MIPU_BLOCK_BYTES  # 0xF0
HSL_SECTORS = 32
HSL_BLOCK_BYTES = 8 + HSL_SECTORS * 8  # 264
HSL_MAGIC = 0x31305348  # 'HS01'
HSL_FLAG_VALID = 1

MIPU_TOTAL_BYTES = MIPU_BLOCK_BYTES + HSL_BLOCK_BYTES  # 408
RGB65_MAGIC = 0x31304752  # 'RG01'
RGB65_FLAG_VALID = 1
RGB65_POINTS = 65
RGB65_BLOCK_BYTES = 8 + 3 * RGB65_POINTS * 2 + 2  # 400
RGB65_FILE_BYTES = YF4_HEADER_BYTES + 512  # 1024

YS01_MAGIC = 0x31305359  # 'YS01'
YS01_FLAG_VALID = 1
YS01_BLOCK_BYTES = 8 + 3 * 5 * 2 + 2  # 40
YS01_FILE_OFFSET = YF4_HEADER_BYTES + RGB65_BLOCK_BYTES  # 0x390
RGB65_EXT_BYTES = RGB65_BLOCK_BYTES + YS01_BLOCK_BYTES  # 440
MIPU_EXT_TOTAL_BYTES = MIPU_TOTAL_BYTES + RGB65_EXT_BYTES  # 848


def pack_direct_isp_yf4(
    name: str,
    *,
    cmat_q10: tuple[int, ...] = (1024, 0, 0, 0, 1024, 0, 0, 0, 1024),
    tone17_q12: tuple[tuple[int, ...], ...] | None = None,
    y2c_q10: tuple[int, ...] = (1024, 1024, 1024, 1024, 1024),
    rgb65: tuple[tuple[int, ...], ...] | None = None,
    hsl_sectors: tuple[tuple[int, int, int, int], ...] | None = None,
    bw: bool = False,
) -> bytes:
    """Build a valid 1,024-byte Direct-ISP .YF4 blob for A:\\ZFC\\NP3\\B01..16.YF4."""
    if len(cmat_q10) != 9:
        raise ValueError("cmat_q10 must have 9 int16 entries")
    if len(y2c_q10) != 5:
        raise ValueError("y2c_q10 must have 5 uint16 anchors")
    if tone17_q12 is None:
        lin17 = tuple((i * 4096) // 16 for i in range(17))
        tone17_q12 = (lin17, lin17, lin17)
    if rgb65 is None:
        lin65 = tuple(min(4095, (i * 4095 + 32) // 64) for i in range(RGB65_POINTS))
        rgb65 = (lin65, lin65, lin65)
    if hsl_sectors is None:
        hsl_sectors = tuple((256, 0, 0, 0) for _ in range(HSL_SECTORS))

    buf = bytearray(RGB65_FILE_BYTES)
    # ZYF4 header (minimal compatible fields + ASCII title at +48..+79)
    struct.pack_into("<III", buf, 0, YF4_MAGIC, 1, RGB65_FILE_BYTES)
    raw_name = name.encode("ascii", "replace")[:31]
    buf[48 : 48 + len(raw_name)] = raw_name

    # MP01 (144 B at +0x60)
    flags = MIPU_FLAG_VALID | MIPU_FLAG_DIRECT_ISP | MIPU_FLAG_RGB65 | (MIPU_FLAG_BW if bw else 0)
    struct.pack_into("<II", buf, MIPU_BLOCK_OFFSET, MIPU_MAGIC, flags)
    struct.pack_into("<9h", buf, MIPU_BLOCK_OFFSET + 8, *cmat_q10)
    for ch in range(3):
        struct.pack_into("<17H", buf, MIPU_BLOCK_OFFSET + 28 + ch * 34, *tone17_q12[ch])
    struct.pack_into("<5H", buf, MIPU_BLOCK_OFFSET + 130, *y2c_q10)

    # HS01 (264 B at +0xF0)
    struct.pack_into("<II", buf, HSL_BLOCK_OFFSET, HSL_MAGIC, HSL_FLAG_VALID)
    for k in range(HSL_SECTORS):
        a, b, e, f = hsl_sectors[k]
        struct.pack_into("<4h", buf, HSL_BLOCK_OFFSET + 8 + k * 8, a, b, e, f)

    # RG01 (400 B at +0x200)
    struct.pack_into("<II", buf, YF4_HEADER_BYTES, RGB65_MAGIC, RGB65_FLAG_VALID)
    for ch in range(3):
        struct.pack_into("<65H", buf, YF4_HEADER_BYTES + 8 + ch * 130, *rgb65[ch])
    return bytes(buf)


def parse_direct_isp_yf4(blob: bytes) -> dict:
    """Validate and inspect a 1,024-byte Direct-ISP .YF4 file."""
    if len(blob) < RGB65_FILE_BYTES:
        raise ValueError(f"Direct-ISP .YF4 must be >= {RGB65_FILE_BYTES} bytes, got {len(blob)}")
    magic = struct.unpack_from("<I", blob, 0)[0]
    if magic != YF4_MAGIC:
        raise ValueError(f"Bad ZYF4 magic: {magic:#x}")
    mp_magic, mp_flags = struct.unpack_from("<II", blob, MIPU_BLOCK_OFFSET)
    if mp_magic != MIPU_MAGIC or not (mp_flags & MIPU_FLAG_DIRECT_ISP):
        raise ValueError(f"Missing MP01 Direct-ISP flag: magic={mp_magic:#x} flags={mp_flags:#x}")
    hs_magic, hs_flags = struct.unpack_from("<II", blob, HSL_BLOCK_OFFSET)
    rg_magic, rg_flags = struct.unpack_from("<II", blob, YF4_HEADER_BYTES)
    ys_magic, ys_flags = struct.unpack_from("<II", blob, YS01_FILE_OFFSET)
    name = blob[48:80].split(b"\0", 1)[0].decode("ascii", "replace")
    return {
        "name": name,
        "flags": mp_flags,
        "bw": bool(mp_flags & MIPU_FLAG_BW),
        "has_hs01": hs_magic == HSL_MAGIC and bool(hs_flags & HSL_FLAG_VALID),
        "has_rg01": rg_magic == RGB65_MAGIC and bool(rg_flags & RGB65_FLAG_VALID),
        "has_ys01": ys_magic == YS01_MAGIC and bool(ys_flags & YS01_FLAG_VALID),
        "cmat_q10": struct.unpack_from("<9h", blob, MIPU_BLOCK_OFFSET + 8),
        "y2c_q10": struct.unpack_from("<5H", blob, MIPU_BLOCK_OFFSET + 130),
    }
