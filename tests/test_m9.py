"""Unicorn + static verification for M9 (multi-shot M-size NV65 LUT loaded from SD)."""
import hashlib
from pathlib import Path
import random
import struct

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
)

from test_photo_observer import BASE, CLOCK, DESC, LOAD, UnicornHarness, stock
from zfc_prism.assembly import assemble, constant, disassemble, invoke
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.loader.m9 import LUT65_BYTES, SITES, WIRE_SIZE
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
A = 0xC1DA4960
MUTEX = 0xC1EB5600
META = 0xC2B6D470
SRC0, SRC1, SRC2 = 0xF6BAE800, 0xF931A800, 0xFBA86800
DST = 0xEF56A800
GAP = 20668416
W, H, S = 4176, 2784, 4224
SPAN = GAP + S * H
OK = 0x04370080


def words(*v):
    return struct.pack(f"<{len(v)}I", *v)


def tight(plane):
    return b"".join(plane[i : i + W] for i in range(0, len(plane), S))


def sample_cube_33(tmp_path: Path) -> bytes:
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    from nv65_table import pack_cube

    n = 33
    lines = ["TITLE \"Test Warm Film 33\"", f"LUT_3D_SIZE {n}", ""]
    for b in range(n):
        bf = b / (n - 1)
        for g in range(n):
            gf = g / (n - 1)
            for r in range(n):
                rf = r / (n - 1)
                ro = min(1.0, max(0.0, 0.92 * rf + 0.08 * gf + 0.04))
                go = min(1.0, max(0.0, 0.96 * gf + 0.04 * (rf * (1.0 - bf))))
                bo = min(1.0, max(0.0, 0.88 * bf + 0.06 * gf + 0.02))
                lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    cube_path = tmp_path / "warm33.cube"
    cube_path.write_text("\n".join(lines) + "\n")
    data = pack_cube(cube_path)
    assert len(data) == LUT65_BYTES
    return data


@pytest.fixture(scope="module", params=["original", "adaptive", "m10"])
def artifact(stock, request):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT / "tools"))
        from build_m9 import build

    blob, plan, feature = build(adaptive=request.param == "adaptive", ml=request.param == "m10")
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert [e.address for e in patch.edits] == SITES
    assert len(patch.init) == 1
    assert len(blob) - 24 <= 0x200000
    for base in (LINK_BASE, *CHECK_BASES, LOAD):
        check_plan = Plan(stock, tail_base=base, card=True)
        feature(check_plan)
        tail = relocate(patch.tail, patch.relocs, base - LINK_BASE)
        assert bytes(check_plan.tail) == tail
        for addr, n, thumb, _ in check_plan.code_spans:
            disassemble(tail[addr - base : addr - base + n], addr, thumb=thumb)
        for edit, direct in zip(patch.edits, check_plan.edits, strict=True):
            assert relocate(edit.replacement, edit.relocs, base - LINK_BASE) == direct.replacement
    return patch, {k: v + LOAD - LINK_BASE for k, v in plan.features["m9"].items()}


def install_fs_hooks(e: UnicornHarness, files: dict[str, bytes], *, chunk_size: int = 65536, io_fail: bool = False):
    handles: dict[int, tuple[str, int, int]] = {}
    next_fd = 10

    def read_cstr(addr: int) -> str:
        raw = bytearray()
        while len(raw) < 128:
            b = e.read(addr + len(raw), 1)
            if b == b"\x00":
                break
            raw.extend(b)
        return raw.decode("ascii")

    def fs_hook(cpu, pc, size, unused):
        nonlocal next_fd
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        ret = 0
        if pc in (0x1002C20C, 0x1002C1E4):
            pass
        elif pc == 0x1019890C:
            e.write(a, bytes(b))
        elif pc == 0x103370AE:
            e._fs_paths[a] = read_cstr(b)
        elif pc == 0x103370B2:
            path = e._fs_paths.get(a, "")
            if b == 0 and path not in files:
                ret = 0x80000001
            else:
                if b & 0x200:
                    files[path] = b""
                elif b == 2 and path in files:
                    pass
                fd = next_fd
                next_fd += 1
                e.write(a + 8, words(fd))
                handles[fd] = (path, b, 0)
                e._fs_fd_map[a] = fd
                ret = OK
        elif pc == 0x10337224:
            fd = e._fs_fd_map.get(a, 0)
            if fd not in handles or io_fail:
                ret = 0x80000002
            else:
                path, mode, pos = handles[fd]
                data = files.get(path, b"")
                take = min(c, max(0, len(data) - pos), chunk_size)
                if take:
                    e.write(b, data[pos : pos + take])
                e.write(d, words(take))
                handles[fd] = (path, mode, pos + take)
                ret = OK
        elif pc == 0x102C647A:
            if a not in handles or io_fail:
                ret = 1
            else:
                path, mode, pos = handles[a]
                payload = e.read(b, c)
                cur = bytearray(files.get(path, b""))
                if pos > len(cur):
                    cur.extend(bytes(pos - len(cur)))
                cur[pos : pos + c] = payload
                files[path] = bytes(cur)
                e.write(d, words(c))
                handles[a] = (path, mode, pos + c)
                ret = 0
        elif pc == 0x102C63FE:
            if a in handles:
                del handles[a]
                ret = 0
            else:
                ret = 1
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    e._fs_paths = {}
    e._fs_fd_map = {}
    for pc in (0x1002C20C, 0x1002C1E4, 0x1019890C, 0x103370AE, 0x103370B2, 0x10337224, 0x102C647A, 0x102C63FE):
        e.map_region(pc, 4)
        e._uc.hook_add(UC_HOOK_CODE, fs_hook, begin=pc, end=pc)


def prepare_harness(stock, artifact, files: dict[str, bytes], *, io_fail: bool = False):
    patch, m = artifact
    e = UnicornHarness()
    e.write(BASE, stock)
    e.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    for edit in patch.edits:
        e.write(edit.address, relocate(edit.replacement, edit.relocs, LOAD - LINK_BASE))
    install_fs_hooks(e, files, io_fail=io_fail)
    e.call_thumb(m["m9_boot"], (LOAD,), max_insns=0)
    return e, m


def nv65_reference(e: UnicornHarness, m: dict, raw: bytes) -> bytes:
    src = 0x40000000
    dst = 0x44000000
    wrapper = 0x38000000
    n = len(raw)//2
    e.write(src, raw)
    e.map_region(dst, 2 * n)
    e.write(
        wrapper,
        assemble(
            f"""
        push {{r4,lr}}; sub sp,#8;
        {constant('r4',dst+n)} str r4,[sp];
        {constant('r4',n//2)} str r4,[sp,#4];
        {invoke(m['nv65_pairs'])}
        add sp,#8; pop {{r4,pc}};
    """,
            wrapper,
        ),
    )
    e.call_thumb(wrapper, (m["lut"], src, src + n, dst), max_insns=0)
    return e.read(dst, 2 * n)


def setup_dispatch_env(e: UnicornHarness):
    e.write(A, bytes(0x5EE0))
    e.write(0xC18102C8, words(0, 0))
    e.write(MUTEX, words(0x10000E4))
    e.write(0xC265D2E4, b"\x02")
    e.write(0xC180FFE4, b"\x04")  # SD mounted (exFAT)
    for i, base in enumerate((DST, SRC0)):
        p = A + i * 0x2F70
        e.write(p, words(base, 0x7644000, 0x276C000, 7, 104))
        e.write(p + 28, words(2))
        e.write(p + 44, words(3, META))
    for i in range(3):
        p = META + i * 28
        e.write(p, words(DST + i * 0x276C000, 0x276C000, META + 84 + 104 * i, 104, 0, 0, p))
    set_pool8_free(e, 2)
    ctx, table, quality, result = [0x31000000 + 4096 * i for i in range(4)]
    e.write(0xC1809064, words(0, ctx, table) + bytes(24))
    e.write(0xC1801CD4, bytes(4))
    e.write(ctx, words(0, result) + bytes(24))
    e.write(result, bytes(160))
    e.write(table, words(0, 0, quality | 1))
    e.write(quality, bytes(4))
    e.map_region(0x24072000, 4096)
    e.map_region(DST, SPAN)
    return quality, result


def set_pool8_free(e: UnicornHarness, free: int):
    e.write(A + 28, words(free))
    for root, indices in ((A + 20, list(reversed(range(free)))), (A + 32, list(range(free, 3)))):
        ring = [root] + [META + 28 * i + 16 for i in indices]
        for i, p in enumerate(ring):
            e.write(p, words(ring[(i + 1) % len(ring)], ring[i - 1]))


def test_sd_lut_loader_statuses(stock, artifact, tmp_path):
    lut_bytes = sample_cube_33(tmp_path)

    e, m = prepare_harness(stock, artifact, {"A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    e.write(0xC180FFE4, b"\x04")
    er = e.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D392000

    e_short, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LUT65.BIN": lut_bytes[:-1], "A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    e_short.write(0xC180FFE4, b"\x04")
    er = e_short.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D393000

    e_long, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LUT65.BIN": lut_bytes + b"\x00", "A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    e_long.write(0xC180FFE4, b"\x04")
    er = e_long.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D393000

    e_io, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LUT65.BIN": lut_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}, io_fail=True)
    e_io.write(0xC180FFE4, b"\x04")
    er = e_io.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D394300 or er == 0x4D394000

    files = {"A:\\ZFC\\LUT65.BIN": lut_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}
    if "nv65_cached_pairs" in artifact[1]:
        damaged = b"\xff\xff" + lut_bytes[2:]
        bad, fields = prepare_harness(stock, artifact, {r"A:\ZFC\LUT65.BIN": damaged,
                                                        r"A:\ZFC\WL.LOG": b"S=01\r\n"})
        bad.write(0xC180FFE4, b"\x04")
        er = bad.call_thumb(fields["m9_export"], (fields["arena"], fields["m9_path"],
                                                  fields["m9_log"]), max_insns=0).r0
        assert (er >> 12) & 15 == 5
    e_ok, m = prepare_harness(stock, artifact, files)
    e_ok.write(0xC180FFE4, b"\x04")
    assert e_ok.read(m["lut"], LUT65_BYTES) == lut_bytes
    er = e_ok.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D391000
    assert len(files["A:\\ZFC\\M9.BIN"]) == WIRE_SIZE
    assert files["A:\\ZFC\\WL.LOG"].startswith(b"S=01\r\nM91 ")


def test_multishot_eventbits3_pool_recovery_and_read_m9(stock, artifact, tmp_path):
    ml = "ml_state" in artifact[1]
    w, h, pitch = (5568, 3712, 5568) if ml else (W, H, S)
    span = GAP + pitch*h
    def pack(plane):
        return plane if ml else tight(plane)

    lut_bytes = sample_cube_33(tmp_path)
    files = {"A:\\ZFC\\LUT65.BIN": lut_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}
    e, m = prepare_harness(stock, artifact, files)
    # The three L surfaces share boundary pages. Map the whole contiguous
    # range once, and map the full output before the M-only helper.
    if ml:
        e.map_region(SRC0, 3*span)
        # Multiple preview submissions rotate the two free pool-8 slots.
        e.map_region(DST, 2*span)
    quality, result = setup_dispatch_env(e)

    rng = random.Random(2026)
    y0, uv0 = rng.randbytes(pitch * h), rng.randbytes(pitch * h)
    y1, uv1 = rng.randbytes(pitch * h), rng.randbytes(pitch * h)
    if "nv65_cached_pairs" in m:
        # Hot and cold colors mixed within stripes. The second frame's
        # uniform-random distribution must revert to the original loop.
        uv0 = bytearray(uv0)
        for row in range(h):
            start = row * pitch
            uv0[start:start+3072] = bytes([128, 128, 0, 255, 255, 0]) * 512
        uv0 = bytes(uv0)
    spare = 0xe2e52000
    p16, wrapper, handle = 0xc1dbc4e0, 0xc2b32060, 0xc2b2c9a0
    available = 6
    loans = []
    if ml:
        e.map_region(spare, span + 4096)
        e.write(spare + span, b"Z"*128)
        e.write(p16, words(0xd4e00000, 0x107e8000))
        e.write(p16+0x2f28, words(1))
        e.write(p16+0x2f6c, words(0))
    e.map_region(SRC0, span)
    e.map_region(SRC1, span)
    e.map_region(SRC2, span)
    e.write(SRC0, y0)
    e.write(SRC0 + GAP, uv0)
    e.write(SRC1, y1)
    e.write(SRC1 + GAP, uv1)
    e.write(SRC2, bytes(pitch * h))
    e.write(SRC2 + GAP, bytes(pitch * h))

    def forbidden(*args):
        raise AssertionError("source frame overwritten")

    e._uc.hook_add(UC_HOOK_MEM_WRITE, forbidden, begin=SRC0, end=SRC0 + span - 1)
    e._uc.hook_add(UC_HOOK_MEM_WRITE, forbidden, begin=SRC1, end=SRC1 + span - 1)
    e._uc.hook_add(UC_HOOK_MEM_WRITE, forbidden, begin=SRC2, end=SRC2 + span - 1)

    expected0 = nv65_reference(e, m, pack(y0) + pack(uv0))
    expected1 = nv65_reference(e, m, pack(y1) + pack(uv1))

    t = 2**32 - 5000
    held = False
    frees = 0
    tasks = []
    pri_calls = []
    current_event_bits = 1
    lose_completion = False
    simulate_concurrent_p8 = False

    def external_take_pool8():
        free_count = struct.unpack("<I", e.read(A + 28, 4))[0]
        assert free_count == 1, free_count
        node = struct.unpack("<I", e.read(A + 20, 4))[0]
        nxt, prv = struct.unpack("<II", e.read(node, 8))
        e.write(prv, words(nxt))
        e.write(nxt + 4, words(prv))
        e.write(A + 28, words(0))
        act_root = A + 32
        act_tail = struct.unpack("<I", e.read(act_root + 4, 4))[0]
        e.write(node, words(act_root, act_tail))
        e.write(act_tail, words(node))
        e.write(act_root + 4, words(node))

    def hook(cpu, pc, size, unused):
        nonlocal held, t, frees, available
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        ret = 1
        if pc == 0x10035E48:
            # Must be entered in ARM state (CPSR.T == 0).
            assert (cpu.reg_read(UC_ARM_REG_CPSR) & 0x20) == 0, "chg_pri called in Thumb mode!"
            pri_calls.append((a, b))
            ret = 0
        elif pc == CLOCK:
            tag = cpu.reg_read(4)
            t += {8: 100, 9: 500, 10: 3100, 11: 640, 12: 20}.get(tag, 4)
            e.write(a, struct.pack("<Q", t))
        elif pc == 0x10198aac:  # no RTOS in Unicorn, verify local-only fallback
            e.write(a, words(0))
        elif pc == 0x100cc318:
            assert (a,b) == (16, 2*GAP)
            ret = available
        elif pc == 0x100cc1ee:
            assert (a,b,c)==(0x4d4c5041,16,2*GAP) and available>=2
            e.write(wrapper, words(a,handle))
            e.write(handle, words(spare,0x2796000,wrapper))
            available -= 1
            loans.append("take")
            ret = wrapper
        elif pc == 0x100cc264:
            assert (a,b)==(wrapper,16) and available==5
            available += 1
            loans.append("give")
        elif pc == 0x1021558a:
            ret=0
        elif pc == 0x101988FA and a == MUTEX:
            assert not held
            held = True
            ret = 1
        elif pc == 0x101988DE and a == MUTEX:
            assert held
            held = False
            ret = 0
        elif pc in (0x101A2216, 0x101A2254):
            assert held and a == A
            if pc == 0x101A2254:
                frees += 1
            return
        elif pc == 0x1011AB22:
            assert a == 0xC1D80308
            cpu.reg_write(UC_ARM_REG_R0, b)
            cpu.reg_write(UC_ARM_REG_PC, 0x10216315)
            return
        elif pc == quality:
            ret = 1
        elif pc == 0x1011AB98:
            if b == 16:
                assert d == 5000
            else:
                assert b == 5 and d == 1000
                if lose_completion:
                    ret = 0
                else:
                    if simulate_concurrent_p8:
                        external_take_pool8()
                    e.write(c, words(current_event_bits))
                    e.write(result + 0x90, words(3_200_000))
                    e.write(result + 0x98, words(0x60001))
                    cpu.reg_write(UC_ARM_REG_R0, 0x41051401)
                    cpu.reg_write(UC_ARM_REG_R1, result)
                    cpu.reg_write(UC_ARM_REG_PC, 0x102161B3)
                    return
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (
        0x10035E48,
        CLOCK, 0x10198aac, 0x100cc318, 0x100cc1ee, 0x100cc264, 0x1021558a,
        0x101988FA,
        0x101988DE,
        0x101A2216,
        0x101A2254,
        0x1011AB22,
        quality,
        0x1011AB98,
        0x1011AB80,
        0x1011AB88,
        0x1019F13A,
        0x1019F238,
        0x1019F1AA,
    ):
        e._uc.hook_add(UC_HOOK_CODE, hook, begin=pc, end=pc)

    def mem_write(cpu, access, addr, size, val, user):
        if val & 1:
            assert not held
            tasks.append(struct.unpack("<II", e.read(0x24072430, 8)))

    e._uc.hook_add(UC_HOOK_MEM_WRITE, mem_write, begin=0x24072004, end=0x24072007)

    def shoot_m(src_y: int, event_bits: int, pool8_free: int, lost: bool = False, concurrent_p8: bool = False):
        nonlocal current_event_bits, lose_completion, simulate_concurrent_p8
        current_event_bits = event_bits
        lose_completion = lost
        simulate_concurrent_p8 = concurrent_p8
        set_pool8_free(e, pool8_free)
        e.write(DESC, struct.pack("<BxHH6x4I", 1, w, h, pitch, pitch, src_y, src_y + GAP) + bytes(196))
        e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)

    # Shot 1: SRC0, event_bits=1, pool8_free=2 -> PUBLISHED + pixels match reference.
    # For M10, reproduce DSC_8106 real-hardware concurrent Pool 8 borrow (2->1->0, return->1, error=2):
    # M10 must record error=2 WITHOUT quarantining!
    shoot_m(SRC0, 1, 2, concurrent_p8=ml)
    assert tasks[-1] == (DST, DST + GAP)
    assert pack(e.read(DST, pitch * h)) + pack(e.read(DST + GAP, pitch * h)) == expected0
    assert frees == 1 and e.read(A + 28, 4) == words(1 if ml else 2)
    # Replay a quality retry on the just-finished audit state, as if the
    # caller had restored the original Y/UV pointers before releasing it.
    arena, msg, params = m["arena"], 0x32005000, 0x32006000
    saved = e.read(arena, 136)
    e.write(arena + 128, words(1, msg))
    e.write(msg, bytes(20) + words(DESC))
    e.write(params, bytes(24) + struct.pack("<BxHH", 1, w, h) + bytes(82)
            + words(SRC0, SRC0 + GAP, pitch, pitch))
    e.call_thumb(m["m9_bind"], (arena, msg, params))
    assert e.read(params+112, 8) == words(DST, DST+GAP)
    assert e.read(arena+64, 4) == words(2)
    e.write(arena, saved)
    if "nv65_cached_pairs" in m:
        slots = struct.unpack("<65536H", e.read(m["lut"]+0x110000, 131072))
        assert sorted(k for k in slots if k) == list(range(1216, 1920))
        assert all(slots[k] >= 1216 for k in (0x8080, 0xff00, 0x00ff))

    if ml:
        # Replay the actual M8 preview plane spacing. A malformed source
        # must stay untouched and never reach our allocator.
        simulate_concurrent_p8 = False
        current_event_bits = 1
        set_pool8_free(e, 2)
        # All three source images share boundary pages.
        e.map_region(0xCEA00000, 0x410000)
        y = 0xCEDF8800
        n = 160 * 120
        e.write(y, b"\x52\x97" * (n//2) + b"\x40\xbc" * (n//2))
        e.write(DESC, struct.pack("<BxHH6x4I", 1, 160, 120, 160, 160, y, y+n+64) + bytes(196))
        e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
        assert tasks[-1] == (y, y+n+64) and frees == 1
        # Check all rows including the last active pair and the 44-byte
        # pitch padding, against the same independent host-side LUT model.
        from read_m9 import eval_nv65_pair
        mapped = struct.pack("<I", eval_nv65_pair(lut_bytes, 0xbc409752))
        for y, pw, ph, stride, gap in [(0xCEA84800,1620,1080,1664,1810432),
                                      (0xCEA00000,640,424,640,271360)]:
            plane = stride*ph
            original = b"\x52\x97"*(plane//2) + bytes(gap-plane) + b"\x40\xbc"*(plane//2)
            e.write(y, original)
            e.write(DESC, struct.pack("<BxHH6x4I", 1, pw, ph, stride, stride, y, y+gap) + bytes(196))
            e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
            out_y, out_uv = tasks[-1]
            assert out_y in (DST, DST+span) and out_uv == out_y+gap
            assert e.read(y, len(original)) == original
            assert e.read(out_y, plane) == (mapped[:2]*(pw//2) + bytes(stride-pw))*ph
            assert e.read(out_uv, plane) == (mapped[2:]*(pw//2) + b"\x80"*(stride-pw))*ph
            assert e.read(A+28,4) == words(2)
        assert frees == 3 and pri_calls[-4:] == [(0,40),(0,0)]*2
        # Fresh job for the same still, with stock input planes restored.
        # The second codec job must never silently get the original colors.
        e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
        assert tasks[-1][0] in (DST, DST+span) and frees == 4
        assert e.read(tasks[-1][0],2) + e.read(tasks[-1][1],2) == mapped
        assert e.read(y, len(original)) == original
        assert pri_calls[-2:] == [(0,40),(0,0)]
        frees -= 1
        del pri_calls[-2:]
        # Neither another bank nor a stale queue may inherit this still.
        other = 0xCEF1FE00
        e.write(DESC, struct.pack("<BxHH6x4I", 1, 1620, 1080, 1664, 1664,
                                  other, other+1810432) + bytes(196))
        e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
        assert tasks[-1] == (other,other+1810432) and frees == 3
        t += 8_000_000
        e.write(DESC, struct.pack("<BxHH6x4I", 1, pw, ph, stride, stride, y, y+gap) + bytes(196))
        e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
        assert tasks[-1] == (y, y+gap) and frees == 3
        # Keep subsequent main-only accounting independent.
        frees -= 2
        del pri_calls[-4:]
        set_pool8_free(e, 1)

    # Shot 2: SRC1, event_bits=3 (DSC_7948 real-hardware flag!) -> ALSO PUBLISHED!
    # For M10, verify thumbnail + overlapping main m9_start do NOT clobber Shot 2 pairing.
    e.write(DST, b"\x55" * span)
    if ml:
        current_event_bits = 3
        lose_completion = False
        simulate_concurrent_p8 = False
        msg_main, msg_thumb, msg_other = 0x32000000, 0x32001000, 0x32002000
        thumb_desc, other_desc = 0x32003000, 0x32004000
        e.write(DESC, struct.pack("<BxHH6x4I", 1, w, h, pitch, pitch, SRC1, SRC1 + GAP) + bytes(196))
        e.write(thumb_desc, struct.pack("<BxHH6x4I", 1, 640, 424, 640, 640, SRC2, SRC2 + 271360) + bytes(196))
        e.write(other_desc, struct.pack("<BxHH6x4I", 1, w, h, pitch, pitch, SRC2, SRC2 + GAP) + bytes(196))
        e.write(msg_main, bytes(12) + words(0x1021640B, 0x42181801, DESC, 0))
        e.write(msg_thumb, bytes(12) + words(0x1021640B, 0x42181801, thumb_desc, 0))
        e.write(msg_other, bytes(12) + words(0x1021640B, 0x42181801, other_desc, 0))
        e.call_thumb(m["m9_start"], (m["arena"], msg_main), max_insns=0)
        e.call_thumb(m["m9_start"], (m["arena"], msg_thumb), max_insns=0)
        e.call_thumb(m["m9_start"], (m["arena"], msg_other), max_insns=0)
        e.call_thumb(0x10216314, (msg_main,), max_insns=0)
    else:
        shoot_m(SRC1, 3, 2)
    target = spare if ml else DST
    assert tasks[-1] == (target, target + GAP)
    assert pack(e.read(target, pitch*h)) + pack(e.read(target+GAP, pitch*h)) == expected1
    assert frees == (1 if ml else 2) and e.read(A+28,4)==words(1 if ml else 2)
    if ml:
        assert loans == ["take","give"] and available == 6
        assert e.read(spare+span,128)==b"Z"*128
        available=1
    if "nv65_cached_pairs" in m:
        # Rejected palette holds counts. It must never be used for row lookup.
        counts = struct.unpack("<65536H", e.read(m["lut"]+0x110000, 131072))
        assert sum(counts) == (16 if ml else 29) * (w // 2) and max(counts) < 1216

    # Shot 3: SRC2, pool8_free=1 -> POOL_LOW clean passthrough (no Pool 8 touch)
    shoot_m(SRC2, 1, 1)
    assert tasks[-1] == (SRC2, SRC2 + GAP)
    assert frees == (1 if ml else 2) and e.read(A + 28, 4) == words(1)

    # Shot 4: SRC0 recovers cleanly once pool8_free returns to 2 -> published_m becomes 3
    shoot_m(SRC0, 1, 2)
    assert tasks[-1] == (DST, DST + GAP)
    assert pack(e.read(DST, pitch * h)) + pack(e.read(DST + GAP, pitch * h)) == expected0
    assert frees == (2 if ml else 3) and e.read(A + 28, 4) == words(2)

    er = e.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D391003

    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import read_m9

    parsed = read_m9.parse_bin(files["A:\\ZFC\\M9.BIN"], table=lut_bytes)
    log_check = read_m9.verify_log_line(files["A:\\ZFC\\WL.LOG"], parsed)
    assert log_check["fields"][0] == 1
    hdr = parsed["header"]
    assert (hdr["total_m"], hdr["published_m"], hdr["skipped_pool_low"], hdr["quarantined"]) == (4, 3, 1, 0)
    assert parsed["lut_check"]["table_hash_match"] is True
    assert parsed["lut_check"]["sample_mismatches"] == 0
    assert parsed["shots"][1]["event_bits"] == 3 and parsed["shots"][1]["status"] == 1
    assert parsed["shots"][2]["status"] == 2  # POOL_LOW

    if ml:
        assert parsed["shots"][0]["preview_status"] == {
            "1620x1080": "预览重排时源地址变化", "640x424": "预览重排超时", "160x120": "布局不匹配",
        }
        assert parsed["shots"][0]["error"] == 2 and parsed["shots"][0]["returned"] == 1
        assert [r["ml"]["pool"] for r in parsed["shots"]] == [8,16,16,8]
        assert parsed["shots"][1]["ml"]["caller_rows"] == 3712
        assert parsed["shots"][1]["ml"]["ready"] == 2
        assert pri_calls == [(0, 40), (0, 0)] * 3, pri_calls
    # Shot 5: lost completion -> quarantine, never returns block, Shot 6 safely passthroughs
    shoot_m(SRC1, 1, 2, lost=True)
    assert e.read(A + 28, 4) == words(1)
    assert frees == (2 if ml else 3)
    shoot_m(SRC2, 1, 2)
    assert tasks[-1] == (SRC2, SRC2 + GAP)
    if ml:
        assert pri_calls == [(0, 40), (0, 0)] * 4, pri_calls
    er2 = e.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er2 == 0x4D391803
    log_path = r"A:\ZFC\WL.LOG"
    latest = read_m9.parse_bin(files[r"A:\ZFC\M9.BIN"], table=lut_bytes)
    read_m9.verify_log_line(files[log_path], latest)
    assert files[log_path].count(b"M91 ") == 1
    changed = files[log_path].replace(b"M91 ", b"EXT ")
    files[log_path] = changed
    er3 = e.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er3 == 0x4D391A03 and files[log_path] == changed


def test_missing_lut_passthrough(stock, artifact):
    e, m = prepare_harness(stock, artifact, {"A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    quality, result = setup_dispatch_env(e)
    e.map_region(SRC0, SPAN)
    tasks = []
    t = 2**32 - 5000

    def hook(cpu, pc, size, unused):
        nonlocal t
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        if pc == 0x10035E48:
            raise AssertionError("chg_pri must not be called when LUT is missing")
        if pc == CLOCK:
            t += 10
            e.write(a, struct.pack("<Q", t))
            ret = 1
        elif pc == 0x101988FA:
            ret = 1
        elif pc == 0x101988DE:
            ret = 0
        elif pc == 0x1011AB22:
            cpu.reg_write(UC_ARM_REG_R0, b)
            cpu.reg_write(UC_ARM_REG_PC, 0x10216315)
            return
        elif pc == 0x1011AB98 and b == 5:
            e.write(c, words(1))
            e.write(result + 0x90, words(3_000_000))
            e.write(result + 0x98, words(0x60001))
            cpu.reg_write(UC_ARM_REG_R0, 0x41051401)
            cpu.reg_write(UC_ARM_REG_R1, result)
            cpu.reg_write(UC_ARM_REG_PC, 0x102161B3)
            return
        else:
            ret = 1
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (
        0x10035E48,
        CLOCK,
        quality,
        0x101988FA,
        0x101988DE,
        0x1011AB22,
        0x1011AB98,
        0x1011AB80,
        0x1011AB88,
        0x1019F13A,
        0x1019F238,
        0x1019F1AA,
    ):
        e._uc.hook_add(UC_HOOK_CODE, hook, begin=pc, end=pc)

    def mem_write(cpu, access, addr, size, val, user):
        if val & 1:
            tasks.append(struct.unpack("<II", e.read(0x24072430, 8)))

    e._uc.hook_add(UC_HOOK_MEM_WRITE, mem_write, begin=0x24072004, end=0x24072007)
    e.write(DESC, struct.pack("<BxHH6x4I", 1, W, H, S, S, SRC0, SRC0 + GAP) + bytes(196))
    e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
    assert tasks == [(SRC0, SRC0 + GAP)]
    assert e.read(A + 28, 4) == words(2)
    er = e.call_thumb(m["m9_export"], (m["arena"], m["m9_path"], m["m9_log"]), max_insns=0).r0
    assert er == 0x4D392000
