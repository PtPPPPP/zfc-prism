# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Replay installed Thumb stubs, native pool manager and mode-0 segment readers."""
import io
import json

import pytest
from PIL import Image
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn import arm_const as a

from build_m17 import FIRMWARE, OUT
from m17_sim import CAP, CALLBACK46, EPOCH, MEDIA, POOL, SLOT, TABLE, UNIT, request, words
from zfc_prism.loader.precapture import ENTER, INPUT, KEYS, LEAVE, OSD, SAVE
from zfc_prism.wlcp import LINK_BASE, relocate, unpack_wlcp

BASE, SP, END, NOTIFY = 0xc3000000, 0xc3fff000, 0x10001000, 0x10001010
R, SDK_OK = 0xc3200000, 0x04370080
ROM = FIRMWARE.read_bytes()


class Machine:
    def __init__(self, full=False):
        out = OUT / "with-full" if full else OUT
        self.info = json.loads((out/"static.json").read_text())
        patch = unpack_wlcp((out/"WL.PAT").read_bytes())
        self.fn = {k: BASE + v for k, v in self.info["offsets"].items()}
        self.q = self.fn["state"]
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(0x10000000, 0x2300000)
        u.mem_write(0x10020000, ROM)
        u.mem_map(0xc1800000, 0x2800000)
        u.mem_map(0xd4e00000, 80*UNIT)
        u.mem_write(BASE, relocate(patch.tail, patch.relocs, BASE-LINK_BASE))
        for e in patch.edits:
            if e.address in (ENTER, INPUT, KEYS, LEAVE, SAVE, OSD, 0x101b806e):
                u.mem_write(e.address, relocate(e.replacement, e.relocs, BASE-LINK_BASE))
        self.services = {0x101988de: 1, 0x101988e4: 1, 0x1020da74: 0xc2a00000,
                         0x1002c20c: 0, 0x1002c1e4: 0, 0x102c63d4: 0xffffffff,
                         0x103622c6: SDK_OK, 0x10198112: 1, 0x102b4dc4: 0,
                         0x10459c4c: 0, 0x10362356: 0, 0x10459fb0: SDK_OK,
                         0x102ae7cc: 0, 0x102b07f4: 0, 0x10459e20: 1,
                         0x10459ed4: SDK_OK, 0x10459fd0: SDK_OK, 0x102b4d24: 0,
                         0x1045d964: 0, 0x101d6708: 0, NOTIFY: 0, 0x10323e50: 0,
                         0x10323dd4: 0, 0x1032a6e8: 0, 0x1044c1dc: 0}
        self.calls, self.cleans, self.files, self.chunks, self.meta = [], [], {}, [], []
        self.short = False
        self.ms = 500
        for addr in self.services:
            u.hook_add(UC_HOOK_CODE, self.service, begin=addr, end=addr)
        self.put(SLOT-12, NOTIFY|1)

    def put(self, addr, *values):
        self.u.mem_write(addr, words(*values))

    def get(self, addr):
        return int.from_bytes(self.u.mem_read(addr, 4), "little")

    def service(self, u, addr, size, _):
        self.calls.append(addr)
        x,y,n,out = (u.reg_read(a.UC_ARM_REG_R0+i) for i in range(4))
        assert u.reg_read(a.UC_ARM_REG_SP)%8 == 0, hex(addr)
        if addr == 0x101d6708:
            self.put(x, self.ms*1000, 0)
        elif addr == 0x1019816a:
            u.mem_write(y,bytes(n))
        elif addr == 0x1020a766:
            assert bytes(u.mem_read(x,20)) == words(0,0,1,0,56)
        elif addr == 0x101875d2:
            self.services[addr] = ATTRS.get(x,0)
        elif addr == 0x10459e20:
            self.files[x] = self.buf = bytearray()
        elif addr in (0x102b07f4, 0x102b4d24):
            rec = y if addr == 0x102b07f4 else n
            ident = self.get(rec)
            info = self.get(rec + 8)
            self.meta.append((
                addr,
                ident,
                bytes(u.mem_read(info + 0x261c, 12)),
                u.mem_read(info + 0x2650, 1)[0],
                u.mem_read(info + 0x33c, 1)[0],
            ))
        elif addr == 0x10459fd0:
            assert 0 < n <= 1<<20
            self.chunks.append(n)
            self.buf.extend(u.mem_read(y,n))
            self.put(out,n-int(self.short))
        elif addr == 0x1045d964:
            assert x == 0x403
        elif addr == NOTIFY:
            assert x in (0x041a0030, 0x041a0031)
        elif addr == 0x1002c1e4:
            self.cleans.append((x, y))
        u.reg_write(a.UC_ARM_REG_R0, self.services[addr])
        u.reg_write(a.UC_ARM_REG_PC, u.reg_read(a.UC_ARM_REG_LR))

    def run(self, entry, *args, end=END, regs=None, replay=None):
        u = self.u
        if isinstance(entry, str):
            entry = self.fn["pc_"+entry]
            args = (self.q,*args)
        values = {i:0x77770000+i for i in range(4,12)}
        values.update(regs or {})
        for i, v in {**values, **dict(enumerate(args))}.items():
            u.reg_write(a.UC_ARM_REG_R0+i, v)
        u.reg_write(a.UC_ARM_REG_SP, SP)
        u.reg_write(a.UC_ARM_REG_LR, END|1)
        u.emu_start(entry|1, end, count=2000000)
        assert u.reg_read(a.UC_ARM_REG_PC)==end, hex(u.reg_read(a.UC_ARM_REG_PC))
        assert u.reg_read(a.UC_ARM_REG_SP)==SP
        # ENTER and KEYS intentionally reconstruct displaced r5 and r6.
        values.update(replay or {})
        for i,v in values.items():
            assert u.reg_read(a.UC_ARM_REG_R0+i)==v, (hex(entry),i)
        return u.reg_read(a.UC_ARM_REG_R0)

    def pool(self, mode):
        self.run(self.fn["boot"])
        self.put(self.q,mode)
        desc = self.get(self.get(0x1013fe08)+16*4)
        self.put(TABLE,self.get(desc+16))
        assert self.run(0x100cc07e,desc,16)==1
        assert self.get(POOL)==0xd4e00000 and self.free()==80

    def free(self):
        return self.run(0x100cc318,16,UNIT)

    def begin(self, mode=2):
        self.pool(mode)
        assert self.run("begin",EPOCH,100,MEDIA)==0
        assert self.free()==(60 if mode==3 else 68)

    def frame(self, i, large=False):
        r=R+i*0x200000
        payload=request(self.u.mem_write,r,i,large)
        assert self.run("track",r+0x8400)==0
        return payload

    def save(self, r, own):
        self.run(ENTER,end=ENTER+10,regs={4:r},replay={5:SLOT-32})
        self.put(SLOT,r)
        start=len(self.calls)
        self.run(SAVE,end=SAVE+(12 if own else 8),regs={4:r,5:r+0x80,7:0})
        assert not self.calls[start:]
        self.put(SLOT,0)
        self.put(r+0x7c,0)
        self.put(r+0x4800+0x324,0)
        self.run(LEAVE,end=LEAVE+10,regs={4:r,5:SLOT-32})

    def seal(self,n,full=True):
        assert self.run("edge",EPOCH,500,int(full))==0
        assert self.run("edge",EPOCH,501,int(not full))==1
        return self.run("end",EPOCH,n,502)

    def drain(self,n):
        for i in range(n):
            assert self.run("step",EPOCH,503+i,MEDIA)==0
        assert self.run("step",EPOCH,600,MEDIA)==6 and self.free()==80


@pytest.fixture
def m():
    return Machine()


def test_pool_and_fragmentation(m):
    m.begin(3)
    assert m.seal(0,False)==0
    m.drain(0)
    # Leave 1 + 44 units. First lease fits, the next must unwind it.
    first=m.run(0x100cc1ee,R,16,UNIT)
    middle=m.run(0x100cc1ee,R+8,16,35*UNIT)
    assert m.run(0x100cc264,first,16)==1
    assert m.run("begin",EPOCH+1,100,MEDIA)==7
    assert m.free()==45
    assert m.run(0x100cc264,middle,16)==1 and m.free()==80


def test_order_and_bytes(m):
    m.begin()
    photos={i:m.frame(i,i==4) for i in range(1,6)}
    for i in (4,2,5,1,3):
        m.save(R+i*0x200000,True)
    assert m.seal(5)==0
    m.drain(5)
    assert list(m.files)==[96,128,160] and max(m.chunks)==1<<20
    for ident,b in m.files.items():
        assert b==photos[ident>>5]
        Image.open(io.BytesIO(b)).load()
    expected_meta = [
        (addr, ident, f"20261226{ident>>5:04d}".encode("ascii"), 0x10 + ((ident >> 5) & 7), 2)
        for ident in (96, 128, 160)
        for addr in (0x102b07f4, 0x102b4d24)
    ]
    assert m.meta == expected_meta


def test_bad_frames_keep_ring(m):
    m.begin()
    for i in range(1,7):
        m.frame(i)
        r=R+i*0x200000
        if i==4:
            m.put(r+0xc8,0x2000000)
        if i==5:
            m.put(r+0x9000,0)
        if i==6:
            m.put(r+0x8100,POOL)
        m.save(r,True)
    assert m.seal(6)==0
    m.drain(6)
    assert list(m.files)==[32,64,96]


@pytest.mark.parametrize("failure",["cancel","short","close","media","timeout","count"])
def test_terminal(m,failure):
    m.begin()
    m.frame(1)
    if failure!="timeout":
        m.save(R+0x200000,True)
    result=m.seal(2 if failure=="count" else 1,failure!="cancel")
    if failure=="cancel":
        m.drain(1)
        assert not m.files
        return
    m.short=failure=="short"
    if failure=="close":
        m.services[0x102b4d24]=3
    if failure!="count":
        result=m.run("step",EPOCH,21000 if failure=="timeout" else 503,MEDIA+(failure=="media"))
    assert result in (2,4,5) and m.get(m.q+132)==4
    assert m.run("begin",EPOCH+1,700,MEDIA)==1 and m.free()==68


@pytest.mark.parametrize("kind",["measure","unknown","raw","dual","P","changed","raw_e7","flag_25b2","fmt_220"])
def test_stock(m,kind):
    if kind=="measure":
        m.put(m.q,1)
    else:
        m.begin()
    request(m.u.mem_write,R,1)
    if kind=="raw":
        m.put(R+0xb0,33)
        m.put(R+0x8410,33)
    if kind=="dual":
        m.put(R+0x7c,2)
    if kind=="P":
        m.put(R+4,1)
    if kind=="raw_e7":
        m.u.mem_write(R+0x5000+0xe7,b"\x01")
    if kind=="flag_25b2":
        m.u.mem_write(R+0x5000+0x25b2,b"\x01")
    if kind=="fmt_220":
        m.u.mem_write(R+0x5000+0x220,b"\x02")
    if kind=="changed":
        assert m.run("track",R+0x8400)==0
        m.put(R+0x4800+0x324,0)
    if kind in ("dual","raw","P","raw_e7","flag_25b2","fmt_220"):
        assert m.run("track",R+0x8400)==2
    m.save(R,False)
    assert m.get(m.q+8)==int(kind=="measure")


def test_lost_lease_falls_through_before_eviction(m):
    m.begin()
    for i in range(1, 5):
        m.frame(i)
        if i < 4:
            m.save(R+i*0x200000, True)
    lease = m.get(m.q+224)
    m.put(lease, 0)
    m.save(R+4*0x200000, False)  # actually resume at the native SAVE BL
    assert m.get(m.q+132) == 4 and m.get(m.q+188) == 4
    assert m.get(m.q+168) == 3 and m.get(m.q+172) == 0
    assert m.get(m.q+304+32) == 1  # previous owner still recorded
    assert m.run("step", EPOCH, 500, MEDIA) == 4 and m.free() == 68


def test_icon_bar_clear(m):
    fb = 0xc3800000
    fb_hw = 0x35a5f200
    dim = R
    m.put(dim, 720 | (480 << 16))
    m.put(0xc1823da0, 1)
    m.u.mem_write(0xc1825b01, b"\x00")
    m.u.mem_map(0x20144000, 0x2000)
    m.u.mem_map(fb_hw & ~0xfff, (720 * 480 * 4 + 0x2000 + 0xfff) & ~0xfff)
    m.put(0x20145200, 1)
    cur_fb = [fb]
    cleans = m.cleans
    cleans.clear()
    def fb_hook(u, addr, size, _):
        m.calls.append(addr)
        u.reg_write(a.UC_ARM_REG_R0, cur_fb[0])
        u.reg_write(a.UC_ARM_REG_PC, u.reg_read(a.UC_ARM_REG_LR))
    for addr, val in ((0x1044b652, dim), (0x1044ddf2, 0)):
        m.services[addr] = val
        m.u.hook_add(UC_HOOK_CODE, m.service, begin=addr, end=addr)
    m.u.hook_add(UC_HOOK_CODE, fb_hook, begin=0x1021553e, end=0x1021553e)
    def px(base, x, y):
        return m.get(base + ((42 + y) * 720 + 44 + x) * 4)
    # Pre 5 (5 bars: x=3..17) on RAM FB -> localized 12-row clean, zero 0x1044ddf2.
    m.put(m.q, 3)
    m.put(m.q + 24, 5)
    m.run("icon")
    assert px(fb, 0, 0) == 0xffe0e0e0 and px(fb, 15, 5) == 0xffe0e0e0
    assert 0x1044ddf2 not in m.calls
    assert cleans == [(fb + 42 * 720 * 4, 12 * 720 * 4)]
    assert cleans[0][1] < 40960
    # Unchanged steady-state repeat call -> zero cleans.
    cleans.clear()
    m.run("icon")
    assert cleans == []
    # Switch to real-HW cached LCD FB alias 0x35a5f200 -> accepted and cleaned locally.
    cur_fb[0] = fb_hw
    m.run("icon")
    assert px(fb_hw, 0, 0) == 0xffe0e0e0 and px(fb_hw, 15, 5) == 0xffe0e0e0
    assert cleans == [(fb_hw + 42 * 720 * 4, 12 * 720 * 4)]
    cleans.clear()
    m.run("icon")
    assert cleans == []
    # Switch back to first FB with Pre 3 (3 bars: x=3..11; x=12..17 must clear to 0).
    cur_fb[0] = fb
    m.put(m.q, 2)
    m.run("icon")
    assert px(fb, 0, 0) == 0xffe0e0e0 and px(fb, 10, 5) == 0xffe0e0e0
    assert all(px(fb, x, 5) == 0 for x in range(12, 18))
    assert cleans == [(fb + 42 * 720 * 4, 12 * 720 * 4)]
    # Switch to Off: clear both double-buffered FBs without calling 0x1044ddf2.
    m.put(m.q, 0)
    cleans.clear()
    m.run("icon")
    assert all(px(fb, x, y) == 0 for y in range(12) for x in range(20))
    assert cleans == [(fb + 42 * 720 * 4, 12 * 720 * 4)]
    cur_fb[0] = fb_hw
    cleans.clear()
    m.run("icon")
    assert all(px(fb_hw, x, y) == 0 for y in range(12) for x in range(20))
    assert cleans == [(fb_hw + 42 * 720 * 4, 12 * 720 * 4)]
    # Repeat Off call -> zero cleans.
    cleans.clear()
    m.run("icon")
    assert cleans == []
    assert 0x1044ddf2 not in m.calls


def test_pc_icon_visible_over_aspect_mask(m):
    fb = 0xc3800000
    dim = R
    shade = 0xb8000000
    m.put(dim, 720 | (480 << 16))
    m.put(0xc1823da0, 1)
    m.u.mem_write(0xc1825b01, b"\x00")
    m.u.mem_map(0x20144000, 0x2000)
    m.put(0x20145200, 1)
    m.u.mem_write(fb, shade.to_bytes(4, "little") * (720 * 480))
    cleans = m.cleans
    cleans.clear()
    def fb_hook(u, addr, size, _):
        m.calls.append(addr)
        u.reg_write(a.UC_ARM_REG_R0, fb)
        u.reg_write(a.UC_ARM_REG_PC, u.reg_read(a.UC_ARM_REG_LR))
    for addr, val in ((0x1044b652, dim), (0x1044ddf2, 0)):
        m.services[addr] = val
        m.u.hook_add(UC_HOOK_CODE, m.service, begin=addr, end=addr)
    m.u.hook_add(UC_HOOK_CODE, fb_hook, begin=0x1021553e, end=0x1021553e)
    px = lambda buf, x, y: m.get(buf + ((42 + y) * 720 + 44 + x) * 4)
    m.put(m.q, 2)  # Pre 3 (3 bars)
    m.run("icon")
    assert px(fb, 0, 0) == 0xffe0e0e0 and px(fb, 10, 5) == 0xffe0e0e0
    assert px(fb, 1, 1) == shade  # interior background untouched
    assert cleans == [(fb + 42 * 720 * 4, 12 * 720 * 4)]
    assert 0x1044ddf2 not in m.calls
    # Clear icon -> restores drawn pixels to 0 while keeping surrounding mask shade.
    m.put(m.q, 0)
    cleans.clear()
    m.run("icon")
    assert px(fb, 0, 0) == 0 and px(fb, 10, 5) == 0
    assert px(fb, 1, 1) == shade
    assert cleans == [(fb + 42 * 720 * 4, 12 * 720 * 4)]
    assert 0x1044ddf2 not in m.calls


def test_hot_path_fast_exits(m):
    # mode=1 (Measure): KEYS updates sw0 only when changed and never calls clock/pending.
    m.put(m.q, 1)
    m.put(m.q + 16, 0x1234)
    m.calls.clear()
    m.run("keys", 0x1234, 0)
    assert m.get(m.q + 16) == 0x1234
    assert 0x101d6708 not in m.calls
    assert m.get(m.q + 44) == 0
    m.run("keys", 0x80000000, 0x1234)
    assert m.get(m.q + 16) == 0x80000000
    assert 0x101d6708 not in m.calls
    # mode=1: enter increments measured and returns; intercept/leave return 0 immediately.
    m.put(m.q, 1)
    m.run("enter", R)
    assert m.run("intercept", R, 0, R + 0xb0) == 0
    assert m.run("leave", R) == 0
    assert 0x100cc318 not in m.calls
    # mode=0 (Off): KEYS/enter/intercept/leave are pure no-ops.
    m.put(m.q, 0)
    m.put(m.q + 16, 0)
    m.calls.clear()
    m.run("keys", 0x80000000, 0)
    assert m.get(m.q + 16) == 0
    m.run("enter", R)
    assert m.run("intercept", R, 0, R + 0xb0) == 0
    assert m.run("leave", R) == 0
    assert not m.calls


def test_sw_listener_osd(m):
    m.put(m.q,1)
    m.put(R,0x80000000)
    m.run(KEYS,end=KEYS+8,regs={4:R,5:R+4},replay={6:R-0x18c})
    assert m.get(m.q+16)==0x80000000
    m.run(INPUT,0,0)
    m.put(m.q,0)
    m.run(OSD)


SOURCE = R+0x10000
ATTRS = {0x1900: 1, 0x181a: 3}
SDK_SERVICES = {0x101f3202:0,0x1019816a:0,0x101875d2:0,0x1006596e:0,
                0x100629b0:0,0x100639de:0,0x10062c94:1,0x1020a61e:0,
                0x10209a4e:0,0x1020a664:0,0x1020a876:0,0x1020a766:56,
                0x1020a8f6:0,0x10198b38:0,0x1018731a:0,0x1018720e:1,
                0x101951e0:0,0x1022d230:0,0x10360c62:0}

def press(m,keys):
    bank = SOURCE+64
    m.put(bank,keys,m.get(m.q+16))
    m.run(KEYS,end=KEYS+8,regs={4:bank,5:bank+4},replay={6:bank-0x18c})


def arm(m,mode):
    # Run the real SDK copy, callback vector, stop request and count listener.
    # Model attribute services, RTOS signals, capacity and sensor submission.
    m.services.update(SDK_SERVICES)
    for addr in SDK_SERVICES:
        m.u.hook_add(UC_HOOK_CODE,m.service,begin=addr,end=addr)
    m.pool(mode)
    m.ms=100
    m.put(SOURCE,MEDIA,1,0,0,0)
    press(m,0x80000000)
    assert m.run("poll",SOURCE)==9
    assert m.get(CALLBACK46)==m.fn["complete"]|1
    assert m.get(CAP+8)&255==2 and 0x1020a8f6 in m.calls


def expose(m,i):
    m.ms+=60
    r=R+0x20000*i
    jpeg=request(m.u.mem_write,r,i)
    # Producer publishes only the epoch-local sequence, owner and DCF ID.
    m.put(SOURCE+8,i,r+0x4800,i<<5)
    m.put(SOURCE+32,1)
    m.run(INPUT,0x04100078,SOURCE+32)
    assert m.get(CAP+0x40)==i and m.get(m.q+160)==i
    return jpeg


@pytest.mark.parametrize("mode,limit",[(2,3),(3,5)])
def test_automatic_burst(m,mode,limit):
    arm(m,mode)
    assert m.free()==80-4*limit
    photos={i:expose(m,i) for i in range(1,7)}
    m.ms+=10
    press(m,0xc0000000)
    expose(m,7)
    # A native post-trigger frame and five delayed file completions.
    m.save(R+0x20000*7,False)
    m.save(R+0x20000*4,True)
    press(m,0)
    assert m.run("poll",SOURCE)==3
    assert m.get(CAP+8)&255==3
    m.run(INPUT,0x04100079,0)
    assert not m.get(CALLBACK46) and not m.get(CAP+0x40)
    assert m.run("poll",SOURCE)==0
    assert m.run("poll",SOURCE)==1  # wait for all native LEAVE acknowledgements
    for i in (2,5,1,6,3):
        m.save(R+0x20000*i,True)
    for _ in range(7):
        assert m.run("poll",SOURCE)==0
    assert m.run("poll",SOURCE)==6 and m.free()==80
    kept=range(7-limit,7)
    assert list(m.files)==[i<<5 for i in kept]
    assert all(m.files[i<<5]==photos[i] for i in kept)


def test_unowned_count_locks_and_forwards(m):
    arm(m,2)
    m.put(CALLBACK46+4,NOTIFY|1)
    m.put(SOURCE+32,1)
    m.run(INPUT,0x04100078,SOURCE+32)
    assert m.get(m.q+132)==4 and m.get(m.q+160)==0
    request(m.u.mem_write,R,1)
    m.save(R,False)
    assert m.free()==68
