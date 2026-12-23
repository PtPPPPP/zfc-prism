# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Z fc Prism contributors
"""Static Nikon Z fc C 1.81 HANS_FONT=2 character coverage validator.

Parses the stock ``hif\\x01\\x00\\x02\\x06\\x00`` font table at VA ``0x107D4788``
(EG payload offset ``0x7B4788``) so missing CJK glyphs are caught at build/test
time rather than after booting QEMU or flashing the SD card.
"""
from __future__ import annotations

from pathlib import Path
import struct

from .zfc_181 import BASE, STOCK_EG_SIZE

HANS_FONT_VA = 0x107D4788
HANS_FONT_SIG = b"hif\x01\x00\x02\x06\x00"
HANS_EXPECTED_COUNT = 849

_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_EG_PATHS = (
    _ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi",
    _ROOT / "outputs/resident/EG198581.BIN",
)
_CACHE: frozenset[int] | None = None


def _load_default_eg() -> bytes:
    for path in _DEFAULT_EG_PATHS:
        if path.exists():
            data = path.read_bytes()
            if len(data) == STOCK_EG_SIZE:
                return data
    container = _ROOT / "inputs/Z_fc_0181.bin"
    if container.exists():
        from ..container import extract_eg_payload  # type: ignore
        return extract_eg_payload(container.read_bytes())
    raise FileNotFoundError(
        "Stock Z fc C 1.81 EG image not found; checked "
        + ", ".join(str(p) for p in (*_DEFAULT_EG_PATHS, container))
    )


def hans_codepoints(eg_bytes: bytes | None = None) -> frozenset[int]:
    """Return the set of Unicode codepoints present in Z fc C 1.81 HANS_FONT=2."""
    global _CACHE
    if eg_bytes is None and _CACHE is not None:
        return _CACHE
    data = _load_default_eg() if eg_bytes is None else eg_bytes
    off = HANS_FONT_VA - BASE
    if data[off : off + len(HANS_FONT_SIG)] != HANS_FONT_SIG:
        raise ValueError(f"Unexpected HANS_FONT header at {HANS_FONT_VA:#x}")
    _sections, sec_size = struct.unpack_from("<HI", data, off + 0x40)
    map_off = off + 0x40 + sec_size
    (count,) = struct.unpack_from("<H", data, map_off)
    cps: set[int] = set()
    for i in range(count):
        first, _glyph_idx, run = struct.unpack_from("<3H", data, map_off + 2 + i * 6)
        if first != 0:
            cps.update(range(first, first + run))
    result = frozenset(cps)
    if len(result) != HANS_EXPECTED_COUNT:
        raise ValueError(f"Expected {HANS_EXPECTED_COUNT} HANS_FONT glyphs, got {len(result)}")
    if eg_bytes is None:
        _CACHE = result
    return result


def missing_hans_glyphs(text: str, cps: frozenset[int] | None = None) -> str:
    """Return unique characters in ``text`` missing from Z fc C 1.81 HANS_FONT=2."""
    table = hans_codepoints() if cps is None else cps
    seen: list[str] = []
    for ch in text:
        if ord(ch) < 0x80:
            continue
        if ord(ch) not in table and ch not in seen:
            seen.append(ch)
    return "".join(seen)
