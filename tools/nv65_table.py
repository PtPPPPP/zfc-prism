"""Offline RGB17 -> packed YUV65 conversion and independent float64 reference."""
import argparse
from pathlib import Path
import struct
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase3/lut-bench"


def cube17(kind):
    b,g,r = np.indices((17,17,17),dtype=float)
    if kind=="nonlinear":
        r,g,b=b,np.minimum(r,g),r
    elif kind=="curve":
        r,g,b=r**2/16,g+g*(16-g)/64,b*(32-b)/16
    elif kind!="identity":
        raise ValueError(kind)
    return np.rint(np.stack((r,g,b),-1)*255/16).astype('u1').tobytes()


def _yuv_to_rgb(yuv: np.ndarray) -> np.ndarray:
    y, u, v = yuv.astype(float).T
    u -= 128.0
    v -= 128.0
    return np.stack((y + 1.402 * v, y - 0.344136 * u - 0.714136 * v, y + 1.772 * u), 1)


def _rgb_to_yuv(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb.T
    l = 0.299 * r + 0.587 * g + 0.114 * b
    return np.clip(np.stack((l, 128.0 + (b - l) / 1.772, 128.0 + (r - l) / 1.402), 1), 0.0, 255.0)


def _tetrahedral_yuv(
    yuv: np.ndarray,
    data: np.ndarray,
    size: int,
    domain_min: np.ndarray,
    domain_max: np.ndarray,
) -> np.ndarray:
    """Apply float64 tetrahedral 3D RGB LUT lookup on BT.601 full-range YUV samples."""
    rgb = _yuv_to_rgb(yuv)
    span = domain_max - domain_min
    norm = np.clip((rgb / 255.0 - domain_min) / span, 0.0, 1.0)
    coord = norm * (size - 1)
    low = np.minimum(coord.astype(int), size - 2)
    frac = coord - low
    order = np.argsort(-frac, axis=1)
    a, b, c = np.take_along_axis(frac, order, axis=1).T
    weights = np.stack((1.0 - a, a - b, b - c, c), axis=1)
    strides = np.array([1, size, size * size], dtype=int)
    vertex = (low * strides).sum(axis=1)
    idx = vertex[:, None] + np.pad(np.cumsum(strides[order], axis=1), ((0, 0), (1, 0)))
    out_rgb = (weights[:, :, None] * data[idx]).sum(axis=1)
    return _rgb_to_yuv(out_rgb)


def _pack_yuv65(result: np.ndarray) -> bytes:
    """Encode 65^3 YUV samples with the 512-byte NV65 tetrahedral offset header."""
    header = bytearray()
    for i in range(64):
        header += struct.pack(
            "<4H",
            *(sum(65**j for j in range(3) if ((i >> (2 * j)) & 3) >= k) for k in (1, 2, 3)),
            0,
        )
    y, u, v = np.floor(result + 0.5).astype("<u4").T
    return bytes(header) + ((y << 22) | (v << 11) | u).astype("<u4").tobytes()


def _grid65_samples() -> np.ndarray:
    v, u, y = np.indices((65, 65, 65))
    return np.stack([y.ravel(), u.ravel(), v.ravel()], axis=1) * 4


def parse_cube(text: str) -> tuple[int, np.ndarray, np.ndarray, np.ndarray]:
    """Parse an Adobe .cube 3D LUT into (size, rgb_float64_0_255, domain_min, domain_max)."""
    size: int | None = None
    domain_min = np.array([0.0, 0.0, 0.0], dtype=float)
    domain_max = np.array([1.0, 1.0, 1.0], dtype=float)
    triples: list[tuple[float, float, float]] = []

    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        head = parts[0].upper()
        if head == "TITLE":
            continue
        if head == "LUT_1D_SIZE":
            raise ValueError(f"Line {lineno}: LUT_1D_SIZE is not supported; expected LUT_3D_SIZE")
        if head == "LUT_3D_SIZE":
            if len(parts) != 2:
                raise ValueError(f"Line {lineno}: invalid LUT_3D_SIZE syntax")
            size = int(parts[1])
            if not (2 <= size <= 129):
                raise ValueError(f"Line {lineno}: LUT_3D_SIZE {size} out of range 2..129")
            continue
        if head == "DOMAIN_MIN":
            if len(parts) != 4:
                raise ValueError(f"Line {lineno}: invalid DOMAIN_MIN syntax")
            domain_min = np.array([float(x) for x in parts[1:]], dtype=float)
            continue
        if head == "DOMAIN_MAX":
            if len(parts) != 4:
                raise ValueError(f"Line {lineno}: invalid DOMAIN_MAX syntax")
            domain_max = np.array([float(x) for x in parts[1:]], dtype=float)
            continue
        if len(parts) != 3:
            raise ValueError(f"Line {lineno}: unexpected directive or column count: {line}")
        triples.append((float(parts[0]), float(parts[1]), float(parts[2])))

    if size is None:
        raise ValueError("Missing LUT_3D_SIZE in .cube file")
    if np.any(domain_max <= domain_min):
        raise ValueError(f"Invalid .cube domain: min={domain_min.tolist()} max={domain_max.tolist()}")
    expected = size**3
    if len(triples) != expected:
        raise ValueError(f"Expected {expected} RGB triples for LUT_3D_SIZE {size}, got {len(triples)}")
    data = np.clip(np.asarray(triples, dtype=float) * 255.0, 0.0, 255.0)
    return size, data, domain_min, domain_max


def transform_cube(
    yuv: np.ndarray,
    data: np.ndarray,
    size: int,
    domain_min: np.ndarray,
    domain_max: np.ndarray,
) -> np.ndarray:
    """Reference float64 tetrahedral conversion for parsed .cube tables."""
    b, g, r = np.indices((size, size, size), dtype=float)
    span = domain_max - domain_min
    ident = np.stack((r, g, b), -1).reshape(-1, 3) / (size - 1)
    ident_rgb = np.clip((ident * span + domain_min) * 255.0, 0.0, 255.0)
    if np.allclose(data, ident_rgb, atol=1e-4) or np.allclose(data, np.rint(ident_rgb), atol=1e-4):
        return yuv.astype(float)
    return _tetrahedral_yuv(yuv, data, size, domain_min, domain_max)


def pack_cube(path: Path) -> bytes:
    """Pack an Adobe .cube 3D LUT file directly into a 1,099,012-byte NV65 table."""
    size, data, domain_min, domain_max = parse_cube(path.read_text(encoding="utf-8-sig"))
    result = transform_cube(_grid65_samples(), data, size, domain_min, domain_max)
    return _pack_yuv65(result)


def transform(yuv, table):
    # Independent floating tetrahedral RGB reference. Input YUV can include
    # out-of-gamut samples. Exact identity always preserves the source.
    if table == cube17("identity"):
        return yuv.astype(float)
    if len(table) != 14739:
        raise ValueError("requires red-fastest RGB8 17^3")
    data = np.frombuffer(table, "u1").astype(float).reshape(-1, 3)
    return _tetrahedral_yuv(
        yuv,
        data,
        17,
        np.array([0.0, 0.0, 0.0], dtype=float),
        np.array([1.0, 1.0, 1.0], dtype=float),
    )


def pack(table):
    # For fractions a,b,c in [0,3], each threshold contributes one vertex.
    # Summing the four vertices is exactly tetrahedral interpolation at /4.
    samples = _grid65_samples()
    if table is None:
        result = np.tile([197.0, 40.0, 64.0], (len(samples), 1))
    else:
        result = transform(samples, table)
    return _pack_yuv65(result)


def inputs():
    rng=np.random.default_rng(181)
    random=rng.integers(0,256,(8192,4),dtype='u1')
    # Adjacent luma samples at neutral, saturated and near-neutral chroma.
    ramps=np.array([(i,i+1,u,v) for u,v in ((128,128),(92,174),(178,94),(130,126))
                    for i in range(0,256,2)],dtype='u1')
    rgb=rng.integers(0,256,(8192,3)).astype(float)
    r,g,b=rgb.T
    l=.299*r+.587*g+.114*b
    valid=np.rint(np.stack((l,l,128+(b-l)/1.772,128+(r-l)/1.402),1)).clip(0,255).astype('u1')
    tests=dict(ramps=ramps,valid=valid,stress=random)
    for shot in (7908,7909):
        path=ROOT/f"outputs/phase3/camera-baseline/observer-v5-{shot}/JP5_01.BIN"
        if path.exists():
            raw=path.read_bytes()
            assert len(raw)==440 and raw[:16]==struct.pack('<4sIII',b'JPO5',424,1,0)
            tests[str(shot)]=np.frombuffer(raw[56:],'u1').reshape(-1,4)
    return tests


def reference(samples,table):
    pairs=samples[:,[0,2,3,1,2,3]].reshape(-1,3)
    result=transform(pairs,table).reshape(-1,2,3)
    output=np.concatenate([result[:,:,0],result[:,:,1:].mean(axis=1)],axis=1)
    return np.floor(output+.5).astype('u1')


def fixtures():
    OUT.mkdir(exist_ok=True,parents=True)
    data=inputs()
    for label,values in data.items():
        (OUT/(label+".pairs")).write_bytes(values.tobytes())
    for kind in ("nonlinear","curve","identity","diagnostic"):
        table=None if kind=="diagnostic" else cube17(kind)
        (OUT/(kind+".nv65")).write_bytes(pack(table))
        if table:
            (OUT/(kind+".rgb")).write_bytes(table)
            for label,values in data.items():
                (OUT/f"{kind}-{label}.ref").write_bytes(reference(values,table).tobytes())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures',action='store_true')
    parser.add_argument('--rgb17',type=Path)
    parser.add_argument('--cube',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.fixtures:
        fixtures()
    elif args.rgb17 and args.output:
        args.output.write_bytes(pack(args.rgb17.read_bytes()))
    elif args.cube and args.output:
        args.output.write_bytes(pack_cube(args.cube))
    else:
        parser.error("supply --fixtures, --rgb17 FILE --output FILE, or --cube FILE --output FILE")
