"""C 1.81 IMPJPGCO lifecycle. Synthetic queue, flag service and hardware results.

Only the stock control flow runs. No live DMA, pixel writes, or timing claims.
"""
import struct

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)

from test_photo_observer import BASE, DESC, PREPARE_CO, UnicornHarness, stock


@pytest.mark.parametrize("message,attempts", [
    (0x42181801, 1), (0x42181801, 2), (0x42181801, 3), (0x42181803, 1),
])
def test_co_submission(stock, message, attempts):
    run_co(stock, message, attempts)


def run_co(stock, message, attempts, stage=None, *, geometry=None, max_insns=1_000_000):
    emu = UnicornHarness()
    emu.write(BASE, stock)
    msg, ctx, table, quality, notify, result = [0x31000000 + 4096*i for i in range(6)]
    planes = (0xF6BAE800, 0xF7F64800)
    width, height = (24, 8) if stage else (5568, 3712)
    if geometry is not None:
        width, height, planes = geometry
    desc = struct.pack("<BxHH6x4I", 1, width, height, width, width, *planes)
    if stage:
        stage.attach(emu, planes)
    emu.write(DESC, desc+bytes(224-len(desc)))
    emu.write(msg, bytes(12)+struct.pack("<4I", notify | 1, message, DESC, DESC))
    emu.write(0xC1809064, struct.pack("<III", 0, ctx, table)+bytes(16))
    emu.write(0xC1801CD4, bytes(4))
    emu.write(ctx, struct.pack("<II", 0, result)+bytes(24))
    emu.write(result, bytes(160))
    emu.write(table, struct.pack("<III", 0, 0, quality | 1))
    emu.map_region(0x24072000, 4096)
    events, notices, jobs = [], [], []
    early = message == 0x42181803

    def write(cpu, access, addr, size, value, user):
        if addr == 0x24072004 and value & 1:
            bound = struct.unpack("<2I", emu.read(0x24072430, 8))
            if stage:
                stage.on_submit(emu, bound)
            else:
                assert bound == planes
            events.append("submit")
            jobs.append(len(jobs)+1)

    def service(cpu, pc, size, user):
        a, b, c, d = (cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                                UC_ARM_REG_R2, UC_ARM_REG_R3))
        ret = 0
        if pc == PREPARE_CO:
            assert a == DESC
            events.append("prepare")
            return
        if pc == 0x1019F274:
            assert a == ctx
            events.append("configure")
            return
        if pc == quality:
            events.append("quality")
            assert len(jobs) <= attempts
            ret = int(len(jobs) == attempts)
        elif pc == 0x1011AB98:
            assert (a, b, d) == (0xC1D80308, 5, 1000)
            events.append("wait")
            # Return flag bit 0 via the real status callback, injecting the
            # synthetic hardware result at the blocked wait boundary.
            emu.write(c, struct.pack("<I", 1))
            emu.write(result+0x90, struct.pack("<I", 1000+len(jobs)))
            cpu.reg_write(UC_ARM_REG_R0, 0x41051401)
            cpu.reg_write(UC_ARM_REG_R1, result)
            cpu.reg_write(UC_ARM_REG_PC, 0x102161B3)
            return
        elif pc == 0x1011AB80:
            assert (a, b) == (0xC1D80308, 1)
            events.append("signal")
            ret = 1
        elif pc == 0x1019F1AA:
            events.append("release_stub")
        elif pc == notify:
            assert b == DESC
            events.append("notify")
            notices.append(a)
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    emu._uc.hook_add(UC_HOOK_MEM_WRITE, write, begin=0x24072004, end=0x24072007)
    for pc in (PREPARE_CO, 0x1019F274, quality, 0x1011AB88, 0x1011AB98, 0x1011AB80,
               0x1019F13A, 0x1019F238, 0x1019F1AA, notify):
        emu.map_region(pc, 2)
        emu._uc.hook_add(UC_HOOK_CODE, service, begin=pc, end=pc)
    emu.call_thumb(0x10216314, (msg,), max_insns=max_insns)
    cycle = ["configure", "submit"] + (["notify"] if early else []) + ["wait", "signal"]
    if not early:
        cycle.append("quality")
    assert events == ["prepare", "quality"] + cycle*attempts + ["release_stub", "notify"]
    assert notices == ([0x42181807] if early else []) + [0x42181801]
    assert emu.read(DESC, len(desc)) == desc
    assert struct.unpack("<II", emu.read(DESC+0x48, 8)) == (1000+attempts, attempts)
    assert [struct.unpack("<I", emu.read(DESC+0x54+8*i, 4))[0]
            for i in range(attempts)] == [1000+j for j in jobs]
