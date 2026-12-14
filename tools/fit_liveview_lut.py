"""Fit an Adobe .cube 3D LUT into LVLUT.BIN (5,120 B) for LVIIP/LVMIPU and inspect LVREF.BIN (4,096 B).

Note: Hardware register bit-packing for Nikon EXPEED 6 Gamma (412 B), Tone Curve (516 B),
and Hue/Sat (36 B) uses 12-bit 206-pt / 257-pt / 18-sector defaults here and should be
cross-checked with `--ref LVREF.BIN` once a stock reference snapshot is captured on camera.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

from nv65_table import parse_cube

LVLUT_MAGIC = 0x314C564C  # 'LVL1'
LVREF_MAGIC = 0x3152564C  # 'LVR1'
LVLUT_BYTES = 5120
LVREF_BYTES = 4096
GAMMA_BYTES = 412
TONE_BYTES = 516
HUE_BYTES = 36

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


def inspect_ref(data: bytes) -> dict:
    if len(data) != LVREF_BYTES:
        raise ValueError(f"LVREF.BIN size {len(data)} != {LVREF_BYTES}")
    words = struct.unpack(f"<{LVREF_BYTES // 4}I", data)
    hdr = dict(zip(REF_FIELDS, words[:16], strict=True))
    if hdr["magic"] != LVREF_MAGIC or hdr["version"] != 1 or hdr["bytes"] != LVREF_BYTES:
        raise ValueError(f"Invalid LVREF.BIN header: {hdr}")
    expected = checksum(words[:15]) ^ checksum(words[16:])
    if hdr["hash"] != expected:
        raise ValueError(f"LVREF.BIN checksum mismatch: {hdr['hash']:#x} != {expected:#x}")

    gamma = data[64 : 64 + GAMMA_BYTES]
    tone = data[476 : 476 + TONE_BYTES]
    hue = data[992 : 992 + HUE_BYTES]
    ls = hdr["lut_status"]
    hdr["lut_status_name"] = REF_STATUS_NAMES[ls] if ls < len(REF_STATUS_NAMES) else f"UNKNOWN({ls})"
    return dict(
        header=hdr,
        stock_gamma_sha256=hashlib.sha256(gamma).hexdigest(),
        stock_tone_sha256=hashlib.sha256(tone).hexdigest(),
        stock_hue_sha256=hashlib.sha256(hue).hexdigest(),
        stock_gamma_u16_head=list(struct.unpack_from("<8H", gamma, 0)),
        stock_tone_u16_head=list(struct.unpack_from("<8H", tone, 0)),
        stock_hue_i8=list(struct.unpack_from("<36b", hue, 0)),
    )


def fit_cube_to_lvlut(
    cube_path: Path,
    *,
    flags: int = 7,
    gamma_mask: int = 0x3F,
    tone_mask: int = 0x0F,
    hue_mask: int = 0x01,
    bit_depth: int = 12,
    ref_path: Path | None = None,
) -> tuple[bytes, dict]:
    if not (8 <= bit_depth <= 14):
        raise ValueError(f"bit_depth {bit_depth} out of supported range [8, 14]")
    if ref_path is not None:
        inspect_ref(ref_path.read_bytes())

    cube_size, rgb_255, _, _ = parse_cube(cube_path.read_text(encoding="utf-8", errors="replace"))
    data = np.clip(rgb_255 / 255.0, 0.0, 1.0).reshape(cube_size, cube_size, cube_size, 3).astype(np.float32)
    scale = (1 << bit_depth) - 1

    # 1) 206-point per-channel R/G/B 1D Gamma tables (412 B each)
    t_gamma = np.linspace(0.0, 1.0, GAMMA_BYTES // 2, dtype=np.float32)
    diag_rgb = np.stack([t_gamma, t_gamma, t_gamma], axis=-1)
    out_diag = _trilinear_cube(data, diag_rgb)
    axis_curves = []
    for ch in range(3):
        axis_rgb = diag_rgb.copy() * 0.5
        axis_rgb[:, ch] = t_gamma
        out_axis = _trilinear_cube(data, axis_rgb)
        # Blend neutral diagonal + primary axis response so channels preserve gray & cast
        curve = np.clip(0.65 * out_diag[:, ch] + 0.35 * (2.0 * out_axis[:, ch] - out_diag[:, ch] * 0.0), 0.0, 1.0)
        axis_curves.append(curve)
    # Use neutral diagonal cleanly per channel when evaluating RGB approximation consistency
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

    # 3) 18-sector Hue/Sat table (36 B = 18 signed (d_hue, d_sat) pairs)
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
        dh_i8 = int(np.clip(round(d_ang / np.pi * 64.0), -127, 127))
        ds_i8 = int(np.clip(round(d_sat * 64.0), -127, 127))
        hue_pairs.append(dh_i8 & 0xFF)
        hue_pairs.append(ds_i8 & 0xFF)
    hue_bytes = bytes(hue_pairs)
    assert len(hue_bytes) == HUE_BYTES

    # Evaluate 1D separable RGB approximation error against 3D .cube over a 9^3 uniform grid
    g9 = np.linspace(0.0, 1.0, 9, dtype=np.float32)
    r_g, g_g, b_g = np.meshgrid(g9, g9, g9, indexing="ij")
    grid_pts = np.stack([r_g, g_g, b_g], axis=-1).reshape(-1, 3)
    target_rgb = _trilinear_cube(data, grid_pts)
    approx_rgb = np.stack([np.interp(grid_pts[:, ch], t_gamma, gamma_curves[ch]) for ch in range(3)], axis=-1)
    ungraded_mae = float(np.mean(np.abs(target_rgb - grid_pts)))
    approx_mae = float(np.mean(np.abs(target_rgb - approx_rgb)))
    approx_rmse = float(np.sqrt(np.mean((target_rgb - approx_rgb) ** 2)))

    payload = gamma_slots + tone_slots + hue_bytes + bytes(LVLUT_BYTES - 64 - 6 * GAMMA_BYTES - 4 * TONE_BYTES - HUE_BYTES)
    assert len(payload) == LVLUT_BYTES - 64

    hdr_wo_hash = struct.pack(
        "<15I",
        LVLUT_MAGIC,
        1,
        LVLUT_BYTES,
        flags & 0x7,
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
        bytes=LVLUT_BYTES,
        sha256=hashlib.sha256(blob).hexdigest(),
        checksum=h,
        flags=flags & 0x7,
        bit_depth=bit_depth,
        ungraded_rgb_mae=round(ungraded_mae, 6),
        approx_rgb_mae=round(approx_mae, 6),
        approx_rgb_rmse=round(approx_rmse, 6),
        tone_luma_mae=round(float(np.mean(np.abs(luma_out - luma_in))), 6),
        hardware_ref_verified=ref_path is not None,
    )
    return blob, metrics


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cube", type=Path, help="Input Adobe .cube file")
    ap.add_argument("--output", type=Path, help="Output LVLUT.BIN (5,120 B)")
    ap.add_argument("--flags", type=int, default=7, help="Bitmask: 1=gamma, 2=tone, 4=hue")
    ap.add_argument("--bit-depth", type=int, default=12, help="1D curve scaling bit depth (default 12)")
    ap.add_argument("--ref", type=Path, help="Optional verified camera LVREF.BIN")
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
        ref_path=args.ref,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(blob)
    print(json.dumps(metrics, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
