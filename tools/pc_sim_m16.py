#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Z fc Prism contributors
"""PC-side ARM Thumb-2 visual pipeline & Cloud Color NP3 MIPU simulator for M16.

Runs the exact compiled ``m9.c (-DM16)`` and ``cloud_np3.c`` Thumb-2 kernels in
Unicorn on a synthetic 320x240 NV16 test scene (color checker, skin patch, gray
ramp, sky gradient, bright specular highlight) and writes:
  - outputs/phase4/m16/pc_sim_preview.png  (labeled visual contact sheet)
  - outputs/phase4/m16/pc_sim_report.json  (byte-diff, XMP CRD, MIPU write/restore audit)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zfc_prism.host import date_stamp as ds_host
from zfc_prism.host import film_grain as fg_host
from zfc_prism.host import np3_yf4 as np3_host
from zfc_prism.loader.lut_combo import M9_SOURCES, compile_thumb_kernel

MEDIA_DIR = ROOT / "src/media"
CODE_BASE = 0x10000
RAM_BASE = 0xC0000000
RAM_SIZE = 0x00400000
STACK_TOP = RAM_BASE + RAM_SIZE - 0x1000
STOP_ADDR = 0x0000F000
M16_SYMS = (
    "m9_init", "m9_done", "m9_bind", "m9_start", "m9_export",
    "m16_set_fx", "m16_fx_soft_prepare", "m16_fx_soft_row",
    "m16_fx_grain_row", "m16_fx_lut_blend_row", "m16_fx_date_stamp",
    "m16_fx_crd_hook", "m16_fx_latch_shot",
)
W, H = 320, 240


def _make_uc(kernel: bytes, stub_addrs: tuple[int, ...] = ()) -> Uc:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00000000, 0x00040000)
    uc.mem_map(RAM_BASE, RAM_SIZE)
    uc.mem_write(CODE_BASE, kernel)
    uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
    uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
    for pg in sorted({a & ~0xFFF for a in stub_addrs}):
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
        sp = (STACK_TOP - 4 * len(extra)) & ~7
        uc.reg_write(UC_ARM_REG_SP, sp)
        for i, val in enumerate(extra):
            uc.mem_write(sp + 4 * i, struct.pack("<I", val & 0xFFFFFFFF))
    uc.emu_start(entry | 1, STOP_ADDR, timeout=20_000_000)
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
    shot_date: tuple[int, int, int, int, int] = (2026, 12, 23, 22, 45),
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


def make_test_scene() -> np.ndarray:
    """Create a rich 320x240 RGB scene (sky gradient, highlights, gray ramp, color patches)."""
    rgb = np.zeros((H, W, 3), dtype=np.uint8)
    ys = np.linspace(0.0, 1.0, H)[:, None]
    xs = np.linspace(0.0, 1.0, W)[None, :]
    # Sky/horizon background gradient
    rgb[:, :, 0] = np.clip(40 + 110 * ys + 25 * xs, 0, 255).astype(np.uint8)
    rgb[:, :, 1] = np.clip(75 + 95 * ys, 0, 255).astype(np.uint8)
    rgb[:, :, 2] = np.clip(170 - 65 * ys + 20 * (1 - xs), 0, 255).astype(np.uint8)
    # Bright specular circle (shows White Mist & Black Mist halation clearly)
    cy, cx = 66, 90
    dist2 = (np.arange(H)[:, None] - cy) ** 2 + (np.arange(W)[None, :] - cx) ** 2
    rgb[dist2 < 24 ** 2] = (252, 248, 240)
    rgb[(dist2 >= 24 ** 2) & (dist2 < 28 ** 2)] = (25, 28, 34)
    # Color checker patches (top right)
    patches = [
        (210, 70, 62), (65, 165, 85), (58, 102, 210),
        (232, 188, 148), (235, 200, 60), (195, 90, 160),
    ]
    for idx, col in enumerate(patches):
        r, c = divmod(idx, 3)
        y0, x0 = 26 + r * 42, 166 + c * 46
        rgb[y0 : y0 + 36, x0 : x0 + 40] = col
    # Neutral gray ramp (shows Film Grain across shadows -> highlights)
    ramp = np.linspace(16, 240, W, dtype=np.uint8)[None, :]
    rgb[126:174, :, 0] = ramp
    rgb[126:174, :, 1] = ramp
    rgb[126:174, :, 2] = ramp
    # Dark lower foreground (high contrast for Date Stamp readability)
    rgb[174:, :, 0] = (26 + 22 * xs).astype(np.uint8)
    rgb[174:, :, 1] = (30 + 20 * ys[174:]).astype(np.uint8)
    rgb[174:, :, 2] = (38 + 20 * (1 - xs)).astype(np.uint8)
    return rgb


def rgb_to_nv16(rgb: np.ndarray) -> tuple[bytearray, bytearray]:
    f = rgb.astype(np.float32)
    r, g, b = f[:, :, 0], f[:, :, 1], f[:, :, 2]
    y = np.clip(np.round(0.299 * r + 0.587 * g + 0.114 * b), 0, 255).astype(np.uint8)
    cb = np.clip(np.round(128 - 0.168736 * r - 0.331264 * g + 0.5 * b), 0, 255).astype(np.uint8)
    cr = np.clip(np.round(128 + 0.5 * r - 0.418688 * g - 0.081312 * b), 0, 255).astype(np.uint8)
    uv = np.empty((H, W), dtype=np.uint8)
    uv[:, 0::2] = cb[:, 0::2]
    uv[:, 1::2] = cr[:, 0::2]
    return bytearray(y.tobytes()), bytearray(uv.tobytes())


def nv16_to_rgb(y_buf: bytes | bytearray, uv_buf: bytes | bytearray) -> np.ndarray:
    y = np.frombuffer(y_buf, dtype=np.uint8).reshape(H, W).astype(np.float32)
    uv = np.frombuffer(uv_buf, dtype=np.uint8).reshape(H, W)
    cb = np.repeat(uv[:, 0::2], 2, axis=1).astype(np.float32) - 128.0
    cr = np.repeat(uv[:, 1::2], 2, axis=1).astype(np.float32) - 128.0
    r = np.clip(np.round(y + 1.402 * cr), 0, 255).astype(np.uint8)
    g = np.clip(np.round(y - 0.344136 * cb - 0.714136 * cr), 0, 255).astype(np.uint8)
    b = np.clip(np.round(y + 1.772 * cb), 0, 255).astype(np.uint8)
    return np.stack((r, g, b), axis=2)


def make_warm_film_lut(y_buf: bytes | bytearray, uv_buf: bytes | bytearray) -> tuple[bytes, bytes]:
    """Synthetic warm filmic target (mirrors a Photo LUT transform for blending tests)."""
    y = np.frombuffer(y_buf, dtype=np.uint8).astype(np.float32)
    uv = np.frombuffer(uv_buf, dtype=np.uint8).reshape(H, W).astype(np.float32)
    # Gentle S-curve on luma + warm amber tint
    yn = y / 255.0
    y_out = np.clip(np.round((yn * yn * (3.0 - 2.0 * yn) * 0.65 + yn * 0.35) * 255.0), 0, 255).astype(np.uint8)
    uv_out = uv.copy()
    uv_out[:, 0::2] = np.clip(np.round((uv[:, 0::2] - 128.0) * 1.12 - 14.0 + 128.0), 0, 255)
    uv_out[:, 1::2] = np.clip(np.round((uv[:, 1::2] - 128.0) * 1.18 + 16.0 + 128.0), 0, 255)
    return y_out.tobytes(), uv_out.astype(np.uint8).tobytes()


def run_arm_fx(
    m16_bin: bytes,
    syms: dict[str, int],
    grain_blob: bytes,
    stamp_blob: bytes,
    y_in: bytes,
    uv_in: bytes,
    *,
    lut_target: tuple[bytes, bytes] | None = None,
    lut_strength: int = 0,
    soft_style: int = 0,
    soft_level: int = 0,
    grain_style: int = 0,
    grain_strength: int = 3,
    grain_nef: int = 0,
    stamp_mode: int = 0,
    stamp_style: int = 0,
) -> tuple[bytes, bytes, str]:
    xmp_emitted: list[str] = []
    crd_fn = 0x101B809A
    uc = _make_uc(m16_bin, (crd_fn,))

    def _xmp_hook(u: Uc, addr: int, size: int, user_data):
        if addr == crd_fn:
            name_ptr = u.reg_read(UC_ARM_REG_R1)
            val = u.reg_read(UC_ARM_REG_R2)
            name = bytes(u.mem_read(name_ptr, 24)).split(b"\0", 1)[0].decode("ascii")
            xmp_emitted.append(f"crd:{name}={val}")
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, _xmp_hook, begin=crd_fn, end=crd_fn + 2)

    fx_addr = RAM_BASE + 0x1000
    writer_addr = RAM_BASE + 0x2000
    g_addr = RAM_BASE + 0x10000
    s_addr = RAM_BASE + 0x40000
    scratch = RAM_BASE + 0x60000
    iy_addr = RAM_BASE + 0xA0000
    iuv_addr = RAM_BASE + 0xC0000
    oy_addr = RAM_BASE + 0xE0000
    ouv_addr = RAM_BASE + 0x100000
    row_tmp = RAM_BASE + 0x120000
    seed = 0x12345679

    uc.mem_write(g_addr, grain_blob)
    uc.mem_write(s_addr, stamp_blob)
    uc.mem_write(iy_addr, y_in)
    uc.mem_write(iuv_addr, uv_in)
    if lut_target is not None:
        uc.mem_write(oy_addr, lut_target[0])
        uc.mem_write(ouv_addr, lut_target[1])
    else:
        uc.mem_write(oy_addr, y_in)
        uc.mem_write(ouv_addr, uv_in)

    _write_fx_state(
        uc, fx_addr,
        lut_strength=lut_strength, soft_style=soft_style, soft_level=soft_level,
        grain_style=grain_style, grain_strength=grain_strength, grain_nef=grain_nef,
        stamp_mode=stamp_mode, stamp_style=stamp_style,
        grain_data=g_addr, stamp_table=s_addr, soft_scratch=scratch, fx_seed=seed,
    )

    if lut_target is not None and lut_strength > 0:
        for row in range(H):
            off = row * W
            _call(uc, CODE_BASE + syms["m16_fx_lut_blend_row"],
                  iy_addr + off, iuv_addr + off, oy_addr + off, ouv_addr + off, W, lut_strength)

    if soft_style:
        assert _call(uc, CODE_BASE + syms["m16_fx_soft_prepare"], fx_addr, oy_addr, W, W, H) == 1
        for row in range(H):
            off = row * W
            uc.mem_write(row_tmp, bytes(uc.mem_read(oy_addr + off, W)))
            _call(uc, CODE_BASE + syms["m16_fx_soft_row"], fx_addr, row_tmp, row, W, row & 1)
            uc.mem_write(oy_addr + off, bytes(uc.mem_read(row_tmp, W)))

    if grain_style:
        for row in range(H):
            off = row * W
            uc.mem_write(row_tmp, bytes(uc.mem_read(oy_addr + off, W)))
            _call(uc, CODE_BASE + syms["m16_fx_grain_row"], fx_addr, row_tmp, row, W, seed, 0)
            uc.mem_write(oy_addr + off, bytes(uc.mem_read(row_tmp, W)))

    if stamp_mode:
        assert _call(uc, CODE_BASE + syms["m16_fx_date_stamp"], fx_addr, oy_addr, ouv_addr, W, W, W, H, 0) == 1

    if grain_style and grain_nef:
        uc.mem_write(writer_addr, struct.pack("<III", RAM_BASE + 0x3000, 512, 0))
        _call(uc, CODE_BASE + syms["m16_fx_crd_hook"], fx_addr, writer_addr)

    xmp_text = " ".join(xmp_emitted)
    return bytes(uc.mem_read(oy_addr, W * H)), bytes(uc.mem_read(ouv_addr, W * H)), xmp_text


def run_arm_np3_preview(np3_bin: bytes, np3_syms: dict[str, int], yf4_path: Path | None, *, caller=0x100C9C9A + 5) -> tuple[dict, np.ndarray]:
    """Run real compiled cloud_np3.c MIPU hook + stock restore audit."""
    stubs = (0x1011BD12, 0x1011D39C, 0x1011D44C, 0x1011D63A, 0x1011D7AC, 0x1011D8FA, 0x1045D964, 0x1045D970)
    uc = _make_uc(np3_bin, stubs)
    calls: dict[str, list] = {"cmat": [], "tone": [], "rgb65": [], "hsl": [], "y2c": [], "prop_set": []}
    pc_val = [3]

    def _hook(u: Uc, addr: int, size: int, user_data):
        r0 = u.reg_read(UC_ARM_REG_R0)
        r1 = u.reg_read(UC_ARM_REG_R1)
        r2 = u.reg_read(UC_ARM_REG_R2)
        r3 = u.reg_read(UC_ARM_REG_R3)
        if addr == 0x1011D39C:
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
        elif addr == 0x1045D970 and r0 == 0x0526:
            pc_val[0] = r1
            calls["prop_set"].append(r1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for st in stubs:
        uc.hook_add(UC_HOOK_CODE, _hook, begin=st, end=st + 2)

    if yf4_path and yf4_path.exists():
        yf4 = yf4_path.read_bytes()
        label = yf4_path.name
    else:
        yf4 = np3_host.pack_direct_isp_yf4(
            "SimFilmNP3",
            cmat_q10=(1180, -40, -10, -20, 1024, 0, -15, -35, 920),
            y2c_q10=(1280, 1280, 1280, 1280, 1280),
        )
        label = "synthetic"
    parsed = np3_host.parse_direct_isp_yf4(yf4)

    box = RAM_BASE + 0x10000
    entry0 = box + 1912
    title_b = parsed["name"].encode("ascii", "replace")[:31].ljust(32, b"\0")
    uc.mem_write(entry0, struct.pack("<I", 3) + title_b + yf4[0x60 : 0x60 + 408] + yf4[512 : 512 + 440])

    handle, desc = RAM_BASE + 0x2000, RAM_BASE + 0x2100
    stock_cmat = RAM_BASE + 0x2400
    uc.mem_write(stock_cmat, struct.pack("<10h", 1024, 0, 0, 0, 1024, 0, 0, 0, 1024, 7))
    uc.mem_write(desc + 0x54, struct.pack("<I", stock_cmat))
    tn_ptrs, tn_data = RAM_BASE + 0x3600, RAM_BASE + 0x3700
    tone_stock = tuple(range(206))
    for i in range(6):
        uc.mem_write(tn_data + i * 412, struct.pack("<206H", *tone_stock))
        uc.mem_write(tn_ptrs + i * 4, struct.pack("<I", tn_data + i * 412))
    uc.mem_write(desc + 0x5C, struct.pack("<I", tn_ptrs))
    rg_ptrs, rg_data = RAM_BASE + 0x2500, RAM_BASE + 0x2600
    rg_stock = tuple(min(4095, (i * 4095 + 32) // 64) for i in range(65)) + (4095,)
    for i in range(6):
        uc.mem_write(rg_data + i * 132, struct.pack("<66H", *rg_stock))
        uc.mem_write(rg_ptrs + i * 4, struct.pack("<I", rg_data + i * 132))
    uc.mem_write(desc + 0x64, struct.pack("<I", rg_ptrs))
    y2_ptrs, y2_data = RAM_BASE + 0x2B00, RAM_BASE + 0x2C00
    for b in range(2):
        uc.mem_write(y2_data + b * 516, struct.pack("<258H", *((1000,) * 257 + (0,))))
        uc.mem_write(y2_ptrs + (b + 2) * 4, struct.pack("<I", y2_data + b * 516))
    uc.mem_write(desc + 0x78, struct.pack("<I", y2_ptrs))
    hs_ptrs, hs_data = RAM_BASE + 0x3100, RAM_BASE + 0x3200
    for s in range(12):
        vals = (256,) * 32 if s in (0, 1, 2, 3) else (0,) * 32
        uc.mem_write(hs_data + s * 64, struct.pack("<32h", *vals))
        uc.mem_write(hs_ptrs + s * 4, struct.pack("<I", hs_data + s * 64))
    uc.mem_write(desc + 0x68, struct.pack("<I", hs_ptrs))

    assert _call(uc, CODE_BASE + np3_syms["np3_select_slot"], box, 1, 0, 0) == 1
    assert pc_val[0] == 1
    _call(uc, CODE_BASE + np3_syms["np3_mipu_hook"], box, handle, desc, caller)
    cmat_applied = list(calls["cmat"][0][:9]) if calls["cmat"] else [1024, 0, 0, 0, 1024, 0, 0, 0, 1024]
    rgb65_writes = len(calls["rgb65"])
    y2c_writes = len(calls["y2c"])
    hsl_writes = len(calls["hsl"])
    assert rgb65_writes == 6 and y2c_writes == 2 and hsl_writes == 12

    if parsed["bw"]:
        assert all(not any(row) for _, _, row in calls["y2c"])
    # Apply the actual captured ARM CMAT matrix + RGB65 R/G/B curves to the synthetic scene for visual inspection!
    scene = make_test_scene().astype(np.float32) / 255.0
    if calls["rgb65"]:
        x_in = np.linspace(0.0, 1.0, 65)
        for ch in range(3):
            curve = np.array(calls["rgb65"][2 * ch][2][:65], dtype=np.float32) / 4095.0
            scene[:, :, ch] = np.interp(scene[:, :, ch], x_in, curve)
    mat = np.array(cmat_applied, dtype=np.float32).reshape(3, 3) / 1024.0
    preview = np.clip(np.round(np.einsum("ij,hwj->hwi", mat, scene) * 255.0), 0, 255).astype(np.uint8)

    # Restore OFF -> verify stock CMAT restored byte-for-byte & PC restored to 3!
    for v in calls.values():
        v.clear()
    assert _call(uc, CODE_BASE + np3_syms["np3_select_slot"], box, 0, 0, 0) == 1
    assert pc_val[0] == 3
    _call(uc, CODE_BASE + np3_syms["np3_mipu_hook"], box, handle, desc, caller)
    assert calls["cmat"] == [(1024, 0, 0, 0, 1024, 0, 0, 0, 1024, 7)]
    assert calls["tone"] == [(i % 2, i // 2, tone_stock) for i in range(6)]
    assert calls["rgb65"] == [(i % 2, i // 2, rg_stock) for i in range(6)]
    assert calls["y2c"] == [(i, 1, (1000,) * 257 + (0,)) for i in range(2)]
    assert calls["hsl"] == [(i, (256 if i < 4 else 0,) * 32) for i in range(12)]
    return {
        "source": label,
        "name": parsed["name"],
        "pc_locked_to": 1,
        "pc_restored_to": pc_val[0],
        "cmat_applied_q10": cmat_applied,
        "rgb65_writes": rgb65_writes,
        "y2c_writes": y2c_writes,
        "hsl_writes": hsl_writes,
        "stock_restore_exact": True,
    }, preview


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--video-dir", type=Path, help="Compare all four M18 synthetic LV presets")
    ap.add_argument("--yf4", type=Path, default=None, help="Optional real converted .YF4 preset to test in MIPU sim")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "outputs/phase4/m16")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    np3_bin, np3_syms = compile_thumb_kernel(
        MEDIA_DIR, ("cloud_np3.c",), "np3_mipu_hook",
        ("np3_scan_slots", "np3_select_slot", "np3_mipu_hook"),
        no_jump_tables=True,
    )
    if args.video_dir:
        sheet = Image.new("RGB", (2*W, 2*(H+24)), (18, 20, 24))
        draw = ImageDraw.Draw(sheet)
        reports = []
        for i in range(4):
            path = args.video_dir / f"V{i+1:02}.YF4"
            assert path.is_file()
            row, rgb = run_arm_np3_preview(np3_bin, np3_syms, path)
            x, y = (i%2)*W, (i//2)*(H+24)
            draw.text((x+6, y+5), row["name"], fill="white")
            sheet.paste(Image.fromarray(rgb), (x, y+24))
            row["rgb65"] = struct.unpack_from("<65H", path.read_bytes(), 520)
            row["mean_abs_diff"] = float(np.abs(rgb.astype(float)-make_test_scene()).mean())
            assert row["mean_abs_diff"] > 0.5
            reports.append(row)
        sheet.save(args.out_dir / "video_preview.png")
        report = dict(camera_verified=False, scene="synthetic RGB", presets=reports)
        (args.out_dir / "video_report.json").write_text(json.dumps(report, indent=2)+"\n")
        return 0
    m16_bin, m16_syms = compile_thumb_kernel(
        MEDIA_DIR, M9_SOURCES, "m9_call", M16_SYMS,
        adaptive=True, ml=True, no_jump_tables=True, defines=("M16",),
    )
    grain_blob = fg_host.data_blob()
    stamp_blob = ds_host.font_table()

    base_rgb = make_test_scene()
    base_y, base_uv = rgb_to_nv16(base_rgb)
    lut_tgt = make_warm_film_lut(base_y, base_uv)

    cases = [
        ("Stock (Baseline)", dict()),
        ("LUT 100%", dict(lut_target=lut_tgt, lut_strength=0)),
        ("LUT 50%", dict(lut_target=lut_tgt, lut_strength=2)),
        ("White Mist Strong", dict(soft_style=1, soft_level=2)),
        ("Black Mist Strong", dict(soft_style=2, soft_level=2)),
        ("FUJI400 (6) + NEF", dict(grain_style=1, grain_strength=6, grain_nef=1)),
        ("HP5 (6) + Date Stamp", dict(grain_style=2, grain_strength=6, stamp_mode=1, stamp_style=4)),
        ("Full Combo", dict(lut_target=lut_tgt, lut_strength=1, soft_style=1, soft_level=1, grain_style=1, grain_strength=4, grain_nef=1, stamp_mode=1, stamp_style=4)),
    ]

    tiles: list[tuple[str, np.ndarray]] = []
    report_cases = []
    base_roundtrip = nv16_to_rgb(base_y, base_uv).astype(np.int16)
    for title, kw in cases:
        oy, ouv, xmp = run_arm_fx(m16_bin, m16_syms, grain_blob, stamp_blob, bytes(base_y), bytes(base_uv), **kw)
        rgb = nv16_to_rgb(oy, ouv)
        mad = float(np.abs(rgb.astype(np.int16) - base_roundtrip).mean())
        entry = {"name": title, "mean_abs_diff": round(mad, 3), "xmp_crd": xmp}
        if kw.get("grain_nef"):
            assert "crd:GrainAmount" in xmp, f"Missing crd:GrainAmount in {title}: {xmp!r}"
        if title != "Stock (Baseline)":
            assert mad > 0.2, f"{title} had unexpectedly tiny pixel diff: {mad}"
        tiles.append((title, rgb))
        report_cases.append(entry)

    np3_report, np3_rgb = run_arm_np3_preview(np3_bin, np3_syms, args.yf4)
    tiles.append((f"NP3: {np3_report['name']}", np3_rgb))

    # Build 3x3 labeled contact sheet PNG
    cols, rows = 3, 3
    hdr = 22
    sheet = Image.new("RGB", (cols * W, rows * (H + hdr)), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for idx, (label, arr) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x0, y0 = c * W, r * (H + hdr)
        draw.text((x0 + 8, y0 + 5), label, fill=(240, 232, 200))
        sheet.paste(Image.fromarray(arr), (x0, y0 + hdr))

    preview_path = args.out_dir / "pc_sim_preview.png"
    sheet.save(preview_path)
    report = {
        "passed": True,
        "scene": f"{W}x{H} NV16 synthetic",
        "m16_kernel_bytes": len(m16_bin),
        "np3_kernel_bytes": len(np3_bin),
        "cases": report_cases,
        "np3_mipu": np3_report,
        "preview_png": str(preview_path),
    }
    report_path = args.out_dir / "pc_sim_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
