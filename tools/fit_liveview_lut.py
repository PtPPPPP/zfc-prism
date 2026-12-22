"""Fit an Adobe .cube 3D LUT into LVLUT.BIN (5,120 B, LVL1 or LVL2) for LVIIP/LVMIPU and inspect LVREF.BIN (4,096 B, LVR1 or LVR2).

M12 (LVL2/LVR2) upgrades liveview support using real-hardware LVREF.BIN findings:
- `desc+0xA8` (`0x20381F90`, 36 B) is a 33-point u8 chroma-gain curve (`128 = 1.0x`) + 3 pad bytes
  (verified on camera in `m11-v2-r1-20261221/LVREF.BIN`: `[128]*9 + [124,120,...,32] + [0,0,0]`).
- `desc+0x54` (176 B) holds three signed 3x3 color matrices (`+0x00` 13-bit, `+0x14` 12-bit, `+0x88` 13-bit).
- `desc+0xC0` holds two 68 B (17-word) tables (`0x20381F00`, `0x20381F48`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

from nv65_table import parse_cube

LVLUT_MAGIC = 0x314C564C   # 'LVL1'
LVLUT2_MAGIC = 0x324C564C  # 'LVL2'
LVREF_MAGIC = 0x3152564C   # 'LVR1'
LVREF2_MAGIC = 0x3252564C  # 'LVR2'
LVLUT_BYTES = 5120
LVREF_BYTES = 4096
GAMMA_BYTES = 412
TONE_BYTES = 516
HUE_BYTES = 36
CMAT_BLOCK_BYTES = 176
TONE17_BYTES = 68
T88_BYTES = 516

# Exact 36 B real-hardware stock table captured at 0x20381F90 (desc+0xA8)
# in outputs/phase4/camera-baseline/m11-v2-r1-20261221/LVREF.BIN (459 commits).
STOCK_CHROMA33_REF = bytes([128] * 9 + list(range(124, 28, -4)) + [0, 0, 0])
assert len(STOCK_CHROMA33_REF) == HUE_BYTES

# Exact Q10 stock 3x3 CMAT slot0 (desc+0x54+0x00) verified identically across
# 1,039 real-hardware commits in m12-r3-20261222/{LVR.12,LVR.13,LVREF.BIN}.
STOCK_CMAT0_REF = ((1004, 13, 7), (5, 1024, -5), (2, 16, 1006))

REF_STATUS_NAMES = ["UNINIT", "READY", "MISSING", "BAD_SIZE", "BAD_MAGIC", "IO_ERR"]
REF_FIELDS = (
    "magic",
    "version",
    "bytes",
    "lut_status",
    "lut_flags",
    "lut_hash",
    "seen_commits",
    "applied_frames",
    "ref_captured",
    "last_mipu_id",
    "gamma_slots_seen",
    "tone_slots_seen",
    "hue_seen",
    "reserved0",
    "reserved1",
    "hash",
)


def checksum(words: tuple[int, ...] | list[int]) -> int:
    h = 0
    for w in words:
        h = ((h * 33) ^ w) & 0xFFFFFFFF
    return h


def _trilinear_cube(data: np.ndarray, rgb: np.ndarray) -> np.ndarray:
    """Evaluate a (N, N, N, 3) Adobe .cube table ([B][G][R]) at RGB points in [0, 1]."""
    n = data.shape[0]
    scaled = np.clip(rgb, 0.0, 1.0) * (n - 1)
    lo = np.floor(scaled).astype(np.int32)
    hi = np.minimum(lo + 1, n - 1)
    f = scaled - lo
    r0, g0, b0 = lo[..., 0], lo[..., 1], lo[..., 2]
    r1, g1, b1 = hi[..., 0], hi[..., 1], hi[..., 2]
    fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]

    c000 = data[b0, g0, r0]
    c001 = data[b0, g0, r1]
    c010 = data[b0, g1, r0]
    c011 = data[b0, g1, r1]
    c100 = data[b1, g0, r0]
    c101 = data[b1, g0, r1]
    c110 = data[b1, g1, r0]
    c111 = data[b1, g1, r1]

    c00 = c000 * (1.0 - fr) + c001 * fr
    c01 = c010 * (1.0 - fr) + c011 * fr
    c10 = c100 * (1.0 - fr) + c101 * fr
    c11 = c110 * (1.0 - fr) + c111 * fr
    c0 = c00 * (1.0 - fg) + c01 * fg
    c1 = c10 * (1.0 - fg) + c11 * fg
    return np.clip(c0 * (1.0 - fb) + c1 * fb, 0.0, 1.0)


def _decode_cmat_slot(block: bytes, off: int) -> dict:
    vals = list(struct.unpack_from("<9h", block, off))
    rows = [vals[0:3], vals[3:6], vals[6:9]]
    row_sums = [sum(r) for r in rows]
    avg_sum = sum(row_sums) / 3.0 if any(row_sums) else 0.0
    return {"offset": hex(off), "matrix": rows, "row_sums": row_sums, "implied_scale": round(avg_sum, 2)}


def _decode_desc_offsets(lo: int, hi: int) -> list[str]:
    out = []
    for idx in range(32):
        if lo & (1 << idx):
            out.append(hex(idx * 4))
    for idx in range(20):
        if hi & (1 << idx):
            out.append(hex((32 + idx) * 4))
    return out


def inspect_ref(data: bytes) -> dict:
    if len(data) != LVREF_BYTES:
        raise ValueError(f"LVREF.BIN size {len(data)} != {LVREF_BYTES}")
    words = struct.unpack(f"<{LVREF_BYTES // 4}I", data)
    hdr = dict(zip(REF_FIELDS, words[:16], strict=True))
    is_v1 = hdr["magic"] == LVREF_MAGIC and hdr["version"] == 1
    is_v2 = hdr["magic"] == LVREF2_MAGIC and hdr["version"] == 2
    if (not is_v1 and not is_v2) or hdr["bytes"] != LVREF_BYTES:
        raise ValueError(f"Invalid LVREF.BIN header: {hdr}")
    expected = checksum(words[:15]) ^ checksum(words[16:])
    if hdr["hash"] != expected:
        raise ValueError(f"LVREF.BIN checksum mismatch: {hdr['hash']:#x} != {expected:#x}")

    gamma = data[64 : 64 + GAMMA_BYTES]
    tone = data[476 : 476 + TONE_BYTES]
    hue = data[992 : 992 + HUE_BYTES]
    ls = hdr["lut_status"]
    hdr["lut_status_name"] = REF_STATUS_NAMES[ls] if ls < len(REF_STATUS_NAMES) else f"UNKNOWN({ls})"
    out = dict(
        header=hdr,
        stock_gamma_sha256=hashlib.sha256(gamma).hexdigest(),
        stock_tone_sha256=hashlib.sha256(tone).hexdigest(),
        stock_hue_sha256=hashlib.sha256(hue).hexdigest(),
        stock_gamma_u16_head=list(struct.unpack_from("<8H", gamma, 0)),
        stock_tone_u16_head=list(struct.unpack_from("<8H", tone, 0)),
        stock_hue_i8=list(struct.unpack_from("<36b", hue, 0)),
        stock_chroma33=list(hue[:33]),
    )
    if is_v2:
        cmat_seen, tone17_seen, t88_seen, cmat_applied = struct.unpack_from("<4I", data, 1028)
        stock_cmat = data[1044 : 1044 + CMAT_BLOCK_BYTES]
        t17_0 = list(struct.unpack_from("<17I", data, 1220))
        t17_1 = list(struct.unpack_from("<17I", data, 1288))
        stock_t88 = data[1356 : 1356 + T88_BYTES]
        out.update(
            desc_seen_offsets=_decode_desc_offsets(hdr["reserved0"], hdr["reserved1"]),
            cmat_seen=cmat_seen,
            tone17_seen=tone17_seen,
            t88_seen=t88_seen,
            cmat_applied=cmat_applied,
            stock_cmat_sha256=hashlib.sha256(stock_cmat).hexdigest(),
            stock_cmat_matrices={
                "slot0_0x00": _decode_cmat_slot(stock_cmat, 0x00),
                "slot1_0x14": _decode_cmat_slot(stock_cmat, 0x14),
                "slot2_0x88": _decode_cmat_slot(stock_cmat, 0x88),
            },
            stock_tone17_u32=[t17_0, t17_1],
            stock_t88_sha256=hashlib.sha256(stock_t88).hexdigest(),
        )
    return out


def fit_cmat_and_curves(data: np.ndarray, *, shift: int = 10, limit: int = 4095) -> dict:
    """Fit a 3x3 color matrix + 1D post-curves to a 3D .cube via alternating least squares."""
    g9 = np.linspace(0.0, 1.0, 9, dtype=np.float64)
    r_g, g_g, b_g = np.meshgrid(g9, g9, g9, indexing="ij")
    pts = np.stack([r_g, g_g, b_g], axis=-1).reshape(-1, 3)
    target = _trilinear_cube(data, pts).astype(np.float64)

    # Start with neutral diagonal curve estimate (inverse approximation via monotone interp)
    t_curve = np.linspace(0.0, 1.0, 65, dtype=np.float64)
    diag = _trilinear_cube(data, np.stack([t_curve, t_curve, t_curve], axis=-1)).astype(np.float64)
    curves = [diag[:, ch].copy() for ch in range(3)]
    m = np.eye(3, dtype=np.float64)

    # Regularized alternating least squares: target ≈ curve(pts @ M^T)
    reg = 1e-3 * np.eye(3, dtype=np.float64)
    xtx_inv = np.linalg.inv(pts.T @ pts + reg)
    for _ in range(4):
        # Estimate linear target by inverting current 1D curve monotonically
        lin_target = np.empty_like(target)
        for ch in range(3):
            mono = np.maximum.accumulate(curves[ch])
            lin_target[:, ch] = np.interp(target[:, ch], mono, t_curve)
        m_t = xtx_inv @ (pts.T @ lin_target)
        m = m_t.T
        lin_pred = np.clip(pts @ m.T, 0.0, 1.0)
        # Re-fit 1D curve per channel on binned linear predictions
        for ch in range(3):
            bins = np.linspace(0.0, 1.0, 17)
            centers = 0.5 * (bins[:-1] + bins[1:])
            xs, ys = [0.0], [float(np.clip(diag[0, ch], 0.0, 1.0))]
            for b0, b1, c in zip(bins[:-1], bins[1:], centers):
                mask = (lin_pred[:, ch] >= b0) & (lin_pred[:, ch] < b1)
                if np.any(mask):
                    xs.append(float(np.mean(lin_pred[mask, ch])))
                    ys.append(float(np.mean(target[mask, ch])))
            xs.append(1.0)
            ys.append(float(np.clip(diag[-1, ch], 0.0, 1.0)))
            curves[ch] = np.clip(np.interp(t_curve, xs, ys), 0.0, 1.0)

    scale = float(1 << shift)
    m_q = np.clip(np.rint(m * scale), -limit, limit).astype(np.int16)
    m_eff = m_q.astype(np.float64) / scale
    lin_q = np.clip(pts @ m_eff.T, 0.0, 1.0)
    pred_q = np.stack([np.interp(lin_q[:, ch], t_curve, curves[ch]) for ch in range(3)], axis=-1)
    cmat_mae = float(np.mean(np.abs(target - pred_q)))
    cmat_rmse = float(np.sqrt(np.mean((target - pred_q) ** 2)))
    return {
        "matrix_float": m,
        "matrix_q": m_q,
        "shift": shift,
        "t_curve": t_curve,
        "curves": curves,
        "cmat_rgb_mae": round(cmat_mae, 6),
        "cmat_rgb_rmse": round(cmat_rmse, 6),
    }


def fit_cmat_direct(data: np.ndarray, *, shift: int = 10, limit: int = 4095) -> dict:
    """Fit a pure linear 3x3 color matrix directly to a 3D .cube on a 9^3 grid (no phantom 1D curve)."""
    g9 = np.linspace(0.0, 1.0, 9, dtype=np.float64)
    r_g, g_g, b_g = np.meshgrid(g9, g9, g9, indexing="ij")
    pts = np.stack([r_g, g_g, b_g], axis=-1).reshape(-1, 3)
    target = _trilinear_cube(data, pts).astype(np.float64)
    reg = 1e-3 * np.eye(3, dtype=np.float64)
    m = (np.linalg.inv(pts.T @ pts + reg) @ (pts.T @ target)).T
    scale = float(1 << shift)
    m_q = np.clip(np.rint(m * scale), -limit, limit).astype(np.int16)
    m_eff = m_q.astype(np.float64) / scale
    pred = np.clip(pts @ m_eff.T, 0.0, 1.0)
    direct_mae = float(np.mean(np.abs(target - pred)))
    direct_rmse = float(np.sqrt(np.mean((target - pred) ** 2)))
    return {
        "matrix_float": m,
        "matrix_q": m_q,
        "shift": shift,
        "direct_rgb_mae": round(direct_mae, 6),
        "direct_rgb_rmse": round(direct_rmse, 6),
    }


def _apply_chroma33_sim(rgb: np.ndarray, chroma33: bytes, base_chroma33: bytes) -> np.ndarray:
    """Simulate YCbCr chroma scaling by chroma33[idx] / max(base_chroma33[idx], 1) vs luma."""
    arr = rgb.astype(np.float64)
    y = 0.299 * arr[:, 0] + 0.587 * arr[:, 1] + 0.114 * arr[:, 2]
    cb = -0.168736 * arr[:, 0] - 0.331264 * arr[:, 1] + 0.5 * arr[:, 2]
    cr = 0.5 * arr[:, 0] - 0.418688 * arr[:, 1] - 0.081312 * arr[:, 2]
    idx = np.clip(np.rint(y * 32.0).astype(int), 0, 32)
    c_new = np.frombuffer(chroma33[:33], dtype=np.uint8).astype(np.float64)[idx]
    c_stk = np.maximum(np.frombuffer(base_chroma33[:33], dtype=np.uint8).astype(np.float64)[idx], 1.0)
    gain = c_new / c_stk
    cb2, cr2 = cb * gain, cr * gain
    r = y + 1.402 * cr2
    g = y - 0.344136 * cb2 - 0.714136 * cr2
    b = y + 1.772 * cb2
    return np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0)


def _fit_chroma33(data: np.ndarray, base_chroma33: bytes, *, pre_cmat: np.ndarray | None = None) -> bytes:
    """Scale the 33-point real-hardware chroma-gain curve by the .cube's (residual) saturation ratio vs luma."""
    base = np.frombuffer(base_chroma33[:33], dtype=np.uint8).astype(np.float64)
    lumas = np.linspace(0.08, 0.96, 33, dtype=np.float64)
    angles = np.linspace(0.0, 2.0 * np.pi, 12, endpoint=False)
    gains = np.ones(33, dtype=np.float64)
    raw_gains = np.ones(33, dtype=np.float64)

    def _sat(arr: np.ndarray) -> np.ndarray:
        cb = -0.168736 * arr[:, 0] - 0.331264 * arr[:, 1] + 0.5 * arr[:, 2]
        cr = 0.5 * arr[:, 0] - 0.418688 * arr[:, 1] - 0.081312 * arr[:, 2]
        return np.hypot(cb, cr)

    for idx, y in enumerate(lumas):
        # Test moderate chroma ring around neutral gray at luma y
        amp = float(min(0.25, y * 0.6, (1.0 - y) * 0.6))
        if amp < 0.02:
            amp = 0.02
        samples = np.stack(
            [
                y + amp * np.cos(angles),
                y + amp * np.cos(angles - 2.0 * np.pi / 3.0),
                y + amp * np.cos(angles + 2.0 * np.pi / 3.0),
            ],
            axis=-1,
        )
        samples = np.clip(samples, 0.0, 1.0)
        mapped = _trilinear_cube(data, samples)
        in_sat = _sat(samples)
        out_sat = _sat(mapped)
        raw_gains[idx] = float(np.median(out_sat / np.maximum(in_sat, 1e-4)))
        if pre_cmat is None:
            ratio = raw_gains[idx]
            gains[idx] = np.clip(ratio, 0.0, 2.0)
        else:
            after_m = np.clip(samples @ pre_cmat.T, 0.0, 1.0)
            m_sat = _sat(after_m)
            if float(np.median(m_sat)) < 1e-3:
                gains[idx] = 0.0
            else:
                gains[idx] = np.clip(float(np.median(out_sat / np.maximum(m_sat, 1e-4))), 0.0, 2.0)
    # Smooth lightly across neighboring luma steps
    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float64)
    padded = np.pad(gains, (1, 1), mode="edge")
    gains = np.convolve(padded, kernel, mode="valid")
    scaled = np.clip(np.rint(base * gains), 0, 255).astype(np.uint8)
    # Snap near-monochrome curves cleanly to exact zero
    if float(np.max(raw_gains)) < 0.03:
        scaled[:] = 0
    return bytes(scaled) + b"\x00\x00\x00"


def fit_cube_to_lvlut(
    cube_path: Path,
    *,
    flags: int = 7,
    gamma_mask: int = 0x3F,
    tone_mask: int = 0x0F,
    hue_mask: int = 0x01,
    bit_depth: int = 12,
    version: int = 1,
    cmat_flags: int = 0,
    cmat_shift: int = 10,
    tone17_mask: int = 0,
    ref_path: Path | None = None,
) -> tuple[bytes, dict]:
    if not (8 <= bit_depth <= 14):
        raise ValueError(f"bit_depth {bit_depth} out of supported range [8, 14]")
    if version not in (1, 2):
        raise ValueError(f"Unsupported LVLUT version {version} (expected 1 or 2)")
    ref_info = None
    if ref_path is not None:
        ref_info = inspect_ref(ref_path.read_bytes())

    cube_size, rgb_255, _, _ = parse_cube(cube_path.read_text(encoding="utf-8", errors="replace"))
    data = np.clip(rgb_255 / 255.0, 0.0, 1.0).reshape(cube_size, cube_size, cube_size, 3).astype(np.float32)
    scale = (1 << bit_depth) - 1

    # 1) 206-point per-channel R/G/B 1D Gamma tables (412 B each)
    t_gamma = np.linspace(0.0, 1.0, GAMMA_BYTES // 2, dtype=np.float32)
    diag_rgb = np.stack([t_gamma, t_gamma, t_gamma], axis=-1)
    out_diag = _trilinear_cube(data, diag_rgb)
    gamma_curves = [out_diag[:, ch] for ch in range(3)]
    gamma_slots = b"".join(
        struct.pack(f"<{GAMMA_BYTES // 2}H", *np.clip(np.rint(gamma_curves[ch // 2] * scale), 0, scale).astype(int))
        for ch in range(6)
    )

    # 2) 257-point Tone Curve (514 B uint16 LE + 2 B tail = 516 B per slot)
    t_tone = np.linspace(0.0, 1.0, 257, dtype=np.float32)
    tone_diag = _trilinear_cube(data, np.stack([t_tone, t_tone, t_tone], axis=-1))
    luma_in = t_tone
    luma_out = 0.2126 * tone_diag[:, 0] + 0.7152 * tone_diag[:, 1] + 0.0722 * tone_diag[:, 2]
    tone_u16 = np.clip(np.rint(luma_out * scale), 0, scale).astype(int)
    tone_bytes = struct.pack("<257H", *tone_u16) + b"\x00\x00"
    tone_slots = tone_bytes * 4

    # 3) Evaluate 1D separable RGB approximation error against 3D .cube over a 9^3 uniform grid
    g9 = np.linspace(0.0, 1.0, 9, dtype=np.float32)
    r_g, g_g, b_g = np.meshgrid(g9, g9, g9, indexing="ij")
    grid_pts = np.stack([r_g, g_g, b_g], axis=-1).reshape(-1, 3)
    target_rgb = _trilinear_cube(data, grid_pts)
    approx_rgb = np.stack([np.interp(grid_pts[:, ch], t_gamma, gamma_curves[ch]) for ch in range(3)], axis=-1)
    ungraded_mae = float(np.mean(np.abs(target_rgb - grid_pts)))
    approx_mae = float(np.mean(np.abs(target_rgb - approx_rgb)))
    approx_rmse = float(np.sqrt(np.mean((target_rgb - approx_rgb) ** 2)))

    cmat_fit = None
    cmat_mode = None
    cmat_q_arr = None
    hw_lv_rgb_mae = None
    hw_cmat_verified = False
    if version == 1:
        # Legacy v1 18-sector signed (d_hue, d_sat) pairs
        hue_pairs = bytearray()
        angles = np.linspace(0.0, 2.0 * np.pi, 18, endpoint=False)
        for ang in angles:
            sample = np.clip(
                np.array(
                    [
                        0.5 + 0.35 * np.cos(ang),
                        0.5 + 0.35 * np.cos(ang - 2.0 * np.pi / 3.0),
                        0.5 + 0.35 * np.cos(ang + 2.0 * np.pi / 3.0),
                    ],
                    dtype=np.float32,
                ),
                0.0,
                1.0,
            )
            mapped = _trilinear_cube(data, sample[None, :])[0]
            in_cb = -0.168736 * sample[0] - 0.331264 * sample[1] + 0.5 * sample[2]
            in_cr = 0.5 * sample[0] - 0.418688 * sample[1] - 0.081312 * sample[2]
            out_cb = -0.168736 * mapped[0] - 0.331264 * mapped[1] + 0.5 * mapped[2]
            out_cr = 0.5 * mapped[0] - 0.418688 * mapped[1] - 0.081312 * mapped[2]
            in_ang = float(np.arctan2(in_cr, in_cb))
            out_ang = float(np.arctan2(out_cr, out_cb))
            d_ang = ((out_ang - in_ang + np.pi) % (2.0 * np.pi)) - np.pi
            in_sat = float(np.hypot(in_cb, in_cr))
            out_sat = float(np.hypot(out_cb, out_cr))
            d_sat = (out_sat - in_sat) / max(in_sat, 1e-4)
            hue_pairs.append(int(np.clip(round(d_ang / np.pi * 64.0), -127, 127)) & 0xFF)
            hue_pairs.append(int(np.clip(round(d_sat * 64.0), -127, 127)) & 0xFF)
        hue_bytes = bytes(hue_pairs)
        ext = bytes(LVLUT_BYTES - 64 - 6 * GAMMA_BYTES - 4 * TONE_BYTES - HUE_BYTES)
        magic = LVLUT_MAGIC
        eff_flags = flags & 0x7
    else:
        # LVL2: real-hardware-calibrated 33-point chroma-gain curve + 3x3 CMAT + 17-word TONE17
        base_chroma = (
            bytes(ref_info["stock_chroma33"]) + b"\x00\x00\x00"
            if (ref_info is not None and ref_info["header"]["hue_seen"])
            else STOCK_CHROMA33_REF
        )
        if ref_info is not None and ref_info.get("cmat_seen", 0) > 0:
            hw_cmat_verified = True
        cmat_fit = fit_cmat_and_curves(data, shift=cmat_shift, limit=4095)
        if cmat_flags & 1:
            direct_fit = fit_cmat_direct(data, shift=cmat_shift, limit=4095)
            cmat_q_arr = direct_fit["matrix_q"]
            m_eff = cmat_q_arr.astype(np.float64) / float(1 << cmat_shift)
            hue_bytes = _fit_chroma33(data, base_chroma, pre_cmat=m_eff)
            hw_pred = _apply_chroma33_sim(np.clip(grid_pts.astype(np.float64) @ m_eff.T, 0.0, 1.0), hue_bytes, base_chroma)
            cmat_mode = "direct"
        else:
            cmat_q_arr = cmat_fit["matrix_q"]
            hue_bytes = _fit_chroma33(data, base_chroma)
            hw_pred = _apply_chroma33_sim(grid_pts.astype(np.float64), hue_bytes, base_chroma)
            cmat_mode = "als"
        hw_lv_rgb_mae = round(float(np.mean(np.abs(target_rgb.astype(np.float64) - hw_pred))), 6)
        m_q = cmat_q_arr.reshape(-1).tolist()
        id_q = [1 << cmat_shift, 0, 0, 0, 1 << cmat_shift, 0, 0, 0, 1 << cmat_shift]
        id_q_12 = [min(2047, v) for v in id_q]
        t17_in = np.linspace(0.0, 1.0, 17, dtype=np.float32)
        t17_diag = _trilinear_cube(data, np.stack([t17_in, t17_in, t17_in], axis=-1))
        t17_luma = 0.2126 * t17_diag[:, 0] + 0.7152 * t17_diag[:, 1] + 0.0722 * t17_diag[:, 2]
        t17_u32 = np.clip(np.rint(t17_luma * scale), 0, scale).astype(int).tolist()
        t17_bytes = struct.pack("<17I", *t17_u32)
        ext = (
            struct.pack("<4I", cmat_flags & 0xF, cmat_shift, tone17_mask & 0x3, 0)
            + struct.pack("<9h", *m_q)
            + struct.pack("<9h", *id_q_12)
            + struct.pack("<9h", *id_q)
            + b"\x00\x00"
            + t17_bytes
            + t17_bytes
            + bytes(276)
        )
        assert len(ext) == 484
        magic = LVLUT2_MAGIC
        eff_flags = (flags & 0x7) | (8 if (cmat_flags & 0x7) else 0) | (16 if (tone17_mask & 0x3) else 0)

    payload = gamma_slots + tone_slots + hue_bytes + ext
    assert len(payload) == LVLUT_BYTES - 64

    hdr_wo_hash = struct.pack(
        "<15I",
        magic,
        version,
        LVLUT_BYTES,
        eff_flags,
        gamma_mask & 0x3F,
        tone_mask & 0xF,
        hue_mask & 0x1,
        bit_depth,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    payload_words = struct.unpack(f"<{(LVLUT_BYTES - 64) // 4}I", payload)
    hdr_words = struct.unpack("<15I", hdr_wo_hash)
    h = checksum(hdr_words) ^ checksum(payload_words)
    blob = hdr_wo_hash + struct.pack("<I", h) + payload
    assert len(blob) == LVLUT_BYTES

    metrics = dict(
        cube=str(cube_path),
        version=version,
        bytes=LVLUT_BYTES,
        sha256=hashlib.sha256(blob).hexdigest(),
        checksum=h,
        flags=eff_flags,
        bit_depth=bit_depth,
        ungraded_rgb_mae=round(ungraded_mae, 6),
        approx_rgb_mae=round(approx_mae, 6),
        approx_rgb_rmse=round(approx_rmse, 6),
        tone_luma_mae=round(float(np.mean(np.abs(luma_out - luma_in))), 6),
        hardware_ref_verified=ref_path is not None,
        hardware_cmat_ref_verified=hw_cmat_verified,
    )
    if cmat_fit is not None:
        metrics.update(
            cmat_flags=cmat_flags & 0xF,
            cmat_shift=cmat_shift,
            cmat_mode=cmat_mode,
            cmat_rgb_mae=cmat_fit["cmat_rgb_mae"],
            cmat_rgb_rmse=cmat_fit["cmat_rgb_rmse"],
            hw_lv_rgb_mae=hw_lv_rgb_mae,
            cmat_q=cmat_q_arr.tolist(),
            chroma33_head=list(hue_bytes[:12]),
            chroma33_mean=round(float(np.mean(list(hue_bytes[:33]))), 2),
        )
    return blob, metrics


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cube", type=Path, help="Input Adobe .cube file")
    ap.add_argument("--output", type=Path, help="Output LVLUT.BIN (5,120 B)")
    ap.add_argument("--version", type=int, choices=(1, 2), default=1, help="LVL1 (default) or LVL2 (M12)")
    ap.add_argument("--flags", type=int, default=7, help="Base bitmask: 1=gamma, 2=tone, 4=chroma33/hue")
    ap.add_argument("--cmat-flags", type=int, default=0, help="LVL2 CMAT bitmask: 1=slot0, 2=slot1, 4=slot2, 8=compose")
    ap.add_argument("--cmat-shift", type=int, default=10, help="LVL2 CMAT Q-shift (default 10 = 1024)")
    ap.add_argument("--tone17-mask", type=int, default=0, help="LVL2 desc+0xC0 mask (bits 0..1)")
    ap.add_argument("--bit-depth", type=int, default=12, help="1D curve scaling bit depth (default 12)")
    ap.add_argument("--ref", type=Path, help="Optional verified camera LVREF.BIN (LVR1/LVR2)")
    ap.add_argument("--inspect", type=Path, help="Inspect and validate LVREF.BIN (4,096 B)")
    args = ap.parse_args()

    if args.inspect is not None:
        info = inspect_ref(args.inspect.read_bytes())
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return
    if args.cube is None or args.output is None:
        ap.error("--cube and --output are required unless --inspect is used")

    blob, metrics = fit_cube_to_lvlut(
        args.cube,
        flags=args.flags,
        bit_depth=args.bit_depth,
        version=args.version,
        cmat_flags=args.cmat_flags,
        cmat_shift=args.cmat_shift,
        tone17_mask=args.tone17_mask,
        ref_path=args.ref,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(blob)
    print(json.dumps(metrics, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
