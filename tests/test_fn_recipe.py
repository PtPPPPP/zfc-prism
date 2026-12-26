"""Run the relocated backend. Mock only stock services and input JPEG jobs.

No Fn installer or dial events. We drive snapshot/submit/label as their caller.
"""
import struct

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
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
        self.write_hook = None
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
            if self.write_hook and self.write_hook(self.name):
                rc = 1
            elif self.name == self.fail:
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
    from zfc_prism.assembly import disassemble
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
    # Assert zero ARMv7-UNPREDICTABLE `bic sp, ...` across all fn_strip trampolines.
    from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    tail_bytes = bytes(patch.tail)
    for name, off in dev["sites"].items():
        if name.startswith(("name_", "info_", "step_", "row_")):
            continue
        va = BASE + (off - LINK_BASE)
        chunk = tail_bytes[off - LINK_BASE : off - LINK_BASE + 32]
        for ins in md.disasm(chunk, va):
            assert not (ins.mnemonic.startswith("bic") and ins.op_str.startswith("sp,")), (name, ins)
    # Exercise real relocated State 9 hook chain and native windows.
    native = {e.address:e for e in patch.edits if e.address in fn_strip.SITES}
    assert len(native)==16 and 0x10303246 in native
    assert not any(0x103c0000<=a<0x103e0000 for a in native)
    for addr,e in native.items():
        assert e.expected.hex()==fn_strip.SITES[addr]
        r.write(addr,relocate(e.replacement,e.relocs,BASE-LINK_BASE))

    r.uc.mem_map(0xc2580000,0x10000)
    ui_state_val = [9]
    cap_calls = []
    stock_props = {0x1a0b: 0}
    def hook_fn(u, addr, _sz, _):
        a0, a1, a2 = [r.reg(i) for i in range(3)]
        rc = 0
        if addr == 0x1030e21c:
            rc = ui_state_val[0]
        elif addr == 0x102ef9be:
            rc = 0
        elif addr == 0x1041f476:
            stock_props[a0] = a1
        elif addr == 0x10484ef0:
            rc = stock_props.get(a0, 0)
        elif addr == 0x1044cec2 or addr == 0x1044cf1e:
            raw = bytes(r.mem(a0, 64))
            txt = raw.decode("utf-16le").split("\0", 1)[0] if addr == 0x1044cf1e else raw.split(b"\0", 1)[0].decode("ascii")
            cap_calls.append((a1, txt))
        elif addr == 0x1044c1d4:
            rc = RAM + 1536
        u.reg_write(UC_ARM_REG_R0, rc)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    for site in (0x1030e21c, 0x102ef9be, 0x1041f3e6, 0x1041f476, 0x10484ef0,
                 0x1044c1d4, 0x1044c686, 0x1044cec2, 0x1044cf1e, 0x1048725c, 0x1032319c):
        r.uc.hook_add(UC_HOOK_CODE, hook_fn, begin=site, end=site)

    # Also stop cleanly at trampoline resume targets exercised directly in isolation.
    def stop_hook(u, _addr, _sz, _):
        u.reg_write(UC_ARM_REG_PC, 0x4101F000)  # STOP
    for site in (0x105317a0, 0x10309d96, 0x10309d10, 0x103095fe):
        r.uc.hook_add(UC_HOOK_CODE, stop_hook, begin=site, end=site)
    r.write(0x10303250, b"\x70\xbd")  # pop {r4, r5, r6, pc}
    for stub in (0x10303708, 0x10303730, 0x1030374e, 0x103037a0, 0x1030371c):
        r.write(stub, b"\x70\x47")

    def call(name,*args):
        return r.run(BASE + dev["functions"][name],dict(enumerate((state,*args))))

    assert call("fn_strip_open")==0
    assert r.call("fn_menu",r.ctx,4,0)==1
    assert r.finish()[5]==0 and r.files["FNCFG.BIN"][8]==1
    # Native State 9 entry chain: mode_to_ui -> ui_notify -> ui_apply_1a0b -> strip_map_1a0b.
    assert r.run(0x10080914,{0:0x19})==0x18
    r.run(0x1053148e,{0:0x18})
    assert r.mem(0xc25818e6,1)==b"\x18"
    r.run(0x1053176e,{0:RAM+640},frame=24)
    assert stock_props[0x1a0b]==0x17
    assert r.run(0x1030d6d0,{})==1
    assert r.mem(0xc182c859,1)==b"\x19"

    assert call("fn_strip_open")==1
    r.io.clear()
    # Real State 9 dial router 0x10303246 intercepts in State 9 and passes through in State 0.
    ui_state_val[0] = 0
    assert r.run(0x10303246,{0:0x47})==0
    assert r.get(state+84)==0
    ui_state_val[0] = 9
    assert r.run(0x10303246,{0:0x47})==1
    assert r.get(state+84)==1
    assert call("fn_native_tick",RAM+512)==1
    assert r.mem(RAM+512+30,1)==b"\1"
    # Sub dial updates last_caption_row=1 -> strip_tick_upd refreshes slot 281 (strength caption).
    assert r.run(0x10303246,{0:0x48})==1
    assert r.get(state+88)==1 and r.mem(state+0x99,1)==b"\1"
    cap_calls.clear()
    r.run(0x10309cf8,{5:RAM+512})
    assert any(slot==281 and "75%" in txt for slot,txt in cap_calls)
    # Also verify awaiting_poll completion refreshes caption even when fn_native_tick returns 0.
    assert call("fn_strip_exit")==1 and call("fn_strip_exit")==0
    assert not r.io and r.get(state+112)==1
    assert r.mem(state+0x37,1)==b"\1"  # awaiting_poll == 1
    assert r.finish()[2:]==(1,1,0,0)
    r.write(state+0x33,b"\1")  # tick polls while awaiting_poll
    cap_calls.clear()
    call("fn_strip_tick", 0)
    assert r.mem(state+0x37,1)==b"\0" and r.mem(state+0x9a,1)==b"\1"
    r.run(0x10309cf8,{5:RAM+512})
    assert any(slot==279 for slot,_ in cap_calls)
    r.write(state+0x33,b"\0")

    # Physical S1 via real 0x103036fc cancels and passes through to stock.
    assert call("fn_strip_open")==1
    assert r.run(0x103036fc,{0:0x47,1:1})==1
    assert r.run(0x103036fc,{0:0x53,1:1})==0x53
    assert call("fn_strip_exit")==0 and r.get(state+112)==1
    assert r.mem(path,len(fn_strip.CFG_PATH))==fn_strip.CFG_PATH
    assert r.call("fn_menu",r.ctx,4,0)==1
    assert r.finish()[5]==0 and r.files["FNCFG.BIN"][8]==0
    assert call("fn_strip_open")==0


def test_m9_busy_drop_dedup_burst_and_8s_expiry(r):
    """Verify T2: busy fallback drops q_msg, dedup/burst count, 8s expiry and clock-wrap."""
    orig_calls = []
    def orig_hook(u, addr, _sz, _):
        orig_calls.append((r.reg(0), r.reg(1)))
        u.reg_write(UC_ARM_REG_R0, 1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    r.uc.hook_add(UC_HOOK_CODE, orig_hook, begin=0x10216206, end=0x10216206)

    assert r.submit(1, 1, 2) == 1
    r.finish()
    # 1) m9_call busy fallback (x->writer == 1) must drop msg from q_msg so bank A is reusable.
    msg, desc = RAM + 128, RAM + 256
    r.write(msg + 12, struct.pack("<III", 0x1021640b, 0x42181801, desc))
    r.write(desc + 2, struct.pack("<HH", 4176, 2784))
    r.call("m9_start", r.x, msg)
    assert r.submit(2, 8, 3) == 1
    assert r.finish()[2:] == (8, 3, 0, 0)
    assert r.call("fn_reusable", r.x, A) == 0
    r.put(r.x + 0xE0, 1)  # force busy !enter(&x->writer)
    r.call("m9_call", r.x, msg, 0, 0)
    r.put(r.x + 0xE0, 0)
    assert orig_calls == [(msg, 0)]
    assert r.call("fn_reusable", r.x, A) == 1

    # 2) Duplicate msg retires old slot and republishes into 1 slot (q_overwrites stays 0);
    #    5th distinct msg increments q_overwrites.
    q_ow_off = 0x1A0  # offsetof(struct ml, q_overwrites)
    q_msg_off = 172   # offsetof(struct ml, q_msg)
    msgs = [RAM + 1600 + i * 32 for i in range(5)]
    for m in msgs:
        r.write(m + 12, struct.pack("<III", 0x1021640b, 0x42181801, desc))
    r.call("m9_start", r.x, msgs[0])
    r.call("m9_start", r.x, msgs[0])  # retire+republish duplicate
    assert r.get(r.ml + q_ow_off) == 0
    assert sum(bool(r.get(r.ml+420+4*i)) and r.get(r.ml+q_msg_off+4*i)==msgs[0]
               for i in range(4)) == 1
    for m in msgs[1:]:
        r.call("m9_start", r.x, m)
    assert r.get(r.ml + q_ow_off) == 1

    # 3) 8-second protection expiry & clock-wrap safety on preview_start/shot_recipe (bank A retired while B is live).
    assert r.submit(3, 8, 1) == 1
    assert r.finish()[2:] == (8, 1, 0, 0)
    assert r.get(r.s + 132) == B
    # Clear queued msgs from step 2 so only preview_epoch/preview_start pins A.
    for m in msgs:
        r.put(r.x + 0xE0, 1)
        r.call("m9_call", r.x, m, 0, 0)
        r.put(r.x + 0xE0, 0)
    r.put(r.ml + 0x19C, A | 1)  # shot_recipe pins retired bank A
    # Put preview_epoch == main_epoch and preview_start = 1000.
    epoch = r.get(r.ml + 0x508)
    r.put(r.ml + 0x50C, epoch)
    r.write(r.ml + 0x5D8, struct.pack("<Q", 1000))
    # Clock wrap (now < preview_start): must NOT prematurely reuse.
    r.now = 500
    assert r.call("fn_reusable", r.x, A) == 0
    # Within 8s window: must NOT reuse.
    r.now = 1000 + 7_999_999
    assert r.call("fn_reusable", r.x, A) == 0
    # Past 8s window: expires preview_epoch and allows reuse.
    r.now = 1000 + 8_000_001
    assert r.call("fn_reusable", r.x, A) == 1
    assert r.get(r.ml + 0x50C) != epoch


def test_cfg_fault_injection_consistency(r, stock):
    """Verify T3: FNCFG rollback/undo decoupling & FNPREV clear-failure safety."""
    # 1) FNCFG write failure rolls back RAM shadow_assigned & stock 0x1045 prop.
    props = {0x1045: 0x22}
    def prop_hook(u, addr, _sz, _):
        if addr == 0x1045d964:
            u.reg_write(UC_ARM_REG_R0, props.get(r.reg(0), 0))
        else:
            props[r.reg(0)] = r.reg(1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    r.uc.hook_add(UC_HOOK_CODE, prop_hook, begin=0x1045d964, end=0x1045d964)
    r.uc.hook_add(UC_HOOK_CODE, prop_hook, begin=0x1045d970, end=0x1045d970)
    state = BASE + r.info["fn_strip"]["state"]
    r.fail = "FNCFG.BIN"
    assert r.call("fn_menu", r.ctx, 4, 0) == 1
    assert r.finish()[5] == 3
    assert r.mem(state + 0x30, 1) == b"\0"
    assert props[0x1045] == 0x22

    # 2) Unrelated r->undo == 1 must NOT cause FNCFG write success to report status 3.
    r.fail = None
    r.put(r.ctx + 68, 1)  # r->undo = 1
    assert r.call("fn_menu", r.ctx, 4, 0) == 1
    assert r.finish()[5] == 0
    assert r.mem(state + 0x30, 1) == b"\1"
    r.put(r.ctx + 68, 0)

    # 3) Lock timeout clears assign_request so it cannot leak to the next LUT switch.
    r.put(r.s + 0x28, 1)  # s->locked = 1 -> wait_enter times out
    assert r.call("fn_menu", r.ctx, 4, 0) == 1
    assert r.finish()[5] == 2
    assert r.get(r.ctx + 348) == 0  # assign_request cleared before wait_enter
    r.put(r.s + 0x28, 0)

    # 4) LUTCFG+FXCFG succeed, clearing FNPREV (2nd write) fails, refresh succeeds -> reboot keeps (8,2).
    assert r.submit(1, 1, 3) == 1
    assert r.finish()[2:] == (1, 3, 0, 0)
    fnprev_writes = [0]
    def fail_clear(name):
        if name == "FNPREV.BIN":
            fnprev_writes[0] += 1
            return fnprev_writes[0] == 2
        return False
    r.write_hook = fail_clear
    assert r.submit(2, 8, 2) == 1
    assert r.finish()[2:] == (8, 2, 0, 3)
    r.write_hook = None
    reboot = Recipe(stock, r.files)
    assert reboot.boot()[2:] == (8, 2, 0, 0)

    # 5) Double FNPREV write failure preserves r->previous (slot 8) and r->undo == 1.
    prev_slot_before = r.get(r.ctx + 252 + 8)
    r.write_hook = lambda name: name == "FNPREV.BIN" and fnprev_writes[0] >= 3
    fnprev_writes[0] = 3
    assert r.submit(3, 16, 1) == 1
    assert r.finish()[2:] == (16, 1, 0, 3)
    assert r.get(r.ctx + 68) == 1
    assert r.get(r.ctx + 252 + 8) == prev_slot_before
    r.write_hook = None


def main_message(dev, addr):
    desc = addr+64
    dev.write(addr+12, struct.pack("<III", 0x1021640b, 0x42181801, desc))
    dev.write(desc+2, struct.pack("<HH", 4176, 2784))


def interleave_enqueue(dev, peer, msg, trigger, tag):
    """Preempt at a queue read and run the second CPU's real Thumb producer.

    The emulator contexts have independent stacks. Only the queue ranges are
    exchanged at this scheduling point. Both clocks deliberately read 101.
    """
    main_message(peer, msg)
    seen = []

    def transfer(src, dst):
        for start, end in ((168,224), (388,440)):
            dst.write(dst.ml+start, bytes(src.mem(src.ml+start,end-start)))

    def preempt(*_):
        if seen:
            return
        seen.append(dev.get(dev.ml+392))
        transfer(dev,peer)
        peer.put(peer.ml+388,tag)
        peer.call("m9_start",peer.x,msg)
        transfer(peer,dev)

    addr=dev.ml+trigger
    dev.uc.hook_add(UC_HOOK_MEM_READ,preempt,begin=addr,end=addr+3)
    return seen


@pytest.mark.parametrize("initial", [0, 0xffffffff-1])
def test_busy_drop_reused_pointer_same_tick(r, stock, initial):
    """Re-publish between loading an old ticket and its CAS, including wrap."""
    msg, at = RAM+128, RAM+512
    main_message(r,msg)
    r.put(r.ml+168,initial)
    r.put(r.ml+388,A|1)
    r.call("m9_start",r.x,msg)
    i=initial&3
    seen=interleave_enqueue(r,Recipe(stock,{}),msg,172+4*i,B|2)
    def original(u, *_):
        u.reg_write(UC_ARM_REG_R0,1)
        u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    r.uc.hook_add(UC_HOOK_CODE,original,begin=0x10216206,end=0x10216206)
    r.put(r.x+224,1)
    r.call("m9_call",r.x,msg,0,0)
    r.put(r.x+224,0)
    assert seen==[0] and r.get(r.ml+420+4*i)==(1 if initial else 2)
    assert r.call("fn_take",r.x,msg,at)==B|2 and r.get(at)==101
    assert r.call("fn_take",r.x,msg,at)==0 and r.get(at)==0xffffffff


def test_consumer_payload_cannot_be_overwritten(r,stock):
    """Another producer arrives after retirement, before the timestamp read."""
    msg, at=RAM+128, RAM+512
    for i in range(4):
        main_message(r,msg+i*128)
        r.put(r.ml+388,A|i)
        r.call("m9_start",r.x,msg+i*128)
    seen=interleave_enqueue(r,Recipe(stock,{}),msg+512,192,B|2)
    assert r.call("fn_take",r.x,msg,at)==A
    assert seen==[1] and r.get(at)==101
    assert r.get(r.ml+436)==1 and r.get(r.ml+416)==0 and not r.get(r.ml+392)
    for i in range(1,4):
        assert r.call("fn_take",r.x,msg+i*128,at)==A|i
    assert r.call("fn_take",r.x,msg+512,at)==0


def test_reuse_and_consumer_fail_closed_on_contention(r):
    msg, at=RAM+128, RAM+512
    main_message(r,msg)
    r.put(r.ml+388,A|1)
    r.call("m9_start",r.x,msg)
    r.put(r.ml+388,B)
    r.put(r.ml+392,1)
    assert r.call("fn_reusable",r.x,A)==0 and r.get(r.x+224)==0
    assert r.call("fn_take",r.x,msg,at)==0
    assert r.get(at)==0xffffffff and r.get(r.ml+392)==1
    r.put(r.ml+392,0)
    assert r.call("fn_reusable",r.x,A)==1
    assert r.get(r.ml+436)==1


def test_full_ring_duplicate_replaces_only_its_own_slot(r):
    at=RAM+1024
    msgs=[RAM+128+i*128 for i in range(5)]
    for i,msg in enumerate(msgs):
        main_message(r,msg)
        if i<4:
            r.put(r.ml+388,A|i)
            r.call("m9_start",r.x,msg)
    r.put(r.ml+388,B|1)
    r.call("m9_start",r.x,msgs[2])
    assert r.get(r.ml+416)==0
    assert sum(bool(r.get(r.ml+420+4*i)) for i in range(4))==4
    r.put(r.ml+388,B|3)
    r.call("m9_start",r.x,msgs[4])
    assert r.get(r.ml+416)==1
    # The fifth distinct message displaces only the oldest publication.
    assert r.call("fn_take",r.x,msgs[0],at)==0 and r.get(at)==0xffffffff
    assert [r.call("fn_take",r.x,msg,at) for msg in msgs[1:]]==[A|1,B|1,A|3,B|3]
