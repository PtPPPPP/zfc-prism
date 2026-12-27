"""Execute the linked WLCP, the C 1.81 search/command code and synthetic NV16."""
import json
import struct

import pytest
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm_const as a

from build_batch3 import OUT, FIRMWARE
from zfc_prism.loader.batch3 import DETECT, SEARCH, DRIVE, TIMING, OSD
from zfc_prism.wlcp import LINK_BASE, relocate, unpack_wlcp

ROM = FIRMWARE.read_bytes()
BASE, SP, END = 0xc3000000, 0xc3f00000, 0xc3f80000
AF, TABLE, FLAG = 0xc2598984, 0xc2597990, 0xc18c7ca0
FB, DIM, BUF = 0xc3400000, 0xc3200000, 0xc3600000
MSG, REQ, TV_LR = 0xc239c2c0, 0xc18e5a44, 0x100efd33
TX = 0xc28ec780
R, PC, LR = a.UC_ARM_REG_R0, a.UC_ARM_REG_PC, a.UC_ARM_REG_LR


def words(*args):
    return struct.pack(f"<{len(args)}I", *args)


class Camera:
    def __init__(self, full=False):
        out = OUT/"with-full" if full else OUT
        patch = unpack_wlcp((out/"WL.PAT").read_bytes())
        self.f = {k: BASE+v for k, v in json.loads((out/"static.json").read_text())["offsets"].items()}
        self.q = self.f["state"]
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(0x10020000, 0x2200000)
        u.mem_write(0x10020000, ROM)
        u.mem_map(0xc1800000, 0x2800000)
        u.mem_map(0x20140000, 0x2000)
        u.mem_map(0x20144000, 0x2000)
        u.mem_write(BASE, relocate(patch.tail, patch.relocs, BASE-LINK_BASE))
        for e in patch.edits:
            u.mem_write(e.address, relocate(e.replacement, e.relocs, BASE-LINK_BASE))
        self.read, self.write = u.mem_read, u.mem_write
        self.files = {}
        self.fail_write = False
        self.clock = 800000
        self.fb = FB
        self.flushes = []
        self.cleans = []
        self.services = {0x1002c20c, 0x1002c1e4, 0x102c63d4, 0x102c63fe, 0x102c644a, 0x102c647a,
                         0x101d6708, 0x1045d964, 0x1044b652, 0x1021553e, 0x1044ddf2,
                         0x10323e50, 0x10323dd4, 0x1032a6e8, 0x1044c1dc,
                         0x10198a48, 0x1021a256, 0x10190d44, 0x1021a218, 0x1020da74}
        for addr in self.services:
            u.hook_add(UC_HOOK_CODE, self.service, begin=addr, end=addr)
        for k, addr in self.f.items():
            if k.startswith("b3_"):
                u.hook_add(UC_HOOK_CODE, self.aligned, begin=addr, end=addr)
        self.put(0x20145200, 1)
        self.put(0x20144110, 1)

    def aligned(self, u, pc, *_):
        assert u.reg_read(a.UC_ARM_REG_SP)%8 == 0, hex(pc)

    def put(self, p, *v):
        self.write(p, words(*v))

    def get(self, p, n=4):
        return int.from_bytes(self.read(p, n), "little")

    def service(self, u, pc, *_):
        self.aligned(u, pc)
        x, y, n, actual = (u.reg_read(R+i) for i in range(4))
        result = 0
        if pc == 0x101d6708:
            self.put(x, self.clock, 0)
        elif pc == 0x1045d964:
            result = {0xc19: 6, 0xc1b: 1}[x]
        elif pc == 0x102c63d4:
            self.path = bytes(self.read(x, 24)).split(b"\0")[0]
            result = 7 if y or self.path in self.files else 0xffffffff
        elif pc == 0x1020da74:
            assert x <= 544 * 1024 + 64
            result = 0xc3a00000
        elif pc == 0x102c647a:
            if self.fail_write:
                self.put(actual, 0)
                result = 0xffffffff
            else:
                self.files[self.path] = bytes(self.read(y, n))
                self.put(actual, n)
        elif pc == 0x102c644a:
            data = self.files[self.path][:n]
            self.write(y, data)
            self.put(actual, len(data))
        elif pc == 0x1044b652:
            result = DIM
        elif pc == 0x1021553e:
            result = self.fb
        elif pc == 0x1044ddf2:
            self.flushes.append(x)
        elif pc == 0x1002c1e4:
            self.cleans.append((x, y))
        elif pc == 0x10198a48:
            self.write(x, bytes(self.read(y, n)))
        u.reg_write(R, result)
        u.reg_write(PC, u.reg_read(LR))

    def call(self, fn, *args, regs=None, end=END, changed=()):
        u = self.u
        pc = self.f[fn] if isinstance(fn, str) else fn
        values = {i: 0x55550000+i for i in range(4, 12)}
        values.update(enumerate(args[:4]))
        values.update(regs or {})
        if len(args)>4:
            self.put(SP, *args[4:])
        for i, v in values.items():
            u.reg_write(R+i, v)
        u.reg_write(a.UC_ARM_REG_SP, SP)
        u.reg_write(LR, end|1)
        u.emu_start(pc|1, end, count=20000000)
        assert u.reg_read(PC) == end, hex(u.reg_read(PC))
        assert u.reg_read(a.UC_ARM_REG_SP) == SP
        for i in range(4, 12):
            if i not in changed:
                assert u.reg_read(R+i) == values[i], (hex(pc), i)
        return u.reg_read(R)

    def subjects(self, boxes, w=192, h=128):
        self.write(TABLE+10, struct.pack("<HH", w, h))
        self.put(TABLE+0x38, len(boxes))
        for i, box in enumerate(boxes):
            self.write(TABLE+0x3c+i*64, struct.pack("<IBx4h", 123+i, 1, *box))


def test_private_rows_faces_gradient_and_strength():
    m = Camera(True)
    m.call("boot")
    w, h = 192, 128
    src = bytes(78+12*((x//3+y//3)%2)+95*(x>=48) for y in range(h) for x in range(w))
    uv = bytes([111, 144])*(w*h//2)
    m.write(BUF, src+uv)
    tmp = BUF+0x20000
    fx = m.f["fx_state"]
    q, prepare, row = struct.unpack("<III", m.read(fx+144, 12))
    assert (q, prepare, row) == (m.q, m.f["b3_prepare"]|1, m.f["b3_row"]|1)
    boxes = [(48, 64, 76, 90), (144, 64, 70, 84)]

    def image(n, level):
        m.put(m.q, level)
        m.subjects(boxes[:n])
        m.call(DETECT, DIM, DIM, DIM)
        assert m.get(m.q+16) == n
        m.call(prepare, q, BUF, w, w|(h<<16))
        out = bytearray()
        for y in range(h):
            m.write(tmp-4, b"HEAD"+src[w*y:w*y+w]+uv[w*y:w*y+w]+b"TAIL")
            m.call(row, q, tmp, y, w)
            assert m.read(tmp-4, 4) == b"HEAD" and m.read(tmp+w, w+4) == uv[:w]+b"TAIL"
            out.extend(m.read(tmp, w))
        assert m.read(BUF, 2*w*h) == src+uv
        return out

    assert image(0, 3) == src
    delta = []
    for level in (1, 2, 3):
        out = image(1, level)
        delta.append(sum(abs(a-b) for a, b in zip(out, src)))
    assert 0 < delta[0] < delta[1] < delta[2], delta
    assert all(out[i] == v for i, v in enumerate(src) if i%w>=96)
    out = image(2, 3)
    changed = [(i%w, i//w) for i, v in enumerate(src) if out[i]!=v]
    assert any(x<96 for x, y in changed) and any(x>=96 for x, y in changed)
    for x, y in changed:
        assert x not in (47, 48)
        assert any(((x+.5-cx)*2/bw)**2 + ((y+.5-cy)*2/bh)**2 <= 1.01 for cx, cy, bw, bh in boxes)


def test_multi_subject_closeup_and_latency():
    m = Camera(True)
    m.call("boot")
    m.put(m.q, 2)
    # 6 entries in SUBJECT: 2 non-face (type 2, 3) + 4 faces (type 1) -> must latch all 4 faces.
    m.write(TABLE + 10, struct.pack("<HH", 192, 128))
    m.put(TABLE + 0x38, 6)
    entries = [(10, 2, (48, 64, 40, 40)), (11, 3, (96, 64, 40, 40)),
               (12, 1, (32, 48, 40, 40)), (13, 1, (80, 48, 40, 40)),
               (14, 1, (128, 48, 40, 40)), (15, 1, (160, 80, 40, 40))]
    for i, (ident, kind, box) in enumerate(entries):
        m.write(TABLE + 0x3c + i * 64, struct.pack("<IBx4h", ident, kind, *box))
    m.call(DETECT, DIM, DIM, DIM)
    assert m.get(m.q + 16) == 4
    # 2 s latency still applies (window is 3 s); 4 s latency expires.
    m.write(BUF, bytes([120]) * (192 * 128))
    m.clock += 2_000_000
    m.call("b3_prepare", m.q, BUF, 192, 192 | (128 << 16))
    assert m.get(m.q + 1344) == 4
    m.call(DETECT, DIM, DIM, DIM)
    m.clock += 4_000_000
    m.call("b3_prepare", m.q, BUF, 192, 192 | (128 << 16))
    assert m.get(m.q + 1344) == 0
    # Close-up face (> 256 KiB ROI, <= 544 KiB dynamic pool) must NOT be skipped.
    w, h = 768, 768
    m.write(BUF, bytes([128]) * (w * h))
    m.subjects([(384, 384, 600, 600)], w, h)
    m.call(DETECT, DIM, DIM, DIM)
    m.call("b3_prepare", m.q, BUF, w, w | (h << 16))
    assert m.get(m.q + 1344) == 1


def test_m16_lut_grain_then_m15_crop():
    m = Camera(True)
    m.call("boot")
    w, h = 640, 416
    fx, dst, lut = m.f["fx_state"], BUF+0x100000, BUF+0x200000
    m.put(m.q, 2)
    m.subjects([(320, 208, 120, 100)], w, h)
    src = bytes(100+12*((x//8+y//8)%2) for y in range(h) for x in range(w))
    m.write(BUF, src+bytes([128])*len(src))
    m.call(DETECT, DIM, DIM, DIM)
    m.call("b3_prepare", m.q, BUF, w, w|(h<<16))
    original = src[208*w:209*w]
    m.write(dst-4, b"HEAD"+original+bytes([128])*w+b"TAIL")
    m.call("b3_row", m.q, dst, 208, w)
    assert m.read(dst, w) != original
    m.write(lut+512, words(144|(128<<11)|(128<<22))*65**3)
    y = BUF+0x80000
    m.write(y-4, b"HEAD"+bytes(2*w)+b"TAIL")
    m.call("nv65_pairs", lut, dst, dst+w, y, y+w, w//2)
    m.call("m16_fx_lut_blend_row", dst, dst+w, y, y+w, w, 2)
    before = m.read(y, w)
    assert before != m.read(dst, w)
    m.put(fx+20, 1, 4)
    m.call("m16_fx_grain_row", fx, y, 208, w, 12345, 0)
    assert m.read(y, w) != before
    for p in (dst, y):
        assert m.read(p-4, 4) == b"HEAD" and m.read(p+2*w, 4) == b"TAIL"
    v, job, crop = DIM, DIM+512, DIM+1024
    m.put(v+64, 1)
    m.put(v+104, crop)
    m.write(job+24, struct.pack("<HHH", 1, w, h))
    m.put(job+0x70, dst, dst+w*h, w, w)
    m.write(dst+208*w, bytes(m.read(y, w)))
    assert m.call("view_crop_jpeg", v, job) == crop
    assert m.get(crop+28, 2)==224 and m.get(crop+0x70)==dst+96*w
    assert m.read(BUF, len(src)) == src


@pytest.mark.parametrize("start", ["ok", "half"])
def test_native_search_handoff_and_loss(start):
    m = Camera(True)
    if start == "ok":
        m.write(AF+16, b"\x01")  # TBB index 1 is ready, index 0 rejects OK
        m.call(0x100775a2)
    else:
        # Inject the half-press state-machine input, run the stock state-4 transition.
        m.call(0x100738ae, 0, regs={4: AF, 5: BUF, 8: 1, 9: FLAG}, end=0x10073a00, changed=(6,))
    assert m.get(AF+16, 1) == 4
    m.subjects([(48, 64, 70, 80)])
    m.put(TABLE+0x1e, 48|(64<<16))
    regs = {4: AF, 5: BUF, 9: FLAG, 11: 0}
    m.call(SEARCH, regs=regs, end=0x10073a00)
    assert not m.get(AF+8)
    m.put(m.q+4, 1)
    m.put(TABLE+0x1e, 180|(64<<16))
    m.call(SEARCH, regs=regs, end=SEARCH+10, changed=(7,))
    assert m.u.reg_read(R+7) == TABLE
    m.call(SEARCH, regs=regs, end=0x10073a00, changed=(7, 8, 10))
    assert not m.get(AF+8) and not m.get(FLAG+24)
    m.put(TABLE+0x1e, 48|(64<<16))
    m.call(SEARCH, regs=regs, end=0x10073a00, changed=(6, 7, 8, 10))
    assert m.get(AF+8)==123 and m.get(AF+16, 1)==2 and m.u.reg_read(R+6)==3
    # C 1.81 chooses mode in the caller, independently of the search hook.
    m.put(BUF+0xf7c, 1)
    m.put(DIM+0x144, DIM+0x200)
    m.write(DIM+0x240, b"\x06")
    m.write(DIM+0x26d, b"\x01")
    m.call(0x10074164, regs={4: DIM, 5: BUF}, end=0x100741e6, changed=(8,))
    assert m.u.reg_read(R+8)==0x203
    m.write(AF+16, b"\x04")
    m.put(TABLE+0x38, 0)
    m.call(SEARCH, regs=regs, end=0x10073a00)
    assert not m.get(FLAG+24) and m.get(AF+16, 1)==4


def test_lens_limits_persist_and_lcd_cleanup():
    m = Camera()
    m.call("boot")
    lens = m.q+68
    m.call("b3_action", m.q, 2)
    m.put(lens, 123, 50, 200, 1000, 1000, 1)
    assert m.call("b3_action", m.q, 3)
    m.put(lens+8, 800)
    assert m.call("b3_action", m.q, 4)
    assert set(m.files) == {b"A:\\ZFC\\FLOCK.BIN", b"A:\\ZFC\\B3CFG.BIN"}
    m.write(m.q, bytes(0x6000))
    m.call("boot")
    assert m.get(m.q+8)==1
    for serial, target, allow in [(0, 100, True), (456, 100, True), (123, 500, True),
                                  (123, 100, False), (123, 900, False)]:
        m.put(lens, serial, 50, 500, 2000, 1000, 0)
        m.put(BUF, target, 20, 0)
        m.put(TX+1, 0)
        m.call(DRIVE, BUF)
        assert m.get(TX+1)==(target if allow else 0)
    m.put(DIM, 720|(480<<16))
    m.put(0xc1823da0, 7)
    p = FB+(438*720+240)*4
    m.put(p+4, 0xffe8e8e8)  # stock pixel in the same color as our ruler
    m.flushes.clear(); m.cleans.clear()
    m.call(OSD)
    assert m.get(p)==0xffff4040
    assert m.flushes == []
    assert len(m.cleans) == 1 and m.cleans[0][1] < 40960
    # Unchanged repeat call -> zero cleans.
    m.cleans.clear()
    m.call(OSD)
    assert m.cleans == []
    # Real-HW cached LCD FB alias 0x35a5f200 -> accepted and cleaned locally.
    fb_hw = 0x35a5f200
    m.u.mem_map(fb_hw & ~0xfff, (720 * 480 * 4 + 0x2000 + 0xfff) & ~0xfff)
    m.fb = fb_hw
    p_hw = fb_hw+(438*720+240)*4
    m.cleans.clear()
    m.call(OSD)
    assert m.get(p_hw)==0xffff4040
    assert len(m.cleans) == 1 and m.cleans[0][1] < 40960
    m.cleans.clear()
    m.call(OSD)
    assert m.cleans == []
    m.fb = FB
    m.put(lens+8, 700, 3500, 1000, 1)
    m.clock += 500000
    m.cleans.clear()
    m.call(OSD)
    assert m.get(p+168*4)==0xff60ff80
    assert m.get(p-8*720*4+(248+30)*4)==0xffe8e8e8  # top bar of 3 in 3.5 m
    assert len(m.cleans) == 1 and m.cleans[0][1] < 40960
    m.put(0x20145200, 0)
    m.cleans.clear()
    m.call(OSD)
    assert m.read(p, 320*4)==words(0, 0xffe8e8e8)+bytes(318*4)
    assert len(m.cleans) == 1 and m.cleans[0][1] < 40960
    assert m.flushes == []
    assert m.call("b3_action", m.q, 5)


def test_config_write_failure_rollback():
    m = Camera()
    m.call("boot")
    lens = m.q + 68
    m.put(lens, 123, 50, 200, 1000, 1000, 1)
    assert m.call("b3_action", m.q, 0) == 1
    assert m.call("b3_action", m.q, 3) == 1
    before_cfg = m.read(m.q, 16)
    before_slot = m.read(lens + 24, 16)
    m.fail_write = True
    for row in (0, 1, 2, 6):
        assert m.call("b3_action", m.q, row) == 0
        assert m.read(m.q, 16) == before_cfg
    m.put(lens + 8, 800)
    assert m.call("b3_action", m.q, 4) == 0
    assert m.read(lens + 24, 16) == before_slot
    assert m.call("b3_action", m.q, 5) == 0
    assert m.read(lens + 24, 16) == before_slot


def test_starlight_stack_only():
    m = Camera()
    msg = words(0, 0, 192, 1152, 0, 0, 0, 0, 0, 4, 0, 0, 0, 0, 0)
    m.write(MSG, msg)
    m.write(REQ, b"\x09")
    seen, writes = [], []

    def timing_consumer(u, pc, *_):
        m.aligned(u, pc)
        ptr = u.reg_read(R+5)
        seen.append((ptr, bytes(m.read(ptr, 60))))
        u.reg_write(PC, 0x10117859)  # native epilogue, skip sensor service

    m.u.hook_add(UC_HOOK_CODE, timing_consumer, begin=TIMING+8, end=TIMING+8)
    m.u.hook_add(UC_HOOK_MEM_WRITE, lambda u, k, p, *a: writes.append(p))
    # LCD off/on/half-press, then EVF active, then HDMI/unknown screen (2).
    cases = ((0, 0, 0, 1, 0), (1, 0, 0, 1, 0), (1, 0x80000000, 0, 1, 0),
             (1, 0, 1, 0, 1), (1, 0, 2, 1, 1))
    for enabled, sw, scr, lcd_live, evf_live in cases:
        m.put(m.q+12, enabled)
        m.put(0xc1f8880c, sw)
        m.write(0xc1825b01, bytes([scr]))
        m.put(0x20145200, lcd_live)
        m.put(0x20144110, lcd_live)
        m.put(0x20141200, evf_live)
        m.put(0x20140110, evf_live)
        m.call(TIMING, MSG, end=TV_LR & ~1)
    capped = (SP-96, msg[:12]+words(750)+msg[16:])
    assert seen == [(MSG, msg), capped, (MSG, msg), capped, (MSG, msg)]
    assert m.read(MSG, 60)==msg and all(SP-512<=x<SP for x in writes)
