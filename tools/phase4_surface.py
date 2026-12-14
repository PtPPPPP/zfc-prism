"""C 1.81 offline image-pool inventory and synthetic surface-to-JPEG arguments.

Call unmodified Thumb functions separately, with no service stubs. The host
supplies a synthetic owner, context and workspace and selects owner + 0x18 as
input to the JPEG producer. No allocation, asynchronous dispatch or DMA runs.
"""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack, unpack_from

from zfc_prism.verify.unicorn_emu import UnicornHarness

ROOT = Path(__file__).resolve().parents[1]
EG = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
OUT = ROOT / "outputs/phase4/surface.json"
BASE = 0x10020000
SHA = "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
OWNER, CONTEXT = 0x30000000, 0x30001000
WORK, OTHER, RESOURCE, DESC, PARAMS = range(0x30006000, 0x3000B000, 0x1000)
CONSTRUCT, PRODUCE, PREPARE_CO = 0x101410C6, 0x1009793C, 0x10216532


def pools(eg):
    """Fixed-block descriptors selected by mode byte 2. Capacity is not availability."""
    result = {}
    for pool_id in (8, 9):
        record, = unpack_from("<I", eg, 0x11687144 - BASE + pool_id * 4)
        obj, size, unit, _, addr, flags = unpack_from("<6I", eg, record - BASE)
        assert unit == 5568 * 3712 * 2 and size == 3 * unit and flags & 255 == 0
        assert addr == (0xEF56A800 if pool_id == 8 else 0xF6BAE800)
        result[str(pool_id)] = dict(record=hex(record), base=hex(addr), end=hex(addr+size),
                                    object_bytes=obj, capacity_bytes=size, block_bytes=unit,
                                    nominal_blocks=size//unit)
    return result


def sample(e, owner_base, field70, selector):
    # Deliberately unmapped image planes. Only argument construction is tested.
    e.write(OWNER, pack("<II", 0, OWNER+0x200) + bytes(0x1F8)
            + pack("<II", owner_base, 5568*3712*2))
    ctx = bytearray(0x4000)
    ctx[0x70] = field70
    ctx[0x221] = ctx[0x222] = selector
    e.write(CONTEXT, bytes(ctx))
    e.call_thumb(CONSTRUCT, (OWNER, CONTEXT, 0))
    mode, sy, sc, aw, ah, w, h, y, uv = unpack(
        "<Bx6H6xII", e.read(OWNER+0x18, 28))
    sec = unpack("<Bx6H", e.read(OWNER+0x4C, 14))
    assert mode == 1 and sy == sc and y == owner_base
    assert uv-y == max(sy*ah, sec[1]*sec[4])
    e.write(WORK, pack("<II", OWNER+0x18, OTHER) + bytes(40))
    e.write(OTHER, bytes(12))
    e.write(RESOURCE, bytes(32))
    e.write(DESC, bytes(160))
    e.write(PARAMS, bytes(184))
    e.call_thumb(PRODUCE, (WORK, RESOURCE, DESC))
    assert unpack("<BxHH6x4I", e.read(DESC, 28)) == (mode, w, h, sy, sc, y, uv)
    e.call_thumb(PREPARE_CO, (DESC, PARAMS))
    assert unpack("<BxHH", e.read(PARAMS+0x18, 6)) == (mode, w, h)
    assert unpack("<4I", e.read(PARAMS+0x70, 16)) == (y, uv, sy, sc)
    return dict(ctx_70=field70, ctx_221_222=selector,
                primary=dict(active=[w,h], storage=[aw,ah], strides=[sy,sc]),
                secondary=dict(active=list(sec[5:]), storage=list(sec[3:5]), strides=list(sec[1:3])),
                y=hex(y), uv=hex(uv), plane_gap=uv-y, co_preserved=True)


def main():
    eg = EG.read_bytes()
    assert sha256(eg).hexdigest() == SHA
    descriptors = pools(eg)
    e = UnicornHarness()
    e.write(BASE, eg)
    offset = 0x120893D4 - BASE
    e.write(0xC1800000, eg[offset:offset+0xF8E58])
    rows = [sample(e, int(descriptors["9"]["base"], 16), key, size)
            for key in (0, 1) for size in (0, 1)]
    assert rows[1]["primary"]["active"] == [5568,3712]
    assert rows[3]["primary"]["active"] == [4176,2784]
    assert rows[3]["primary"]["strides"] == [4176,4176]
    assert rows[3]["secondary"]["storage"] == [4224,2816]
    assert rows[3]["plane_gap"] == 4224 * 2816
    report = dict(scope=__doc__, eg_sha256=SHA, mode2_pools=descriptors,
                  entrypoints=[hex(x) for x in (CONSTRUCT, PRODUCE, PREPARE_CO)],
                  stubs=[], samples=rows)
    OUT.parent.mkdir(exist_ok=True, parents=True)
    OUT.write_text(json.dumps(report, indent=2)+"\n")
    print(OUT, sha256(OUT.read_bytes()).hexdigest())
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
