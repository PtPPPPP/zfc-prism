"""Checked ARM / Thumb-2 assembler (Keystone) and disassembler (Capstone) helpers."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class DisasmInsn:
    address: int
    size: int
    mnemonic: str
    op_str: str
    raw: bytes


def constant(register: str, value: int) -> str:
    """Emit movw/movt pair to load any 32-bit immediate into `register`."""
    value &= 0xFFFFFFFF
    return f"movw {register}, #{value & 0xFFFF}; movt {register}, #{value >> 16};"


def invoke(address: int, *, thumb: bool = True) -> str:
    """Emit explicit Thumb (|1) or ARM (&~1) indirect call via r12.

    Forces callers to declare target ISA state explicitly to prevent Thumb/ARM
    mode faults (e.g. calling ARM-mode memcpy 0x10198A48 with bit0 set).
    """
    target = (address | 1) if thumb else (address & ~1)
    return constant("r12", target) + " blx r12;"


def jump(site: int, target: int, length: int = 8, *, thumb: bool = True) -> bytes:
    """Build a Thumb-2 absolute `ldr.w pc, [pc, #imm]` trampoline padded with NOPs."""
    target_word = (target | 1) if thumb else (target & ~1)
    if site % 4 == 0:
        code = bytes.fromhex("dff800f0") + struct.pack("<I", target_word)
    elif site % 2 == 0:
        code = bytes.fromhex("dff804f0 00bf") + struct.pack("<I", target_word)
    else:
        raise ValueError(f"Jump site {site:#x} must be halfword-aligned")
    if length < len(code) or (length - len(code)) % 2:
        raise ValueError(
            f"Jump ({len(code)} B) does not fit displaced window ({length} B) at {site:#x}"
        )
    return code + bytes.fromhex("00bf") * ((length - len(code)) // 2)


def branch_jump(site: int, target: int, length: int = 8, *, thumb: bool = True) -> bytes:
    """Build a native 4-byte Thumb-2 `b.w` branch padded with NOPs when in +/-16 MiB range."""
    if thumb and site % 2 == 0 and target % 2 == 0 and length >= 4 and (length - 4) % 2 == 0:
        disp = target - (site + 4)
        if -16_777_216 <= disp <= 16_777_214:
            code = assemble(f"b.w #{target:#x};", site, arm=False)
            if len(code) == 4:
                return code + bytes.fromhex("00bf") * ((length - 4) // 2)
    return jump(site, target, length=length, thumb=thumb)


def _keystone_assemble(source: str, address: int, *, arm: bool = False) -> bytes:
    try:
        from keystone import KS_ARCH_ARM, KS_MODE_ARM, KS_MODE_THUMB, KS_MODE_V8, Ks
    except ImportError as exc:
        raise RuntimeError(
            'keystone-engine is required for assembly; install with `uv pip install -e ".[asm]"`'
        ) from exc

    mode = KS_MODE_ARM if arm else (KS_MODE_THUMB | KS_MODE_V8)
    raw, _ = Ks(KS_ARCH_ARM, mode).asm(source, addr=address, as_bytes=True)
    if raw is None:
        raise ValueError(f"Keystone returned empty output for assembly at {address:#x}")
    return bytes(raw)


def check_short_branches(source: str, address: int) -> None:
    """Detect silent Keystone wrap-around on out-of-range Thumb `cbz`/`cbnz` branches."""
    found = re.findall(r"\bcbn?z\s+r\d+\s*,\s*(\w+)", source)
    if not found:
        return
    labels = list(dict.fromkeys(found))
    marked = source
    for idx, label in enumerate(labels):
        marked = re.sub(rf"(?<![\w.]){re.escape(label)}:", f"{label}: udf #{idx};", marked, count=1)
    raw = _keystone_assemble(marked, address, arm=False)

    starts: list[int] = []
    offset = 0
    while offset + 2 <= len(raw):
        starts.append(offset)
        (half,) = struct.unpack_from("<H", raw, offset)
        offset += 4 if (half >> 11) in (0b11101, 0b11110, 0b11111) else 2

    markers: dict[int, int] = {}
    targets: list[tuple[int, int]] = []
    for start in starts:
        (half,) = struct.unpack_from("<H", raw, start)
        if (half & 0xFF00) == 0xDE00:
            markers.setdefault(half & 0xFF, start)
        elif (half & 0xF500) == 0xB100:
            imm = (((half >> 9) & 1) << 6) | (((half >> 3) & 31) << 1)
            targets.append((start, start + 4 + imm))

    for (start, target), label in zip(targets, found):
        if markers.get(labels.index(label)) != target:
            raise ValueError(
                f"cbz/cbnz at {address + start:#x} cannot reach '{label}'; replace with cmp + b<cond>"
            )


def assemble(
    source: str,
    address: int,
    capacity: int | None = None,
    *,
    arm: bool = False,
) -> bytes:
    """Assemble Thumb-2 (default) or ARM source with branch-range & capacity checks."""
    if not arm and address % 2 != 0:
        raise ValueError(f"Thumb code address {address:#x} must be halfword-aligned")
    if arm and address % 4 != 0:
        raise ValueError(f"ARM code address {address:#x} must be word-aligned")

    raw = _keystone_assemble(source, address, arm=arm)
    if not arm:
        check_short_branches(source, address)
    if capacity is not None and len(raw) > capacity:
        raise ValueError(f"Assembled code ({len(raw)} B) exceeds capacity ({capacity} B) at {address:#x}")
    return raw


def disassemble(code: bytes, address: int, *, thumb: bool = True) -> list[DisasmInsn]:
    """Disassemble bytes via Capstone and assert full byte coverage (no undecodable tail)."""
    try:
        from capstone import CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB, Cs
    except ImportError as exc:
        raise RuntimeError(
            'capstone is required for disassembly checks; install with `uv pip install -e ".[asm]"`'
        ) from exc

    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM)
    insns = [
        DisasmInsn(
            address=insn.address,
            size=insn.size,
            mnemonic=insn.mnemonic,
            op_str=insn.op_str,
            raw=bytes(insn.bytes),
        )
        for insn in md.disasm(code, address)
    ]
    decoded = sum(i.size for i in insns)
    if decoded != len(code):
        raise ValueError(
            f"Capstone decoded {decoded}/{len(code)} bytes starting at {address:#x} (invalid instruction bytes)"
        )
    return insns
