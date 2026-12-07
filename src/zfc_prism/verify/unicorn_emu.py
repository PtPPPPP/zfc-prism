"""Layer 2 verification: Unicorn ARM Thumb-2 instruction-level emulation harness."""

from __future__ import annotations

from dataclasses import dataclass

SENTINEL_LR = 0xE000F000
STACK_TOP = 0xCFFF0000
STACK_SIZE = 0x10000  # 64 KiB


@dataclass(frozen=True)
class CallResult:
    r0: int
    sp_before: int
    sp_after: int
    callee_saved_ok: bool


class UnicornHarness:
    """Minimal deterministic ARM Cortex/Thumb-2 emulator with ABI & stack checks."""

    def __init__(self) -> None:
        try:
            from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, Uc
        except ImportError as exc:
            raise RuntimeError(
                'unicorn is required for emulation tests; install with `uv pip install -e ".[verify]"`'
            ) from exc
        self._uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self._mapped: list[tuple[int, int]] = []
        # Map sentinel return page and stack
        self.map_region(SENTINEL_LR, 0x1000)
        self.map_region(STACK_TOP - STACK_SIZE, STACK_SIZE)

    def map_region(self, address: int, size: int) -> None:
        aligned_addr = address & ~0xFFF
        end = (address + size + 0xFFF) & ~0xFFF
        aligned_size = end - aligned_addr
        for m_start, m_end in self._mapped:
            if not (end <= m_start or aligned_addr >= m_end):
                return
        self._uc.mem_map(aligned_addr, aligned_size)
        self._mapped.append((aligned_addr, end))

    def write(self, address: int, data: bytes) -> None:
        self.map_region(address, max(1, len(data)))
        self._uc.mem_write(address, data)

    def read(self, address: int, size: int) -> bytes:
        return bytes(self._uc.mem_read(address, size))

    def call_thumb(
        self,
        func_addr: int,
        args: tuple[int, ...] = (),
        *,
        max_insns: int = 200_000,
    ) -> CallResult:
        from unicorn.arm_const import (
            UC_ARM_REG_LR,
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

        if len(args) > 4:
            raise ValueError("call_thumb supports up to 4 register arguments (r0-r3)")

        sp_init = STACK_TOP - 0x100
        self._uc.reg_write(UC_ARM_REG_SP, sp_init)
        self._uc.reg_write(UC_ARM_REG_LR, SENTINEL_LR | 1)

        arg_regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        for reg, val in zip(arg_regs, args):
            self._uc.reg_write(reg, val & 0xFFFFFFFF)

        callee_regs = (
            UC_ARM_REG_R4,
            UC_ARM_REG_R5,
            UC_ARM_REG_R6,
            UC_ARM_REG_R7,
            UC_ARM_REG_R8,
            UC_ARM_REG_R9,
            UC_ARM_REG_R10,
            UC_ARM_REG_R11,
        )
        sentinels = {reg: 0xA5A50000 + idx for idx, reg in enumerate(callee_regs)}
        for reg, val in sentinels.items():
            self._uc.reg_write(reg, val)

        self._uc.emu_start(func_addr | 1, SENTINEL_LR, count=max_insns)

        sp_after = self._uc.reg_read(UC_ARM_REG_SP)
        r0 = self._uc.reg_read(UC_ARM_REG_R0)
        callee_ok = all(self._uc.reg_read(reg) == val for reg, val in sentinels.items())

        if sp_after != sp_init:
            raise AssertionError(f"Stack imbalance after call: sp_before={sp_init:#x}, sp_after={sp_after:#x}")
        if not callee_ok:
            raise AssertionError("Callee-saved registers (r4-r11) were clobbered")

        return CallResult(r0=r0, sp_before=sp_init, sp_after=sp_after, callee_saved_ok=callee_ok)
