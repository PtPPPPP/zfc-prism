"""Exercise C 1.81 table transfers with simulated register memory, without an ISP."""
import struct
from pathlib import Path

import pytest
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC

from zfc_prism.container import extract_eg_from_container
from zfc_prism.platform.zfc_181 import BASE, CONTAINER_NAME
from zfc_prism.verify.unicorn_emu import UnicornHarness


@pytest.fixture(scope="module")
def stock():
    path = Path(__file__).resolve().parents[1] / "inputs" / CONTAINER_NAME
    if not path.is_file():
        pytest.skip("Local official C 1.81 container required")
    return extract_eg_from_container(path.read_bytes(), verify_stock_hash=True)


@pytest.mark.parametrize("entry,literal,register,nbytes", [
    (0x1011D44C, 0x1011D68C, 0x20383900, 412),
    (0x1011D8FA, 0x1011DAD8, 0x20385134, 516),
    (0x1011DE20, 0x1011DF14, 0x20381F90, 36),
])
@pytest.mark.parametrize("bank", [0, 1])
def test_stock_photo_isp_transfer(stock, entry, literal, register, nbytes, bank):
    assert struct.unpack_from("<I", stock, literal - BASE)[0] == register
    emu = UnicornHarness()
    start = 0x1011D000
    emu.write(start, stock[start - BASE:start - BASE + 0x2000])
    context, source = 0x30000000, 0x30001000
    emu.write(context, bytes(4) + bytes([bank]))
    data = bytes((i * 37 + 11) % 256 for i in range(nbytes))
    emu.write(source, data)
    dest = register + (bank << 18)
    emu.map_region(dest, nbytes)
    stores = []

    def record(cpu, kind, address, size, value, user):
        stores.append((cpu.reg_read(UC_ARM_REG_PC), address, size, value))

    emu._uc.hook_add(UC_HOOK_MEM_WRITE, record, begin=dest & ~4095, end=(dest | 4095))
    args = (context, source) if entry == 0x1011DE20 else (context, 0, 0, source)
    emu.call_thumb(entry, args)
    assert stores == [(0x1011E2AE, dest+i, 4, int.from_bytes(data[i:i+4], "little"))
                      for i in range(0, nbytes, 4)]
    assert emu.read(dest, nbytes) == data


def test_stock_still_task_registration(stock):
    """Resolve the IMPJPGEN descriptor with the stock task lookup and check its consumer."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    emu = UnicornHarness()
    for address in (0x10053000, 0x10215000):
        emu.write(address, stock[address-BASE:address-BASE+4096])
    emu.map_region(0xC1800000, 4096)
    table = emu.call_thumb(0x1005398C).r0
    emu.call_thumb(0x102157E0, (table,))
    descriptor = emu.call_thumb(0x102157E6, (0x78,)).r0
    name_ram = descriptor + 0x10
    name_rom = 0x120893D4 + name_ram - 0xC1800000
    assert name_rom == 0x12173BAC
    assert stock[name_rom-BASE:name_rom-BASE+9] == b"IMPJPGEN\0"

    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    def instruction(address):
        ins = next(decoder.disasm(stock[address-BASE:address-BASE+4], address))
        return ins.mnemonic, ins.op_str

    assert instruction(0x101257AA) == ("movs", "r0, #0x78")
    assert instruction(0x101257AC) == ("bl", "#0x102157e6")
    assert instruction(0x101257B4) == ("ldr", "r1, [pc, #0x12c]")
    assert struct.unpack_from("<I", stock, 0x101258E4-BASE)[0] == 0x1012575D
    assert instruction(0x101257BA) == ("b.w", "#0x1011aae4")
    assert instruction(0x1020D796) == ("add.w", "r1, r2, #0x10")
    assert instruction(0x1020D7A6) == ("str", "r6, [r4, #0x2c]")
    assert instruction(0x10125778) == instruction(0x10125790) == ("bl", "#0x1012563e")
    assert instruction(0x1012567E) == ("ldr", "r0, [r7, #0x14]")


@pytest.mark.parametrize("mode", [0, 1, 2])
def test_still_request_to_encoder_registers(stock, mode):
    """Follow an original producer through parameter setup with isolated RAM as MMIO."""
    emu = UnicornHarness()
    emu.write(BASE, stock)
    work, src, other, resource, desc, params, ctx = (0x30000000+i*4096 for i in range(7))
    surface = bytearray(0x20)
    struct.pack_into("<B", surface, 0, mode)
    struct.pack_into("<HH", surface, 2, 736, 368)
    struct.pack_into("<HH", surface, 10, 716, 352)
    struct.pack_into("<II", surface, 20, 0x40100000, 0x40200000)
    emu.write(src, bytes(surface))
    emu.write(other, struct.pack("<3I", 0, 0, 0x40300000))
    emu.write(work, struct.pack("<3I", src, other, 0) + bytes(36))
    emu.write(resource, bytes(24))
    emu.write(desc, bytes(160))
    emu.write(params, bytes(176))
    emu.write(ctx, bytes(16))
    emu.map_region(0x24073000, 4096)
    emu.call_thumb(0x1009793C, (work, resource, desc))
    emu.call_thumb(0x10125888, (desc, params))
    emu.call_thumb(0x1019EB94, (ctx, params))
    assert emu.read(0x24073000, 1) == bytes([mode])
    assert struct.unpack("<4I", emu.read(0x24073410, 16)) == (736, 368, 716, 352)
    assert struct.unpack("<2I", emu.read(0x24073430, 8)) == (0x40100000, 0x40200000)
    assert struct.unpack("<I", emu.read(0x24073440, 4))[0] == 0x40300000
    # Pixel buffers are intentionally unmapped. Configuration only passes addresses.
    assert emu.read(src, len(surface)) == bytes(surface)


@pytest.mark.parametrize("message,submissions", [
    (0x42181C01, 1), (0x42181C01, 2), (0x42181C02, 1), (0x42181C03, 0),
])
def test_stock_jpeg_request_lifetime(stock, message, submissions):
    """Run the real IMPJPGEN loop with synthetic task services and a simulated event.

    The event is injected at the wait API. No encoder completion or timing is inferred.
    A second submission of the same surface must not imply a second pixel transform.
    """
    exercise_jpeg_request(stock, message, submissions)


def exercise_jpeg_request(stock, message, submissions, instrument=None):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

    emu = UnicornHarness()
    emu.write(BASE, stock)
    if instrument is not None:
        instrument(emu, stock)
    state, mmio = 0xC1809080, 0x24073000
    emu.map_region(0xC1801000, 4096)
    emu.map_region(mmio, 4096)
    msg, desc, ctx, table, quality, notify = (0x30000000 + i*4096 for i in range(6))
    yp, cp = 0x40100000, 0x40200000  # intentionally unmapped
    emu.write(state, struct.pack("<III", 0, ctx, table))
    emu.write(ctx, bytes(16))
    emu.write(table, struct.pack("<III", 0, 0, quality | 1))
    emu.write(msg, bytes(12) + struct.pack("<4I", notify | 1, message, desc, 123))
    emu.write(desc, struct.pack("<BBHH", 1, 0, 8, 4) + bytes(0xa0-6))
    emu.write(desc+0x0c, struct.pack("<4I", 11, 12, yp, cp))
    events, attempts, notices = [], [], []

    def observe(cpu, pc, size, user):
        a, b, c = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        if pc == 0x10125888:
            assert a == desc
            events.append("prepare")
            return
        if pc == 0x1019EB94:
            assert a == ctx
            events.append("configure")
            return
        if pc == 0x1019EDCA:
            assert a == ctx
            attempts.append(emu.read(mmio+0x430, 8) + emu.read(mmio+0x410, 16))
            events.append("start")
            return
        result = 0
        if pc == quality:
            index = int.from_bytes(emu.read(a+0x18, 4), "little")
            result = int(index >= submissions)
        elif pc == 0x1011AB98:
            assert b == 5 and len(attempts) <= submissions
            assert int.from_bytes(emu.read(mmio+0x404, 4), "little") & 0xc000 == 0x4000
            emu.write(c, struct.pack("<I", 1))
            events.append("simulated_event")
            result = 1
        elif pc == notify:
            assert b == 123
            notices.append(a)
        cpu.reg_write(UC_ARM_REG_R0, result)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (0x10125888, 0x1019EB94, 0x1019EDCA, 0x1011AB88, 0x1011AB98,
               0x1019EA8A, 0x1019EAF0, quality, notify):
        emu.map_region(pc, 2)
        emu._uc.hook_add(UC_HOOK_CODE, observe, begin=pc, end=pc)
    emu.call_thumb(0x1012575C, (msg,))
    assert events == ["prepare"] * bool(submissions) + ["configure", "start", "simulated_event"] * submissions
    assert attempts == [struct.pack("<6I", yp, cp, 11, 12, 8, 4)] * submissions
    assert len(notices) == {0x42181C01: 1, 0x42181C02: 2, 0x42181C03: 0}[message]
    return emu


def test_stock_liveview_mipu_service_and_callchain(stock):
    """Resolve LVIIP/LVMIPU/IMPMIPU service descriptors and verify static call chain."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    emu = UnicornHarness()
    for address in (0x10053000, 0x10215000):
        emu.write(address, stock[address - BASE : address - BASE + 4096])
    emu.map_region(0xC1800000, 8192)
    table = emu.call_thumb(0x1005398C).r0
    emu.call_thumb(0x102157E0, (table,))

    for svc_id, expected_name in (
        (0x79, b"IMPMIPU0\0"),
        (0x7A, b"IMPMIPU1\0"),
        (0xEA, b"LVMIPU\0"),
        (0xEB, b"LVIIP\0"),
    ):
        desc = emu.call_thumb(0x102157E6, (svc_id,)).r0
        name_rom = 0x120893D4 + (desc + 0x10) - 0xC1800000
        assert stock[name_rom - BASE : name_rom - BASE + len(expected_name)] == expected_name

    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

    def insn(va: int) -> tuple[str, str]:
        i = next(decoder.disasm(stock[va - BASE : va - BASE + 4], va))
        return i.mnemonic, i.op_str

    assert insn(0x1009DFC4) == ("bl", "#0x100aa6e8")
    assert insn(0x100AA71E) == ("bl", "#0x100aadd6")
    assert insn(0x100AA736) == ("bl", "#0x100c9c8e")
    assert insn(0x100AA742) == ("bl", "#0x100c9ca2")
    assert insn(0x100C9344) == ("bl", "#0x100c9dbe")
    assert insn(0x100C93F2) == ("bl", "#0x1011d8fa")
    assert insn(0x100C94FC) == ("bl", "#0x1011de20")
    assert insn(0x100C9DCE) == ("bl", "#0x1011d44c")


@pytest.mark.parametrize("bank", [0, 1])
def test_stock_liveview_mipu_builder_to_isp_registers(stock, bank):
    """Run real LVIIP/LVMIPU builder 0x100AADD6 -> commit 0x100C9092 into ISP MMIO."""
    emu = UnicornHarness()
    emu.write(BASE, stock)

    hl_params = 0x30000000
    lut_payload = 0x30010000  # 32 KiB (payload +0x0000..+0x2FFF, enable flags +0x3000..+0x3FFF)
    aux_buf = 0x30020000  # 16 KiB secondary param struct [hl_params + 0x364]
    mipu_desc = 0x30030000  # 512 B
    staging_buf = 0x30040000  # 8 KiB
    mipu_ctx = 0x30050000  # 64 B

    for addr, size in (
        (hl_params, 0x1000),
        (lut_payload, 0x8000),
        (aux_buf, 0x4000),
        (mipu_desc, 0x1000),
        (staging_buf, 0x2000),
        (mipu_ctx, 0x1000),
    ):
        emu.map_region(addr, size)

    mmio_base = 0x20380000 + (bank << 18)
    emu.map_region(mmio_base, 0x10000)

    gamma_data = bytes((i * 19 + 5) & 0xFF for i in range(412))
    curve_data = bytes((i * 41 + 17) & 0xFF for i in range(516))
    hue_data = bytes((i * 73 + 29) & 0xFF for i in range(36))

    emu.write(lut_payload + 0x0798, gamma_data)
    emu.write(lut_payload + 0x195C, curve_data)
    emu.write(lut_payload + 0x2F70, hue_data)
    emu.write(hl_params + 0x360, struct.pack("<II", lut_payload, aux_buf))
    emu.write(mipu_ctx, bytes(4) + bytes([bank]))

    # Case 1: All three ISP LUT enable flags disabled -> builder nulls descriptors, 0 writes.
    emu.call_thumb(0x100AADD6, (hl_params, mipu_desc, staging_buf))
    emu.call_thumb(0x100C9092, (mipu_ctx, mipu_desc, 0, 0))
    assert emu.read(mmio_base + 0x3900, 412) == bytes(412)
    assert emu.read(mmio_base + 0x5134, 516) == bytes(516)
    assert emu.read(mmio_base + 0x1F90, 36) == bytes(36)

    # Case 2: Enable Gamma (+0x39E9), 257-pt Tone Curve (+0x3A01), and 36-seg Hue/Sat (+0x39D9).
    emu.write(lut_payload + 0x39E9, b"\x01")
    emu.write(lut_payload + 0x3A01, b"\x01")
    emu.write(lut_payload + 0x39D9, b"\x01")
    emu.call_thumb(0x100AADD6, (hl_params, mipu_desc, staging_buf))
    emu.call_thumb(0x100C9092, (mipu_ctx, mipu_desc, 0, 0))
    assert emu.read(mmio_base + 0x3900, 412) == gamma_data
    assert emu.read(mmio_base + 0x5134, 516) == curve_data
    assert emu.read(mmio_base + 0x1F90, 36) == hue_data
