"""Stage 2A Unicorn L2 parity tests for Batch 2 unified photo pipeline (M16 + Cloud Color NP3)."""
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
    UC_ARM_REG_SP,
)

from zfc_prism.host import date_stamp as ds_host
from zfc_prism.host import film_grain as fg_host
from zfc_prism.host import np3_yf4 as np3_host
from zfc_prism.host import soft_focus as sf_host
from zfc_prism.loader.lut_combo import M9_SOURCES, compile_thumb_kernel

MEDIA_DIR = Path(__file__).resolve().parents[1] / "src/media"
CODE_BASE = 0x10000
RAM_BASE = 0xC0000000
RAM_SIZE = 0x00400000  # 4 MiB
STACK_TOP = RAM_BASE + RAM_SIZE - 0x1000
STOP_ADDR = 0x0000F000

M16_SYMS = (
    "m9_init", "m9_done", "m9_bind", "m9_start", "m9_export",
    "m16_set_fx", "m16_fx_soft_prepare", "m16_fx_soft_row",
    "m16_fx_grain_row", "m16_fx_lut_blend_row", "m16_fx_date_stamp",
    "m16_fx_crd_hook", "m16_fx_latch_shot",
)


@pytest.fixture(scope="module")
def m16_kernel():
    return compile_thumb_kernel(
        MEDIA_DIR, M9_SOURCES, "m9_call", M16_SYMS,
        adaptive=True, ml=True, no_jump_tables=True, defines=("M16",),
    )


@pytest.fixture(scope="module")
def np3_kernel():
    return compile_thumb_kernel(
        MEDIA_DIR, ("cloud_np3.c",), "np3_mipu_hook",
        ("np3_scan_slots", "np3_select_slot", "np3_mipu_hook"),
        no_jump_tables=True,
    )


@pytest.fixture(scope="module")
def grain_blob():
    return fg_host.data_blob()


@pytest.fixture(scope="module")
def stamp_table():
    return ds_host.font_table()


def _make_uc(kernel: bytes, stub_addrs: tuple[int, ...] = ()) -> Uc:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00000000, 0x00040000)
    uc.mem_map(RAM_BASE, RAM_SIZE)
    uc.mem_write(CODE_BASE, kernel)
    uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
    uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
    # Map stub pages for firmware calls
    pages = set(a & ~0xFFF for a in stub_addrs)
    for pg in sorted(pages):
        uc.mem_map(pg, 0x1000)
    return uc


def _call(uc: Uc, entry: int, *args: int) -> int:
    regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
    uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
    uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
    for reg, val in zip(regs, args[:4]):
        uc.reg_write(reg, val & 0xFFFFFFFF)
    if len(args) > 4:
        extra = args[4:]
        sp = STACK_TOP - 4 * len(extra)
        sp &= ~7
        uc.reg_write(UC_ARM_REG_SP, sp)
        for i, val in enumerate(extra):
            uc.mem_write(sp + 4 * i, struct.pack("<I", val & 0xFFFFFFFF))
    uc.emu_start(entry | 1, STOP_ADDR, timeout=10_000_000)
    return uc.reg_read(UC_ARM_REG_R0)


def _write_fx_state(
    uc: Uc,
    addr: int,
    *,
    lut_strength: int = 0,
    soft_style: int = 0,
    soft_level: int = 0,
    grain_style: int = 0,
    grain_strength: int = 3,
    grain_nef: int = 0,
    stamp_mode: int = 0,
    stamp_style: int = 0,
    np3_slot: int = 0,
    grain_data: int = 0,
    stamp_table: int = 0,
    soft_scratch: int = 0,
    shot_date: tuple[int, int, int, int, int] = (2026, 12, 23, 21, 45),
    shot_orient: int = 0,
    shot_valid: int = 1,
    fx_seed: int = 0x12345679,
) -> None:
    buf = bytearray(256)
    struct.pack_into(
        "<16I", buf, 0,
        0x31435846, 1, lut_strength, soft_style,
        soft_level, grain_style, grain_strength, grain_nef,
        stamp_mode, stamp_style, np3_slot, 0,
        grain_data, stamp_table, soft_scratch, 0,
    )
    y, m, d, hr, mn = shot_date
    struct.pack_into("<HBBBBBB", buf, 64, y, m, d, hr, mn, shot_orient, shot_valid)
    struct.pack_into("<II", buf, 72, 1, fx_seed)
    uc.mem_write(addr, bytes(buf))


def _make_test_luma(w: int, h: int) -> bytearray:
    out = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            base = (x * 220 // w + y * 80 // h) & 255
            # Add bright highlight square for Black Mist testing
            if w // 3 <= x < w // 2 and h // 3 <= y < h // 2:
                base = 248
            out[y * w + x] = base
    return out


def test_compile_sizes_and_pic(m16_kernel, np3_kernel):
    m16_bin, m16_syms = m16_kernel
    np3_bin, np3_syms = np3_kernel
    assert 0 < len(m16_bin) < 24_000, f"Unexpected m9 -DM16 size: {len(m16_bin)}"
    assert 0 < len(np3_bin) < 12_000, f"Unexpected cloud_np3 size: {len(np3_bin)}"
    for sym in M16_SYMS:
        assert sym in m16_syms
    for sym in ("np3_scan_slots", "np3_select_slot", "np3_mipu_hook"):
        assert sym in np3_syms


@pytest.mark.parametrize("strength_idx", [0, 1, 2, 3])
def test_lut_strength_blend_parity(m16_kernel, strength_idx):
    raw, syms = m16_kernel
    uc = _make_uc(raw)
    w = 64
    in_y = bytes((i * 3) & 255 for i in range(w))
    in_uv = bytes((128 + ((i * 5) % 60) - 30) & 255 for i in range(w))
    out_y = bytes((255 - i * 2) & 255 for i in range(w))
    out_uv = bytes((128 + ((i * 7) % 80) - 40) & 255 for i in range(w))
    a_iy, a_iuv = RAM_BASE + 0x1000, RAM_BASE + 0x1100
    a_oy, a_ouv = RAM_BASE + 0x1200, RAM_BASE + 0x1300
    uc.mem_write(a_iy, in_y)
    uc.mem_write(a_iuv, in_uv)
    uc.mem_write(a_oy, out_y)
    uc.mem_write(a_ouv, out_uv)
    _call(uc, CODE_BASE + syms["m16_fx_lut_blend_row"], a_iy, a_iuv, a_oy, a_ouv, w, strength_idx)
    got_y = bytes(uc.mem_read(a_oy, w))
    got_uv = bytes(uc.mem_read(a_ouv, w))
    if strength_idx == 0:
        assert got_y == out_y and got_uv == out_uv
    else:
        wt = 4 - strength_idx
        inv = strength_idx
        exp_y = bytes(((a * inv + b * wt + 2) >> 2) for a, b in zip(in_y, out_y))
        exp_uv = bytes(((a * inv + b * wt + 2) >> 2) for a, b in zip(in_uv, out_uv))
        assert got_y == exp_y
        assert got_uv == exp_uv


@pytest.mark.parametrize("style,level", [(1, 0), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2)])
def test_soft_focus_byte_parity(m16_kernel, style, level):
    raw, syms = m16_kernel
    uc = _make_uc(raw)
    w, h = 320, 240
    plane = _make_test_luma(w, h)
    ref = bytearray(plane)
    sf_host.soft_plane(ref, w, h, w, style, level)

    fx_addr = RAM_BASE + 0x1000
    src_addr = RAM_BASE + 0x10000
    scratch_addr = RAM_BASE + 0x40000
    row_addr = RAM_BASE + 0x80000
    _write_fx_state(uc, fx_addr, soft_style=style, soft_level=level, soft_scratch=scratch_addr)
    uc.mem_write(src_addr, bytes(plane))

    ok = _call(uc, CODE_BASE + syms["m16_fx_soft_prepare"], fx_addr, src_addr, w, w, h)
    assert ok == 1
    out = bytearray()
    for y in range(h):
        uc.mem_write(row_addr, bytes(plane[y * w : (y + 1) * w]))
        _call(uc, CODE_BASE + syms["m16_fx_soft_row"], fx_addr, row_addr, y, w, y & 1)
        out.extend(uc.mem_read(row_addr, w))
    assert out == ref, f"Soft focus mismatch for style={style} level={level}"


@pytest.mark.parametrize("style,strength,is_preview", [(1, 1, 0), (1, 6, 0), (2, 1, 0), (2, 6, 1)])
def test_film_grain_byte_parity(m16_kernel, grain_blob, style, strength, is_preview):
    raw, syms = m16_kernel
    uc = _make_uc(raw)
    w, h = 320, 64
    seed = 0x5A3C1177
    plane = bytes(_make_test_luma(w, h))
    ref = fg_host.grain_plane(plane, w, w, h, style, strength, bool(is_preview), seed, data=grain_blob)

    fx_addr = RAM_BASE + 0x1000
    grain_addr = RAM_BASE + 0x10000
    row_addr = RAM_BASE + 0x50000
    _write_fx_state(
        uc, fx_addr, grain_style=style, grain_strength=strength,
        grain_data=grain_addr, fx_seed=seed,
    )
    uc.mem_write(grain_addr, grain_blob)

    out = bytearray()
    for y in range(h):
        uc.mem_write(row_addr, plane[y * w : (y + 1) * w])
        _call(uc, CODE_BASE + syms["m16_fx_grain_row"], fx_addr, row_addr, y, w, seed, is_preview)
        out.extend(uc.mem_read(row_addr, w))
    assert bytes(out) == ref


def test_nef_xmp_crd_hook(m16_kernel):
    raw, syms = m16_kernel
    crd_fn = 0x101B809A
    uc = _make_uc(raw, (crd_fn,))
    emitted: list[tuple[str, int]] = []

    def _stub_emit(u: Uc, addr: int, size: int, user_data):
        if addr == crd_fn:
            name_ptr = u.reg_read(UC_ARM_REG_R1)
            val = u.reg_read(UC_ARM_REG_R2)
            raw_s = bytes(u.mem_read(name_ptr, 24)).split(b"\0", 1)[0].decode("ascii")
            emitted.append((raw_s, val))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, _stub_emit, begin=crd_fn, end=crd_fn + 2)
    fx_addr = RAM_BASE + 0x1000
    writer_addr = RAM_BASE + 0x2000

    # FUJI400 strength 4, NEF ON
    _write_fx_state(uc, fx_addr, grain_style=1, grain_strength=4, grain_nef=1)
    uc.mem_write(writer_addr, struct.pack("<III", RAM_BASE + 0x3000, 512, 0))
    _call(uc, CODE_BASE + syms["m16_fx_crd_hook"], fx_addr, writer_addr)
    amt, sz, fq = fg_host.lightroom_grain(1, 4)
    assert emitted == [("GrainAmount", amt), ("GrainSize", sz), ("GrainFrequency", fq)]

    # Overflow/low space -> skipped
    emitted.clear()
    uc.mem_write(writer_addr, struct.pack("<III", RAM_BASE + 0x3000, 80, 0))
    _call(uc, CODE_BASE + syms["m16_fx_crd_hook"], fx_addr, writer_addr)
    assert emitted == []

    # HP5 strength 6, NEF ON
    _write_fx_state(uc, fx_addr, grain_style=2, grain_strength=6, grain_nef=1)
    uc.mem_write(writer_addr, struct.pack("<III", RAM_BASE + 0x3000, 512, 0))
    _call(uc, CODE_BASE + syms["m16_fx_crd_hook"], fx_addr, writer_addr)
    amt, sz, fq = fg_host.lightroom_grain(2, 6)
    assert emitted == [("GrainAmount", amt), ("GrainSize", sz), ("GrainFrequency", fq)]


@pytest.mark.parametrize(
    "mode,style,orient",
    [
        (ds_host.MODE_DATE, 0, ds_host.ORIENT_LANDSCAPE),
        (ds_host.MODE_DATE_TIME, ds_host.GLOW_FLAG | 0, ds_host.ORIENT_LANDSCAPE),
        (ds_host.MODE_DATE, ds_host.GLOW_FLAG | 1, ds_host.ORIENT_CCW),
        (ds_host.MODE_DATE, 2, ds_host.ORIENT_CW),
    ],
)
def test_date_stamp_byte_parity(m16_kernel, stamp_table, mode, style, orient):
    raw, syms = m16_kernel
    uc = _make_uc(raw)
    w, h = 640, 424
    date = (2026, 12, 23, 21, 45)
    y_ref = bytearray([48] * (w * h))
    c_ref = bytearray([128] * (w * h))
    assert ds_host.stamp_frame(y_ref, c_ref, w, h, w, w, 1, date, mode, style, orient, table=stamp_table)

    fx_addr = RAM_BASE + 0x1000
    tbl_addr = RAM_BASE + 0x10000
    y_addr = RAM_BASE + 0x40000
    c_addr = RAM_BASE + 0x90000
    _write_fx_state(
        uc, fx_addr, stamp_mode=mode, stamp_style=style, stamp_table=tbl_addr,
        shot_date=date, shot_orient=orient, shot_valid=1,
    )
    uc.mem_write(tbl_addr, stamp_table)
    uc.mem_write(y_addr, bytes([48] * (w * h)))
    uc.mem_write(c_addr, bytes([128] * (w * h)))

    rc = _call(uc, CODE_BASE + syms["m16_fx_date_stamp"], fx_addr, y_addr, c_addr, w, w, w, h, 0)
    assert rc == 1
    assert bytes(uc.mem_read(y_addr, w * h)) == bytes(y_ref)
    assert bytes(uc.mem_read(c_addr, w * h)) == bytes(c_ref)


def test_date_stamp_respects_xpan_crop_and_latch(m16_kernel, stamp_table):
    raw, syms = m16_kernel
    uc = _make_uc(raw)
    fx_addr = RAM_BASE + 0x1000
    ctx_addr = RAM_BASE + 0x2000
    info_addr = RAM_BASE + 0x10000
    tbl_addr = RAM_BASE + 0x20000
    w, h = 640, 424
    y_addr = RAM_BASE + 0x50000
    c_addr = RAM_BASE + 0xA0000

    # Test fx_latch_shot reading info+0x261C (date) and info+0x260D (orientation)
    _write_fx_state(uc, fx_addr, stamp_mode=1, stamp_style=0, stamp_table=tbl_addr, shot_valid=0)
    uc.mem_write(ctx_addr + 0x3A4, struct.pack("<I", info_addr))
    uc.mem_write(info_addr + 0x261C, struct.pack("<HBBBBB", 2026, 12, 23, 22, 30, 5))
    uc.mem_write(info_addr + 0x260D, bytes([0]))
    _call(uc, CODE_BASE + syms["m16_fx_latch_shot"], fx_addr, ctx_addr)
    yr, mo, dy, hr, mn, ori, valid = struct.unpack("<HBBBBBB", uc.mem_read(fx_addr + 64, 8))
    assert (yr, mo, dy, hr, mn, ori, valid) == (2026, 12, 23, 22, 30, 0, 1)

    # Stamp with XPAN aspect mask (1): cropped height ~224 centered around y=100..324
    uc.mem_write(tbl_addr, stamp_table)
    uc.mem_write(y_addr, bytes([32] * (w * h)))
    uc.mem_write(c_addr, bytes([128] * (w * h)))
    rc = _call(uc, CODE_BASE + syms["m16_fx_date_stamp"], fx_addr, y_addr, c_addr, w, w, w, h, 1)
    assert rc == 1
    y_out = bytes(uc.mem_read(y_addr, w * h))
    # Nothing stamped outside XPAN band (top 96 rows and bottom 96 rows stay 32)
    assert all(b == 32 for b in y_out[: 96 * w])
    assert all(b == 32 for b in y_out[(h - 96) * w :])
    assert any(b != 32 for b in y_out[100 * w : 324 * w])


def test_cloud_np3_mipu_direct_isp_and_restore(np3_kernel):
    raw, syms = np3_kernel
    stubs = (
        0x1011BD12,  # MIPU_LATCH
        0x1011D39C,  # MIPU_WRITE_CMAT
        0x1011D44C,  # MIPU_WRITE_TONE
        0x1011D63A,  # MIPU_WRITE_RGB65
        0x1011D7AC,  # MIPU_WRITE_HSL
        0x1011D8FA,  # MIPU_WRITE_Y2C
        0x1045D964,  # PROP_GET
        0x1045D970,  # PROP_SET
    )
    uc = _make_uc(raw, stubs)
    calls: dict[str, list] = {"latch": [], "cmat": [], "tone": [], "rgb65": [], "hsl": [], "y2c": [], "prop_set": []}
    pc_val = [3]  # pretend stock Picture Control is Vivid (3)

    def _hook(u: Uc, addr: int, size: int, user_data):
        r0 = u.reg_read(UC_ARM_REG_R0)
        r1 = u.reg_read(UC_ARM_REG_R1)
        r2 = u.reg_read(UC_ARM_REG_R2)
        r3 = u.reg_read(UC_ARM_REG_R3)
        if addr == 0x1011BD12:
            calls["latch"].append((r0, r1))
        elif addr == 0x1011D39C:
            calls["cmat"].append(struct.unpack("<10h", u.mem_read(r1, 20)))
        elif addr == 0x1011D44C:
            calls["tone"].append((r1, r2, struct.unpack("<206H", u.mem_read(r3, 412))))
        elif addr == 0x1011D63A:
            calls["rgb65"].append((r1, r2, struct.unpack("<66H", u.mem_read(r3, 132))))
        elif addr == 0x1011D7AC:
            calls["hsl"].append((r1, struct.unpack("<32h", u.mem_read(r2, 64))))
        elif addr == 0x1011D8FA:
            calls["y2c"].append((r1, r2, struct.unpack("<258H", u.mem_read(r3, 516))))
        elif addr == 0x1045D964:
            u.reg_write(UC_ARM_REG_R0, pc_val[0] if r0 == 0x0526 else 0)
        elif addr == 0x1045D970:
            if r0 == 0x0526:
                pc_val[0] = r1
                calls["prop_set"].append(r1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for s in stubs:
        uc.hook_add(UC_HOOK_CODE, _hook, begin=s, end=s + 2)

    # Build a synthetic 1 KiB Direct-ISP .YF4 (gain 1.25x CMAT, boosted RGB65, 1.5x Y2C, hue-rotated HS01)
    cmat_in = (1280, 0, 0, 0, 1024, 0, 0, 0, 768)
    rgb65_curve = tuple(min(4095, (i * 4095 + 32) // 64) for i in range(65))
    y2c_in = (1536, 1536, 1536, 1536, 1536)
    hsl_in = tuple((300, 32, 16, 0) for _ in range(32))
    yf4 = np3_host.pack_direct_isp_yf4(
        "TestNP3", cmat_q10=cmat_in, y2c_q10=y2c_in,
        rgb65=(rgb65_curve, rgb65_curve, rgb65_curve), hsl_sectors=hsl_in,
    )
    info = np3_host.parse_direct_isp_yf4(yf4)
    assert info["name"] == "TestNP3" and info["has_hs01"] and info["has_rg01"]

    # Populate np3_box: slot 1 entry directly (entry offset after header+active_buf+io_buf)
    box_addr = RAM_BASE + 0x10000
    # Compute entry[0] offset safely: active_buf=40 (848 B) -> 888, io_buf (1024 B) -> 1912
    entry0 = box_addr + 1912
    uc.mem_write(entry0, struct.pack("<I", 3) + b"TestNP3".ljust(32, b"\0") + yf4[0x60 : 0x60 + 408] + yf4[512 : 512 + 440])

    # Mock mipu_handle (byte+4 = 0) and mipu_desc with CMAT, RGB65, Y2C, HSL
    handle = RAM_BASE + 0x2000
    desc = RAM_BASE + 0x2100
    stock_cmat = RAM_BASE + 0x2400
    uc.mem_write(stock_cmat, struct.pack("<10h", 1024, 0, 0, 0, 1024, 0, 0, 0, 1024, 7))
    uc.mem_write(desc + 0x54, struct.pack("<I", stock_cmat))
    uc.mem_write(desc + 0xCC, struct.pack("<I", 1))
    uc.mem_write(desc + 0xD0, struct.pack("<I", 1))

    rg_ptrs = RAM_BASE + 0x2500
    rg_data = RAM_BASE + 0x2600
    rg_stock = tuple(min(4095, (i * 4095 + 32) // 64) for i in range(65)) + (4095,)
    for i in range(6):
        uc.mem_write(rg_data + i * 132, struct.pack("<66H", *rg_stock))
        uc.mem_write(rg_ptrs + i * 4, struct.pack("<I", rg_data + i * 132))
    uc.mem_write(desc + 0x64, struct.pack("<I", rg_ptrs))

    y2_ptrs = RAM_BASE + 0x2B00
    y2_data = RAM_BASE + 0x2C00
    y2_stock = (1000,) * 257 + (0,)
    for b in range(2):
        uc.mem_write(y2_data + b * 516, struct.pack("<258H", *y2_stock))
        uc.mem_write(y2_ptrs + (b + 2) * 4, struct.pack("<I", y2_data + b * 516))
    uc.mem_write(desc + 0x78, struct.pack("<I", y2_ptrs))

    hs_ptrs = RAM_BASE + 0x3100
    hs_data = RAM_BASE + 0x3200
    for s in range(12):
        vals = (256,) * 32 if s in (0, 1, 2, 3) else (0,) * 32
        uc.mem_write(hs_data + s * 64, struct.pack("<32h", *vals))
        uc.mem_write(hs_ptrs + s * 4, struct.pack("<I", hs_data + s * 64))
    uc.mem_write(desc + 0x68, struct.pack("<I", hs_ptrs))

    # An in-flight MIPU callback excludes both ON and OFF before property changes.
    busy = box_addr + 32
    uc.mem_write(busy, struct.pack("<I", 1))
    snapshot = bytes(uc.mem_read(box_addr, 888))
    for slot in (1, 0):
        assert _call(uc, CODE_BASE + syms["np3_select_slot"], box_addr, slot, 0, 0) == 0
    assert uc.mem_read(box_addr, 888) == snapshot and not any(calls.values())
    uc.mem_write(busy, bytes(4))

    # Select slot 1 -> locks Picture Control (0x0526) to Standard (1)
    rc = _call(uc, CODE_BASE + syms["np3_select_slot"], box_addr, 1, 0, 0)
    assert rc == 1
    assert pc_val[0] == 1 and calls["prop_set"] == [1]

    assert uc.mem_read(busy, 4) == bytes(4)
    uc.mem_write(busy, struct.pack("<I", 1))
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9C9A + 5)
    assert not calls["cmat"] and not calls["latch"]
    assert uc.mem_read(busy, 4) == struct.pack("<I", 1)
    uc.mem_write(busy, bytes(4))

    # Run LV MIPU hook (0x100C9C9A + 5)
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9C9A + 5)
    assert len(calls["cmat"]) == 1
    assert calls["cmat"][0][:9] == cmat_in
    assert calls["cmat"][0][9] == 7
    assert len(calls["rgb65"]) == 6
    assert len(calls["y2c"]) == 2
    assert calls["y2c"][0][2][100] == 1500
    assert len(calls["hsl"]) == 12
    assert calls["latch"] == [(handle, 1)]

    # Partial 60 Hz LV commit with same gen_applied and no RGB65/Y2C/HSL descriptors:
    # must write only CMAT + latch, skipping untouched blocks.
    calls = {k: [] for k in calls}
    uc.mem_write(desc + 0x64, struct.pack("<III", 0, 0, 0))
    uc.mem_write(desc + 0x78, struct.pack("<I", 0))
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9C9A + 5)
    assert len(calls["cmat"]) == 1
    assert calls["rgb65"] == [] and calls["y2c"] == [] and calls["hsl"] == []
    assert calls["latch"] == [(handle, 1)]
    # A partial still descriptor on the same ISP instance must never inherit
    # the previous viewfinder's tone, saturation or hue tables.
    calls = {k: [] for k in calls}
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9730 + 5)
    assert len(calls["cmat"]) == 1 and calls["latch"] == [(handle, 1)]
    assert calls["rgb65"] == [] and calls["y2c"] == [] and calls["hsl"] == []
    calls = {k: [] for k in calls}
    uc.mem_write(desc + 0x54, bytes(4))
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9730 + 5)
    assert not any(calls.values())
    uc.mem_write(desc + 0x54, struct.pack("<I", stock_cmat))

    # A new LV preset without HS01 must release the previous hue transform
    # even when this particular update supplies only a matrix.
    entry1 = entry0 + 884
    uc.mem_write(entry1, bytes(uc.mem_read(entry0, 884)))
    uc.mem_write(entry1 + 36 + 144, bytes(8))
    assert _call(uc, CODE_BASE + syms["np3_select_slot"], box_addr, 2, 0, 0) == 1
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9C9A + 5)
    assert len(calls["hsl"]) == 12
    for bank, values in calls["hsl"]:
        assert values == ((256,) * 32 if bank < 4 else (0,) * 32)
    assert calls["latch"] == [(handle, 1)]
    calls = {k: [] for k in calls}
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9C9A + 5)
    assert calls["hsl"] == []
    assert _call(uc, CODE_BASE + syms["np3_select_slot"], box_addr, 1, 0, 0) == 1
    # Restore descriptors for Still and OFF restore checks.
    uc.mem_write(desc + 0x64, struct.pack("<I", rg_ptrs))
    uc.mem_write(desc + 0x68, struct.pack("<I", hs_ptrs))
    uc.mem_write(desc + 0x78, struct.pack("<I", y2_ptrs))

    # Run Still MIPU hook (0x100C9730 + 5)
    calls = {k: [] for k in calls}
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9730 + 5)
    assert len(calls["cmat"]) == 1
    assert calls["latch"] == [(handle, 1)]

    # Switch back to OFF (slot 0) -> restores PC=3 and next LV frame restores stock MIPU + latch
    calls = {k: [] for k in calls}
    rc = _call(uc, CODE_BASE + syms["np3_select_slot"], box_addr, 0, 0, 0)
    assert rc == 1
    assert pc_val[0] == 3 and calls["prop_set"] == [3]
    _call(uc, CODE_BASE + syms["np3_mipu_hook"], box_addr, handle, desc, 0x100C9C9A + 5)
    assert len(calls["cmat"]) == 1 and calls["cmat"][0][:9] == (1024, 0, 0, 0, 1024, 0, 0, 0, 1024)
    assert len(calls["rgb65"]) == 6 and len(calls["y2c"]) == 2 and len(calls["hsl"]) == 12
    assert calls["latch"] == [(handle, 1)]


def test_mipu_np3_hook_skips_on_nonzero_rc():
    """Verify shipped fx_mipu_np3 skips np3_mipu_hook when 0x100C9092 returns != 0."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    from zfc_prism.wlcp import LINK_BASE, relocate, unpack_wlcp

    wl_pat = Path(__file__).resolve().parents[1] / "outputs/phase4/fn-lut/WL.PAT"
    if not wl_pat.is_file():
        pytest.skip("fn-lut WL.PAT missing")
    patch = unpack_wlcp(wl_pat.read_bytes())
    edit = next(e for e in patch.edits if e.address == 0x100C9092)
    rep = relocate(edit.replacement, edit.relocs, 0)
    hook_addr = struct.unpack_from("<I", rep, 6)[0] & ~1
    off = hook_addr - LINK_BASE

    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    insns = list(md.disasm(patch.tail[off : off + 48], hook_addr))
    assert any(i.mnemonic == "cbnz" and i.op_str.startswith("r4,") for i in insns), insns

    # Extract movw/movt ip target for runner (1st blx ip) and np3_mipu_hook (2nd blx ip).
    targets = []
    movw = movt = None
    for i in insns:
        if i.mnemonic == "movw" and i.op_str.startswith("ip,"):
            movw = int(i.op_str.split("#")[1], 0)
        elif i.mnemonic == "movt" and i.op_str.startswith("ip,"):
            movt = int(i.op_str.split("#")[1], 0)
        elif i.mnemonic == "blx" and i.op_str == "ip" and movw is not None and movt is not None:
            targets.append(((movt << 16) | movw) & ~1)
            movw = movt = None
    assert len(targets) == 2, targets
    runner_addr, np3_hook = targets

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(LINK_BASE, (len(patch.tail) + 0x2000 + 0xFFF) & ~0xFFF)
    uc.mem_write(LINK_BASE, bytes(patch.tail))
    uc.mem_map(0x00000000, 0x10000)
    uc.mem_map(RAM_BASE, 0x10000)

    called = {"np3": 0}
    runner_rc = [1]

    def _runner_hook(u: Uc, addr: int, size: int, _):
        u.reg_write(UC_ARM_REG_R0, runner_rc[0])
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def _np3_hook(u: Uc, addr: int, size: int, _):
        called["np3"] += 1
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, _runner_hook, begin=runner_addr, end=runner_addr)
    uc.hook_add(UC_HOOK_CODE, _np3_hook, begin=np3_hook, end=np3_hook)

    for rc, want in ((1, 0), (0, 1)):
        called["np3"] = 0
        runner_rc[0] = rc
        uc.reg_write(UC_ARM_REG_R0, RAM_BASE + 0x1000)
        uc.reg_write(UC_ARM_REG_R1, RAM_BASE + 0x2000)
        uc.reg_write(UC_ARM_REG_R2, 1)
        uc.reg_write(UC_ARM_REG_SP, RAM_BASE + 0x8000)
        uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
        uc.emu_start(hook_addr | 1, STOP_ADDR, count=1000)
        assert uc.reg_read(UC_ARM_REG_R0) == rc
        assert called["np3"] == want


def test_m16_hans_font_coverage():
    """Every Chinese menu label in M13/M14/M15/M16 must exist in Z fc C 1.81 HANS_FONT=2."""
    import re
    from zfc_prism.loader import menu_framework
    from zfc_prism.platform.fonts import hans_codepoints, missing_hans_glyphs

    cps = hans_codepoints()
    assert len(cps) == 849

    # Check base MENU_STRINGS plus all conditional M14/M15/M16 string tuples in menu_framework.py
    pairs = list(menu_framework.MENU_STRINGS)
    src = Path(menu_framework.__file__).read_text(encoding="utf-8")
    for en, zh in re.findall(r'\("([^"]+)",\s*"([^"]+)"\)', src):
        pairs.append((en, zh))

    missing = {}
    for en, zh in pairs:
        miss = missing_hans_glyphs(zh, cps)
        if miss:
            missing[f"{en} ({zh})"] = miss
    assert not missing, f"Missing Z fc HANS_FONT=2 glyphs: {missing}"
