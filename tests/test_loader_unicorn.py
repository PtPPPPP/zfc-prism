"""Instruction-level Unicorn ARM Thumb-2 emulation tests for WLCP card-loader core."""

from __future__ import annotations

import binascii
import struct

from zfc_prism.assembly import assemble, constant
from zfc_prism.loader.card_loader import ZfcLoaderConfig, assemble_core_primitives
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import (
    CHECK_BASES,
    LINK_BASE,
    CardEdit,
    CardPatch,
    find_relocs,
    pack_wlcp,
    relocate,
)

LOADER_BASE = 0x12200000
DATA_BASE = 0xC2000000


def _setup_loader() -> tuple[UnicornHarness, dict[str, int], ZfcLoaderConfig]:
    cfg = ZfcLoaderConfig()
    blob, syms = assemble_core_primitives(LOADER_BASE, cfg)
    emu = UnicornHarness()
    emu.write(LOADER_BASE, blob)
    return emu, syms, cfg


def test_unicorn_crc32_matches_stdlib() -> None:
    emu, syms, _ = _setup_loader()
    samples = [
        b"",
        b"A",
        b"WLCP-ZFC-TEST-PAYLOAD-1234567890",
        bytes(range(256)),
    ]
    for idx, sample in enumerate(samples):
        addr = DATA_BASE + idx * 0x1000
        emu.write(addr, sample if sample else b"\x00")
        res = emu.call_thumb(syms["crc32"], (addr, len(sample)))
        assert res.r0 == (binascii.crc32(sample) & 0xFFFFFFFF)


def test_unicorn_target_address_whitelist() -> None:
    emu, syms, cfg = _setup_loader()
    # Writable EG code window -> translated via DRAM alias
    res_code = emu.call_thumb(syms["target"], (cfg.code_lo + 0x1234, 8))
    assert res_code.r0 == cfg.code_lo + 0x1234 + cfg.dram_alias

    # Main RAM window -> identity address
    res_ram = emu.call_thumb(syms["target"], (cfg.ram_lo + 0x2000, 16))
    assert res_ram.r0 == cfg.ram_lo + 0x2000

    # Unwritable upper EG / NOR -> refused (0)
    res_upper = emu.call_thumb(syms["target"], (cfg.code_hi, 4))
    assert res_upper.r0 == 0

    # Overflow -> refused (0)
    res_ovf = emu.call_thumb(syms["target"], (0xFFFFFFF8, 16))
    assert res_ovf.r0 == 0


def test_unicorn_sections_and_check_relocs() -> None:
    emu, syms, _ = _setup_loader()
    patch = CardPatch(
        resident_id=0x11223344,
        tail=b"\x11\x22\x33\x44\x55\x66\x77\x88",
        relocs=[(0, 0), (4, 1)],
        edits=[CardEdit(address=0x10100000, expected=b"\x01\x02", replacement=b"\x03\x04")],
        init=[4],
    )
    wlcp_blob = pack_wlcp(patch)
    body = wlcp_blob[24:]  # body starts right after 24-byte header

    body_addr = DATA_BASE + 0x10000
    out_addr = DATA_BASE + 0x20000
    emu.write(body_addr, body)
    emu.write(out_addr, b"\x00" * 32)

    res = emu.call_thumb(syms["sections"], (body_addr, body_addr + len(body), out_addr))
    assert res.r0 == 0
    fields = struct.unpack("<8I", emu.read(out_addr, 32))
    tail_size, rel_ptr, rel_cnt, edits_ptr, edit_cnt, _edits_end, init_ptr, init_cnt = fields
    assert tail_size == 8
    assert rel_cnt == 2
    assert edit_cnt == 1
    assert init_cnt == 1

    # Validate relocs in Unicorn
    chk_ok = emu.call_thumb(syms["check_relocs"], (rel_ptr, rel_cnt, tail_size))
    assert chk_ok.r0 == 1

    # Out-of-bounds reloc rejected
    chk_oob = emu.call_thumb(syms["check_relocs"], (rel_ptr, rel_cnt, 4))
    assert chk_oob.r0 == 0

    # Unknown REQUIRED section -> returns 13
    req_patch = CardPatch(
        resident_id=0x11223344,
        tail=b"\x00\x00\x00\x00",
        relocs=[],
        edits=[],
        init=[],
        extra=[(77, 1, b"\xaa\xbb\xcc\xdd")],
    )
    req_body = pack_wlcp(req_patch)[24:]
    req_addr = DATA_BASE + 0x30000
    emu.write(req_addr, req_body)
    res_req = emu.call_thumb(syms["sections"], (req_addr, req_addr + len(req_body), out_addr))
    assert res_req.r0 == 13


def test_unicorn_apply_relocs_matches_python_reference() -> None:
    emu, syms, _ = _setup_loader()

    def build_tail(base: int) -> bytes:
        target = base + 0x30
        code = assemble(constant("r0", target) + "bx lr;", base)
        while len(code) % 4 != 0:
            code += b"\x00\xbf"
        return code + struct.pack("<I", target)

    tail0 = build_tail(LINK_BASE)
    tail_ref = build_tail(CHECK_BASES[0])
    delta = CHECK_BASES[0] - LINK_BASE
    relocs = find_relocs(tail0, tail_ref, delta)
    assert relocate(tail0, relocs, delta) == tail_ref

    reloc_words = struct.pack(
        f"<{len(relocs)}I",
        *[((kind & 0xF) << 28) | (off & 0x0FFFFFFF) for off, kind in relocs],
    )
    tail_addr = DATA_BASE + 0x40000
    rel_addr = DATA_BASE + 0x50000
    emu.write(tail_addr, tail0)
    emu.write(rel_addr, reloc_words)

    emu.call_thumb(syms["apply_relocs"], (tail_addr, rel_addr, len(relocs), delta & 0xFFFFFFFF))
    assert emu.read(tail_addr, len(tail0)) == tail_ref
