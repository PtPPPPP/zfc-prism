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
