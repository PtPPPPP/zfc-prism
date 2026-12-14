"""Unit tests for direct Adobe .cube -> NV65 conversion in tools/nv65_table.py."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import nv65_table  # noqa: E402

NV65_SIZE = 512 + 65**3 * 4  # 1,099,012 bytes


def _format_cube(arr_rgb: np.ndarray, size: int, *, with_meta: bool = True) -> str:
    lines: list[str] = []
    if with_meta:
        lines.extend(
            [
                "# Synthetic .cube fixture",
                'TITLE "Zfc Test LUT"',
                f"LUT_3D_SIZE {size}",
                "DOMAIN_MIN 0.0 0.0 0.0",
                "DOMAIN_MAX 1.0 1.0 1.0",
            ]
        )
    else:
        lines.append(f"LUT_3D_SIZE {size}")
    for r, g, b in arr_rgb.reshape(-1, 3):
        lines.append(f"{r:.9f} {g:.9f} {b:.9f}")
    return "\n".join(lines) + "\n"


def _nv65_lookup(nv65_bytes: bytes, pairs_u8: np.ndarray) -> np.ndarray:
    """Simulate NV65 /4 tetrahedral interpolation matching src/media/nv65.S."""
    header = np.frombuffer(nv65_bytes[:512], dtype="<u2").reshape(64, 4)
    table = np.frombuffer(nv65_bytes[512:], dtype="<u4")

    def eval_sum(y: np.ndarray, ui: np.ndarray, uf: np.ndarray, vi: np.ndarray, vf: np.ndarray):
        yi, yf = (y >> 2).astype(int), (y & 3).astype(int)
        base = (vi * 65 + ui) * 65 + yi
        sel = (vf << 4) | (uf << 2) | yf
        o1, o2, o3 = header[sel, 0].astype(int), header[sel, 1].astype(int), header[sel, 2].astype(int)
        p0, p1, p2, p3 = table[base], table[base + o1], table[base + o2], table[base + o3]
        ys = (p0 >> 22) + (p1 >> 22) + (p2 >> 22) + (p3 >> 22)
        us = (p0 & 0x7FF) + (p1 & 0x7FF) + (p2 & 0x7FF) + (p3 & 0x7FF)
        vs = ((p0 >> 11) & 0x7FF) + ((p1 >> 11) & 0x7FF) + ((p2 >> 11) & 0x7FF) + ((p3 >> 11) & 0x7FF)
        return ys.astype(int), us.astype(int), vs.astype(int)

    y0, y1, u, v = [pairs_u8[:, k] for k in range(4)]
    ui, uf = (u >> 2).astype(int), (u & 3).astype(int)
    vi, vf = (v >> 2).astype(int), (v & 3).astype(int)
    ys0, us0, vs0 = eval_sum(y0, ui, uf, vi, vf)
    ys1, us1, vs1 = eval_sum(y1, ui, uf, vi, vf)
    ry0 = (ys0 + 2) >> 2
    ry1 = (ys1 + 2) >> 2
    ru = (us0 + us1 + 4) >> 3
    rv = (vs0 + vs1 + 4) >> 3
    return np.stack([ry0, ry1, ru, rv], axis=1).astype(np.uint8)


def test_parse_cube_valid_and_errors():
    b, g, r = np.indices((17, 17, 17), dtype=float) / 16.0
    txt = _format_cube(np.stack((r, g, b), -1), 17, with_meta=True)
    size, data, dmin, dmax = nv65_table.parse_cube(txt)
    assert size == 17
    assert data.shape == (17**3, 3)
    assert np.allclose(dmin, [0.0, 0.0, 0.0])
    assert np.allclose(dmax, [1.0, 1.0, 1.0])

    with pytest.raises(ValueError, match="LUT_1D_SIZE"):
        nv65_table.parse_cube("LUT_1D_SIZE 256\n0 0 0\n")
    with pytest.raises(ValueError, match="Expected"):
        nv65_table.parse_cube("LUT_3D_SIZE 2\n0 0 0\n")
    with pytest.raises(ValueError, match="domain"):
        nv65_table.parse_cube("LUT_3D_SIZE 2\nDOMAIN_MIN 1 0 0\nDOMAIN_MAX 0 1 1\n" + "0 0 0\n" * 8)


def test_pack_cube_17_matches_pack_rgb17_exactly(tmp_path: Path):
    for kind in ("identity", "nonlinear"):
        rgb8 = nv65_table.cube17(kind)
        arr = np.frombuffer(rgb8, dtype=np.uint8).astype(float).reshape(17, 17, 17, 3) / 255.0
        cube_path = tmp_path / f"{kind}.cube"
        cube_path.write_text(_format_cube(arr, 17), encoding="utf-8")

        got = nv65_table.pack_cube(cube_path)
        expected = nv65_table.pack(rgb8)
        assert len(got) == NV65_SIZE
        assert hashlib.sha256(got).hexdigest() == hashlib.sha256(expected).hexdigest()
        assert got == expected


def test_pack_cube_33_cli_and_nv65_accuracy(tmp_path: Path):
    # Smooth 33^3 teal-and-orange style curve LUT
    b, g, r = np.indices((33, 33, 33), dtype=float) / 32.0
    out_r = np.clip(r + 0.08 * np.sin(np.pi * r) * (1.0 - b), 0.0, 1.0)
    out_g = np.clip(g * 0.96 + 0.02 * np.sin(np.pi * g), 0.0, 1.0)
    out_b = np.clip(b + 0.09 * np.sin(np.pi * b) * (1.0 - r), 0.0, 1.0)
    arr = np.stack((out_r, out_g, out_b), -1)

    cube_path = tmp_path / "teal_orange_33.cube"
    out_path = tmp_path / "lut33.nv65"
    cube_path.write_text(_format_cube(arr, 33), encoding="utf-8")

    subprocess.run(
        [sys.executable, str(ROOT / "tools" / "nv65_table.py"), "--cube", str(cube_path), "--output", str(out_path)],
        check=True,
    )
    packed = out_path.read_bytes()
    assert len(packed) == NV65_SIZE

    size, data, dmin, dmax = nv65_table.parse_cube(cube_path.read_text(encoding="utf-8"))
    samples = nv65_table.inputs()
    for label in ("ramps", "valid", "stress"):
        pairs = samples[label]
        pair_triples = pairs[:, [0, 2, 3, 1, 2, 3]].reshape(-1, 3)
        ref = nv65_table.transform_cube(pair_triples, data, size, dmin, dmax).reshape(-1, 2, 3)
        ref_pairs = np.floor(np.concatenate([ref[:, :, 0], ref[:, :, 1:].mean(axis=1)], axis=1) + 0.5).astype(int)
        got_pairs = _nv65_lookup(packed, pairs).astype(int)
        diff = np.abs(got_pairs - ref_pairs)
        assert int(diff.max()) <= 2, f"{label}: max diff {diff.max()}"
        assert float(np.percentile(diff, 99)) <= 1.0, f"{label}: p99 diff {np.percentile(diff, 99)}"
