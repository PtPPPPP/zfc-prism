"""WLCP v2 SD-card patch container format & 64 KiB relocation engine.

Compatible with Wonder Lantern Z30 card-loader v2 protocol:
- 24-byte header: <4sIIIII (magic='WLCP', format=2, resident_id, link_base, body_bytes, body_crc32)
- 4-byte aligned sections: TAIL (1), RELOCS (2), EDITS (3), INIT (4), REQUIRED flag = 1
- Relocations: high 4 bits kind (0=ABS32, 1=MOVT), low 28 bits offset.
"""

from __future__ import annotations

import binascii
import struct
from dataclasses import dataclass, field

MAGIC = b"WLCP"
FORMAT = 2
LINK_BASE = 0x20000000
CHECK_BASES = (0x31230000, 0x42460000)  # 64 KiB aligned, differing in both MOVT nibbles
ALIGN = 0x10000

SEC_TAIL = 1
SEC_RELOCS = 2
SEC_EDITS = 3
SEC_INIT = 4
SECTIONS = (SEC_TAIL, SEC_RELOCS, SEC_EDITS, SEC_INIT)
REQUIRED = 1

ABS32 = 0
MOVT = 1

HEADER = struct.Struct("<4sIIIII")
SECTION = struct.Struct("<HHI")


@dataclass
class CardEdit:
    address: int
    expected: bytes
    replacement: bytes
    relocs: list[tuple[int, int]] = field(default_factory=list)
    name: str = ""


@dataclass
class CardPatch:
    resident_id: int
    tail: bytes
    relocs: list[tuple[int, int]]
    edits: list[CardEdit] = field(default_factory=list)
    init: list[int] = field(default_factory=list)
    link_base: int = LINK_BASE
    extra: list[tuple[int, int, bytes]] = field(default_factory=list)


def _movt_imm(h1: int, h2: int) -> int:
    return ((h1 & 0xF) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 0x7) << 8) | (h2 & 0xFF)


def _set_movt_imm(h1: int, h2: int, imm: int) -> tuple[int, int]:
    h1 = (h1 & ~0x040F) | ((imm >> 12) & 0xF) | (((imm >> 11) & 1) << 10)
    h2 = (h2 & ~0x70FF) | (((imm >> 8) & 0x7) << 12) | (imm & 0xFF)
    return h1, h2


def is_movt(h1: int) -> bool:
    return (h1 & 0xFBF0) == 0xF2C0


def relocate(data: bytes, relocs: list[tuple[int, int]], delta: int) -> bytes:
    """Relocate `data` by `delta` bytes (must be a multiple of 64 KiB)."""
    if delta % ALIGN != 0:
        raise ValueError("Relocation delta must be a multiple of 64 KiB")
    out = bytearray(data)
    for offset, kind in relocs:
        if offset % 2 != 0 or offset < 0 or offset + 4 > len(out):
            raise ValueError(f"Invalid relocation offset {offset:#x}")
        if kind == ABS32:
            (word,) = struct.unpack_from("<I", out, offset)
            struct.pack_into("<I", out, offset, (word + delta) & 0xFFFFFFFF)
        elif kind == MOVT:
            h1, h2 = struct.unpack_from("<HH", out, offset)
            new_imm = (_movt_imm(h1, h2) + (delta >> 16)) & 0xFFFF
            struct.pack_into("<HH", out, offset, *_set_movt_imm(h1, h2, new_imm))
        else:
            raise ValueError(f"Unknown relocation kind: {kind}")
    return bytes(out)


def find_relocs(a: bytes, b: bytes, delta: int, *, where: str = "tail") -> list[tuple[int, int]]:
    """Infer all ABS32 and MOVT relocations by comparing two assemblies linked `delta` apart."""
    if len(a) != len(b):
        raise ValueError(f"{where}: linked sizes differ ({len(a)} != {len(b)})")
    if delta % ALIGN != 0:
        raise ValueError("Comparison delta must be a multiple of 64 KiB")
    relocs: list[tuple[int, int]] = []
    i = 0
    while i < len(a):
        if a[i] == b[i]:
            i += 1
            continue
        matched = False
        for k in (i & ~1, (i & ~1) - 2):
            if k < 0 or k + 4 > len(a) or a[k:i] != b[k:i]:
                continue
            if relocate(a[k : k + 4], [(0, ABS32)], delta) == b[k : k + 4]:
                relocs.append((k, ABS32))
                i = k + 4
                matched = True
                break
            h1, _ = struct.unpack_from("<HH", a, k)
            if is_movt(h1) and relocate(a[k : k + 4], [(0, MOVT)], delta) == b[k : k + 4]:
                relocs.append((k, MOVT))
                i = k + 4
                matched = True
                break
        if not matched:
            raise ValueError(f"{where}+{i:#x}: address dependence is neither ABS32 nor MOVT")
    return relocs


def _encode_reloc_words(relocs: list[tuple[int, int]], limit: int) -> bytes:
    words: list[int] = []
    for off, kind in relocs:
        if kind not in (ABS32, MOVT) or off % 2 != 0 or off < 0 or off + 4 > limit:
            raise ValueError(f"Invalid relocation ({off:#x}, {kind}) for limit {limit:#x}")
        words.append(((kind & 0xF) << 28) | (off & 0x0FFFFFFF))
    return struct.pack(f"<{len(words)}I", *words) if words else b""


def _decode_reloc_words(payload: bytes, limit: int) -> list[tuple[int, int]]:
    if len(payload) % 4 != 0:
        raise ValueError("Relocation table length not 4-byte aligned")
    out: list[tuple[int, int]] = []
    for (word,) in struct.iter_unpack("<I", payload):
        kind = (word >> 28) & 0xF
        off = word & 0x0FFFFFFF
        if kind not in (ABS32, MOVT) or off % 2 != 0 or off + 4 > limit:
            raise ValueError(f"Corrupt relocation entry {word:#010x} (limit={limit:#x})")
        out.append((off, kind))
    return out


def _pad4(data: bytes) -> bytes:
    return data + bytes((-len(data)) % 4)


def pack_wlcp(patch: CardPatch) -> bytes:
    """Serialize a CardPatch into a WLCP v2 binary blob."""
    if patch.link_base % ALIGN != 0:
        raise ValueError("link_base must be 64 KiB aligned")
    tail_padded = _pad4(patch.tail)
    sections: list[tuple[int, int, bytes]] = [
        (SEC_TAIL, REQUIRED, tail_padded),
        (SEC_RELOCS, REQUIRED, _encode_reloc_words(patch.relocs, len(tail_padded))),
    ]

    edits_buf = bytearray(struct.pack("<I", len(patch.edits)))
    for e in patch.edits:
        if not e.expected or len(e.expected) != len(e.replacement):
            raise ValueError(f"Edit '{e.name}' length mismatch")
        rel_bytes = _encode_reloc_words(e.relocs, len(e.replacement))
        edits_buf.extend(struct.pack("<III", e.address, len(e.expected), len(e.relocs)))
        edits_buf.extend(e.expected)
        edits_buf.extend(e.replacement)
        edits_buf.extend(rel_bytes)
    sections.append((SEC_EDITS, REQUIRED, _pad4(bytes(edits_buf))))

    if patch.init:
        for off in patch.init:
            if off < 0 or off >= len(tail_padded) or off % 2 != 0:
                raise ValueError(f"Invalid init offset {off:#x}")
        sections.append((SEC_INIT, REQUIRED, struct.pack(f"<{len(patch.init)}I", *patch.init)))

    sections.extend(patch.extra)

    body = bytearray()
    for sec_type, flags, payload in sections:
        if len(payload) % 4 != 0:
            raise ValueError(f"Section {sec_type} payload must be 4-byte aligned")
        body.extend(SECTION.pack(sec_type, flags, len(payload)))
        body.extend(payload)

    body_bytes = bytes(body)
    crc = binascii.crc32(body_bytes) & 0xFFFFFFFF
    header = HEADER.pack(MAGIC, FORMAT, patch.resident_id, patch.link_base, len(body_bytes), crc)
    return header + body_bytes


def unpack_wlcp(blob: bytes, *, expected_resident_id: int | None = None) -> CardPatch:
    """Parse and validate a WLCP v2 binary blob."""
    if len(blob) < HEADER.size:
        raise ValueError("WLCP file smaller than 24-byte header")
    magic, fmt, resident_id, link_base, body_len, stored_crc = HEADER.unpack_from(blob, 0)
    if magic != MAGIC:
        raise ValueError(f"Bad magic: {magic!r}")
    if fmt != FORMAT:
        raise ValueError(f"Unsupported WLCP format version: {fmt}")
    if expected_resident_id is not None and resident_id != expected_resident_id:
        raise ValueError(f"Resident ID mismatch: {resident_id:#x} != {expected_resident_id:#x}")
    if link_base % ALIGN != 0:
        raise ValueError(f"Unaligned link_base: {link_base:#x}")
    if len(blob) != HEADER.size + body_len:
        raise ValueError(f"Body size mismatch: actual={len(blob) - HEADER.size}, header={body_len}")

    body = blob[HEADER.size :]
    if (binascii.crc32(body) & 0xFFFFFFFF) != stored_crc:
        raise ValueError("WLCP body CRC32 mismatch")

    pos = 0
    tail = b""
    relocs: list[tuple[int, int]] = []
    edits: list[CardEdit] = []
    init: list[int] = []
    extra: list[tuple[int, int, bytes]] = []
    first = True

    while pos < len(body):
        if pos + SECTION.size > len(body):
            raise ValueError("Truncated WLCP section header")
        sec_type, flags, sec_len = SECTION.unpack_from(body, pos)
        pos += SECTION.size
        if sec_len % 4 != 0 or pos + sec_len > len(body):
            raise ValueError(f"Bad section length {sec_len} at {pos:#x}")
        payload = body[pos : pos + sec_len]
        pos += sec_len

        if first:
            if sec_type != SEC_TAIL:
                raise ValueError("First section in WLCP v2 must be TAIL (type 1)")
            tail = payload
            first = False
            continue

        if sec_type == SEC_TAIL:
            raise ValueError("Duplicate TAIL section")
        elif sec_type == SEC_RELOCS:
            relocs = _decode_reloc_words(payload, len(tail))
        elif sec_type == SEC_EDITS:
            if len(payload) < 4:
                raise ValueError("EDITS section too short")
            (count,) = struct.unpack_from("<I", payload, 0)
            epos = 4
            for idx in range(count):
                if epos + 12 > len(payload):
                    raise ValueError(f"Truncated edit #{idx}")
                addr, elen, rcount = struct.unpack_from("<III", payload, epos)
                epos += 12
                need = elen * 2 + rcount * 4
                if elen == 0 or epos + need > len(payload):
                    raise ValueError(f"Corrupt edit #{idx} bounds")
                exp = payload[epos : epos + elen]
                rep = payload[epos + elen : epos + elen * 2]
                erel = _decode_reloc_words(payload[epos + elen * 2 : epos + need], elen)
                epos += need
                edits.append(CardEdit(address=addr, expected=exp, replacement=rep, relocs=erel))
        elif sec_type == SEC_INIT:
            if len(payload) % 4 != 0:
                raise ValueError("INIT section not 4-byte aligned")
            init = [w for (w,) in struct.iter_unpack("<I", payload)]
            for off in init:
                if off >= len(tail) or off % 2 != 0:
                    raise ValueError(f"Invalid init offset {off:#x}")
        else:
            if flags & REQUIRED:
                raise ValueError(f"Unknown REQUIRED section type {sec_type}")
            extra.append((sec_type, flags, payload))

    if first:
        raise ValueError("Missing TAIL section")

    return CardPatch(
        resident_id=resident_id,
        tail=tail,
        relocs=relocs,
        edits=edits,
        init=init,
        link_base=link_base,
        extra=extra,
    )
