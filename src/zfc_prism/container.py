"""Pure-stdlib Nikon legacy firmware container parser, decoder, and encoder.

Zero third-party dependencies (no numpy required). Supports both:
- explicit 256-byte XOR tables (loaded from user-supplied tables.json), and
- input-derived XOR mask recovery from known-zero offsets (WonderLantern scheme).
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import struct
from dataclasses import dataclass

from .platform.zfc_181 import (
    CONTAINER_SHA256,
    CONTAINER_SIZE,
    EG_MODULE_PREFIX,
    StockImage,
    crc16_ccitt,
    sha256,
)

HEADER_LEN = 0x20
BODY_DIR_OFF = 0x20
DIR_ENTRY = 32
DIR_BASE = 48
TRAILER = 16


@dataclass(frozen=True)
class ContainerModule:
    name: str
    offset: int
    length: int
    payload: bytes
    stored_crc: int
    calc_crc: int

    @property
    def crc_ok(self) -> bool:
        return self.stored_crc == self.calc_crc

    @property
    def raw_with_crc(self) -> bytes:
        return self.payload + self.stored_crc.to_bytes(2, "big")


@dataclass(frozen=True)
class ContainerInfo:
    plain_body: bytes
    modules: list[ContainerModule]
    package_crc_stored: int
    package_crc_calc: int
    trailer_zeros_ok: bool


def load_xor_tables(path: pathlib.Path) -> tuple[bytes, bytes, bytes]:
    """Load Xor_Ord1..3 tables from a JSON file and validate 256-byte length."""
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    tables: list[bytes] = []
    for key in ("Xor_Ord1", "Xor_Ord2", "Xor_Ord3"):
        arr = raw.get(key)
        if not isinstance(arr, list) or len(arr) != 256:
            raise ValueError(f"{key} must be a 256-element list")
        tables.append(bytes(int(x) & 0xFF for x in arr))
    return tables[0], tables[1], tables[2]


def crypt_body_with_tables(
    body: bytes,
    t1: bytes,
    t2: bytes,
    t3: bytes,
    *,
    label_plain: bool = True,
) -> bytes:
    """Symmetric XOR transform of container body using pure-stdlib 64 KiB translate blocks."""
    if len(t1) != 256 or len(t2) != 256 or len(t3) != 256:
        raise ValueError("XOR tables must each be 256 bytes")
    pattern = b"".join(t1.translate(bytes(v ^ r for v in range(256))) for r in t2)
    out = bytearray(body)
    start_plain = HEADER_LEN if label_plain else 0
    for block_start in range(0, len(body), 65536):
        high = t3[(block_start >> 16) & 255]
        stop = min(block_start + 65536, len(body))
        low = max(block_start, start_plain)
        if low >= stop:
            continue
        out[low:stop] = bytes(
            b ^ pattern[idx - block_start] ^ high
            for idx, b in enumerate(body[low:stop], low)
        )
    return bytes(out)


def recover_mask_from_zero_samples(
    encoded_body: bytes,
    zero_anchor: int,
    samples: list[int],
) -> tuple[bytes, bytes, bytes]:
    """Recover (columns, rows, blocks) XOR mask purely from known-zero body offsets."""
    if zero_anchor % 256 != 0:
        raise ValueError("zero_anchor must be 256-byte aligned")
    if not samples or len(encoded_body) <= max(samples + [zero_anchor + 255]):
        raise ValueError("Encoded body too short for provided zero-sample offsets")
    anchor_byte = encoded_body[zero_anchor]
    columns = bytes(val ^ anchor_byte for val in encoded_body[zero_anchor : zero_anchor + 256])
    values: list[int | None] = [None] * 512
    values[0] = 0
    for offset in samples:
        row = (offset >> 8) & 255
        block = 256 + ((offset >> 16) & 255)
        value = encoded_body[offset] ^ columns[offset & 255]
        if values[row] is not None:
            recovered = values[row] ^ value
            if values[block] is not None and values[block] != recovered:
                raise ValueError("Inconsistent known-zero mask samples")
            values[block] = recovered
        elif values[block] is not None:
            values[row] = values[block] ^ value
        else:
            raise ValueError("Disconnected mask sample ordering")
    if any(v is None for v in values):
        raise ValueError("Incomplete XOR mask recovery from samples")
    rows = bytes(v for v in values[:256])  # type: ignore[arg-type]
    blocks = bytes(v for v in values[256:])  # type: ignore[arg-type]
    return columns, rows, blocks


def parse_decoded_body(plain: bytes) -> ContainerInfo:
    """Validate and parse a decrypted Nikon legacy container body."""
    if len(plain) < HEADER_LEN + BODY_DIR_OFF + TRAILER:
        raise ValueError("Decoded body too small")
    if plain[:HEADER_LEN] != b" " * HEADER_LEN:
        raise ValueError("Missing 32-byte plaintext space label")
    count, dir_size, rsv0, rsv1 = struct.unpack_from(">4I", plain, BODY_DIR_OFF)
    if not 0 < count <= 64:
        raise ValueError(f"Implausible module count: {count}")
    if dir_size != DIR_BASE + DIR_ENTRY * count:
        raise ValueError(f"Directory size mismatch: {dir_size} != {DIR_BASE + DIR_ENTRY * count}")
    if rsv0 != 0 or rsv1 != 0:
        raise ValueError("Directory reserved words are non-zero")

    modules: list[ContainerModule] = []
    expected_offset = DIR_BASE + DIR_ENTRY * count
    seen_names: set[str] = set()
    for i in range(count):
        base = BODY_DIR_OFF + 16 + i * DIR_ENTRY
        raw_name, offset, length, m_rsv0, m_rsv1 = struct.unpack_from(">16s4I", plain, base)
        name = raw_name.split(b"\0", 1)[0].decode("ascii", "replace")
        if not name or any(not (32 <= ord(c) < 127) for c in name):
            raise ValueError(f"Bad module name at index {i}: {raw_name!r}")
        if name in seen_names:
            raise ValueError(f"Duplicate module name: {name}")
        seen_names.add(name)
        if m_rsv0 != 0 or m_rsv1 != 0:
            raise ValueError(f"Module {name}: reserved words non-zero")
        if offset != expected_offset or length < 2 or offset + length > len(plain) - TRAILER:
            raise ValueError(f"Module {name}: invalid bounds off={offset:#x} len={length}")
        blob = plain[offset : offset + length]
        payload = blob[:-2]
        stored_crc = int.from_bytes(blob[-2:], "big")
        calc_crc = crc16_ccitt(payload)
        if stored_crc != calc_crc:
            raise ValueError(f"Module {name}: CRC mismatch ({stored_crc:#06x} != {calc_crc:#06x})")
        modules.append(
            ContainerModule(
                name=name,
                offset=offset,
                length=length,
                payload=payload,
                stored_crc=stored_crc,
                calc_crc=calc_crc,
            )
        )
        expected_offset += length

    if expected_offset != len(plain) - TRAILER:
        raise ValueError("Modules do not cover container body up to trailer")

    trailer = plain[-TRAILER:]
    pkg_stored = int.from_bytes(trailer[:2], "big")
    pkg_calc = crc16_ccitt(plain[:-TRAILER])
    trailer_zeros_ok = trailer[2:] == b"\0" * 14
    if pkg_stored != pkg_calc or not trailer_zeros_ok:
        raise ValueError("Package trailer CRC or zero-padding mismatch")

    return ContainerInfo(
        plain_body=plain,
        modules=modules,
        package_crc_stored=pkg_stored,
        package_crc_calc=pkg_calc,
        trailer_zeros_ok=trailer_zeros_ok,
    )


def encode_container(
    modules: list[tuple[str, bytes]],
    t1: bytes,
    t2: bytes,
    t3: bytes,
) -> bytes:
    """Build an encrypted Nikon legacy container from (name, payload_without_crc) tuples."""
    if not 0 < len(modules) <= 64:
        raise ValueError("Module count must be 1..64")
    count = len(modules)
    dir_size = DIR_BASE + DIR_ENTRY * count
    plain = bytearray(b" " * HEADER_LEN)
    plain.extend(struct.pack(">4I", count, dir_size, 0, 0))

    cursor = dir_size
    blobs: list[bytes] = []
    for name, payload in modules:
        raw_name = name.encode("ascii")
        if len(raw_name) > 16:
            raise ValueError(f"Module name too long: {name}")
        crc = crc16_ccitt(payload)
        blob = payload + crc.to_bytes(2, "big")
        plain.extend(struct.pack(">16s4I", raw_name.ljust(16, b"\0"), cursor, len(blob), 0, 0))
        blobs.append(blob)
        cursor += len(blob)

    for blob in blobs:
        plain.extend(blob)
    pkg_crc = crc16_ccitt(bytes(plain))
    plain.extend(pkg_crc.to_bytes(2, "big") + b"\0" * 14)

    body_cipher = crypt_body_with_tables(bytes(plain), t1, t2, t3, label_plain=True)
    header = hashlib.sha1(bytes(plain)).digest() + b"\0" * 12
    return header + body_cipher


def _resolve_xor_tables(
    body: bytes,
    *,
    tables_path: pathlib.Path | None = None,
    zero_samples_path: pathlib.Path | None = None,
) -> tuple[bytes, bytes, bytes]:
    """Resolve (t1, t2, t3) XOR tables from explicit tables.json or zero-samples JSON."""
    if tables_path is not None:
        return load_xor_tables(tables_path)
    if zero_samples_path is not None:
        zcfg = json.loads(zero_samples_path.read_text(encoding="utf-8-sig"))
        return recover_mask_from_zero_samples(
            body, int(zcfg["zero_anchor"]), [int(x) for x in zcfg["samples"]]
        )
    from importlib.resources import files

    default_zs = files("zfc_prism.platform").joinpath("zfc_181_zero_samples.json")
    if not default_zs.is_file():
        raise ValueError("Either tables_path or zero_samples_path must be supplied to decode container")
    zcfg = json.loads(default_zs.read_text(encoding="utf-8"))
    return recover_mask_from_zero_samples(
        body, int(zcfg["zero_anchor"]), [int(x) for x in zcfg["samples"]]
    )


def decode_container_bytes(
    data: bytes,
    *,
    tables_path: pathlib.Path | None = None,
    zero_samples_path: pathlib.Path | None = None,
) -> ContainerInfo:
    """Decrypt and parse a Nikon legacy container using either tables.json or zero-samples JSON."""
    if len(data) < HEADER_LEN + BODY_DIR_OFF + TRAILER:
        raise ValueError("Container file too small")
    body = data[HEADER_LEN:]
    if body[:HEADER_LEN] != b" " * HEADER_LEN:
        raise ValueError("Space label missing (not a legacy Nikon container)")

    t1, t2, t3 = _resolve_xor_tables(
        body, tables_path=tables_path, zero_samples_path=zero_samples_path
    )

    last_err: Exception | None = None
    for label_plain in (True, False):
        plain = crypt_body_with_tables(body, t1, t2, t3, label_plain=label_plain)
        try:
            return parse_decoded_body(plain)
        except ValueError as exc:
            last_err = exc
    raise ValueError(f"Failed to decode container with any label_plain mode: {last_err}")


def rebuild_container_with_eg(
    stock_container_bytes: bytes,
    new_eg_with_crc: bytes,
    *,
    tables_path: pathlib.Path | None = None,
    zero_samples_path: pathlib.Path | None = None,
) -> bytes:
    """Re-encode a Nikon container replacing the EG module (keeping EX/TPJ untouched)."""
    if len(new_eg_with_crc) < 4 or crc16_ccitt(new_eg_with_crc) != 0:
        raise ValueError("Replacement EG image must include a valid trailing big-endian CRC16")
    info = decode_container_bytes(
        stock_container_bytes, tables_path=tables_path, zero_samples_path=zero_samples_path
    )
    t1, t2, t3 = _resolve_xor_tables(
        stock_container_bytes[HEADER_LEN:],
        tables_path=tables_path,
        zero_samples_path=zero_samples_path,
    )
    replaced = False
    modules: list[tuple[str, bytes]] = []
    for mod in info.modules:
        if mod.name.startswith(EG_MODULE_PREFIX):
            modules.append((mod.name, new_eg_with_crc[:-2]))
            replaced = True
        else:
            modules.append((mod.name, mod.payload))
    if not replaced:
        raise ValueError(f"No module starting with '{EG_MODULE_PREFIX}' found in container")

    encoded = encode_container(modules, t1, t2, t3)
    # Round-trip decode verify before returning
    decode_container_bytes(encoded, tables_path=tables_path, zero_samples_path=zero_samples_path)
    return encoded


def extract_eg_from_container(
    data: bytes,
    *,
    tables_path: pathlib.Path | None = None,
    zero_samples_path: pathlib.Path | None = None,
    verify_stock_hash: bool = True,
) -> bytes:
    """Extract and validate the EG module (with 2-byte CRC) from Z_fc_0181.bin."""
    if verify_stock_hash:
        if len(data) != CONTAINER_SIZE or sha256(data) != CONTAINER_SHA256:
            raise ValueError(
                f"Input container SHA-256/size mismatch; expected official Z_fc_0181.bin ({CONTAINER_SIZE} B)"
            )
    info = decode_container_bytes(data, tables_path=tables_path, zero_samples_path=zero_samples_path)
    eg = next((m for m in info.modules if m.name.startswith(EG_MODULE_PREFIX)), None)
    if eg is None:
        raise ValueError(f"No module starting with '{EG_MODULE_PREFIX}' found in container")
    raw = eg.raw_with_crc
    StockImage(raw, strict=verify_stock_hash)
    return raw
