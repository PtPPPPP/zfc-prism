"""JP5 tests exercise the exact SD patch with synthetic buffers only."""
import struct

import pytest
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

from test_photo_observer import (BASE, DESC, LOAD, DIGEST, MAIN, invoke, PAGE, PREPARE_CO,
                                 UnicornHarness, check_static, load_observer, stock)
from zfc_prism.loader.photo_samples import (EMPTY, HEADER, HIGH, LOW, PLANE_BYTES,
                                            ROW_BYTES, decode_grid, install_photo_samples)

LIMIT = HIGH - 2 * PLANE_BYTES


def test_grid_static(stock):
    check_static(stock, install_photo_samples, 2192, DIGEST, [PREPARE_CO, PAGE])


@pytest.mark.parametrize("y", [LOW, MAIN, 0xF931A800, LIMIT])
def test_grid_access(stock, y):
    emu = UnicornHarness()
    emu.write(BASE, stock)
    load_observer(emu, stock, install_photo_samples, DIGEST)
    actual, expected, grid = [], [], []

    def watch(cpu, access, address, size, value, data):
        actual.append((access, address, size))

    emu._uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, watch, begin=LOW, end=HIGH-1)
    for i in range(96):
        off = (116 + (i//12)*232)*5568 + 232 + 464*(i%12)
        pair = (i, 255-i, 16+i, 208-i)
        grid.append(pair)
        for j in range(2):
            pos = y + 20668416*j + off
            emu.write(pos-2, b"!!"+bytes(pair[2*j:2*j+2])+b"??")
            expected.append((UC_MEM_READ, pos, 2))

    for bad in (dict(mode=2), dict(width=5566), dict(height=3710), dict(ys=5600),
                dict(cs=5600), dict(c=y+20668416-1), dict(plane=0, c=20668416)):
        invoke(emu, y, **bad)
    for base in (LOW-2048, LIMIT+2048, MAIN+2):
        invoke(emu, base)
    assert not actual and emu.read(LOAD, 16) == bytes(16)
    invoke(emu, y)
    invoke(emu, y)
    assert actual == expected
    assert struct.unpack("<4I", emu.read(LOAD, 16)) == (0, 1, 0, 0)
    data = HEADER.pack(b"JPO5", ROW_BYTES, 1, 0) + emu.read(LOAD+80, ROW_BYTES)
    assert decode_grid(data) == dict(lost=False, sample=dict(
        time_us=2**33, descriptor=DESC, plane0=y, plane1=y+20668416, grid=grid))
    for bad in (data[:8], data[:-1], data+b"!", b"JPO4"+data[4:],
                data[:8]+bytes([2])+data[9:], data[:28]+bytes(4)+data[32:],
                data[:52]+bytes(4)+data[56:]):
        with pytest.raises(ValueError):
            decode_grid(bad)
    assert decode_grid(EMPTY) == dict(lost=False, sample=None)


def packet(grid, lost=0):
    return (HEADER.pack(b"JPO5", ROW_BYTES, 1, lost)
            + struct.pack("<Q8I", 1, DESC, 0x301, 5568, 3712, 5568, 5568, MAIN, MAIN+PLANE_BYTES)
            + bytes(grid))


@pytest.mark.parametrize("limited,swap,half", [(False,False,False), (True,True,True),
                                                (False,True,False), (True,False,True)])
def test_compare(limited, swap, half):
    from zfc_prism.photo_compare import compare
    # Sparse synthetic 422 planes, independent coordinates and chroma patterns.
    raw = bytearray(41336832)
    grid = []
    for i in range(96):
        y, x = 116+232*(i//12), 232+464*(i%12)
        pixels = [15+i, 240-i]
        p = y*5568+x
        raw[p:p+2] = bytes(pixels)
        uv = [30+i%40, 205+i%40]
        for j, value in enumerate(uv):
            u = 20668416 + j*10334208 + (y*(2 if half else 1))*2784+x//2
            raw[u] = value
            raw[u+2784] = value
        if swap:
            uv.reverse()
        if limited:
            pixels = [round(16+v*219/255) for v in pixels]
            uv = [round(128+(v-128)*224/255) for v in uv]
        grid.extend(pixels+uv)
    result = compare(packet(grid), raw)
    level = "limited" if limited else "full"
    assert result["luma"]["candidate"] == level
    assert result["chroma"]["candidate"] == "-".join(
        ["CrCb" if swap else "CbCr", "420" if half else "422", level])


def test_inconclusive():
    from zfc_prism.photo_compare import compare
    raw = bytes([128])*41336832
    for value in (128, 240):
        result = compare(packet([value]*384), raw)
        assert result["luma"]["candidate"] is result["chroma"]["candidate"] is None
    for bad in (EMPTY, packet([128]*384, 1)):
        with pytest.raises(ValueError):
            compare(bad, raw)
    with pytest.raises(ValueError):
        compare(packet([128]*384), b"")


def test_layout_despite_ambiguous_range():
    from zfc_prism.photo_compare import compare, POINTS
    raw = bytearray(41336832)
    grid = []
    for i, (x, y) in enumerate(POINTS):
        u, v = (80, 204) if i < 4 else (125, 131)
        raw[20668416+y*2784+x//2] = u
        raw[31002624+y*2784+x//2] = v
        grid.extend([0,0,u,v])
    result = compare(packet(grid), raw)
    assert result["layout"]["candidate"] == "CbCr-422"
    assert result["chroma"]["candidate"] is result["chroma_range"]["candidate"] is None
    assert result["chroma_range"]["separated"] == dict(
        points=4, components=8, closer_full=8, closer_limited=0)


def test_jp5_chart_pair():
    """Local C 1.81 camera data. Check fixed thresholds against the original JPEG."""
    import hashlib
    from pathlib import Path
    import shutil
    from zfc_prism.photo_compare import compare, native_jpeg

    root = Path(__file__).resolve().parents[1] / "outputs/phase3/camera-baseline/observer-v5-7909"
    binary, jpeg = root / "JP5_01.BIN", root / "DSC_7909.JPG"
    if not binary.exists() or not jpeg.exists():
        pytest.skip("Requires local DSC_7909 and its matching JP5 capture")
    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        pytest.skip("Requires ffmpeg and ffprobe")
    data = binary.read_bytes()
    assert hashlib.sha256(data).hexdigest() == "664e11549c40b1af60231d1db6775a0c3930c9d9e4f6f13f3a964dbc10f4521d"
    assert hashlib.sha256(jpeg.read_bytes()).hexdigest() == "9533d3e686f3822a01d81da594c5bc42e99d17c840ce17690f48f46535d3bbf5"
    profile = compare(data, native_jpeg(jpeg))
    assert profile["points"] == 96
    assert profile["luma"]["candidate"] == profile["chroma_range"]["candidate"] == "full"
    assert profile["layout"]["candidate"] == "CbCr-422"
    assert profile["chroma"]["candidate"] == "CbCr-422-full"
