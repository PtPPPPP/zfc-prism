"""Instruction-level Unicorn ARM Thumb-2 emulation tests for WLCP card-loader core."""

from __future__ import annotations

import binascii
import hashlib
import pytest
import pathlib
import struct
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R8,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)

from zfc_prism.assembly import assemble, constant
from zfc_prism.loader.card_loader import (
    DEFAULT_RESIDENT_ID,
    EXPECTED_IMU_PATCH_BYTES,
    EXPECTED_INITTASK_SLEEP_BYTES,
    FirmwareBannerConfig,
    IMU_PATCH_SITE,
    INITTASK_SLEEP_SITE,
    ZfcLoaderConfig,
    assemble_core_primitives,
    assemble_full_loader,
    build_card_patch,
    install_resident_loader,
)
from zfc_prism.loader.firmware_banner import banner_hook_source, install_firmware_banner
from zfc_prism.plan import Plan
from zfc_prism.platform.zfc_181 import BASE, crc16_ccitt
from zfc_prism.verify.static_gate import verify_build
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


def _test_cfg(stub_base: int = 0x10600000) -> ZfcLoaderConfig:
    """Build a test ZfcLoaderConfig with distinct stub addresses for full-loader Unicorn tests."""
    return ZfcLoaderConfig(
        inittask_site=INITTASK_SLEEP_SITE,
        sleep_ms=stub_base + 0x110,
        sd_mount_flag=0xC180FFE4,
        imu_site=0x10219842,
        accel_read=stub_base + 0x00,
        imu_success=stub_base + 0x10,
        imu_failure=stub_base + 0x20,
        memset_zero=stub_base + 0x30,
        memcpy_arm=stub_base + 0x40,
        fs_set_path=stub_base + 0x50,
        fs_open=stub_base + 0x60,
        fs_close=stub_base + 0x70,
        fs_read=stub_base + 0x80,
        fd_close=stub_base + 0x90,
        fd_write=stub_base + 0xA0,
        pool_alloc=stub_base + 0xB0,
        pool_free=stub_base + 0xC0,
        smp_registry=0xC2A2EC10,
        cpu_count=0xC18EBAFC,
        ipi_slot=0xC2A126D8,
        ipi_handler=0x100527A8,
        ipi_lock=stub_base + 0xD0,
        ipi_unlock=stub_base + 0xE0,
        ipi_call=stub_base + 0xF0,
        ipi_wait_done=stub_base + 0x100,
        page0_record=0xC18365F8,
        cell_addr=0xC1836604,
    )


def _install_bx_lr(emu: UnicornHarness, addr: int, *, arm: bool = False) -> None:
    emu.write(addr, b"\x1e\xff\x2f\xe1" if arm else b"\x70\x47")


def _setup_full_loader(stub_base: int = 0x10600000) -> tuple[UnicornHarness, dict[str, int], ZfcLoaderConfig]:
    cfg = _test_cfg(stub_base)
    blob, syms, _ = assemble_full_loader(LOADER_BASE, cfg)
    emu = UnicornHarness()
    emu.write(LOADER_BASE, blob)
    emu.map_region(cfg.ram_lo, 0x01400000)  # C1800000..C2C00000
    emu.map_region(0x10200000, 0x00300000)  # EG code window
    emu.map_region(0x10200000 + cfg.dram_alias, 0x00300000)  # DRAM alias
    return emu, syms, cfg


def test_unicorn_check_init_and_call_init() -> None:
    emu, syms, _ = _setup_full_loader()
    init_tbl = DATA_BASE + 0x1000
    tail_base = DATA_BASE + 0x10000
    log_addr = DATA_BASE + 0x20000
    emu.write(log_addr, b"\x00" * 16)

    # Emit two init callbacks into tail_base at +0x10 and +0x40 that write r0 and magic to log_addr
    fn1 = assemble(
        f"""
        {constant('r1', log_addr)}
        str r0, [r1];
        bx lr;
        """,
        tail_base + 0x10,
    )
    fn2 = assemble(
        f"""
        {constant('r1', log_addr + 4)}
        str r0, [r1];
        movs r2, #0x42;
        str r2, [r1, #4];
        bx lr;
        """,
        tail_base + 0x40,
    )
    emu.write(tail_base + 0x10, fn1)
    emu.write(tail_base + 0x40, fn2)

    emu.write(init_tbl, struct.pack("<2I", 0x10, 0x40))
    assert emu.call_thumb(syms["check_init"], (init_tbl, 2, 0x100)).r0 == 1
    assert emu.call_thumb(syms["check_init"], (init_tbl, 2, 0x40)).r0 == 0  # equal to tail_size

    emu.write(init_tbl + 0x20, struct.pack("<I", 0x11))  # odd offset
    assert emu.call_thumb(syms["check_init"], (init_tbl + 0x20, 1, 0x100)).r0 == 0

    emu.call_thumb(syms["call_init"], (tail_base, init_tbl, 2))
    assert struct.unpack("<3I", emu.read(log_addr, 12)) == (tail_base, tail_base, 0x42)


def test_unicorn_validate_all_branches() -> None:
    emu, syms, cfg = _setup_full_loader()
    edit_addr = 0x10219000
    expected = b"\x01\x02\x03\x04\x05"  # intentionally odd-length to test EDITS _pad4 handling
    replacement = b"\x0a\x0b\x0c\x0d\x0e"
    emu.write(edit_addr, expected)

    patch = CardPatch(
        resident_id=DEFAULT_RESIDENT_ID,
        tail=b"\x00\xbf\x00\xbf\x00\xbf\x00\xbf",
        relocs=[(0, 0)],
        edits=[CardEdit(address=edit_addr, expected=expected, replacement=replacement)],
        init=[4],
    )
    valid_blob = bytearray(pack_wlcp(patch))
    buf_addr = DATA_BASE + 0x10000
    sec_out = DATA_BASE + 0x20000

    def run_val(blob_bytes: bytes | bytearray, *, res_id: int = DEFAULT_RESIDENT_ID) -> int:
        raw = bytes(blob_bytes)
        emu.write(buf_addr, raw)
        emu.write(sec_out, b"\x00" * 32)
        return emu.call_thumb(syms["validate"], (buf_addr, len(raw), res_id, sec_out)).r0

    assert run_val(valid_blob) == 0

    # Bad header cases -> 4
    assert run_val(valid_blob[:20]) == 4
    bad = bytearray(valid_blob)
    bad[0:4] = b"NOPE"
    assert run_val(bad) == 4
    bad = bytearray(valid_blob)
    struct.pack_into("<I", bad, 4, 99)
    assert run_val(bad) == 4
    assert run_val(valid_blob, res_id=0xDEADBEEF) == 4
    bad = bytearray(valid_blob)
    struct.pack_into("<I", bad, 12, LINK_BASE + 4)  # unaligned link_base
    assert run_val(bad) == 4

    # CRC mismatch -> 5
    bad_crc = bytearray(valid_blob)
    bad_crc[-1] ^= 0xFF
    assert run_val(bad_crc) == 5

    # Unknown optional section -> 0; unknown REQUIRED section -> 12
    opt_blob = pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=b"\x00\xbf\x00\xbf",
            relocs=[],
            edits=[CardEdit(address=edit_addr, expected=expected, replacement=replacement)],
            init=[],
            extra=[(99, 0, b"\x01\x02\x03\x04")],
        )
    )
    assert run_val(opt_blob) == 0

    req_blob = pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=b"\x00\xbf\x00\xbf",
            relocs=[],
            edits=[],
            init=[],
            extra=[(99, 1, b"\x01\x02\x03\x04")],
        )
    )
    assert run_val(req_blob) == 12

    # Bad section structure -> 6 (corrupt first section type to 2 instead of TAIL=1 with fixed CRC)
    bad_sec_body = bytearray(valid_blob[24:])
    struct.pack_into("<H", bad_sec_body, 0, 2)
    bad_sec = bytearray(valid_blob[:24]) + bad_sec_body
    struct.pack_into("<I", bad_sec, 20, binascii.crc32(bad_sec_body) & 0xFFFFFFFF)
    assert run_val(bad_sec) == 6

    # Bad relocs -> 7 (tail reloc at odd offset)
    bad_rel_patch = CardPatch(
        resident_id=DEFAULT_RESIDENT_ID,
        tail=b"\x00\xbf\x00\xbf",
        relocs=[(1, 0)],
        edits=[],
        init=[],
    )
    # Bypass python encoder guard by flipping offset word and recomputing CRC
    rel_blob = bytearray(pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=b"\x00\xbf\x00\xbf",
            relocs=[(0, 0)],
            edits=[],
            init=[],
        )
    ))
    body = bytearray(rel_blob[24:])
    # First section header(8) + tail(4) + second section header(8) -> reloc word at offset 20
    struct.pack_into("<I", body, 20, 1)
    rel_blob = rel_blob[:24] + body
    struct.pack_into("<I", rel_blob, 20, binascii.crc32(body) & 0xFFFFFFFF)
    assert run_val(rel_blob) == 7

    # Bad init -> 9
    ini_blob = bytearray(pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=b"\x00\xbf\x00\xbf",
            relocs=[],
            edits=[],
            init=[0],
        )
    ))
    body = bytearray(ini_blob[24:])
    struct.pack_into("<I", body, len(body) - 4, 8)  # out of 4-byte tail bounds
    ini_blob = ini_blob[:24] + body
    struct.pack_into("<I", ini_blob, 20, binascii.crc32(body) & 0xFFFFFFFF)
    assert run_val(ini_blob) == 9

    # Target outside whitelist -> 8
    bad_tgt_blob = pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=b"\x00\xbf\x00\xbf",
            relocs=[],
            edits=[CardEdit(address=0x04000000, expected=b"\x01\x02", replacement=b"\x03\x04")],
            init=[],
        )
    )
    assert run_val(bad_tgt_blob) == 8

    # Expected mismatch -> 8
    emu.write(edit_addr, b"\xff\xff\xff\xff\xff")
    assert run_val(valid_blob) == 8


def test_unicorn_apply_edits_with_smp_ipi() -> None:
    emu, syms, cfg = _setup_full_loader()
    for a in (cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    # Write mock edit payload using LINK_BASE movt constant
    edit_addr = 0x104D047E
    exp = b"\x00" * 8
    rep_link = assemble(constant("r6", LINK_BASE + 0x20), edit_addr)
    rep_hi = assemble(constant("r6", CHECK_BASES[0] + 0x20), edit_addr)
    erel = find_relocs(rep_link, rep_hi, CHECK_BASES[0] - LINK_BASE, where="test_edit")
    emu.write(edit_addr, exp)
    emu.write(edit_addr + cfg.dram_alias, exp)

    blob = pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=b"\x00\xbf\x00\xbf",
            relocs=[],
            edits=[CardEdit(address=edit_addr, expected=exp, replacement=rep_link, relocs=erel)],
            init=[],
        )
    )
    buf_addr = DATA_BASE + 0x10000
    sec_out = DATA_BASE + 0x20000
    emu.write(buf_addr, blob)
    assert emu.call_thumb(syms["validate"], (buf_addr, len(blob), DEFAULT_RESIDENT_ID, sec_out)).r0 == 0
    _ts, _rp, _rc, edits_ptr, edit_cnt, _ee, _ip, _ic = struct.unpack("<8I", emu.read(sec_out, 32))

    # Test SMP mismatch -> 11
    emu.write(cfg.cpu_count, struct.pack("<I", 2))
    emu.write(cfg.smp_registry, struct.pack("<I", 0))
    emu.write(cfg.ipi_slot, struct.pack("<I", cfg.ipi_handler))
    assert emu.call_thumb(syms["apply_edits"], (edits_ptr, edit_cnt, 0)).r0 == 11

    # Enable SMP + hook ipi_call/ipi_wait_done
    emu.write(cfg.smp_registry, struct.pack("<I", 1))
    events: list[str] = []
    peer_flag_addr = cfg.page0_record + 0x18

    def on_ipi_lock(uc, *_args):
        events.append("lock")

    def on_ipi_call(uc, *_args):
        fn = uc.reg_read(UC_ARM_REG_R0)
        arg = uc.reg_read(UC_ARM_REG_R1)
        wait_mode = uc.reg_read(UC_ARM_REG_R2)
        self_run = uc.reg_read(UC_ARM_REG_R3)
        assert fn == syms["peer_park"]
        assert arg == peer_flag_addr
        assert wait_mode == 0 and self_run == 0
        uc.mem_write(arg, struct.pack("<I", 1))  # simulate Core 1 parked bit
        events.append("call")

    def on_ipi_wait(uc, *_args):
        (flag_val,) = struct.unpack("<I", uc.mem_read(peer_flag_addr, 4))
        assert flag_val == 2
        events.append("wait_done")

    def on_ipi_unlock(uc, *_args):
        events.append("unlock")

    h1 = emu._uc.hook_add(UC_HOOK_CODE, on_ipi_lock, begin=cfg.ipi_lock, end=cfg.ipi_lock)
    h2 = emu._uc.hook_add(UC_HOOK_CODE, on_ipi_call, begin=cfg.ipi_call, end=cfg.ipi_call)
    h3 = emu._uc.hook_add(UC_HOOK_CODE, on_ipi_wait, begin=cfg.ipi_wait_done, end=cfg.ipi_wait_done)
    h4 = emu._uc.hook_add(UC_HOOK_CODE, on_ipi_unlock, begin=cfg.ipi_unlock, end=cfg.ipi_unlock)
    try:
        delta = (0xC2400000 - LINK_BASE) & 0xFFFFFFFF
        rc = emu.call_thumb(syms["apply_edits"], (edits_ptr, edit_cnt, delta)).r0
        assert rc == 0
    finally:
        for hk in (h1, h2, h3, h4):
            emu._uc.hook_del(hk)

    assert events == ["lock", "call", "wait_done", "unlock"]
    assert emu.read(edit_addr + cfg.dram_alias, 8) == assemble(constant("r6", 0xC2400000 + 0x20), edit_addr)


def _install_fs_and_pool_hooks(emu: UnicornHarness, cfg: ZfcLoaderConfig, state: dict) -> list[int]:
    """Install Unicorn CODE hooks implementing Z fc FS/pool stubs against in-memory `state`."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

    def read_cstr(uc, addr: int) -> str:
        raw = bytes(uc.mem_read(addr, 64))
        return raw.split(b"\x00", 1)[0].decode("ascii", "replace")

    def on_memset(uc, *_args):
        dst, ln = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        uc.mem_write(dst, b"\x00" * ln)

    def on_memcpy(uc, *_args):
        dst, src, ln = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)
        uc.mem_write(dst, bytes(uc.mem_read(src, ln)))

    def on_set_path(uc, *_args):
        h, p = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        uc.mem_write(h, struct.pack("<I", p))

    def on_fs_open(uc, *_args):
        h, mode = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1) & 0xFFFF
        (path_ptr,) = struct.unpack("<I", uc.mem_read(h, 4))
        path = read_cstr(uc, path_ptr)
        if mode == 0 and path not in state["files"]:
            uc.reg_write(UC_ARM_REG_R0, 0xDEAD0001)
            return
        fd = state["next_fd"]
        state["next_fd"] += 1
        state["fds"][fd] = path
        state["cursor"][fd] = 0
        if mode != 0:
            state["files"][path] = bytearray()
        uc.mem_write(h + 8, struct.pack("<I", fd))
        uc.reg_write(UC_ARM_REG_R0, cfg.fs_success)

    def on_fs_read(uc, *_args):
        h, dst, want, got_ptr = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        (fd,) = struct.unpack("<I", uc.mem_read(h + 8, 4))
        data = state["files"][state["fds"][fd]]
        pos = state["cursor"][fd]
        chunk = bytes(data[pos : pos + want])
        uc.mem_write(dst, chunk)
        uc.mem_write(got_ptr, struct.pack("<I", len(chunk)))
        state["cursor"][fd] = pos + len(chunk)
        uc.reg_write(UC_ARM_REG_R0, cfg.fs_success)

    def on_fd_write(uc, *_args):
        fd, src, want, got_ptr = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        state["files"][state["fds"][fd]].extend(bytes(uc.mem_read(src, want)))
        uc.mem_write(got_ptr, struct.pack("<I", want))
        uc.reg_write(UC_ARM_REG_R0, 0)

    def on_fd_close(uc, *_args):
        uc.reg_write(UC_ARM_REG_R0, 0)

    def on_pool_alloc(uc, *_args):
        sz = uc.reg_read(UC_ARM_REG_R0)
        ptr = (state["heap"] + 15) & ~15
        state["heap"] = ptr + sz
        uc.reg_write(UC_ARM_REG_R0, ptr)

    return [
        emu._uc.hook_add(UC_HOOK_CODE, on_memset, begin=cfg.memset_zero, end=cfg.memset_zero),
        emu._uc.hook_add(UC_HOOK_CODE, on_memcpy, begin=cfg.memcpy_arm, end=cfg.memcpy_arm),
        emu._uc.hook_add(UC_HOOK_CODE, on_set_path, begin=cfg.fs_set_path, end=cfg.fs_set_path),
        emu._uc.hook_add(UC_HOOK_CODE, on_fs_open, begin=cfg.fs_open, end=cfg.fs_open),
        emu._uc.hook_add(UC_HOOK_CODE, on_fs_read, begin=cfg.fs_read, end=cfg.fs_read),
        emu._uc.hook_add(UC_HOOK_CODE, on_fd_write, begin=cfg.fd_write, end=cfg.fd_write),
        emu._uc.hook_add(UC_HOOK_CODE, on_fd_close, begin=cfg.fd_close, end=cfg.fd_close),
        emu._uc.hook_add(UC_HOOK_CODE, on_pool_alloc, begin=cfg.pool_alloc, end=cfg.pool_alloc),
    ]


def test_unicorn_load_and_write_log() -> None:
    emu, syms, cfg = _setup_full_loader()
    for a in (cfg.memset_zero, cfg.fs_set_path, cfg.fs_open, cfg.fs_close, cfg.fs_read, cfg.fd_close, cfg.fd_write, cfg.pool_alloc, cfg.pool_free):
        assert a is not None
        _install_bx_lr(emu, a, arm=False)
    for a in (cfg.memcpy_arm, cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    # Single-core mode in this test to verify load() + run_once() cleanly
    emu.write(cfg.cpu_count, struct.pack("<I", 1))
    emu.write(cfg.page0_record, b"\x00" * 44)

    # Prepare a real relocatable CardPatch editing 0x104D047E with an init callback writing to PAGE0 unused marker
    edit_addr = 0x104D047E
    exp = b"\xAA\xBB\xCC\xDD"
    rep_lo = b"\x11\x22\x33\x44"
    init_marker = DATA_BASE + 0x30000
    emu.write(edit_addr, exp)
    emu.write(edit_addr + cfg.dram_alias, exp)
    emu.write(init_marker, b"\x00" * 8)

    def make_patch_tail(base: int) -> bytes:
        code = assemble(
            f"""
            {constant('r1', init_marker)}
            str r0, [r1];
            movs r2, #1;
            str r2, [r1, #4];
            bx lr;
            """,
            base,
        )
        while len(code) % 4:
            code += b"\x00\xbf"
        return code

    t0 = make_patch_tail(LINK_BASE)
    t1 = make_patch_tail(CHECK_BASES[0])
    trel = find_relocs(t0, t1, CHECK_BASES[0] - LINK_BASE, where="tail")
    wlcp_blob = pack_wlcp(
        CardPatch(
            resident_id=DEFAULT_RESIDENT_ID,
            tail=t0,
            relocs=trel,
            edits=[CardEdit(address=edit_addr, expected=exp, replacement=rep_lo)],
            init=[0],
        )
    )

    state = {"heap": 0xC2300000, "files": {"A:\\ZFC\\WL.PAT": wlcp_blob}, "fds": {}, "next_fd": 7, "cursor": {}}
    hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    try:
        assert emu.call_thumb(syms["run_once"]).r0 == 1
        (alloc_base,) = struct.unpack("<I", emu.read(cfg.page0_record + 0x08, 4))
        (cell_val,) = struct.unpack("<I", emu.read(cfg.cell_addr, 4))
        assert cell_val == 1
        assert alloc_base % 0x10000 == 0
        assert emu.read(edit_addr + cfg.dram_alias, 4) == rep_lo
        assert struct.unpack("<2I", emu.read(init_marker, 8)) == (alloc_base, 1)
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=01\r\n"

        # Reset state & run with missing WL.PAT -> CELL=2, WL.LOG="S=02\r\n"
        state["files"].pop("A:\\ZFC\\WL.PAT")
        emu.write(cfg.page0_record, b"\x00" * 44)
        assert emu.call_thumb(syms["run_once"]).r0 == 2
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=02\r\n"
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_unicorn_nor_diag_module_dumps_boot_and_imu() -> None:
    from zfc_prism.loader.nor_diag import (
        IMU_SELECTOR_ADDR,
        NOR_BOOT_BASE,
        NOR_BOOT_SIZE,
        analyze_nor_boot,
        install_nor_diag,
    )

    emu, syms, cfg = _setup_full_loader()
    for a in (cfg.memset_zero, cfg.fs_set_path, cfg.fs_open, cfg.fs_close, cfg.fs_read, cfg.fd_close, cfg.fd_write, cfg.pool_alloc, cfg.pool_free):
        assert a is not None
        _install_bx_lr(emu, a, arm=False)
    for a in (cfg.memcpy_arm, cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    emu.write(cfg.cpu_count, struct.pack("<I", 1))
    emu.write(cfg.page0_record, b"\x00" * 44)
    emu.write(IMU_SELECTOR_ADDR, struct.pack("<I", 0x00007701))

    # Populate synthetic 128 KiB NOR boot block at 0x10000000..0x1001FFFF
    nor_blob = bytearray((i * 13 + 7) & 0xFF for i in range(NOR_BOOT_SIZE))
    struct.pack_into("<4I", nor_blob, 0, 0xEA00000E, 0xE59FF018, 0xE59FF018, 0xE59FF018)
    nor_blob[0x1000:0x100F] = b"DSC BootLoader\x00"
    nor_blob[0x1020:0x1024] = b"SAPP"
    struct.pack_into("<I", nor_blob, 0x2000, 0x0428201C)
    emu.write(NOR_BOOT_BASE, bytes(nor_blob))

    fb = FirmwareBannerConfig()
    emu.write(fb.site, fb.expected_site_bytes)
    emu.write(fb.site + cfg.dram_alias, fb.expected_site_bytes)

    synth_stock = bytearray(b"\x00" * 0x520000)
    synth_stock[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
    synth_stock[IMU_PATCH_SITE - BASE : IMU_PATCH_SITE - BASE + 10] = EXPECTED_IMU_PATCH_BYTES
    synth_stock[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
    synth_stock.extend(crc16_ccitt(bytes(synth_stock)).to_bytes(2, "big"))

    wlcp_blob, _ = build_card_patch(
        bytes(synth_stock),
        features=[
            lambda p: install_firmware_banner(p, label="WL", value="DIAG"),
            lambda p: install_nor_diag(p, cfg),
        ],
        strict=False,
    )

    state = {"heap": 0xC2300000, "files": {"A:\\ZFC\\WL.PAT": wlcp_blob}, "fds": {}, "next_fd": 7, "cursor": {}}
    hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    try:
        assert emu.call_thumb(syms["run_once"], max_insns=600_000).r0 == 1
        assert struct.unpack("<I", emu.read(cfg.cell_addr, 4))[0] == 1
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=01\r\n"

        dumped = bytes(state["files"]["A:\\ZFC\\NORBOOT.BIN"])
        diag_txt = bytes(state["files"]["A:\\ZFC\\DIAG.TXT"]).decode("ascii")
        assert dumped == bytes(nor_blob)
        assert "IMU=01\r\n" in diag_txt
        assert "IMU_WORD=00007701\r\n" in diag_txt
        assert "CPU=00000001\r\n" in diag_txt
        assert "BL0=EA00000E\r\n" in diag_txt
        assert "BL1=E59FF018\r\n" in diag_txt
        assert "DUMP=00020000\r\n" in diag_txt

        analysis = analyze_nor_boot(dumped, diag_text=diag_txt)
        assert analysis["is_blank"] is False
        assert analysis["has_gpio_0428201c"] is True
        assert hex(NOR_BOOT_BASE + 0x1020) in analysis["sapp_marker_vas"]
        assert analysis["diag"]["imu_selector"] == 1
        assert analysis["diag"]["cpu_count"] == 1
        assert analysis["diag"]["dump_bytes"] == NOR_BOOT_SIZE
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_rebuild_container_roundtrip_and_cli_builds(tmp_path: pathlib.Path) -> None:
    fw_path = pathlib.Path(__file__).resolve().parent.parent / "inputs" / "Z_fc_0181.bin"
    if not fw_path.exists():
        return

    from zfc_prism.cli import main as cli_main
    from zfc_prism.container import decode_container_bytes
    from zfc_prism.wlcp import unpack_wlcp

    res_dir = tmp_path / "resident"
    probe_dir = tmp_path / "probe"
    card_pat = tmp_path / "card" / "ZFC" / "WL.PAT"
    assert cli_main(["build-resident", "--firmware", str(fw_path), "--out-dir", str(res_dir)]) == 0
    assert cli_main(["build-probe", "--firmware", str(fw_path), "--out-dir", str(probe_dir)]) == 0
    assert cli_main(["build-diag-card", "--firmware", str(fw_path), "--out", str(card_pat)]) == 0

    rebuilt_bin = (res_dir / "Z_fc_0181.unkeyed_container.bin").read_bytes()
    assert not (res_dir / "Z_fc_0181.bin").exists()
    assert not (probe_dir / "Z_fc_0181.bin").exists()
    assert (probe_dir / "Z_fc_0181.unkeyed_container.bin").exists()
    assert (res_dir / "EG198581.BIN").read_bytes() == (res_dir / "eg1985_018100_loader.bi").read_bytes()
    assert (probe_dir / "EG198581.BIN").read_bytes() == (probe_dir / "eg1985_018100_probe.bi").read_bytes()
    orig_info = decode_container_bytes(fw_path.read_bytes())
    new_info = decode_container_bytes(rebuilt_bin)
    assert [m.name for m in new_info.modules] == [m.name for m in orig_info.modules]
    assert new_info.modules[0].payload == orig_info.modules[0].payload
    assert new_info.modules[1].payload == orig_info.modules[1].payload
    assert new_info.modules[2].raw_with_crc == (res_dir / "eg1985_018100_loader.bi").read_bytes()
    assert new_info.package_crc_stored == new_info.package_crc_calc

    patch = unpack_wlcp(card_pat.read_bytes(), expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(patch.init) == 1 and len(patch.edits) == 1


def test_unicorn_inittask_stub_waits_for_sd_mount_then_loads() -> None:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0

    emu, syms, cfg = _setup_full_loader()
    for a in (
        cfg.sleep_ms,
        cfg.memset_zero,
        cfg.fs_set_path,
        cfg.fs_open,
        cfg.fs_close,
        cfg.fs_read,
        cfg.fd_close,
        cfg.fd_write,
        cfg.pool_alloc,
        cfg.pool_free,
    ):
        assert a is not None
        _install_bx_lr(emu, a, arm=False)
    for a in (cfg.memcpy_arm, cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    # Terminate each stub iteration cleanly when jumping back to INITTASK_SLEEP_SITE
    assert cfg.inittask_site is not None and cfg.sd_mount_flag is not None
    _install_bx_lr(emu, cfg.inittask_site, arm=False)

    emu.write(cfg.cpu_count, struct.pack("<I", 1))
    emu.write(cfg.page0_record, b"\x00" * 44)
    emu.write(cfg.sd_mount_flag, b"\x00")

    fb = FirmwareBannerConfig()
    emu.write(fb.site, fb.expected_site_bytes)
    emu.write(fb.site + cfg.dram_alias, fb.expected_site_bytes)

    synth_stock = bytearray(b"\x00" * 0x520000)
    synth_stock[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
    synth_stock[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
    synth_stock.extend(crc16_ccitt(bytes(synth_stock)).to_bytes(2, "big"))
    wlcp_blob, _ = build_card_patch(
        bytes(synth_stock),
        features=[lambda p: install_firmware_banner(p, label="WL", value="PRISM")],
        strict=False,
    )

    state = {"heap": 0xC2300000, "files": {"A:\\ZFC\\WL.PAT": wlcp_blob}, "fds": {}, "next_fd": 7, "cursor": {}}
    hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    sleep_args: list[int] = []

    def on_sleep(uc, *_args):
        sleep_args.append(uc.reg_read(UC_ARM_REG_R0))

    hooks.append(emu._uc.hook_add(UC_HOOK_CODE, on_sleep, begin=cfg.sleep_ms, end=cfg.sleep_ms))
    sp_init = 0xCFFF0000 - 0x100

    def step_stub() -> None:
        emu._uc.reg_write(UC_ARM_REG_SP, sp_init)
        emu._uc.emu_start(syms["stub"] | 1, cfg.inittask_site, count=200_000)
        assert emu._uc.reg_read(UC_ARM_REG_SP) == sp_init
        assert emu._uc.reg_read(UC_ARM_REG_R4) == 1000

    try:
        emu._uc.reg_write(UC_ARM_REG_R4, 1000)
        # 1. Before SD mounts (sd_mount_flag == 0): stub sleeps 1000ms, increments total beat (+0x2B), does NOT increment ticks or load
        step_stub()
        assert struct.unpack("<4I", emu.read(cfg.page0_record, 16)) == (0, 0, 0, 0)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 1

        # 2. Mount SD (FAT32 -> 3): tick 1 (< start_ticks=2) does not load yet
        emu.write(cfg.sd_mount_flag, b"\x03")
        step_stub()
        assert struct.unpack("<4I", emu.read(cfg.page0_record, 16)) == (1, 0, 0, 0)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 2

        # 3. Tick 2 (== start_ticks=2): loads WL.PAT, applies banner edit, writes WL.LOG=S=01, latches state=2
        step_stub()
        ticks, st, alloc_base, cell_val = struct.unpack("<4I", emu.read(cfg.page0_record, 16))
        assert (ticks, st, cell_val) == (2, 2, 1)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 3
        assert alloc_base != 0 and alloc_base % 0x10000 == 0
        assert emu.read(fb.site + cfg.dram_alias, len(fb.expected_site_bytes)) != fb.expected_site_bytes
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=01\r\n"

        # 4. Subsequent tick stays latched cleanly
        step_stub()
        assert struct.unpack("<2I", emu.read(cfg.page0_record, 8)) == (2, 2)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 4
        assert sleep_args == [1000, 1000, 1000, 1000]
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_unicorn_resident_telemetry_banner_hook() -> None:
    from unicorn.arm_const import UC_ARM_REG_R9
    from zfc_prism.loader.firmware_banner import (
        TELEMETRY_ER_LABEL,
        TELEMETRY_ROW1_TEMPLATE,
        TELEMETRY_ROW2_TEMPLATE,
        TELEMETRY_WL_LABEL,
        resident_telemetry_banner_source,
    )

    stub_base = 0x10600000
    fb = FirmwareBannerConfig(
        widget=stub_base + 0x00,
        set_text=stub_base + 0x10,
        bind=stub_base + 0x20,
        align=stub_base + 0x30,
        show=stub_base + 0x40,
        small=stub_base + 0x50,
        large=stub_base + 0x60,
        large_table=0x10756D78,
    )
    cfg = ZfcLoaderConfig()
    emu = UnicornHarness()
    for off in (0x00, 0x10, 0x20, 0x30, 0x40, 0x50, 0x60):
        _install_bx_lr(emu, stub_base + off)

    wl_label_addr = DATA_BASE
    er_label_addr = DATA_BASE + 0x10
    row1_tmpl_addr = DATA_BASE + 0x20
    row2_tmpl_addr = DATA_BASE + 0x40
    emu.write(wl_label_addr, TELEMETRY_WL_LABEL)
    emu.write(er_label_addr, TELEMETRY_ER_LABEL)
    emu.write(row1_tmpl_addr, TELEMETRY_ROW1_TEMPLATE)
    emu.write(row2_tmpl_addr, TELEMETRY_ROW2_TEMPLATE)

    hook_addr = LOADER_BASE
    hook_code = assemble(
        resident_telemetry_banner_source(
            wl_label_addr=wl_label_addr,
            er_label_addr=er_label_addr,
            row1_tmpl_addr=row1_tmpl_addr,
            row2_tmpl_addr=row2_tmpl_addr,
            loader_cfg=cfg,
            cfg=fb,
        ),
        hook_addr,
    )
    emu.write(hook_addr, hook_code)

    id_tbl = DATA_BASE + 0x100
    sb_obj = DATA_BASE + 0x200
    emu.write(id_tbl + 4, struct.pack("<HHHH", 0x1111, 0x2222, 0x3333, 0x4444))
    emu.write(sb_obj + 0x0C, struct.pack("<I", 0xCAFE0001))

    recorded: dict[str, list] = {"set_text": [], "bind": [], "align": [], "show": [], "branch": []}

    def on_widget(uc, *_args):
        wid = uc.reg_read(UC_ARM_REG_R0)
        uc.reg_write(UC_ARM_REG_R0, 0xBEEF0000 | wid)

    def on_set_text(uc, *_args):
        ptr = uc.reg_read(UC_ARM_REG_R0)
        raw = bytes(uc.mem_read(ptr, 32)).split(b"\x00", 1)[0].decode("ascii")
        recorded["set_text"].append((raw, uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))

    def on_bind(uc, *_args):
        recorded["bind"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))

    def on_align(uc, *_args):
        sp = uc.reg_read(UC_ARM_REG_SP)
        assert sp % 8 == 0
        (sp0,) = struct.unpack("<I", uc.mem_read(sp, 4))
        recorded["align"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R2), sp0))

    def on_show(uc, *_args):
        recorded["show"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))

    def on_small(uc, *_args):
        recorded["branch"].append(("small", uc.reg_read(UC_ARM_REG_R4), uc.reg_read(UC_ARM_REG_SP)))

    def on_large(uc, *_args):
        recorded["branch"].append(("large", uc.reg_read(UC_ARM_REG_R4), uc.reg_read(UC_ARM_REG_R6), uc.reg_read(UC_ARM_REG_R5), uc.reg_read(UC_ARM_REG_SP)))

    hooks = [
        emu._uc.hook_add(UC_HOOK_CODE, on_widget, begin=fb.widget, end=fb.widget),
        emu._uc.hook_add(UC_HOOK_CODE, on_set_text, begin=fb.set_text, end=fb.set_text),
        emu._uc.hook_add(UC_HOOK_CODE, on_bind, begin=fb.bind, end=fb.bind),
        emu._uc.hook_add(UC_HOOK_CODE, on_align, begin=fb.align, end=fb.align),
        emu._uc.hook_add(UC_HOOK_CODE, on_show, begin=fb.show, end=fb.show),
        emu._uc.hook_add(UC_HOOK_CODE, on_small, begin=fb.small, end=fb.small),
        emu._uc.hook_add(UC_HOOK_CODE, on_large, begin=fb.large, end=fb.large),
    ]
    try:
        sp_caller = 0xCFFF0000 - 0x200

        # Case 1: Pre-mount idle state (all zero except InitTask heartbeats = 0x03)
        emu.write(cfg.sd_mount_flag, b"\x00")
        emu.write(cfg.page0_record, b"\x00" * 44)
        emu.write(cfg.page0_record + 0x2B, b"\x03")
        emu.write(sp_caller + 0x4C, struct.pack("<H", 2))
        emu._uc.reg_write(UC_ARM_REG_SP, sp_caller)
        emu._uc.reg_write(UC_ARM_REG_LR, 0xE000F001)
        emu._uc.reg_write(UC_ARM_REG_R4, 1)
        emu._uc.reg_write(UC_ARM_REG_R8, id_tbl)
        emu._uc.reg_write(UC_ARM_REG_R9, sb_obj)
        emu._uc.emu_start(hook_addr | 1, 0xE000F000, count=50_000)

        assert [x[0] for x in recorded["set_text"]] == ["WL", "B03 F0 S0 C00", "ER", "00000000 P0 T0"]
        assert struct.unpack("<H", emu.read(sp_caller + 0x4C, 2))[0] == 6
        assert recorded["branch"] == [("small", 3, sp_caller)]

        # Case 2: Post-load state B=05, F=4, S=2, C=01, E=0x04370080, P=4, T=2 with r4=5 -> r4=7 (branches to large)
        for v in recorded.values():
            v.clear()
        emu.write(cfg.sd_mount_flag, b"\x04")
        p0 = bytearray(44)
        struct.pack_into("<I", p0, 0x00, 2)           # T = 2
        struct.pack_into("<I", p0, 0x04, 2)           # S = 2
        struct.pack_into("<I", p0, 0x0C, 1)           # C = 01
        struct.pack_into("<I", p0, 0x18, 4)           # P = 4
        struct.pack_into("<I", p0, 0x20, 0x04370080)  # E = 04370080
        p0[0x2B] = 5                                  # B = 05
        emu.write(cfg.page0_record, bytes(p0))
        emu.write(sp_caller + 0x4C, struct.pack("<H", 2))
        emu.write(id_tbl + 20, struct.pack("<HHHH", 0x5555, 0x6666, 0x7777, 0x8888))
        emu._uc.reg_write(UC_ARM_REG_SP, sp_caller)
        emu._uc.reg_write(UC_ARM_REG_LR, 0xE000F001)
        emu._uc.reg_write(UC_ARM_REG_R4, 5)
        emu._uc.reg_write(UC_ARM_REG_R5, 0x99)
        emu._uc.emu_start(hook_addr | 1, 0xE000F000, count=50_000)

        assert recorded["set_text"] == [
            ("WL", 2, 2),
            ("B05 F4 S2 C01", 3, 0),
            ("ER", 4, 2),
            ("04370080 P4 T2", 5, 0),
        ]
        assert struct.unpack("<H", emu.read(sp_caller + 0x4C, 2))[0] == 6
        assert recorded["branch"] == [("large", 7, fb.large_table, 0, sp_caller)]

        # Case 3: r4=2 (e.g. 1 lens attached) -> r4=4, branches to small with slot 2->6
        for v in recorded.values():
            v.clear()
        emu.write(sp_caller + 0x4C, struct.pack("<H", 2))
        emu.write(id_tbl + 8, struct.pack("<HHHH", 0x9999, 0xAAAA, 0xBBBB, 0xCCCC))
        emu._uc.reg_write(UC_ARM_REG_SP, sp_caller)
        emu._uc.reg_write(UC_ARM_REG_LR, 0xE000F001)
        emu._uc.reg_write(UC_ARM_REG_R4, 2)
        emu._uc.emu_start(hook_addr | 1, 0xE000F000, count=50_000)
        assert [x[0] for x in recorded["set_text"]] == ["WL", "B05 F4 S2 C01", "ER", "04370080 P4 T2"]
        assert struct.unpack("<H", emu.read(sp_caller + 0x4C, 2))[0] == 6
        assert recorded["branch"] == [("small", 4, sp_caller)]
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_telemetry_resident_gate_and_no_banner_card_patch() -> None:
    from zfc_prism.assembly import disassemble
    from zfc_prism.loader.nor_diag import install_nor_diag
    from zfc_prism.platform.zfc_181 import RESIDENT_CAVE_BASE, RESIDENT_CAVE_END, STOCK_EG_SIZE
    from zfc_prism.wlcp import unpack_wlcp

    fw_path = pathlib.Path(__file__).resolve().parent.parent / "inputs" / "Z_fc_0181.bin"
    if fw_path.exists():
        from zfc_prism.container import extract_eg_from_container

        stock_eg = extract_eg_from_container(fw_path.read_bytes(), verify_stock_hash=True)
        strict = True
    else:
        fb = FirmwareBannerConfig()
        buf = bytearray(b"\x00" * 0x520000)
        buf[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
        buf[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
        buf.extend(crc16_ccitt(bytes(buf)).to_bytes(2, "big"))
        stock_eg = bytes(buf)
        strict = False

    plan = Plan(stock_eg, tail_base=RESIDENT_CAVE_BASE, cave_end=RESIDENT_CAVE_END, strict=strict)
    syms = install_resident_loader(plan, ZfcLoaderConfig(), allow_unverified=True, telemetry_banner=True)
    assert "telemetry_hook_addr" in syms
    assert RESIDENT_CAVE_BASE <= syms["stub"] < RESIDENT_CAVE_END
    assert RESIDENT_CAVE_BASE <= syms["telemetry_hook_addr"] < RESIDENT_CAVE_END
    out_eg, report = plan.finish()
    assert len(out_eg) == len(stock_eg)
    if strict:
        assert len(out_eg) == STOCK_EG_SIZE
    gate = verify_build(out_eg, report)
    assert gate.passed is True, gate.errors

    # Verify both resident hook sites use native Thumb-2 b.w branches into the 0x1002D900 cave
    fb_site = FirmwareBannerConfig().site
    for site, sz in ((INITTASK_SLEEP_SITE, 8), (fb_site, 10)):
        insns = disassemble(out_eg[site - BASE : site - BASE + sz], site, thumb=True)
        assert insns[0].mnemonic == "b.w" and insns[0].size == 4

    blob, patch = build_card_patch(
        stock_eg,
        features=[install_nor_diag],
        strict=strict,
    )
    unpacked = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(unpacked.edits) == 0 and len(unpacked.init) == 1
    assert len(patch.edits) == 0


def test_firmware_banner_build_and_wlcp_roundtrip() -> None:
    fw_path = pathlib.Path(__file__).resolve().parent.parent / "inputs" / "Z_fc_0181.bin"
    if fw_path.exists():
        from zfc_prism.container import extract_eg_from_container

        stock_eg = extract_eg_from_container(fw_path.read_bytes(), verify_stock_hash=True)
        strict = True
    else:
        buf = bytearray(b"\x00" * 0x520000)
        buf[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
        buf[IMU_PATCH_SITE - BASE : IMU_PATCH_SITE - BASE + 10] = EXPECTED_IMU_PATCH_BYTES
        fb = FirmwareBannerConfig()
        buf[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
        buf.extend(crc16_ccitt(bytes(buf)).to_bytes(2, "big"))
        stock_eg = bytes(buf)
        strict = False

    plan = Plan(stock_eg, strict=strict)
    install_resident_loader(plan, ZfcLoaderConfig(), allow_unverified=True)
    out_eg, report = plan.finish()
    gate = verify_build(out_eg, report)
    assert gate.passed is True, gate.errors

    blob, patch = build_card_patch(
        stock_eg,
        features=[lambda p: install_firmware_banner(p, label="WL", value="PRISM")],
        strict=strict,
    )
    assert len(blob) > 64
    assert len(patch.edits) == 1 and patch.edits[0].address == FirmwareBannerConfig().site


def test_unicorn_firmware_banner_hook() -> None:
    stub_base = 0x10600000
    fb = FirmwareBannerConfig(
        widget=stub_base + 0x00,
        set_text=stub_base + 0x10,
        bind=stub_base + 0x20,
        align=stub_base + 0x30,
        show=stub_base + 0x40,
        small=stub_base + 0x50,
        large=stub_base + 0x60,
        large_table=0x10756D78,
    )
    emu = UnicornHarness()
    for off in (0x00, 0x10, 0x20, 0x30, 0x40):
        _install_bx_lr(emu, stub_base + off)
    # Small/large terminal targets pop nothing and return immediately to caller lr
    for off in (0x50, 0x60):
        _install_bx_lr(emu, stub_base + off)

    label_addr = DATA_BASE
    value_addr = DATA_BASE + 0x20
    hook_addr = LOADER_BASE
    emu.write(label_addr, b"WL\x00")
    emu.write(value_addr, b"PRISM\x00")
    hook_code = assemble(banner_hook_source(label_addr=label_addr, value_addr=value_addr, cfg=fb), hook_addr)
    emu.write(hook_addr, hook_code)

    # Set up synthetic widget ID pair table r8 and sb->0xc parent window pointer
    id_tbl = DATA_BASE + 0x100
    sb_obj = DATA_BASE + 0x200
    emu.write(id_tbl + 4, struct.pack("<HH", 0x1111, 0x2222))  # row 1 label/value widget ids
    emu.write(sb_obj + 0x0C, struct.pack("<I", 0xCAFE0001))

    recorded: dict[str, list[tuple[int, ...]]] = {"widget": [], "set_text": [], "bind": [], "align": [], "show": [], "branch": []}

    def on_widget(uc, *_args):
        wid, parent = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        recorded["widget"].append((wid, parent))
        uc.reg_write(UC_ARM_REG_R0, 0xBEEF0000 | wid)

    def on_set_text(uc, *_args):
        recorded["set_text"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))

    def on_bind(uc, *_args):
        recorded["bind"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))

    def on_align(uc, *_args):
        sp = uc.reg_read(UC_ARM_REG_SP)
        (sp0,) = struct.unpack("<I", uc.mem_read(sp, 4))
        recorded["align"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R2), sp0))

    def on_show(uc, *_args):
        recorded["show"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))

    def on_small(uc, *_args):
        recorded["branch"].append(("small", uc.reg_read(UC_ARM_REG_R4)))

    def on_large(uc, *_args):
        recorded["branch"].append(("large", uc.reg_read(UC_ARM_REG_R4), uc.reg_read(UC_ARM_REG_R6), uc.reg_read(UC_ARM_REG_R5)))

    hooks = [
        emu._uc.hook_add(UC_HOOK_CODE, on_widget, begin=fb.widget, end=fb.widget),
        emu._uc.hook_add(UC_HOOK_CODE, on_set_text, begin=fb.set_text, end=fb.set_text),
        emu._uc.hook_add(UC_HOOK_CODE, on_bind, begin=fb.bind, end=fb.bind),
        emu._uc.hook_add(UC_HOOK_CODE, on_align, begin=fb.align, end=fb.align),
        emu._uc.hook_add(UC_HOOK_CODE, on_show, begin=fb.show, end=fb.show),
        emu._uc.hook_add(UC_HOOK_CODE, on_small, begin=fb.small, end=fb.small),
        emu._uc.hook_add(UC_HOOK_CODE, on_large, begin=fb.large, end=fb.large),
    ]
    try:
        from unicorn.arm_const import UC_ARM_REG_R9

        # Case 1: r4=1 (<6) -> increments r4->2, slot 2->4, branches to small
        sp_caller = 0xCFFF0000 - 0x200
        emu.write(sp_caller + 0x4C, struct.pack("<H", 2))
        emu._uc.reg_write(UC_ARM_REG_SP, sp_caller)
        emu._uc.reg_write(UC_ARM_REG_LR, 0xE000F001)
        emu._uc.reg_write(UC_ARM_REG_R4, 1)
        emu._uc.reg_write(UC_ARM_REG_R8, id_tbl)
        emu._uc.reg_write(UC_ARM_REG_R9, sb_obj)
        emu._uc.emu_start(hook_addr | 1, 0xE000F000, count=20_000)

        (new_slot,) = struct.unpack("<H", emu.read(sp_caller + 0x4C, 2))
        assert new_slot == 4
        assert recorded["widget"] == [(0x1111, 0xCAFE0001), (0x2222, 0xCAFE0001)]
        assert recorded["set_text"] == [(label_addr, 2, 2), (value_addr, 3, 0)]
        assert recorded["bind"] == [(0xBEEF1111, 2), (0xBEEF2222, 3)]
        assert recorded["align"] == [(0xBEEF1111, 0, 1), (0xBEEF2222, 1, 0)]
        assert recorded["show"] == [(0xBEEF1111, 1), (0xBEEF2222, 1)]
        assert recorded["branch"] == [("small", 2)]

        # Case 2: r4=7 (>=7) -> skips widget lookup, branches to large with r6=large_table, r5=0, CPSR Z=0
        recorded["branch"].clear()
        emu._uc.reg_write(UC_ARM_REG_SP, sp_caller)
        emu._uc.reg_write(UC_ARM_REG_LR, 0xE000F001)
        emu._uc.reg_write(UC_ARM_REG_R4, 7)
        emu._uc.reg_write(UC_ARM_REG_R5, 0x99)
        emu._uc.emu_start(hook_addr | 1, 0xE000F000, count=20_000)
        assert recorded["branch"] == [("large", 7, fb.large_table, 0)]
        assert (emu._uc.reg_read(UC_ARM_REG_CPSR) & (1 << 30)) == 0
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_unicorn_nor_diag_module_dumps_boot_and_imu() -> None:
    from zfc_prism.loader.nor_diag import (
        IMU_SELECTOR_ADDR,
        NOR_BOOT_BASE,
        NOR_BOOT_SIZE,
        analyze_nor_boot,
        install_nor_diag,
    )

    emu, syms, cfg = _setup_full_loader()
    for a in (cfg.memset_zero, cfg.fs_set_path, cfg.fs_open, cfg.fs_close, cfg.fs_read, cfg.fd_close, cfg.fd_write, cfg.pool_alloc, cfg.pool_free):
        assert a is not None
        _install_bx_lr(emu, a, arm=False)
    for a in (cfg.memcpy_arm, cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    emu.write(cfg.cpu_count, struct.pack("<I", 1))
    emu.write(cfg.page0_record, b"\x00" * 44)
    emu.write(IMU_SELECTOR_ADDR, struct.pack("<I", 0x00007701))

    # Populate synthetic 128 KiB NOR boot block at 0x10000000..0x1001FFFF
    nor_blob = bytearray((i * 13 + 7) & 0xFF for i in range(NOR_BOOT_SIZE))
    struct.pack_into("<4I", nor_blob, 0, 0xEA00000E, 0xE59FF018, 0xE59FF018, 0xE59FF018)
    nor_blob[0x1000:0x100F] = b"DSC BootLoader\x00"
    nor_blob[0x1020:0x1024] = b"SAPP"
    struct.pack_into("<I", nor_blob, 0x2000, 0x0428201C)
    emu.write(NOR_BOOT_BASE, bytes(nor_blob))

    fb = FirmwareBannerConfig()
    emu.write(fb.site, fb.expected_site_bytes)
    emu.write(fb.site + cfg.dram_alias, fb.expected_site_bytes)

    synth_stock = bytearray(b"\x00" * 0x520000)
    synth_stock[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
    synth_stock[IMU_PATCH_SITE - BASE : IMU_PATCH_SITE - BASE + 10] = EXPECTED_IMU_PATCH_BYTES
    synth_stock[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
    synth_stock.extend(crc16_ccitt(bytes(synth_stock)).to_bytes(2, "big"))

    wlcp_blob, _ = build_card_patch(
        bytes(synth_stock),
        features=[
            lambda p: install_firmware_banner(p, label="WL", value="DIAG"),
            lambda p: install_nor_diag(p, cfg),
        ],
        strict=False,
    )

    state = {"heap": 0xC2300000, "files": {"A:\\ZFC\\WL.PAT": wlcp_blob}, "fds": {}, "next_fd": 7, "cursor": {}}
    hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    try:
        assert emu.call_thumb(syms["run_once"], max_insns=600_000).r0 == 1
        assert struct.unpack("<I", emu.read(cfg.cell_addr, 4))[0] == 1
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=01\r\n"

        dumped = bytes(state["files"]["A:\\ZFC\\NORBOOT.BIN"])
        diag_txt = bytes(state["files"]["A:\\ZFC\\DIAG.TXT"]).decode("ascii")
        assert dumped == bytes(nor_blob)
        assert "IMU=01\r\n" in diag_txt
        assert "IMU_WORD=00007701\r\n" in diag_txt
        assert "CPU=00000001\r\n" in diag_txt
        assert "BL0=EA00000E\r\n" in diag_txt
        assert "BL1=E59FF018\r\n" in diag_txt
        assert "DUMP=00020000\r\n" in diag_txt

        analysis = analyze_nor_boot(dumped, diag_text=diag_txt)
        assert analysis["is_blank"] is False
        assert analysis["has_gpio_0428201c"] is True
        assert hex(NOR_BOOT_BASE + 0x1020) in analysis["sapp_marker_vas"]
        assert analysis["diag"]["imu_selector"] == 1
        assert analysis["diag"]["cpu_count"] == 1
        assert analysis["diag"]["dump_bytes"] == NOR_BOOT_SIZE
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_rebuild_container_roundtrip_and_cli_builds(tmp_path: pathlib.Path) -> None:
    fw_path = pathlib.Path(__file__).resolve().parent.parent / "inputs" / "Z_fc_0181.bin"
    if not fw_path.exists():
        return

    from zfc_prism.cli import main as cli_main
    from zfc_prism.container import decode_container_bytes
    from zfc_prism.wlcp import unpack_wlcp

    res_dir = tmp_path / "resident"
    probe_dir = tmp_path / "probe"
    card_pat = tmp_path / "card" / "ZFC" / "WL.PAT"
    assert cli_main(["build-resident", "--firmware", str(fw_path), "--out-dir", str(res_dir)]) == 0
    assert cli_main(["build-probe", "--firmware", str(fw_path), "--out-dir", str(probe_dir)]) == 0
    assert cli_main(["build-diag-card", "--firmware", str(fw_path), "--out", str(card_pat)]) == 0

    rebuilt_bin = (res_dir / "Z_fc_0181.unkeyed_container.bin").read_bytes()
    assert not (res_dir / "Z_fc_0181.bin").exists()
    assert not (probe_dir / "Z_fc_0181.bin").exists()
    assert (probe_dir / "Z_fc_0181.unkeyed_container.bin").exists()
    assert (res_dir / "EG198581.BIN").read_bytes() == (res_dir / "eg1985_018100_loader.bi").read_bytes()
    assert (probe_dir / "EG198581.BIN").read_bytes() == (probe_dir / "eg1985_018100_probe.bi").read_bytes()
    orig_info = decode_container_bytes(fw_path.read_bytes())
    new_info = decode_container_bytes(rebuilt_bin)
    assert [m.name for m in new_info.modules] == [m.name for m in orig_info.modules]
    assert new_info.modules[0].payload == orig_info.modules[0].payload
    assert new_info.modules[1].payload == orig_info.modules[1].payload
    assert new_info.modules[2].raw_with_crc == (res_dir / "eg1985_018100_loader.bi").read_bytes()
    assert new_info.package_crc_stored == new_info.package_crc_calc

    patch = unpack_wlcp(card_pat.read_bytes(), expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(patch.init) == 1 and len(patch.edits) == 1


def test_unicorn_inittask_stub_waits_for_sd_mount_then_loads() -> None:
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0

    emu, syms, cfg = _setup_full_loader()
    for a in (
        cfg.sleep_ms,
        cfg.memset_zero,
        cfg.fs_set_path,
        cfg.fs_open,
        cfg.fs_close,
        cfg.fs_read,
        cfg.fd_close,
        cfg.fd_write,
        cfg.pool_alloc,
        cfg.pool_free,
    ):
        assert a is not None
        _install_bx_lr(emu, a, arm=False)
    for a in (cfg.memcpy_arm, cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    # Terminate each stub iteration cleanly when jumping back to INITTASK_SLEEP_SITE
    assert cfg.inittask_site is not None and cfg.sd_mount_flag is not None
    _install_bx_lr(emu, cfg.inittask_site, arm=False)

    emu.write(cfg.cpu_count, struct.pack("<I", 1))
    emu.write(cfg.page0_record, b"\x00" * 44)
    emu.write(cfg.sd_mount_flag, b"\x00")

    fb = FirmwareBannerConfig()
    emu.write(fb.site, fb.expected_site_bytes)
    emu.write(fb.site + cfg.dram_alias, fb.expected_site_bytes)

    synth_stock = bytearray(b"\x00" * 0x520000)
    synth_stock[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
    synth_stock[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
    synth_stock.extend(crc16_ccitt(bytes(synth_stock)).to_bytes(2, "big"))
    wlcp_blob, _ = build_card_patch(
        bytes(synth_stock),
        features=[lambda p: install_firmware_banner(p, label="WL", value="PRISM")],
        strict=False,
    )

    state = {"heap": 0xC2300000, "files": {"A:\\ZFC\\WL.PAT": wlcp_blob}, "fds": {}, "next_fd": 7, "cursor": {}}
    hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    sleep_args: list[int] = []

    def on_sleep(uc, *_args):
        sleep_args.append(uc.reg_read(UC_ARM_REG_R0))

    hooks.append(emu._uc.hook_add(UC_HOOK_CODE, on_sleep, begin=cfg.sleep_ms, end=cfg.sleep_ms))
    sp_init = 0xCFFF0000 - 0x100

    def step_stub() -> None:
        emu._uc.reg_write(UC_ARM_REG_SP, sp_init)
        emu._uc.emu_start(syms["stub"] | 1, cfg.inittask_site, count=200_000)
        assert emu._uc.reg_read(UC_ARM_REG_SP) == sp_init
        assert emu._uc.reg_read(UC_ARM_REG_R4) == 1000

    try:
        emu._uc.reg_write(UC_ARM_REG_R4, 1000)
        # 1. Before SD mounts (sd_mount_flag == 0): stub sleeps 1000ms, increments total beat (+0x2B), does NOT increment ticks or load
        step_stub()
        assert struct.unpack("<4I", emu.read(cfg.page0_record, 16)) == (0, 0, 0, 0)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 1

        # 2. Mount SD (FAT32 -> 3): tick 1 (< start_ticks=2) does not load yet
        emu.write(cfg.sd_mount_flag, b"\x03")
        step_stub()
        assert struct.unpack("<4I", emu.read(cfg.page0_record, 16)) == (1, 0, 0, 0)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 2

        # 3. Tick 2 (== start_ticks=2): loads WL.PAT, applies banner edit, writes WL.LOG=S=01, latches state=2
        step_stub()
        ticks, st, alloc_base, cell_val = struct.unpack("<4I", emu.read(cfg.page0_record, 16))
        assert (ticks, st, cell_val) == (2, 2, 1)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 3
        assert alloc_base != 0 and alloc_base % 0x10000 == 0
        assert emu.read(fb.site + cfg.dram_alias, len(fb.expected_site_bytes)) != fb.expected_site_bytes
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=01\r\n"

        # 4. Subsequent tick stays latched cleanly
        step_stub()
        assert struct.unpack("<2I", emu.read(cfg.page0_record, 8)) == (2, 2)
        assert emu.read(cfg.page0_record + 0x2B, 1)[0] == 4
        assert sleep_args == [1000, 1000, 1000, 1000]
    finally:
        for hk in hooks:
            emu._uc.hook_del(hk)


def test_minimal_cave_probe_build_and_unicorn() -> None:
    from zfc_prism.assembly import disassemble
    from zfc_prism.loader.firmware_banner import FW_C_LABEL_ADDR, install_minimal_cave_probe
    from zfc_prism.platform.zfc_181 import RESIDENT_CAVE_BASE, RESIDENT_CAVE_END, STOCK_EG_SIZE

    fw_path = pathlib.Path(__file__).resolve().parent.parent / "inputs" / "Z_fc_0181.bin"
    fb = FirmwareBannerConfig()
    if fw_path.exists():
        from zfc_prism.container import extract_eg_from_container

        stock_eg = extract_eg_from_container(fw_path.read_bytes(), verify_stock_hash=True)
        strict = True
    else:
        buf = bytearray(b"\x00" * 0x520000)
        buf[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
        buf[FW_C_LABEL_ADDR - BASE : FW_C_LABEL_ADDR - BASE + 2] = b"C\x00"
        buf.extend(crc16_ccitt(bytes(buf)).to_bytes(2, "big"))
        stock_eg = bytes(buf)
        strict = False

    plan = Plan(stock_eg, tail_base=RESIDENT_CAVE_BASE, cave_end=RESIDENT_CAVE_END, strict=strict)
    syms = install_minimal_cave_probe(plan, marker_char="Z")
    assert syms["marker_addr"] == FW_C_LABEL_ADDR
    assert syms["hook_addr"] == RESIDENT_CAVE_BASE

    out_eg, report = plan.finish()
    assert len(out_eg) == len(stock_eg)
    if strict:
        assert len(out_eg) == STOCK_EG_SIZE
    gate = verify_build(out_eg, report)
    assert gate.passed is True, gate.errors

    assert out_eg[FW_C_LABEL_ADDR - BASE : FW_C_LABEL_ADDR - BASE + 1] == b"Z"
    insns = disassemble(out_eg[fb.site - BASE : fb.site - BASE + 10], fb.site, thumb=True)
    assert insns[0].mnemonic == "b.w" and insns[0].size == 4
    assert int(insns[0].op_str.lstrip("#"), 0) == RESIDENT_CAVE_BASE

    # Layer 2: execute from fb.site through the 0x1002D900 cave passthrough in Unicorn
    emu = UnicornHarness()
    emu.write(syms["hook_addr"], out_eg[syms["hook_addr"] - BASE : syms["hook_addr"] - BASE + syms["hook_size"]])
    emu.write(fb.site, out_eg[fb.site - BASE : fb.site - BASE + 10])

    # Small path: r4=1 (<6) -> stops at fb.small with r4 preserved
    emu._uc.reg_write(UC_ARM_REG_R4, 1)
    emu._uc.reg_write(UC_ARM_REG_R5, 0x77)
    emu._uc.reg_write(UC_ARM_REG_R6, 0x88)
    emu._uc.emu_start(fb.site | 1, fb.small, count=1_000)
    assert emu._uc.reg_read(UC_ARM_REG_R4) == 1
    assert emu._uc.reg_read(UC_ARM_REG_R5) == 0x77
    assert emu._uc.reg_read(UC_ARM_REG_R6) == 0x88

    # Large path (r4=6): stops at fb.large with r6=large_table, r5=0, Z=1
    emu._uc.reg_write(UC_ARM_REG_R4, 6)
    emu._uc.reg_write(UC_ARM_REG_R5, 0x99)
    emu._uc.reg_write(UC_ARM_REG_R6, 0x11)
    emu._uc.emu_start(fb.site | 1, fb.large, count=1_000)
    assert emu._uc.reg_read(UC_ARM_REG_R4) == 6
    assert emu._uc.reg_read(UC_ARM_REG_R5) == 0
    assert emu._uc.reg_read(UC_ARM_REG_R6) == fb.large_table
    assert (emu._uc.reg_read(UC_ARM_REG_CPSR) & (1 << 30)) != 0

    # Large path (r4=7): stops at fb.large with r6=large_table, r5=0, Z=0
    emu._uc.reg_write(UC_ARM_REG_R4, 7)
    emu._uc.reg_write(UC_ARM_REG_R5, 0x99)
    emu._uc.reg_write(UC_ARM_REG_R6, 0x11)
    emu._uc.emu_start(fb.site | 1, fb.large, count=1_000)
    assert emu._uc.reg_read(UC_ARM_REG_R4) == 7
    assert emu._uc.reg_read(UC_ARM_REG_R5) == 0
    assert emu._uc.reg_read(UC_ARM_REG_R6) == fb.large_table
    assert (emu._uc.reg_read(UC_ARM_REG_CPSR) & (1 << 30)) == 0


def test_firmware_management_eg198581_native_path_unicorn(tmp_path: pathlib.Path) -> None:
    """Verify real FirmwareManagement.c wildcard, kind=2 menu parser, and CRC16 paths in Unicorn."""
    fw_path = pathlib.Path(__file__).resolve().parent.parent / "inputs" / "Z_fc_0181.bin"
    if not fw_path.exists():
        return

    import unicorn as uc
    from zfc_prism.cli import main as cli_main
    from zfc_prism.container import extract_eg_from_container
    from zfc_prism.platform.zfc_181 import DEFAULT_MAX_CAPACITY, STOCK_EG_SIZE, UPDATE_FILENAME

    out_dir = tmp_path / "resident"
    assert (
        cli_main(
            [
                "build-resident",
                "--telemetry-banner",
                "--firmware",
                str(fw_path),
                "--out-dir",
                str(out_dir),
            ]
        )
        == 0
    )
    eg198581_bytes = (out_dir / UPDATE_FILENAME).read_bytes()
    assert len(eg198581_bytes) == STOCK_EG_SIZE

    stock_eg = extract_eg_from_container(fw_path.read_bytes(), verify_stock_hash=True)
    mu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
    mu.mem_map(BASE, 0x0220_0000)
    mu.mem_write(BASE, stock_eg)
    mu.mem_map(0xC000_0000, 0x0300_0000)
    src, dst, length, _ = struct.unpack_from("<4I", stock_eg, 0x14000)
    mu.mem_write(dst, stock_eg[src - BASE : src - BASE + length])

    stop_pc = BASE
    scratch_base = 0xC2E0_0000
    mu.mem_write(0xC2A2_ED8C, struct.pack("<I", 0x11FA_1DE1))  # RVCT __ctype_table

    # Part A: Check FirmwareManagement wildcard table 0x11685500 and real matcher 0x101CDBAE
    tbl_off = 0x11685500 - BASE
    entries = [struct.unpack_from("<3I", stock_eg, tbl_off + i * 12) for i in range(4)]
    assert entries[1][0] == 2 and entries[1][2] == 0
    assert entries[2][0] == 4 and entries[2][2] == 0
    pat_eg_va = entries[1][1]
    pat_zfc_va = entries[2][1]
    assert stock_eg[pat_eg_va - BASE : pat_eg_va - BASE + 13] == b"EG1985??.BIN\x00"
    assert stock_eg[pat_zfc_va - BASE : pat_zfc_va - BASE + 13] == b"Z_FC_???.BIN\x00"

    def run_wildcard(pattern_va: int, filename: str) -> int:
        name_va = scratch_base
        mu.mem_write(name_va, filename.encode("ascii") + b"\x00")
        mu.reg_write(UC_ARM_REG_SP, 0xC010_0000)
        mu.reg_write(UC_ARM_REG_R0, 0)
        mu.reg_write(UC_ARM_REG_R1, pattern_va)
        mu.reg_write(UC_ARM_REG_R2, name_va)
        mu.reg_write(UC_ARM_REG_LR, stop_pc | 1)
        mu.emu_start(0x101CDBAE | 1, stop_pc, count=50_000)
        return mu.reg_read(UC_ARM_REG_R0)

    # exFAT has no 8.3 alias so 9-char stem Z_fc_0181.bin fails Z_FC_???.BIN, while FAT32 8.3 alias matches.
    assert run_wildcard(pat_zfc_va, "Z_fc_0181.bin") == 0
    assert run_wildcard(pat_zfc_va, "Z_FC_0~1.BIN") == 1
    assert run_wildcard(pat_eg_va, UPDATE_FILENAME) == 1

    # Part B: Execute real kind=2 menu validator 0x101CBF24 against EG198581.BIN
    mu.mem_write(0xC259_4C90 + 0x04, struct.pack("<I", BASE))
    mu.mem_write(0xC259_4C90 + 0x10, struct.pack("<I", DEFAULT_MAX_CAPACITY))
    mu.mem_write(0xC18C_7B0C + 0x04, struct.pack("<I", scratch_base))
    dir_entry_va = scratch_base + 0x10000
    mu.mem_write(dir_entry_va + 0x218, struct.pack("<I", len(eg198581_bytes)))

    file_pos = {"off": 0}

    def fs_hook(u: uc.Uc, addr: int, _size: int, _data: object) -> None:
        a = addr & ~1
        if a == 0x1033_7232:
            file_pos["off"] = u.reg_read(UC_ARM_REG_R1)
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(uc.arm_const.UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif a == 0x1033_7224:
            dst_ptr = u.reg_read(UC_ARM_REG_R1)
            cnt = u.reg_read(UC_ARM_REG_R2)
            out_cnt_ptr = u.reg_read(UC_ARM_REG_R3)
            chunk = eg198581_bytes[file_pos["off"] : file_pos["off"] + cnt]
            u.mem_write(dst_ptr, chunk)
            u.mem_write(out_cnt_ptr, struct.pack("<I", len(chunk)))
            u.reg_write(UC_ARM_REG_R0, 0x0437_0080)
            u.reg_write(uc.arm_const.UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    hk = mu.hook_add(UC_HOOK_CODE, fs_hook, begin=0x1033_7220, end=0x1033_7240)
    try:
        mu.reg_write(UC_ARM_REG_SP, 0xC010_0000)
        mu.reg_write(UC_ARM_REG_R0, dir_entry_va)
        mu.reg_write(UC_ARM_REG_R1, 0x1234)
        mu.reg_write(UC_ARM_REG_LR, stop_pc | 1)
        mu.emu_start(0x101C_BF24 | 1, stop_pc, count=50_000)
        assert mu.reg_read(UC_ARM_REG_R0) == 1
        assert mu.mem_read(0xC259_52F8 + 0x0C, 1)[0] == 3  # module_type == C
        assert struct.unpack("<I", mu.mem_read(0xC259_52F8 + 0x08, 4))[0] == 1  # module_count == 1
        assert bytes(mu.mem_read(0xC259_52F8 + 0x0D, 6)) == b"01.81\x00"
    finally:
        mu.hook_del(hk)

    # Part C: Execute real update-loader CRC16 verifier 0x101D2460 against EG198581.BIN
    mu.mem_write(BASE, eg198581_bytes)
    mu.reg_write(UC_ARM_REG_SP, 0xC010_0000)
    mu.reg_write(UC_ARM_REG_R0, len(eg198581_bytes))
    mu.reg_write(UC_ARM_REG_R1, BASE)
    mu.reg_write(UC_ARM_REG_LR, stop_pc | 1)
    mu.emu_start(0x101D_2460 | 1, stop_pc)
    assert mu.reg_read(UC_ARM_REG_R0) == 0



def _install_icm_hooks(
    emu: UnicornHarness,
    icm_base: int,
    samples: list[bytes],
    *,
    missing_response: str | None = None,
) -> tuple[list[int], dict]:
    """Install Unicorn MEM hooks emulating the QEMU ICM-42605 I2C test channel.

    Models the register semantics in ``nikon-z30-display.c`` ``z30_i2c_access``:
    CTRL(0x00)/STATUS(0x04)/ADDRESS(0x08)/DATA(0x0c)/ISR(0x10)/TRANSFER_SIZE(0x14).
    """
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE

    st = {
        "ctrl": 0,
        "status": 0,
        "isr": 0,
        "transfer_size": 0,
        "tx": [],          # bytes written to DATA since last FIFO_CLEAR
        "transfers": [],   # tx snapshot at each ADDRESS-write transaction trigger
        "rx": bytearray(),
        "sample_idx": 0,
    }
    emu.map_region(icm_base, 0x1000)

    def on_write(uc, access, addr, size, value, _ud):
        if access != UC_MEM_WRITE:
            return
        off = addr - icm_base
        if off == 0x00:  # CTRL
            if value & 0x40:  # FIFO_CLEAR
                st["tx"] = []
            st["ctrl"] = value & ~0x40
        elif off == 0x0c:  # DATA write -> tx queue
            st["tx"].append(value & 0xFF)
        elif off == 0x14:  # TRANSFER_SIZE
            st["transfer_size"] = value
        elif off == 0x10:  # ISR write -> clear bits
            st["isr"] &= ~value
            uc.mem_write(icm_base + 0x10, struct.pack("<I", st["isr"]))
        elif off == 0x08:  # ADDRESS write -> trigger transaction
            if st["ctrl"] & 0x02:  # MASTER
                st["transfers"].append(bytes(st["tx"]))
                if missing_response is not None:
                    st["isr"] = 4 if missing_response == "nack" else 0
                    uc.mem_write(icm_base + 0x10, struct.pack("<I", st["isr"]))
                    return
                if st["ctrl"] & 0x01:  # READ
                    n = st["transfer_size"]
                    s = samples[st["sample_idx"] % len(samples)]
                    st["sample_idx"] += 1
                    st["rx"] = bytearray(s[:n])
                    st["status"] |= 0x20  # RX_VALID
                    st["transfer_size"] = 0
                    if st["rx"]:
                        uc.mem_write(icm_base + 0x0c, struct.pack("<I", st["rx"][0]))
                else:  # WRITE
                    st["status"] |= 0x40  # TX_VALID
                st["isr"] |= 0x01  # DONE
                uc.mem_write(icm_base + 0x10, struct.pack("<I", st["isr"]))
                uc.mem_write(icm_base + 0x04, struct.pack("<I", st["status"]))
                uc.mem_write(icm_base + 0x14, struct.pack("<I", st["transfer_size"]))

    def on_read(uc, access, addr, size, value, _ud):
        off = addr - icm_base
        if off == 0x0c:  # DATA read -> provide current byte, then advance
            if st["rx"]:
                # Unicorn latches the value we mem_write here (the hook's write is
                # visible to the in-flight read), so provide the CURRENT byte first.
                uc.mem_write(icm_base + 0x0c, struct.pack("<I", st["rx"][0]))
                st["rx"].pop(0)
                if not st["rx"]:
                    st["status"] &= ~0x20  # RX_VALID cleared
                    uc.mem_write(icm_base + 0x04, struct.pack("<I", st["status"]))
            else:
                uc.mem_write(icm_base + 0x0c, struct.pack("<I", 0))

    hooks = [
        emu._uc.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=icm_base, end=icm_base + 0x1F),
        emu._uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=icm_base, end=icm_base + 0x1F),
    ]
    return hooks, st


def test_unicorn_gyro_card_module_captures_timestamped_samples() -> None:
    from zfc_prism.loader.gyro_card import ICM_BASE, install_gyro_card

    emu, syms, cfg = _setup_full_loader()
    for a in (cfg.memset_zero, cfg.fs_set_path, cfg.fs_open, cfg.fs_close, cfg.fs_read, cfg.fd_close, cfg.fd_write, cfg.pool_alloc, cfg.pool_free):
        assert a is not None
        _install_bx_lr(emu, a, arm=False)
    for a in (cfg.memcpy_arm, cfg.ipi_lock, cfg.ipi_unlock, cfg.ipi_call, cfg.ipi_wait_done):
        assert a is not None
        _install_bx_lr(emu, a, arm=True)

    emu.write(cfg.cpu_count, struct.pack("<I", 1))
    emu.write(cfg.page0_record, b"\x00" * 44)

    fb = FirmwareBannerConfig()
    emu.write(fb.site, fb.expected_site_bytes)
    emu.write(fb.site + cfg.dram_alias, fb.expected_site_bytes)

    # Synthetic 12-byte IMU samples (accel 3x int16 BE + gyro 3x int16 BE), 8 samples.
    samples = [struct.pack(">6h", i, i + 1, i + 2, 100 + i, 101 + i, 102 + i) for i in range(8)]

    synth_stock = bytearray(b"\x00" * 0x520000)
    synth_stock[INITTASK_SLEEP_SITE - BASE : INITTASK_SLEEP_SITE - BASE + 8] = EXPECTED_INITTASK_SLEEP_BYTES
    synth_stock[IMU_PATCH_SITE - BASE : IMU_PATCH_SITE - BASE + 10] = EXPECTED_IMU_PATCH_BYTES
    synth_stock[fb.site - BASE : fb.site - BASE + 10] = fb.expected_site_bytes
    synth_stock.extend(crc16_ccitt(bytes(synth_stock)).to_bytes(2, "big"))

    wlcp_blob, _ = build_card_patch(
        bytes(synth_stock),
        features=[
            lambda p: install_firmware_banner(p, label="WL", value="GYRO"),
            lambda p: install_gyro_card(p, cfg),
        ],
        strict=False,
    )

    state = {"heap": 0xC2300000, "files": {"A:\\ZFC\\WL.PAT": wlcp_blob}, "fds": {}, "next_fd": 7, "cursor": {}}
    fs_hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    icm_hooks, icm_st = _install_icm_hooks(emu, ICM_BASE, samples)
    try:
        assert emu.call_thumb(syms["run_once"], max_insns=600_000).r0 == 1
        assert struct.unpack("<I", emu.read(cfg.cell_addr, 4))[0] == 1
        assert bytes(state["files"]["A:\\ZFC\\WL.LOG"]) == b"S=01\r\n"

        gyro_bin = bytes(state["files"]["A:\\ZFC\\GYRO.BIN"])
        assert len(gyro_bin) == 8 * 16
        for i in range(8):
            ts = struct.unpack("<I", gyro_bin[i * 16 : i * 16 + 4])[0]
            raw = gyro_bin[i * 16 + 4 : i * 16 + 16]
            assert ts == i
            assert raw == samples[i]

        # ICM-42605 config writes were issued: GYRO_CONFIG0=0x27, ACCEL_CONFIG0=0x47, PWR_MGMT0=0x0f
        tx = icm_st["transfers"]
        assert tx[0] == bytes([0x4F, 0x27])
        assert tx[1] == bytes([0x50, 0x47])
        assert tx[2] == bytes([0x4E, 0x0F])
        # select_reg(0x1f) for each sample follows the three config writes
        assert tx[3] == bytes([0x1F])
        assert tx[4] == bytes([0x1F])
        assert icm_st["sample_idx"] == 8
    finally:
        for hk in fs_hooks + icm_hooks:
            emu._uc.hook_del(hk)


@pytest.mark.parametrize("clocked", [False, True])
@pytest.mark.parametrize("fault", [None, "nack", "timeout", "short-read"])
def test_gyro_startup_card_exact_bytes_and_failed_reads(fault, clocked):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    from zfc_prism.loader.gyro_card import CLOCK_READER, GYRO_BIN_PATH, ICM_BASE, install_gyro_card
    from zfc_prism.wlcp import unpack_wlcp

    # This init-only feature has no stock-byte edits. Link against a CRC-valid
    # test image and require byte identity with the official-container CLI output.
    blob, _ = build_card_patch(bytes(4), features=[lambda p: install_gyro_card(p, clocked=clocked)], strict=False)
    digest = ("ed8faf8b11cd80690239e1c18b981e7eb2cab9e4c90763ee18a625745edc6e1b" if clocked
              else "feec80348b704a512a9086b55e6d4079b187cab986f428f433c24593a3c12645")
    assert hashlib.sha256(blob).hexdigest() == digest
    card = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert not card.edits and len(card.relocs) == 1
    entry, = card.init
    base = CHECK_BASES[0]
    data = relocate(card.tail, card.relocs, base - card.link_base)
    dis = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    assert sum(i.size for i in dis.disasm(data[entry:], base + entry)) == len(data) - entry

    cfg = ZfcLoaderConfig()
    emu = UnicornHarness()
    emu.write(base, data)
    for addr in (cfg.memset_zero, cfg.fs_set_path, cfg.fs_open, cfg.fs_read, cfg.fd_write,
                 cfg.fd_close, cfg.pool_alloc, cfg.pool_free):
        _install_bx_lr(emu, addr)
    _install_bx_lr(emu, cfg.memcpy_arm, arm=True)
    state = dict(heap=DATA_BASE, files={}, fds={}, next_fd=7, cursor={})
    emu.map_region(DATA_BASE, 0x1000)
    samples = [struct.pack(">6h", i, -i, 8192, -1000*i, 511*i, -1) for i in range(8)]
    if fault == "short-read":
        samples[-1] = samples[-1][:-1]
    hooks = _install_fs_and_pool_hooks(emu, cfg, state)
    times = [(1 << 32) - 3 + i*i for i in range(8)]
    output = GYRO_BIN_PATH
    if clocked:
        output = GYRO_BIN_PATH.replace(".BIN", ".TS6")
        _install_bx_lr(emu, CLOCK_READER)
        ticks = iter(times)

        def on_clock(uc, *_args):
            uc.mem_write(uc.reg_read(UC_ARM_REG_R0), struct.pack("<Q", next(ticks)))

        hooks.append(emu._uc.hook_add(UC_HOOK_CODE, on_clock, begin=CLOCK_READER, end=CLOCK_READER))
    icm, _ = _install_icm_hooks(emu, ICM_BASE, samples,
                                missing_response=fault if fault in ("timeout", "nack") else None)
    try:
        result = emu.call_thumb(base + entry)
        assert result.callee_saved_ok and result.sp_after == result.sp_before
        if fault is None:
            assert state["files"][output] == b"".join(
                (struct.pack("<Q", times[i]) if clocked else struct.pack("<I", i)) + raw for i, raw in enumerate(samples))
        else:
            assert output not in state["files"]
    finally:
        for hook in hooks + icm:
            emu._uc.hook_del(hook)
