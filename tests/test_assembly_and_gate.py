"""Offline tests for Keystone assembly, Capstone disassembly gate, and Thumb/ARM safety."""

from __future__ import annotations

import pytest

from zfc_prism.assembly import assemble, branch_jump, constant, disassemble, invoke, jump
from zfc_prism.plan import Plan
from zfc_prism.platform.zfc_181 import BASE, crc16_ccitt
from zfc_prism.verify.static_gate import verify_build


def _synthetic_stock() -> bytes:
    payload = bytearray(b"\x00\xbf" * 0x8000)  # 64 KiB of Thumb NOPs, 4-byte aligned
    return bytes(payload) + crc16_ccitt(bytes(payload)).to_bytes(2, "big")


def test_invoke_thumb_and_arm_bit0_semantics() -> None:
    thumb_asm = invoke(0x10218AD6, thumb=True)
    arm_asm = invoke(0x10198A48, thumb=False)
    # Thumb target must set bit 0 (0x8AD7); ARM target must clear bit 0 (0x8A48)
    assert f"#{0x8AD7}" in thumb_asm
    assert f"#{0x8A48}" in arm_asm

    code = assemble(thumb_asm + arm_asm + "bx lr;", 0x10030000)
    insns = disassemble(code, 0x10030000, thumb=True)
    assert any(i.mnemonic == "blx" for i in insns)


def test_short_branch_overflow_is_rejected() -> None:
    # Over 126 bytes between cbz and target -> Keystone silently wraps unless guarded
    nops = "nop; " * 80
    bad_src = f"cbz r0, far_lbl; {nops} far_lbl: bx lr;"
    with pytest.raises(ValueError, match="cannot reach"):
        assemble(bad_src, 0x10030000)

    good_src = f"cmp r0, #0; beq.w far_lbl; {nops} far_lbl: bx lr;"
    raw = assemble(good_src, 0x10030000)
    disassemble(raw, 0x10030000, thumb=True)


def test_plan_and_capstone_static_gate() -> None:
    stock = _synthetic_stock()
    plan = Plan(stock, strict=False)
    fn_addr = plan.alloc(
        assemble(constant("r0", 0x12345678) + "bx lr;", plan.address),
        is_code=True,
        thumb=True,
        name="demo_fn",
    )
    site = BASE + 0x200
    tramp = jump(site, fn_addr, length=8, thumb=True)
    plan.edit(site, tramp, "site_tramp", is_code=False)

    out, report = plan.finish()
    gate = verify_build(out, report)
    assert gate.passed
    assert gate.crc_ok
    assert gate.disassembled_spans == 1

    # Corrupt a code span byte -> Capstone gate must fail
    bad = bytearray(out)
    span_va = int(report["code_spans"][0]["va"], 16)
    bad[span_va - BASE] = 0xFF
    bad[span_va - BASE + 1] = 0xDE  # undefined Thumb encoding or mismatch
    # Recompute CRC so only Capstone/report catches it
    bad[-2:] = crc16_ccitt(bytes(bad[:-2])).to_bytes(2, "big")
    gate_bad = verify_build(bytes(bad), report)
    assert not gate_bad.passed


def test_branch_jump_uses_bw_in_range_and_falls_back_far() -> None:
    # Unaligned halfword site 0x104D047E -> 0x1002E600 (-4.85 MiB) uses 4-byte Thumb-2 b.w + NOPs
    near_bytes = branch_jump(0x104D047E, 0x1002E600, length=10, thumb=True)
    assert len(near_bytes) == 10
    insns = disassemble(near_bytes, 0x104D047E, thumb=True)
    assert insns[0].mnemonic == "b.w" and insns[0].size == 4
    assert all(ins.mnemonic == "nop" for ins in insns[1:])

    # Far target > 16 MiB away falls back to literal-pool ldr.w pc trampoline
    far_bytes = branch_jump(0x104D047E, 0x1218710C, length=10, thumb=True)
    assert far_bytes == jump(0x104D047E, 0x1218710C, length=10, thumb=True)
