"""Run the relocated backend. Mock only stock services and input JPEG jobs.

No Fn installer or dial events. We drive snapshot/submit/label as their caller.
"""
import struct

import pytest
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from test_batch1 import BASE, RAM, Camera, ROOT

OUT = ROOT / "outputs/phase4/fn-lut"
A, B = 0x43000000, 0x43200000
SIZE = 512 + 65**3 * 4
OK = 0x04370080
MASK = 1 | 2 | 256 | 65536


def table(value):
    header = b"".join(struct.pack("<4H", *(sum(65**j for j in range(3)
                      if ((i >> (2*j)) & 3) >= k) for k in (1, 2, 3)), 0) for i in range(64))
    return header + struct.pack("<I", value << 22) * 65**3


def lutcfg(slot):
    words = [0x3146434c, 1, slot, 0] + [0]*11
    h = 0
    for w in words:
        h = (h*33 ^ w) & 0xffffffff
    return struct.pack("<16I", *words, h)


class Recipe(Camera):
    def __init__(self, fw, files):
        super().__init__(fw, OUT)
        self.uc.mem_map(A, 0x400000)
        self.uc.mem_map(0xc1830000, 0x10000)
        self.fn = {k: BASE + v for k, v in self.info["fn_recipe"].items()}
        self.ctx = self.fn["ctx"]
        self.s, self.fx, self.pc = struct.unpack("<3I", self.mem(self.ctx, 12))
        self.x = BASE + self.info["offsets"]["m9_arena"]
        self.ml = self.x + 81408
        self.lv = BASE + self.info["offsets"]["lv_arena"]
        self.files, self.io, self.wakes, self.fail, self.now = files, [], 0, None, 101
        self.put(self.s+48, self.fn["m9_init"])
        self.put(self.s+56, self.fn["lv_init"])
        self.put(0xc180ffe4, 1)
        self.put(self.get(self.ctx+16), A)
        self.put(self.pc+40+848+1024, 3)
        for site in (0x1019890c, 0x103370ae, 0x103370b2, 0x102c63fe, 0x10337224, 0x102c647a,
                     0x1002c20c, 0x1002c1e4, 0x1020da74, 0x10198aac, 0x10216f52,
                     0x101989a2, 0x101989a8, 0x101d6708, 0x1045d964, 0x1045d970):
            self.uc.hook_add(UC_HOOK_CODE, self.service, begin=site, end=site)

    def service(self, u, addr, size, _):
        a, b, c, d = [self.reg(i) for i in range(4)]
        assert u.reg_read(UC_ARM_REG_SP) % 8 == 0
        rc = 0
        if addr == 0x103370ae:
            self.name = bytes(self.mem(b, 24)).split(b"\0")[0].decode().split("\\")[-1]
        elif addr == 0x103370b2:
            self.io.append((self.name, b))
            self.pos = 0
            self.put(a+8, 7)
            if b or self.name in self.files:
                rc = OK
        elif addr == 0x10337224:
            part = self.files[self.name][self.pos:self.pos+c]
            if part:
                self.write(b, part)
            self.pos += len(part)
            self.put(d, len(part))
            rc = OK
        elif addr == 0x102c647a:
            if self.name == self.fail:
                rc = 1
            else:
                self.files[self.name] = bytes(self.mem(b, c))
                self.put(d, c)
        elif addr == 0x1020da74:
            assert a == 1920*1024 + 64
            rc = B
        elif addr in (0x10198aac, 0x10216f52):
            self.put(a, 123)
        elif addr == 0x101989a8:
            assert b == 1
            self.wakes += 1
        elif addr == 0x101d6708:
            self.write(a, struct.pack("<Q", self.now))
        u.reg_write(UC_ARM_REG_R0, rc)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def call(self, key, *args):
        return self.run(self.fn[key], dict(enumerate(args)), count=12000000)

    def boot(self):
        self.call("m11_init", self.s, self.x, A, self.lv)
        self.call("fn_fx_load", self.ctx)
        self.call("fn_boot", self.ctx)
        self.io.clear()
        return self.snapshot()

    def snapshot(self):
        assert self.call("fn_snapshot", self.ctx, RAM) == 1
        return struct.unpack("<6I", self.mem(RAM, 24))

    def submit(self, gen, slot, strength):
        before = len(self.io)
        rc = self.call("fn_submit", self.ctx, gen, slot, strength)
        assert len(self.io) == before
        return rc

    def finish(self):
        self.call("callback")
        return self.snapshot()


@pytest.fixture(scope="module")
def stock():
    if not (OUT/"WL.PAT").exists():
        from build_fn_lut import build
        build()
    return (ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi").read_bytes()


@pytest.fixture
def r(stock):
    dev = Recipe(stock, {"LUTCFG.BIN": lutcfg(0), "LUT01.BIN": table(3),
                         "LUT08.BIN": table(50), "LUT16.BIN": table(91)})
    assert dev.boot() == (1, MASK, 0, 0, 0, 0)
    return dev


def test_empty_or_missing_on_boot(stock):
    dev = Recipe(stock, {})
    assert dev.call("fn_snapshot", dev.ctx, RAM) == 0
    assert dev.boot() == (1, 1, 0, 0, 0, 0)
    assert dev.submit(1, 1, 0) == 4
    dev = Recipe(stock, {"LUTCFG.BIN": lutcfg(8), "LUT01.BIN": table(1)})
    assert dev.boot() == (1, 3, 0, 0, 0, 2)


def test_callbacks(r):
    assert r.submit(1, 0, 3) == 0
    for slot, strength in ((2, 0), (17, 0), (8, 4), (0xffffffff, 1)):
        assert r.submit(1, slot, strength) == 4
    r.put(r.ctx+60, 1)
    assert r.call("fn_snapshot", r.ctx, RAM) == 0
    assert r.submit(1, 1, 1) == 2
    r.put(r.ctx+60, 0)
    for slot, raw, expected, wide in [(1, b"", b"01\0", 0), (8, b"Gold\0", b"08 Gold\0", 0),
                                      (16, "日落\0".encode("utf-16"), "16 日落\0".encode("utf-16le"), 1)]:
        if raw:
            r.write(r.s+192+32*(slot-1), raw)
        r.write(RAM, b"!"*65)
        assert r.call("fn_label", r.ctx, slot, RAM, 1) == wide
        assert r.mem(RAM, len(expected)) == expected and r.mem(RAM+64, 1) == b"!"
    assert r.submit(1, 8, 1) == 1
    assert r.submit(1, 8, 1) == 2
    assert r.snapshot() == (1, MASK, 0, 0, 0, 1)
    assert r.wakes == 1 and not r.io
    assert r.finish() == (2, MASK, 8, 1, 0, 0)
    assert r.submit(1, 16, 3) == 3
    assert r.submit(2, 8, 1) == 0
    assert r.wakes == 1


@pytest.mark.parametrize("bad", ["missing", "short", "long", "header", "node"])
def test_bad_candidate(r, bad):
    assert r.submit(1, 1, 2) == 1
    assert r.finish()[2:] == (1, 2, 0, 0)
    old = bytes(r.mem(A, SIZE+4))
    good = r.files.pop("LUT08.BIN")
    if bad != "missing":
        r.files["LUT08.BIN"] = {"short": good[:-1], "long": good+b"!",
                                "header": b"!"+good[1:], "node": good[:-1]+b"\xff"}[bad]
    assert r.submit(2, 8, 0) == 1
    assert r.finish() == (2, MASK, 1, 2, 0, 2)
    assert r.mem(A, SIZE+4) == old and r.get(r.s+132) == A
    assert r.files["LUTCFG.BIN"] == lutcfg(1)


def test_strength_and_menu(r):
    assert r.submit(1, 16, 0) == 1
    assert r.finish()[2:] == (16, 0, 0, 0)
    r.io.clear()
    for strength in (1, 2, 3, 0, 1):
        assert r.call("fn_menu", r.ctx, 1, 0) == 1
        assert r.finish()[2:] == (16, strength, 0, 0)
        assert r.get(r.ml+388) == A | strength
    assert all(name in ("LUTCFG.BIN", "FXCFG.BIN", "FNPREV.BIN") for name, _ in r.io)
    assert r.call("fn_menu", r.ctx, 0, 0) == 1
    assert r.finish()[2:] == (0, 1, 0, 0)
    assert r.call("fn_menu", r.ctx, 1, 0) == 0


def test_np3_mutual_exclusion(r):
    assert r.call("fn_menu", r.ctx, 3, 1) == 1
    assert r.finish()[2:] == (0, 0, 1, 0)
    assert r.submit(2, 0, 3) == 0 and r.get(r.pc+8) == 1
    del r.files["LUT16.BIN"]
    assert r.submit(2, 16, 0) == 1
    assert r.finish()[2:] == (0, 0, 1, 2)
    assert r.submit(2, 1, 3) == 1
    assert r.finish()[2:] == (1, 3, 0, 0)
    assert r.get(r.pc+8) == 0
    assert r.call("fn_menu", r.ctx, 3, 2) == 1
    assert r.finish()[2:] == (1, 3, 0, 2)


@pytest.mark.parametrize("failure", ["FNPREV.BIN", "LUTCFG.BIN", "FXCFG.BIN"])
def test_unsaved_reboot(r, stock, failure):
    assert r.submit(1, 1, 3) == 1
    assert r.finish()[2:] == (1, 3, 0, 0)
    r.fail = failure
    assert r.submit(2, 8, 2) == 1
    assert r.finish()[2:] == (8, 2, 0, 3)
    assert not r.get(r.fx+4)
    reboot = Recipe(stock, r.files)
    assert reboot.boot()[2:] == (1, 3, 0, 0)
    assert reboot.mem(A, SIZE) == r.files["LUT01.BIN"]


def test_two_shots_and_retries(r):
    assert r.submit(1, 1, 2) == 1
    r.finish()
    msg, desc, at = RAM+128, RAM+256, RAM+512
    r.write(msg+12, struct.pack("<III", 0x1021640b, 0x42181801, desc))
    r.write(desc+2, struct.pack("<HH", 4176, 2784))
    r.call("m9_start", r.x, msg)
    assert r.submit(2, 8, 3) == 1
    assert r.finish()[2:] == (8, 3, 0, 0)
    assert r.call("fn_reusable", r.x, A) == 0
    assert r.call("fn_take", r.x, msg, at) == A | 2
    # Seed only the successful main encode/diagnostic fields. The actual
    # preview selection, retry binding and bank lifetime are the Thumb code.
    r.put(r.ml+1280, r.get(A+SIZE))
    assert r.submit(3, 16, 1) == 1
    assert r.finish() == (3, MASK, 8, 3, 0, 2)
    for i, (w, h) in enumerate(((1620, 1080), (640, 424), (160, 120))):
        assert r.call("fn_preview", r.x, 1 << i, 0) == A | 2
        assert r.call("fn_preview", r.x, 1 << i, 1) == 0
        r.put(r.ml+1296+32*i, 1)
        assert r.call("fn_preview", r.x, 1 << i, 1) == A | 2
        params = RAM+1024
        r.put(r.x+128, 1)
        r.put(r.x+132, msg)
        r.put(r.x+108, desc)
        r.put(r.x+28, 0x55000000)
        r.put(r.x+228, 0x54000000)
        r.put(r.ml+1284, w*h)
        r.write(r.ml+460, struct.pack("<II", w, h))
        r.put(r.ml+452, w)
        r.write(params+24, struct.pack("<HHH", 1, w, h))
        for _ in range(2):
            r.write(params+112, struct.pack("<4I", 0x54000000, 0x54000000+w*h, w, w))
            r.call("m9_bind", r.x, msg, params)
            assert r.get(params+112) == 0x55000000
            assert r.get(params+116) == 0x55000000+w*h
            r.call("m9_done", r.x, msg, 1)
    assert r.get(r.x+64) == r.get(r.x+68) == 6
    r.put(r.x+128, 0)
    r.put(r.ml+1288, 1)  # m9_call advances main_epoch before a new main
    r.call("m9_start", r.x, msg)
    assert r.call("fn_take", r.x, msg, at) == B | 3
    assert r.call("fn_preview", r.x, 1, 1) == 0
    assert r.call("fn_reusable", r.x, A) == 1
    assert r.submit(3, 16, 1) == 1
    assert r.finish()[2:] == (16, 1, 0, 0)


def test_two_different_save_failures(r, stock):
    assert r.submit(1, 1, 1) == 1
    assert r.finish()[2:] == (1, 1, 0, 0)
    r.fail = "FNPREV.BIN"
    assert r.submit(2, 8, 2) == 1
    assert r.finish()[2:] == (8, 2, 0, 3)
    r.fail = "FXCFG.BIN"
    assert r.submit(3, 16, 3) == 1
    assert r.finish()[2:] == (16, 3, 0, 3)
    assert Recipe(stock, r.files).boot()[2:] == (1, 1, 0, 0)


def test_installed_strip_and_native_windows(r, stock):
    """Run actual relocated strip, dispatcher and recipe worker in one address space."""
    from zfc_prism.loader import fn_strip
    from zfc_prism.wlcp import unpack_wlcp, relocate, LINK_BASE
    dev = r.info["fn_strip"]
    state = BASE + dev["state"]
    assert r.get(r.ctx+316) == state
    path = r.get(r.ctx+324)
    assert path >= state+832
    assert r.mem(path,len(fn_strip.CFG_PATH)) == fn_strip.CFG_PATH
    assert struct.unpack("<4I",r.mem(state,16)) == (
        r.ctx, r.fn["fn_snapshot"], r.fn["fn_submit"], r.fn["fn_label"])
    r.uc.mem_map(0xc2000000,0x20000)
    patch = unpack_wlcp((OUT/"WL.PAT").read_bytes())
    native = {e.address:e for e in patch.edits if e.address in fn_strip.SITES}
    assert len(native)==15 and not any(0x103c0000<=a<0x103e0000 for a in native)
    for addr,e in native.items():
        assert e.expected.hex()==fn_strip.SITES[addr]
        r.write(addr,relocate(e.replacement,e.relocs,BASE-LINK_BASE))

    def call(name,*args):
        return r.run(BASE + dev["functions"][name],dict(enumerate((state,*args))))

    assert call("fn_strip_open")==0
    assert r.call("fn_menu",r.ctx,4,0)==1
    assert r.finish()[5]==0 and r.files["FNCFG.BIN"][8]==1
    assert r.run(0x10080914,{0:0x19})==0x18
    r.write(0xc182c859,b"\x19")
    assert call("fn_strip_open")==1
    r.io.clear()
    assert r.run(0x103036fc,{0:0x47,1:1})==1
    assert r.get(state+84)==1
    assert call("fn_native_tick",RAM+512)==1
    assert r.mem(RAM+512+30,1)==b"\1"
    assert r.run(0x103036fc,{0:0x48,1:1})==1
    assert r.get(state+88)==1
    assert call("fn_strip_exit")==1 and call("fn_strip_exit")==0
    assert not r.io and r.get(state+112)==1
    assert r.finish()[2:]==(1,1,0,0)
    assert call("fn_strip_open")==1
    assert r.run(0x103036fc,{0:0x47,1:1})==1
    # Physical S1 is passed to stock after cancelling. Never use it as sub-CW.
    assert r.run(0x103036fc,{0:0x53,1:1})==0x53
    assert call("fn_strip_exit")==0 and r.get(state+112)==1
    assert r.mem(path,len(fn_strip.CFG_PATH))==fn_strip.CFG_PATH
    assert r.call("fn_menu",r.ctx,4,0)==1
    assert r.finish()[5]==0 and r.files["FNCFG.BIN"][8]==0
    assert call("fn_strip_open")==0
