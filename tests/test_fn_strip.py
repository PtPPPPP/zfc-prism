# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
"""Offline static, Plan, and Unicorn Thumb-2 tests for Z fc C 1.81 Photo LUT Fn strip."""
from __future__ import annotations

from pathlib import Path
import struct

import pytest
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)

from zfc_prism.assembly import disassemble
from zfc_prism.loader import fn_strip
from zfc_prism.plan import Plan
from zfc_prism.platform.fonts import missing_hans_glyphs

STOCK_EG = Path("/home/ptp/Projects/ZFC/zfc-qemu/.local/firmware/eg1985_018100.bi")

# Unicorn memory layout (all RWX pages, zero collision with firmware VAs).
CODE_BASE = 0x20000000
STUB_BASE = 0x20010000
RAM_BASE = 0x20020000
STACK_TOP = 0x20040000

STATE_ADDR = RAM_BASE + 0x0000
MODE_ADDR = RAM_BASE + 0x1000
HOLD_ADDR = RAM_BASE + 0x1100
DESC_ADDR = RAM_BASE + 0x1200
ROW0_GEO = RAM_BASE + 0x1300
ROW1_GEO = RAM_BASE + 0x1400
STRIP_ST = RAM_BASE + 0x1500
INFO_BUF = RAM_BASE + 0x1600
OUT_BUF = RAM_BASE + 0x1700
UTF16_FLAG = RAM_BASE + 0x1800
CFG_BUF = RAM_BASE + 0x1900

STUB_SNAP = STUB_BASE + 0x000
STUB_SUB = STUB_BASE + 0x010
STUB_LBL = STUB_BASE + 0x020
STUB_GET = STUB_BASE + 0x030
STUB_SET = STUB_BASE + 0x040
STUB_RET = STUB_BASE + 0x0F0

CALLEE_REGS = (
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
)
SENTINELS = (0x44440004, 0x55550005, 0x66660006, 0x77770007,
             0x88880008, 0x99990009, 0xAAAA000A, 0xBBBB000B)

# State offsets verified by _Static_assert in src/media/fn_strip.h.
OFF_SHADOW = 0x30
OFF_ACTIVE = 0x33
OFF_SUBMITTED = 0x34
OFF_CANCELLED = 0x35
OFF_EVF_SUSPEND = 0x36
OFF_AWAITING = 0x37
OFF_SUBMIT_RC = 0x38
OFF_CAND_SLOT = 0x54
OFF_CAND_STR = 0x58
OFF_SAVED_STR = 0x5C
OFF_VALID_COUNT = 0x60
OFF_SUB_DESCS = 0xF0

ACT_MAIN_CW = 0x13
ACT_MAIN_CCW = 0x14
ACT_SUB_CW = 0x53
ACT_SUB_CCW = 0x54
ACT_HALF_PRESS = 0xA0


@pytest.fixture(scope="module")
def kernel():
    return fn_strip.compile_fn_strip_kernel()


class Harness:
    """Minimal Unicorn ARM Thumb-2 AAPCS runner for the real compiled fn_strip.c binary."""

    def __init__(self, code: bytes, syms: dict[str, int]):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.mem_map(CODE_BASE, 0x10000)
        self.uc.mem_map(STUB_BASE, 0x10000)
        self.uc.mem_map(RAM_BASE, 0x20000)
        self.uc.mem_write(CODE_BASE, code)
        # Put Thumb `bx lr` (0x4770) at every callback stub address.
        for addr in (STUB_SNAP, STUB_SUB, STUB_LBL, STUB_GET, STUB_SET, STUB_RET):
            self.uc.mem_write(addr, b"\x70\x47")
        self.syms = syms

        # Mock backend & camera state.
        self.props = {0x1045: 0, 0x1400: 0}
        self.snap_ok = 1
        self.snap_data = [10, 0b1_0000_1010, 1, 1, 7, 0]  # gen=10, slots 0/1/3/8, cur=1, str=1, np3=7, ready
        self.sub_rc = 1
        self.lbl_enc = 0
        self.lbl_bytes = b"Kodak 2383\0"
        self.submits: list[tuple[int, int, int, int]] = []
        self.snaps = 0
        self.np3_touched = False

        def on_stub(uc: Uc, addr: int, _size: int, _user):
            # Verify AAPCS 8-byte SP alignment on every callback entry.
            sp = uc.reg_read(UC_ARM_REG_SP)
            assert sp % 8 == 0, f"Unaligned SP {sp:#x} entering callback {addr:#x}"
            if addr == STUB_SNAP:
                self.snaps += 1
                out_ptr = uc.reg_read(UC_ARM_REG_R1)
                if self.snap_ok:
                    uc.mem_write(out_ptr, struct.pack("<6I", *self.snap_data))
                uc.reg_write(UC_ARM_REG_R0, self.snap_ok)
            elif addr == STUB_SUB:
                args = tuple(uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
                self.submits.append(args)
                uc.reg_write(UC_ARM_REG_R0, self.sub_rc)
            elif addr == STUB_LBL:
                out_ptr = uc.reg_read(UC_ARM_REG_R2)
                raw = self.lbl_bytes[:64].ljust(64, b"\0")
                uc.mem_write(out_ptr, raw)
                uc.reg_write(UC_ARM_REG_R0, self.lbl_enc)
            elif addr == STUB_GET:
                key = uc.reg_read(UC_ARM_REG_R0)
                uc.reg_write(UC_ARM_REG_R0, self.props.get(key, 0))
            elif addr == STUB_SET:
                key = uc.reg_read(UC_ARM_REG_R0)
                val = uc.reg_read(UC_ARM_REG_R1)
                self.props[key] = val

        self.uc.hook_add(UC_HOOK_CODE, on_stub, begin=STUB_BASE, end=STUB_BASE + 0x60)
        self.call("fn_strip_init_state", STATE_ADDR, 0xCAFEBABE, STUB_SNAP, STUB_SUB, STUB_LBL)
        # Redirect hardware addresses inside struct fn_strip_state to mapped test RAM/stubs.
        self.uc.mem_write(
            STATE_ADDR + 0x10,
            struct.pack("<8I", STUB_GET, STUB_SET, MODE_ADDR, HOLD_ADDR, DESC_ADDR, ROW0_GEO, ROW1_GEO, STRIP_ST),
        )

    def call(self, name: str, *args: int) -> int:
        uc = self.uc
        sp0 = STACK_TOP - 0x40
        uc.reg_write(UC_ARM_REG_SP, sp0)
        if len(args) > 4:
            for i, v in enumerate(args[4:]):
                uc.mem_write(sp0 + i * 4, struct.pack("<I", v & 0xFFFFFFFF))
        for i, r in enumerate((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)):
            uc.reg_write(r, (args[i] & 0xFFFFFFFF) if i < len(args) else 0)
        for r, v in zip(CALLEE_REGS, SENTINELS):
            uc.reg_write(r, v)
        uc.reg_write(UC_ARM_REG_LR, STUB_RET | 1)
        uc.emu_start((CODE_BASE + self.syms[name]) | 1, STUB_RET)
        assert uc.reg_read(UC_ARM_REG_SP) == sp0, f"{name}: SP imbalance"
        for r, v in zip(CALLEE_REGS, SENTINELS):
            assert uc.reg_read(r) == v, f"{name}: clobbered callee-saved reg"
        return uc.reg_read(UC_ARM_REG_R0)

    def u8(self, addr: int) -> int:
        return self.uc.mem_read(addr, 1)[0]

    def u32(self, addr: int) -> int:
        return struct.unpack("<I", self.uc.mem_read(addr, 4))[0]

    def set_mode(self, movie: int) -> None:
        self.uc.mem_write(MODE_ADDR + 0x40, bytes([movie]))

    def set_hold(self, held: bool) -> None:
        self.uc.mem_write(HOLD_ADDR, struct.pack("<H", 0x4000 if held else 0))

    def bind_and_open(self) -> int:
        self.call("fn_strip_menu_select", STATE_ADDR)
        return self.call("fn_strip_open", STATE_ADDR)

    def caption(self, row: int = 0) -> tuple[int, str]:
        self.uc.mem_write(OUT_BUF, bytes(64))
        self.uc.mem_write(UTF16_FLAG, bytes(4))
        enc = self.call("fn_strip_format_caption", STATE_ADDR, row, OUT_BUF, UTF16_FLAG)
        assert enc == self.u32(UTF16_FLAG)
        raw = bytes(self.uc.mem_read(OUT_BUF, 64))
        if enc == 1:
            txt = raw.decode("utf-16le").split("\0", 1)[0]
        else:
            txt = raw.split(b"\0", 1)[0].decode("ascii")
        return enc, txt


# --- 1. Static / Plan / Font Checks ---

def test_sites_match_stock_and_no_batch1_overlap(kernel):
    assert STOCK_EG.exists(), f"Missing read-only stock image {STOCK_EG}"
    fw = STOCK_EG.read_bytes()
    base = 0x10020000
    for addr, hx in fn_strip.SITES.items():
        exp = bytes.fromhex(hx)
        assert fw[addr - base : addr - base + len(exp)] == exp, f"Mismatch at {addr:#x}"
    fn_strip.check_no_overlap()


def test_plan_install_and_validation(kernel):
    fw = STOCK_EG.read_bytes()
    plan = Plan(fw, tail_base=0xC2400000, card=True, strict=False)
    code, syms = kernel
    with pytest.raises(ValueError):
        fn_strip.install_fn_strip(plan, ctx=1, snapshot=0x20000001, submit=0x20000010, label=0x20000020, kernel=code, symbols=syms)
    res = fn_strip.install_fn_strip(
        plan, ctx=0x1234, snapshot=0x20000000, submit=0x20000010, label=0x20000020, kernel=code, symbols=syms
    )
    assert set(res.keys()) >= {"state", "sites", "functions"}
    assert res["state"] >= 0xC2400000
    assert len(res["sites"]) == len(fn_strip.SITES)
    assert set(fn_strip.EXPORTED_SYMBOLS).issubset(res["functions"].keys())
    assert not any(e.name.startswith("fn_strip") and (base_a := 0x10020000 + e.offset) in fn_strip.MAINLINE_BATCH1_EDITS for e in plan.edits)
    # Disassemble installed Thumb trampoline to verify clean instructions.
    fn_tail_va = res["sites"]["fn_tail"]
    off = fn_tail_va - plan.tail_base
    insns = disassemble(bytes(plan.tail[off : off + 32]), fn_tail_va, thumb=True)
    assert len(insns) >= 4
    # Overlapping Plan edit must fail loudly.
    with pytest.raises(ValueError):
        fn_strip.check_no_overlap(plan)


def test_zh_hans_glyphs_all_present():
    for s in ("风格快调", "关闭", "强度", "处理中", "加载失败", "未保存", "无效", "过期", "无变化", "已取消"):
        assert missing_hans_glyphs(s) == "", f"Missing HANS_FONT=2 glyphs in {s}"


# --- 2. Unicorn Thumb-2 Behavioral Checks (AAPCS SP + R4-R11 enforced on every call) ---

def test_unbound_and_no_turn_and_roundtrip(kernel):
    h = Harness(*kernel)
    # Default unbound: bind_mode == 0, open == 0, no submits.
    assert h.call("fn_strip_is_assigned", STATE_ADDR) == 0
    assert h.call("fn_strip_bind_mode", STATE_ADDR, 0x1045) == 0
    assert h.call("fn_strip_open", STATE_ADDR) == 0
    assert h.submits == []

    # Stock reassignment clears stale shadow.
    h.call("fn_strip_menu_select", STATE_ADDR)
    assert h.call("fn_strip_bind_mode", STATE_ADDR, 0x1045) == 0x19
    h.props[0x1045] = 7
    assert h.call("fn_strip_is_assigned", STATE_ADDR) == 0
    assert h.u8(STATE_ADDR + OFF_SHADOW) == 0
    h.props[0x1045] = 0

    # Hold + release without turning -> 0 submits.
    assert h.bind_and_open() == 1
    assert h.call("fn_strip_exit", STATE_ADDR) == 0
    assert h.submits == []

    # Turn away and back to initial -> 0 submits.
    assert h.call("fn_strip_open", STATE_ADDR) == 1
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9) == 1
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CCW, 9) == 1
    assert h.call("fn_strip_exit", STATE_ADDR) == 0
    assert h.submits == []


def test_sparse_mask_slot00_and_strength(kernel):
    h = Harness(*kernel)
    # mask bits 1, 3, 8 -> valid_slots = [0, 1, 3, 8], initial slot=1 str=1 (75%).
    assert h.bind_and_open() == 1
    assert h.u32(STATE_ADDR + OFF_VALID_COUNT) == 4
    # Step CW rapidly across sparse slots: 1 -> 3 -> 8 -> 0 -> 1.
    seen = []
    for _ in range(4):
        assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9) == 1
        seen.append(h.u32(STATE_ADDR + OFF_CAND_SLOT))
    assert seen == [3, 8, 0, 1]
    # Reverse CCW: 1 -> 0.
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CCW, 9) == 1
    assert h.u32(STATE_ADDR + OFF_CAND_SLOT) == 0
    # On slot 00: strength sub-row descriptor count == 0, sub-dial ignored, saved_str preserved.
    assert h.u32(STATE_ADDR + OFF_SUB_DESCS + 0) == 0
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_SUB_CW, 9) == 1
    assert h.u32(STATE_ADDR + OFF_SAVED_STR) == 1
    # Move back to slot 8 and step strength: 1 -> 2 -> 3 -> 0 (100%).
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CCW, 9) == 1
    assert h.u32(STATE_ADDR + OFF_CAND_SLOT) == 8
    assert h.u32(STATE_ADDR + OFF_CAND_STR) == 1
    for expected in (2, 3, 0):
        assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_SUB_CW, 9) == 1
        assert h.u32(STATE_ADDR + OFF_CAND_STR) == expected
    # Duplicate release submits AT MOST ONCE.
    assert h.call("fn_strip_exit", STATE_ADDR) == 1
    assert h.call("fn_strip_exit", STATE_ADDR) == 0
    assert h.submits == [(0xCAFEBABE, 10, 8, 0)]


def test_cancel_evf_and_non_photo_passthrough(kernel):
    h = Harness(*kernel)
    # Half-press shutter cancels candidate without submit and clears overlay.
    assert h.bind_and_open() == 1
    h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9)
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_HALF_PRESS, 9) == 2
    assert h.u32(DESC_ADDR) == 0
    assert h.call("fn_strip_exit", STATE_ADDR) == 0
    assert h.submits == []

    # LCD<->EVF teardown while Fn stays physically held: no submit, candidate preserved.
    assert h.call("fn_strip_open", STATE_ADDR) == 1
    h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9)  # slot 3
    h.set_hold(True)
    assert h.call("fn_strip_exit", STATE_ADDR) == 0
    assert h.u8(STATE_ADDR + OFF_EVF_SUSPEND) == 1
    assert h.u32(DESC_ADDR) == 0
    assert h.submits == []
    # Re-open while Fn held restores candidate 3 without calling snapshot again.
    snaps_before = h.snaps
    assert h.call("fn_strip_open", STATE_ADDR) == 1
    assert h.snaps == snaps_before
    assert h.u32(STATE_ADDR + OFF_CAND_SLOT) == 3
    h.set_hold(False)
    assert h.call("fn_strip_exit", STATE_ADDR) == 1
    assert h.submits == [(0xCAFEBABE, 10, 3, 1)]

    # Non-photo (video) mode & non-strip UI state pass through untouched.
    h.set_mode(1)
    assert h.call("fn_strip_bind_mode", STATE_ADDR, 0x1045) == 0
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9) == 0
    h.set_mode(0)
    assert h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 0) == 0


@pytest.mark.parametrize("rc,expect_await,expect_resnap", [
    (0, 0, False),  # no_change
    (1, 1, False),  # accepted -> awaiting_poll, do not claim saved prematurely
    (2, 0, False),  # busy
    (3, 0, True),   # stale -> re-read snapshot once
    (4, 0, False),  # invalid
])
def test_submit_return_codes_and_busy_snapshot(kernel, rc, expect_await, expect_resnap):
    h = Harness(*kernel)
    h.sub_rc = rc
    assert h.bind_and_open() == 1
    h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9)
    snaps_before = h.snaps
    assert h.call("fn_strip_exit", STATE_ADDR) == 1
    assert h.u8(STATE_ADDR + OFF_SUBMIT_RC) == rc
    assert h.u8(STATE_ADDR + OFF_AWAITING) == expect_await
    assert (h.snaps > snaps_before) == expect_resnap
    if rc == 1:
        # Caption shows pending until tick polls non-pending status from snapshot.
        _, txt = h.caption(0)
        assert "PENDING" in txt
        h.snap_data[5] = 0
        h.call("fn_strip_tick", STATE_ADDR, INFO_BUF)
        assert h.u8(STATE_ADDR + OFF_AWAITING) == 0

    # Snapshot busy (returns 0): safe fallback, no submit on release.
    h.snap_ok = 0
    assert h.call("fn_strip_open", STATE_ADDR) == 0
    assert h.u8(STATE_ADDR + OFF_ACTIVE) == 0
    n_sub = len(h.submits)
    assert h.call("fn_strip_exit", STATE_ADDR) == 0
    assert len(h.submits) == n_sub


def test_captions_languages_and_cfg_roundtrip(kernel):
    h = Harness(*kernel)
    assert h.bind_and_open() == 1

    # EN ASCII label + strength.
    assert h.caption(0) == (0, "Kodak 2383")
    assert h.caption(1) == (0, "Strength: 75%")

    # Empty name falls back to 2-digit slot number; zh-Hant (27) uses EN policy.
    h.lbl_bytes = b"\0"
    h.props[0x1400] = 27
    h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9)  # slot 3
    assert h.caption(0) == (0, "03")

    # zh-Hans (26) uses UTF-16LE and verified HANS_FONT=2 glyphs.
    h.props[0x1400] = 26
    h.lbl_enc = 1
    h.lbl_bytes = "胶片色\0".encode("utf-16le")
    enc, txt = h.caption(0)
    assert (enc, txt) == (1, "胶片色")
    assert h.caption(1) == (1, "强度: 75%")

    # Slot 00 hides strength caption.
    h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9)  # slot 8
    h.call("fn_strip_dial_filter", STATE_ADDR, ACT_MAIN_CW, 9)  # slot 0
    assert h.caption(1)[1] == ""

    # FNCFG.BIN 32-byte encode/decode round-trip and corrupt fallback.
    h.call("fn_strip_cfg_encode", STATE_ADDR, CFG_BUF)
    raw = bytes(h.uc.mem_read(CFG_BUF, 32))
    assert struct.unpack_from("<II", raw, 0) == (0x31534E46, 1)
    h.call("fn_strip_menu_clear", STATE_ADDR)
    assert h.u8(STATE_ADDR + OFF_SHADOW) == 0
    assert h.call("fn_strip_cfg_decode", STATE_ADDR, CFG_BUF) == 1
    assert h.u8(STATE_ADDR + OFF_SHADOW) == 1
    # Corrupt checksum must reject and clear shadow.
    bad = bytearray(raw)
    bad[8] ^= 1
    h.uc.mem_write(CFG_BUF, bytes(bad))
    assert h.call("fn_strip_cfg_decode", STATE_ADDR, CFG_BUF) == 0
    assert h.u8(STATE_ADDR + OFF_SHADOW) == 0
