"""Offline tests for WLCP v2 SD-card container and 64 KiB relocation discovery."""

from __future__ import annotations

import struct

import pytest

from zfc_prism.assembly import assemble, constant
from zfc_prism.wlcp import (
    ABS32,
    CHECK_BASES,
    LINK_BASE,
    MOVT,
    CardEdit,
    CardPatch,
    find_relocs,
    pack_wlcp,
    relocate,
    unpack_wlcp,
)


def test_find_relocs_abs32_and_movt_roundtrip() -> None:
    def build_tail(base: int) -> bytes:
        # Function uses MOVW/MOVT to reference (base + 0x20) and embeds an ABS32 pointer in literal pool
        target = base + 0x20
        code = assemble(constant("r0", target) + "bx lr;", base)
        while len(code) % 4 != 0:
            code += b"\x00\xbf"
        code += struct.pack("<I", target)
        return code

    t0 = build_tail(LINK_BASE)
    t1 = build_tail(CHECK_BASES[0])
    t2 = build_tail(CHECK_BASES[1])

    r1 = find_relocs(t0, t1, CHECK_BASES[0] - LINK_BASE)
    r2 = find_relocs(t0, t2, CHECK_BASES[1] - LINK_BASE)
    assert r1 == r2
    assert {kind for _, kind in r1} == {MOVT, ABS32}

    moved = relocate(t0, r1, CHECK_BASES[0] - LINK_BASE)
    assert moved == t1


def test_wlcp_pack_unpack_and_tamper_gates() -> None:
    tail = b"\x01\x02\x03\x04\x05\x06\x07\x08"
    patch = CardPatch(
        resident_id=0xCAFEBABE,
        tail=tail,
        relocs=[(4, ABS32)],
        edits=[
            CardEdit(
                address=0x101765DA,
                expected=b"\x9d\xb1\x03\x2c",
                replacement=b"\x00\xbf\x03\x2c",
                relocs=[],
                name="zebra_a",
            )
        ],
        init=[0],
        extra=[(99, 0, b"\x11\x22\x33\x44")],  # optional unknown section
    )

    blob = pack_wlcp(patch)
    parsed = unpack_wlcp(blob, expected_resident_id=0xCAFEBABE)
    assert parsed.resident_id == 0xCAFEBABE
    assert parsed.tail == tail
    assert parsed.relocs == [(4, ABS32)]
    assert len(parsed.edits) == 1
    assert parsed.edits[0].address == 0x101765DA
    assert parsed.init == [0]
    assert len(parsed.extra) == 1

    # Wrong resident_id rejected
    with pytest.raises(ValueError, match="Resident ID mismatch"):
        unpack_wlcp(blob, expected_resident_id=0x12345678)

    # Corrupted CRC32 rejected
    bad_crc = bytearray(blob)
    bad_crc[-1] ^= 0x01
    with pytest.raises(ValueError, match="CRC32 mismatch"):
        unpack_wlcp(bytes(bad_crc))

    # Unknown REQUIRED section rejected (status 13 equivalent)
    patch_req = CardPatch(
        resident_id=0xCAFEBABE,
        tail=tail,
        relocs=[],
        edits=[],
        init=[],
        extra=[(99, 1, b"\x11\x22\x33\x44")],
    )
    with pytest.raises(ValueError, match="Unknown REQUIRED section"):
        unpack_wlcp(pack_wlcp(patch_req))
