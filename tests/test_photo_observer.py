"""Exercise stock EXIF selectors and a read-only, bounded WLCP JPEG observation."""
import hashlib
import struct
from pathlib import Path

import pytest
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6,
                               UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP)

from zfc_prism.assembly import assemble, disassemble
from zfc_prism.container import extract_eg_from_container
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, ZfcLoaderConfig, build_card_patch
from zfc_prism.loader.photo_observer import (CLOCK, ER_BASE, EXIF_WIDTH, HEADER, LIMIT, PAGE, PATH,
                                            PREPARE, PREPARE_CO, PRODUCE, RECORD,
                                            decode_observations, export_name, install_photo_observer)
from zfc_prism.plan import Plan
from zfc_prism.platform.zfc_181 import BASE, CONTAINER_NAME
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OBSERVER_SHA = "dda372929151c97527db6293b3b18f65e125169d3dba3d9938f5a217803944f3"
LOAD = 0xC2BA0000
DESC, PARAMS = 0x30000000, 0x30001000


@pytest.fixture(scope="module")
def stock():
    path = Path(__file__).resolve().parents[1] / "inputs" / CONTAINER_NAME
    if not path.is_file():
        pytest.skip("Local official C 1.81 container required")
    return extract_eg_from_container(path.read_bytes(), verify_stock_hash=True)


def load_observer(emu, stock, feature=install_photo_observer, digest=OBSERVER_SHA):
    blob, _ = build_card_patch(stock, features=[feature])
    assert hashlib.sha256(blob).hexdigest() == digest
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    emu.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    for edit in patch.edits:
        assert emu.read(edit.address, len(edit.expected)) == edit.expected
        emu.write(edit.address, relocate(edit.replacement, edit.relocs, LOAD - LINK_BASE))

    def clock(cpu, pc, size, user):
        assert cpu.reg_read(UC_ARM_REG_SP) % 8 == 0
        count = int.from_bytes(emu.read(LOAD + 4, 4), "little")
        emu.write(cpu.reg_read(UC_ARM_REG_R0), struct.pack("<Q", 2**33 + count))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    emu._uc.hook_add(UC_HOOK_CODE, clock, begin=CLOCK, end=CLOCK)


DIGEST = "2473c99ba768bf9a59b828d994ecef2bce7b1a47ed7016fdcb0feecb849ed827"
MAIN = 0xF6BAE800


def invoke(emu, y, **changes):
    values = dict(mode=1, width=5568, height=3712, ys=5568, cs=5568, plane=y, c=y+20668416)
    values.update(changes)
    desc = struct.pack("<BxHH6x4I", *values.values()) + bytes(132)
    emu.write(DESC, desc)
    emu.write(PARAMS, bytes(184))
    emu.call_thumb(PREPARE_CO, (DESC, PARAMS))
    assert emu.read(DESC, len(desc)) == desc
    assert emu.read(PARAMS+0x1a, 4) == desc[2:6]
    assert emu.read(PARAMS+0x70, 16) == desc[20:28]+desc[12:20]


def test_observer_static(stock):
    check_static(stock, install_photo_observer, 4292, OBSERVER_SHA,
                 [PREPARE, PREPARE_CO, PRODUCE, EXIF_WIDTH, PAGE])


def check_static(stock, feature, length, digest, sites, *, entry_names=None):
    blob, _ = build_card_patch(stock, features=[feature])
    assert len(blob) == length and hashlib.sha256(blob).hexdigest() == digest
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert [e.address for e in patch.edits] == sites and not patch.init
    for base in (LINK_BASE, *CHECK_BASES, LOAD):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        tail = relocate(patch.tail, patch.relocs, base - LINK_BASE)
        assert bytes(plan.tail) == tail
        for addr, n, thumb, _ in plan.code_spans:
            disassemble(tail[addr-base:addr-base+n], addr, thumb=thumb)
        entries = [span for span in plan.code_spans if entry_names is None or span[3] in entry_names]
        for edit, direct, (addr, n, thumb, _) in zip(patch.edits, plan.edits, entries, strict=True):
            disassemble(edit.expected, edit.address)
            relocated = relocate(edit.replacement, edit.relocs, base - LINK_BASE)
            assert relocated == direct.replacement
            from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
            from capstone.arm import ARM_REG_PC
            decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
            decoder.detail = True
            ins = next(decoder.disasm(relocated[:4], edit.address))
            assert ins.mnemonic == "ldr.w" and ins.operands[0].reg == ARM_REG_PC
            mem = ins.operands[1].mem
            assert mem.base == ARM_REG_PC and not mem.index
            literal = ((edit.address + 4) & ~3) + mem.disp - edit.address
            assert literal == (6 if edit.address % 4 else 4)
            assert struct.unpack_from("<I", relocated, literal)[0] == addr | 1
            for start, end in ((4, literal), (literal+4, len(relocated))):
                if start < end:
                    assert all(i.mnemonic == "nop" for i in
                               disassemble(relocated[start:end], edit.address+start))
    with pytest.raises(ValueError, match="CRC"):
        unpack_wlcp(blob[:-1] + bytes([blob[-1] ^ 1]))


@pytest.mark.parametrize("selector,slot", [(0, 0), (6, 12), (7, 16), (8, 0)])
def test_patchkit_exif_dimensions(stock, selector, slot):
    """P3 indices 31/32 select objects, not necessarily the main JPEG request."""
    emu = UnicornHarness()
    emu.write(BASE, stock)
    load_observer(emu, stock)
    out, owner, context, array = 0x30000000, 0x30001000, 0x30002000, 0x30003000
    emu.write(owner + 12, struct.pack("<I", array))
    emu.write(context + 24, bytes([selector]))
    for offset, width, height in ((0, 5568, 3712), (12, 640, 424), (16, 160, 120)):
        obj = 0x30004000 + 32 * offset
        emu.write(array + offset, struct.pack("<I", obj))
        emu.write(obj, struct.pack("<HHH", 0, width, height))
        if slot == offset:
            expected = (width, height)
    for tag, fn, value in zip((0xA002, 0xA003), (0x102D2AD8, 0x102D2AF6), expected, strict=True):
        record = 0x116C2D90 + 16 * (tag - 0xA002)
        assert struct.unpack("<4I", emu.read(record, 16)) == (0x30000 | tag, 1, 0, fn | 1)
        emu.write(out, b"!" * 16)
        emu.call_thumb(fn, (out, owner, context))
        assert emu.read(out, 16) == b"!" * 8 + struct.pack("<H", value) + b"!" * 6
    assert int.from_bytes(emu.read(LOAD+4, 4), "little") == 1
    row = RECORD.unpack(emu.read(LOAD+64+HEADER.size, RECORD.size))
    assert row == (2**33, 0x30004000+32*slot, 512+selector, expected[0], 0, 0, 0, 0, 0)


@pytest.mark.parametrize("selection,width,height", [(0, 5568, 3712), (1, 4176, 2784), (None, 716, 352)])
def test_patchkit_geometry_to_jpeg(stock, selection, width, height):
    """Join two stock fragments with a *synthetic* surface binding, not a live object claim."""
    emu = UnicornHarness()
    emu.write(BASE, stock)
    image, dims, offsets, work, other, resource, ctx = (0x31000000 + 4096*i for i in range(7))
    emu.write(image, bytes(128))
    if selection is None:
        emu.write(dims, struct.pack("<HH", width, height))
    else:
        # P3 #16 calls the dimension lookup. Map its original scatter globals.
        start = 0x120893D4 - BASE
        emu.write(0xC1800000, stock[start:start+0xF8E58])
        dims = emu.call_thumb(0x1020C8C8, (0, 0, selection, selection)).r0
        assert struct.unpack("<HH", emu.read(dims, 4)) == (width, height)
    emu.write(offsets, bytes(4))
    for reg, val in ((UC_ARM_REG_R0, dims), (UC_ARM_REG_R6, dims), (UC_ARM_REG_R4, image),
                     (UC_ARM_REG_R10, offsets), (UC_ARM_REG_R11, offsets)):
        emu._uc.reg_write(reg, val)
    emu._uc.emu_start(0x10141594 | 1, 0x101415C4, count=64)
    assert emu._uc.reg_read(UC_ARM_REG_PC) == 0x101415C4
    stride = (width + 15) & ~15
    assert struct.unpack("<6H", emu.read(image + 26, 12)) == (stride, stride, width, height, width, height)
    # The test alone connects image+24 to the surface and supplies unmapped plane addresses.
    emu.write(image + 24, b"\x01")
    emu.write(image + 44, struct.pack("<II", 0x40100000, 0x40200000))
    emu.write(work, struct.pack("<II", image + 24, other) + bytes(40))
    for addr in (other, resource, DESC, PARAMS, ctx):
        emu.write(addr, bytes(176))
    emu.map_region(0x24073000, 4096)
    load_observer(emu, stock)
    emu.call_thumb(0x1009793C, (work, resource, DESC))
    # Artificially select this task as EXIF's default source. A matching tag
    # demonstrates compatible offsets, not that the live firmware shares the object.
    owner, array, context, out = (0x32000000 + i*4096 for i in range(4))
    emu.write(owner+12, struct.pack("<I", array))
    emu.write(array, struct.pack("<I", DESC))
    emu.write(context, bytes(32))
    emu.write(out, bytes(16))
    for fn, expected in ((0x102D2AD8, width), (0x102D2AF6, height)):
        emu.call_thumb(fn, (out, owner, context))
        assert emu.read(out+8, 2) == struct.pack("<H", expected)
    emu.call_thumb(PREPARE, (DESC, PARAMS))
    emu.call_thumb(0x1019EB94, (ctx, PARAMS))
    assert struct.unpack("<4I", emu.read(0x24073410, 16)) == (stride, stride, width, height)
    assert struct.unpack("<2I", emu.read(0x24073430, 8)) == (0x40100000, 0x40200000)
    assert int.from_bytes(emu.read(LOAD+4, 4), "little") == 3
    rows = list(RECORD.iter_unpack(emu.read(LOAD+64+HEADER.size, RECORD.size*3)))
    assert [r[2] for r in rows] == [257, 512, 1]
    assert all(r[1] == DESC for r in rows)
    assert rows[0][3:] == rows[2][3:] == (width, height, stride, stride, 0x40100000, 0x40200000)


EXPORT_CASES = ["normal", "full", "busy", "empty", "no_card", "open_fail",
                                   "short_write", "export_busy", "write_close", "read_open",
                                   "read_error", "read_close", "stale", "long", "mismatch",
                                   "multi", "hex", "zero_then_seven"]


@pytest.mark.parametrize("version,case", [(4, c) for c in EXPORT_CASES] +
                         [(5, c) for c in EXPORT_CASES if c not in ("full", "hex")])
def test_observer_export(stock, case, version):
    if version == 5:
        from zfc_prism.loader import photo_samples as jp5
        limit, row_size, base = 1, jp5.ROW_BYTES, jp5.ER_BASE
        if case == "zero_then_seven":
            case = "zero_then_one"
    else:
        limit, row_size, base = LIMIT, RECORD.size, ER_BASE
    cfg = ZfcLoaderConfig()
    emu = UnicornHarness()
    emu.write(BASE, stock)
    if version == 5:
        load_observer(emu, stock, jp5.install_photo_samples, DIGEST)
        for x, y in jp5.POINTS:
            for p in (MAIN, MAIN+jp5.PLANE_BYTES):
                emu.write(p+y*jp5.WIDTH+x, b"ab")
    else:
        load_observer(emu, stock)
    # Resume at the exact boundary and unwind only the page's original stack frame.
    emu.write(PAGE+10, assemble("add sp,#0x54; pop.w {r4-r11,pc};", PAGE+10))
    emu.write(cfg.sd_mount_flag, bytes([case != "no_card"]))
    emu.write(cfg.page0_record, bytes(44))
    if case in ("busy", "export_busy"):
        emu.write(LOAD + (12 if case == "export_busy" else 0), struct.pack("<I", 1))
    calls, exports, names, buffers = [], [], [], []
    position = 0
    content = b""

    def service(cpu, pc, size, user):
        nonlocal position, content
        a, b, c, d = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        assert cpu.reg_read(UC_ARM_REG_SP) % 8 == 0
        calls.append(pc)
        result = 0
        if pc == cfg.fs_open:
            name = emu.read(int.from_bytes(emu.read(a, 4), "little"), len(PATH))
            count = int.from_bytes(emu.read(LOAD+4,4),"little")
            assert name == b"A:\\ZFC\\" + f"JP{version}_{count:02X}.BIN".encode() + b"\0"
            assert b in (0, 0x301) and c == 0
            if b:
                names.append(name)
            else:
                position = 0
            result = 0 if case == ("open_fail" if b else "read_open") else cfg.fs_success
            emu.write(a+8, struct.pack("<I", 7))
        elif pc == cfg.fd_write:
            assert a == 7
            n = c - int(case == "short_write")
            buffers.append(b)
            exports.append(emu.read(b, n))
            content = exports[-1]
            if case == "stale":
                content = HEADER.pack(b"JPO4", RECORD.size, 0, 0)
            if case == "long":
                content += b"!"
            if case == "mismatch":
                content = content[:-1] + bytes([content[-1] ^ 1])
            emu.write(d, struct.pack("<I", n))
        elif pc == cfg.fs_read:
            assert 0 < c <= HEADER.size + limit * row_size + 1
            part = content[position:position+(min(13, c) if case == "multi" else c)]
            if part:
                emu.write(b, part)
            position += len(part)
            emu.write(d, struct.pack("<I", len(part)))
            result = 0 if case == "read_error" else cfg.fs_success
        elif pc == cfg.fs_close:
            result = 0 if case == "read_close" else cfg.fs_success
        else:
            assert pc == cfg.fd_close and a == 7
            result = int(case == "write_close")
        cpu.reg_write(UC_ARM_REG_R0, result)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for fn in (cfg.fs_open, cfg.fd_write, cfg.fd_close, cfg.fs_read, cfg.fs_close):
        emu._uc.hook_add(UC_HOOK_CODE, service, begin=fn, end=fn)
    count = {"empty": 0, "full": LIMIT+2, "hex": 15, "zero_then_seven": 7}.get(case, 2)
    if case in ("zero_then_seven", "zero_then_one"):
        emu.call_thumb(PAGE, (123,))
        assert len(exports[0]) == 16
        calls.clear()
    for i in range(count):
        if version == 5:
            invoke(emu, MAIN)
            continue
        desc = struct.pack("<BBHH6x4I", 1, 0, 16+i, 4, 64, 72, 0x40100000, 0x40200000) + bytes(132)
        emu.write(DESC, desc)
        emu.write(PARAMS, bytes(176))
        emu.call_thumb(PREPARE, (DESC, PARAMS))
        assert emu.read(DESC, len(desc)) == desc
        assert struct.unpack("<HH", emu.read(PARAMS+22, 4)) == (16+i, 4)
    assert not calls
    assert emu.call_thumb(PAGE, (123,)).r0 == 123
    guard, committed, lost, exporting, written = struct.unpack("<5I", emu.read(LOAD, 20))
    assert guard == int(case == "busy") and exporting == int(case == "export_busy")
    assert lost == int(case in ("busy", "full"))
    assert committed == (0 if case == "busy" else min(count, limit))
    er = int.from_bytes(emu.read(cfg.page0_record + 32, 4), "little")
    stage = {"no_card": 1, "open_fail": 2, "short_write": 3, "write_close": 4, "read_open": 5,
             "read_error": 6, "stale": 6, "long": 6, "read_close": 7, "mismatch": 8}.get(case, 9)
    mask = ((8 if version == 5 else 1) << 16) if committed else 0
    assert er == (0 if case == "export_busy" else base + stage*256 + (0 if stage == 1 else mask+committed))
    assert written == (committed+1 if stage == 9 and case != "export_busy" else 0)
    if case in ("no_card", "export_busy"):
        assert not calls
    elif case == "open_fail":
        assert calls == [cfg.fs_open]
    else:
        assert calls[:3] == [cfg.fs_open, cfg.fd_write, cfg.fd_close]
        if stage >= 6:
            assert calls[3] == cfg.fs_open and calls[-1] == cfg.fs_close
        if case == "short_write":
            with pytest.raises(ValueError, match="length"):
                (jp5.decode_grid if version == 5 else decode_observations)(exports[0])
        elif version == 5:
            parsed = jp5.decode_grid(exports[-1])
            assert parsed["lost"] == (case == "busy")
            if committed:
                assert parsed["sample"]["grid"] == [(97,98,97,98)]*96
            else:
                assert parsed["sample"] is None
        else:
            parsed = decode_observations(exports[-1])
            assert parsed["version"] == "JPO4" and parsed["lost"] == (case in ("busy", "full"))
            assert all(row["source"] == "prepare" for row in parsed["records"])
            assert [r["width"] for r in parsed["records"]] == list(range(16, 16+committed))
            assert [r["time_us"] for r in parsed["records"]] == [2**33+i for i in range(committed)]
        if stage == 9:
            calls.clear()
            emu.call_thumb(PAGE, (123,))
            assert not calls
        if case in ("zero_then_seven", "zero_then_one"):
            assert names == ([PATH, b"A:\\ZFC\\JP4_07.BIN\0"] if version == 4 else
                             [jp5.PATH, jp5.PATH.replace(b"00", b"01")])
            assert list(map(len, exports)) == [16, 296 if version == 4 else 440]
            assert buffers[0] != buffers[1] and all(b % 64 == 0 for b in buffers)


def test_bad_observation_files():
    header = HEADER.pack(b"JPO1", RECORD.size, 1, 0)
    for data in (b"", b"BAD!" + header[4:], header, header + bytes(RECORD.size+1),
                 HEADER.pack(b"JPO1", RECORD.size, LIMIT+1, 0) + bytes(RECORD.size*(LIMIT+1)),
                 HEADER.pack(b"JPO1", RECORD.size, 2, 0) + RECORD.pack(1, *([0]*8)) + bytes(RECORD.size)):
        with pytest.raises(ValueError):
            decode_observations(data)


def test_version_and_source_validation():
    record = RECORD.pack(12, 4, 1, 16, 8, 16, 16, 1, 2)
    assert decode_observations(HEADER.pack(b"JPO1", 40, 1, 0) + record)["version"] == "JPO1"
    for code in (0x300, 0x201):
        row = RECORD.pack(1, 0, code, 80, 2, 0, 0, 0, 0)
        with pytest.raises(ValueError):
            decode_observations(HEADER.pack(b"JPO2", 40, 1, 0) + row)


def test_observer_separate_paths(stock):
    """A producer-only run should remain visible without any prepare calls."""
    emu = UnicornHarness()
    emu.write(BASE, stock)
    load_observer(emu, stock)
    work, surface, other, resource = (0x32000000+4096*i for i in range(4))
    emu.write(work, struct.pack("<II", surface, other)+bytes(40))
    emu.write(other, bytes(12))
    emu.write(resource, bytes(32))
    emu.write(DESC, bytes(160))
    src = struct.pack("<BxHH4xHH6xII", 2, 5600, 5632, 5568, 3712, 0x40100000, 0x40200000)
    emu.write(surface, src)
    emu.call_thumb(PRODUCE, (work, resource, DESC))
    assert emu.read(surface, len(src)) == src
    assert int.from_bytes(emu.read(LOAD+4, 4), "little") == 1
    row = RECORD.unpack(emu.read(LOAD+64+HEADER.size, RECORD.size))
    assert row == (2**33, DESC, 258, 5568, 3712, 5600, 5632, 0x40100000, 0x40200000)


@pytest.mark.parametrize("message,submissions", [
    (0x42181C01, 1), (0x42181C01, 2), (0x42181C02, 1), (0x42181C03, 0),
])
def test_observer_stock_message(stock, message, submissions):
    from test_photo_isp import exercise_jpeg_request

    emu = exercise_jpeg_request(stock, message, submissions, instrument=load_observer)
    assert struct.unpack("<3I", emu.read(LOAD, 12)) == (0, int(submissions > 0), 0)
    if submissions:
        row = RECORD.unpack(emu.read(LOAD+64+HEADER.size, RECORD.size))
        assert row == (2**33, 0x30001000, 1, 8, 4, 11, 12, 0x40100000, 0x40200000)


@pytest.mark.parametrize("route", [0, 1])
def test_surface_message_routing(stock, route):
    """Use the stock asynchronous producer, replacing only allocation and queue delivery."""
    emu = UnicornHarness()
    emu.write(BASE, stock)
    load_observer(emu, stock)
    work, surface, other = 0x31000000, 0x31001000, 0x31002000
    emu.write(work, struct.pack("<IIIB27xII", surface, other, 0, route, 1, 0))
    emu.write(other, bytes(32))
    emu.write(DESC, bytes(224))
    emu.write(surface, struct.pack("<BxHH4xHH6xII", 1, 1664, 1664, 1620, 1080, 0x40100000, 0x40200000))
    calls = []

    def service(cpu, pc, size, user):
        a, b = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1))
        if pc == 0x1020DA74:
            assert (a, b) == (224, 0)
            cpu.reg_write(UC_ARM_REG_R0, DESC)
        else:
            assert b == DESC + 0xB8
            calls.append((a, *struct.unpack("<3I", emu.read(b+16, 12))))
            cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (0x1020DA74, 0x1011AB22):
        emu._uc.hook_add(UC_HOOK_CODE, service, begin=pc, end=pc)
    assert emu.call_thumb(0x10096F7E, (work,)).r0 == 1
    queue, code = (0xC1D80480, 0x42181C01) if route else (0xC1D80308, 0x42181801)
    assert calls == [(queue, code, DESC, DESC)]
    assert struct.unpack("<3I", emu.read(LOAD, 12)) == (0, 1, 0)
    if route:
        return

    # Dispatch the queued message to IMPJPGCO. Track preparation and run the
    # real configuration routine into isolated memory. No DMA or real pixels.
    assert emu.read(0x12173BAC-28, 9) == b"IMPJPGCO\0"
    assert struct.unpack("<I", emu.read(0x1021647C, 4))[0] == 0x10216315
    ctx, table, quality, notify = (0x31003000 + i*4096 for i in range(4))
    emu.write(0xC1809064, struct.pack("<III", 0, ctx, table))
    emu.write(ctx, bytes(32))
    emu.write(table, struct.pack("<III", 0, 0, quality | 1))
    emu.write(DESC + 0xB8 + 12, struct.pack("<I", notify | 1))
    emu.map_region(0x24072000, 4096)
    events = []

    def event(cpu, pc, size, user):
        a, b, _, d = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                                    UC_ARM_REG_R2, UC_ARM_REG_R3))
        if pc == 0x10216532:
            assert a == DESC
            events.append("prepare")
            return
        if pc == 0x1019F274:
            assert a == ctx
            events.append("configure")
            return
        if pc == 0x1019F4D4:
            events.append("start_stub")
        elif pc == 0x10216096:
            emu.write(d, struct.pack("<I", 1))
            events.append("completion_stub")
        elif pc == notify:
            assert b == DESC
            events.append("notify")
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (0x1011AB88, 0x10216532, 0x1019F13A, 0x1019F238, 0x1019F274, 0x1019F4D4,
               0x10216096, 0x1019F1AA, quality, notify):
        emu.map_region(pc, 2)
        emu._uc.hook_add(UC_HOOK_CODE, event, begin=pc, end=pc)
    emu.call_thumb(0x10216314, (DESC + 0xB8,))
    assert events == ["prepare", "configure", "start_stub", "completion_stub", "notify"]
    assert struct.unpack("<4I", emu.read(0x24072410, 16)) == (1664, 1664, 1620, 1080)
    assert struct.unpack("<2I", emu.read(0x24072430, 8)) == (0x40100000, 0x40200000)
    assert struct.unpack("<3I", emu.read(LOAD, 12)) == (0, 2, 0)
    producer, co = RECORD.iter_unpack(emu.read(LOAD+64+HEADER.size, RECORD.size * 2))
    assert (producer[2], co[2]) == (0x101, 0x301)
    assert producer[1] == co[1] == DESC and producer[3:] == co[3:]


@pytest.mark.parametrize("width,height,stride", [(5568,3712,5568), (1620,1080,1664),
                                                  (640,424,640), (160,120,160)])
def test_both_converters_same_geometry(stock, width, height, stride):
    """Candidate dimensions, private addresses and unmapped planes. No physical input."""
    emu = UnicornHarness()
    emu.write(BASE, stock)
    load_observer(emu, stock)
    planes = (0x40100000, 0x42100000)
    data = struct.pack("<BBHH6x4I", 1, 0, width, height, stride, stride, *planes) + bytes(132)
    emu.write(DESC, data)
    for entry, dims, ptrs in ((PREPARE, 0x16, 0x68), (PREPARE_CO, 0x1A, 0x70)):
        emu.write(PARAMS, bytes(184))
        emu.call_thumb(entry, (DESC, PARAMS))
        assert emu.read(DESC, 160) == data
        assert struct.unpack("<HH", emu.read(PARAMS+dims, 4)) == (width, height)
        assert struct.unpack("<4I", emu.read(PARAMS+ptrs, 16)) == (*planes, stride, stride)
    assert int.from_bytes(emu.read(LOAD+4, 4), "little") == 2
    for i, tag in enumerate((1, 0x301)):
        row = RECORD.unpack(emu.read(LOAD+64+HEADER.size+i*RECORD.size, RECORD.size))
        assert row[1:] == (DESC, tag, width, height, stride, stride, *planes)
