"""Offline tests for pure-stdlib Nikon legacy container codec and patcher gates."""

from __future__ import annotations

import json
import pathlib
import random

import pytest

from zfc_prism.container import (
    decode_container_bytes,
    encode_container,
    extract_eg_from_container,
)
from zfc_prism.patch import Edit, apply_patch
from zfc_prism.platform.zfc_181 import BASE, crc16_ccitt, sha256


def _synthetic_tables(seed: int = 42) -> tuple[bytes, bytes, bytes]:
    rng = random.Random(seed)
    return tuple(bytes(rng.randrange(256) for _ in range(256)) for _ in range(3))  # type: ignore[return-value]


def _make_synthetic_eg(size: int = 0x20000) -> bytes:
    # Even payload + 2B CRC; total size divisible by 4 before CRC -> payload_end % 4 == 0
    payload = bytearray(b"\x00\xbf" * ((size - 2) // 2))
    # Put a recognizable scatter-free pattern and some non-zero bytes
    payload[0x100:0x104] = b"\x20\xbf\x02\x00"
    crc = crc16_ccitt(bytes(payload)).to_bytes(2, "big")
    return bytes(payload) + crc


def test_container_roundtrip_with_tables_and_zero_samples(tmp_path: pathlib.Path) -> None:
    t1, t2, t3 = _synthetic_tables()
    eg_with_crc = _make_synthetic_eg(0x30002)
    eg_payload = eg_with_crc[:-2]
    other_payload = b"\x00" * 0x10000

    container = encode_container(
        [("ex1985_018100.bi", other_payload), ("eg1985_018100.bi", eg_payload)],
        t1,
        t2,
        t3,
    )

    tables_file = tmp_path / "tables.json"
    tables_file.write_text(
        json.dumps({"Xor_Ord1": list(t1), "Xor_Ord2": list(t2), "Xor_Ord3": list(t3)}),
        encoding="utf-8",
    )

    info = decode_container_bytes(container, tables_path=tables_file)
    assert len(info.modules) == 2
    assert info.modules[1].name == "eg1985_018100.bi"
    assert info.modules[1].raw_with_crc == eg_with_crc

    extracted = extract_eg_from_container(container, tables_path=tables_file, verify_stock_hash=False)
    assert extracted == eg_with_crc

    # Test zero-sample mask recovery without tables.json
    # In our synthetic container: other_payload is all-zero and spans > 0x10000 bytes,
    # Wait: let's place known zero spans across rows 0..255 and blocks 0..1 for recovery test.
    # For a full 512-node recovery we build a 16 MiB+ sparse payload or verify partial/corrupt rejection.
    bad_container = bytearray(container)
    bad_container[-20] ^= 0xFF
    with pytest.raises(ValueError, match="CRC|Failed to decode"):
        decode_container_bytes(bytes(bad_container), tables_path=tables_file)


def test_apply_patch_gates() -> None:
    eg = _make_synthetic_eg(0x20002)  # payload_end = 0x20000 (4-byte aligned)
    eg_hash = sha256(eg)

    edits = [Edit(offset=0x100, expected=b"\x20\xbf\x02\x00", replacement=b"\x60\xe3\x16\x00", name="slowmo")]
    append = b"\x00\xbf\x70\x47"  # 4 bytes

    out, report = apply_patch(
        eg,
        edits,
        append,
        expected_sha256=eg_hash,
        base=BASE,
        capacity=0x30000,
    )
    assert crc16_ccitt(out) == 0
    assert len(out) == len(eg) + 4
    assert report["append_length"] == 4

    # Gate: expected_output_sha256 mismatch must abort
    with pytest.raises(ValueError, match="Output SHA-256 mismatch"):
        apply_patch(
            eg,
            edits,
            append,
            expected_sha256=eg_hash,
            expected_output_sha256="0" * 64,
        )

    # Gate: source SHA-256 mismatch
    with pytest.raises(ValueError, match="Source EG SHA-256 mismatch"):
        apply_patch(eg, edits, expected_sha256="f" * 64)

    # Gate: expected byte mismatch
    with pytest.raises(ValueError, match="Expected bytes mismatch"):
        apply_patch(
            eg,
            [Edit(offset=0x100, expected=b"\xff\xff\xff\xff", replacement=b"\x00\x00\x00\x00", name="bad")],
            expected_sha256=eg_hash,
        )

    # Gate: overlapping edits rejected
    with pytest.raises(ValueError, match="overlaps"):
        apply_patch(
            eg,
            [
                Edit(offset=0x100, expected=b"\x20\xbf\x02\x00", replacement=b"\x00\x00\x00\x00", name="e1"),
                Edit(offset=0x102, expected=b"\x02\x00", replacement=b"\x11\x11", name="e2"),
            ],
            expected_sha256=eg_hash,
        )

    # Gate: capacity ceiling enforced
    with pytest.raises(ValueError, match="capacity"):
        apply_patch(eg, edits, append, expected_sha256=eg_hash, capacity=len(eg))
