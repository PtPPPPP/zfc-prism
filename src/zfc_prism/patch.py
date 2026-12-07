"""Checked equal-length patching + aligned code-cave append with strict CRC/hash gates."""

from __future__ import annotations

from dataclasses import dataclass

from .platform.zfc_181 import BASE, DEFAULT_MAX_CAPACITY, crc16_ccitt, sha256


@dataclass(frozen=True)
class Edit:
    offset: int
    expected: bytes
    replacement: bytes
    name: str
    is_code: bool = False
    thumb: bool = True


def apply_patch(
    source: bytes,
    edits: list[Edit],
    append: bytes = b"",
    *,
    expected_sha256: str | None,
    base: int = BASE,
    capacity: int = DEFAULT_MAX_CAPACITY,
    expected_output_sha256: str | None = None,
) -> tuple[bytes, dict]:
    """Apply verified non-overlapping edits and optional 4B-aligned append, recomputing CRC-16."""
    source = bytes(source)
    append = bytes(append)
    if expected_sha256 is not None and sha256(source) != expected_sha256:
        raise ValueError("Source EG SHA-256 mismatch")
    if len(source) < 4 or crc16_ccitt(source) != 0:
        raise ValueError("Source EG CRC-16 mismatch")

    payload_end = len(source) - 2
    if append and (payload_end % 4 != 0 or len(append) % 4 != 0):
        raise ValueError("Appended region start and length must be 4-byte aligned")
    if payload_end + len(append) + 2 > capacity:
        raise ValueError(
            f"Patched EG size {payload_end + len(append) + 2} exceeds safety capacity {capacity}"
        )

    ordered = sorted(edits, key=lambda e: e.offset)
    cursor = 0
    for edit in ordered:
        if not edit.expected or len(edit.expected) != len(edit.replacement):
            raise ValueError(f"Edit '{edit.name}' must be non-empty and equal-length")
        if edit.offset < cursor or edit.offset + len(edit.expected) > payload_end:
            raise ValueError(f"Edit '{edit.name}' overlaps previous edit or crosses payload end")
        actual = source[edit.offset : edit.offset + len(edit.expected)]
        if actual != edit.expected:
            raise ValueError(
                f"Expected bytes mismatch for '{edit.name}' at {edit.offset:#x}: "
                f"got {actual.hex()}, expected {edit.expected.hex()}"
            )
        cursor = edit.offset + len(edit.expected)

    output = bytearray(source[:-2] + append)
    for edit in ordered:
        output[edit.offset : edit.offset + len(edit.expected)] = edit.replacement
    output.extend(crc16_ccitt(bytes(output)).to_bytes(2, "big"))
    out_bytes = bytes(output)

    if crc16_ccitt(out_bytes) != 0:
        raise ValueError("Output EG CRC-16 residue is non-zero")
    out_hash = sha256(out_bytes)
    if expected_output_sha256 is not None and out_hash != expected_output_sha256:
        raise ValueError(
            f"Output SHA-256 mismatch: {out_hash} != {expected_output_sha256}"
        )

    report = {
        "source_sha256": sha256(source),
        "sha256": out_hash,
        "size": len(out_bytes),
        "crc_residue": 0,
        "append_address": hex(base + payload_end),
        "append_length": len(append),
        "offset_space": "decoded_eg_module",
        "edits": [
            {
                "name": e.name,
                "offset": hex(e.offset),
                "va": hex(base + e.offset),
                "size": len(e.expected),
                "is_code": e.is_code,
                "thumb": e.thumb,
                "expected_hex": e.expected.hex(),
                "replacement_hex": e.replacement.hex(),
            }
            for e in ordered
        ],
    }
    return out_bytes, report
