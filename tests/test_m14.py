"""Execute relocated M14 Thumb functions and edit sites with synthetic SD/audio."""
import json
import struct
import sys
from pathlib import Path

import pytest
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tools"))
from shutter_samples import wav, demo
from zfc_prism.wlcp import unpack_wlcp, relocate, LINK_BASE
from zfc_prism.loader.shutter_sound import SITES

OUT = ROOT/"outputs/phase4/m14"
BASE, STACK, END = 0x30000000, 0x301ff000, 0x301ff800
A, B = BASE+0x40000, BASE+0x50000
CFG = r"A:\ZFC\SNDCFG.BIN"
WAV = r"A:\ZFC\SHUTTER.WAV"


def words(*values):
    return struct.pack(f"<{len(values)}I", *values)


class Camera:
    def __init__(self, out=OUT, feature="sound", sites=SITES):
        self.uc = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(BASE, 0x200000)
        u.mem_map(0x10000000, 0x800000)
        u.mem_map(0xc1800000, 0xb00000)
        patch = unpack_wlcp((out/"WL.PAT").read_bytes())
        offsets = json.loads((out/"static.json").read_text())[feature]
        self.fn = {k:BASE+v for k,v in offsets.items()}
        self.s = self.fn["state"]
        u.mem_write(BASE, relocate(patch.tail, patch.relocs, BASE-LINK_BASE))
        for e in patch.edits:
            if e.address in sites:
                u.mem_write(e.address, relocate(e.replacement, e.relocs, BASE-LINK_BASE))
        u.mem_write(0xc180ffe4, b"\x04")
        self.files = {WAV:demo(0)}
        self.props = {0x188c:0, 0x46c:1}
        self.queued, self.freed, self.packets = [], [], []
        self.accept = 1
        self.storage = BASE+0xa0004
        self.reads = 0
        for pc in (0x1019890c, 0x103370ae, 0x103370b2, 0x10337224, 0x102c647a,
                   0x102c63fe, 0x1002c20c, 0x1002c1e4, 0x1020da74, 0x1020da86,
                   0x10197ddc, 0x10096d38, 0x1006b540, 0x1006b6fe):
            u.hook_add(UC_HOOK_CODE, self.stub, begin=pc, end=pc)

    def read(self, a, n=1):
        return struct.unpack(f"<{n}I", self.uc.mem_read(a, 4*n))

    def stub(self, u, pc, size, _):
        a,b,c,d = (u.reg_read(R0+i) for i in range(4))
        result = 0
        if pc == 0x1019890c:
            u.mem_write(a, bytes(b))
        elif pc == 0x103370ae:
            self.path = bytes(u.mem_read(b, 48)).split(b"\0")[0].decode()
        elif pc == 0x103370b2:
            self.pos = 0
            u.mem_write(a+8,words(3))
            if b == 0x301 or self.path in self.files:
                result = 0x4370080
        elif pc == 0x10337224:
            self.reads += 1
            chunk = self.files[self.path][self.pos:self.pos+min(510,c)]
            if chunk:
                u.mem_write(b,chunk)
            self.pos += len(chunk)
            u.mem_write(d,words(len(chunk)))
            result = 0x4370080
        elif pc == 0x102c647a:
            self.files[self.path] = bytes(u.mem_read(b,c))
            u.mem_write(d,words(c))
        elif pc == 0x1020da74:
            result = self.storage
            self.storage += a+4
        elif pc == 0x1020da86:
            self.freed.append(a)
        elif pc == 0x10197ddc:
            result = self.props[a]
        elif pc == 0x10096d38:
            assert a == 0x418001e
            rec, free, zero = self.read(b,3)
            assert free == 0x101db79f and not zero
            self.queued.append(self.read(rec,9))
            u.mem_write(0xc21c0368,bytes(u.mem_read(rec,36)))
            result = self.accept
        elif pc in (0x1006b540, 0x1006b6fe):
            self.packets.append(self.read(a,3 if pc==0x1006b540 else 6))
            result = 1
        u.reg_write(R0,result)
        u.reg_write(PC,u.reg_read(LR))

    def call(self, fn, *args):
        u=self.uc
        regs=[0xaff000+i for i in range(8)]
        for i,r in enumerate(regs):
            u.reg_write(R0+4+i,r)
        for i,v in enumerate(args):
            u.reg_write(R0+i,v)
        u.reg_write(SP,STACK)
        u.reg_write(LR,END|1)
        u.emu_start((self.fn[fn] if isinstance(fn,str) else fn)|1,END,count=2000000)
        assert u.reg_read(PC)==END and u.reg_read(SP)==STACK
        assert [u.reg_read(R0+4+i) for i in range(8)]==regs
        return u.reg_read(R0)

    def action(self,row):
        self.call("sound_action",self.s,row)


@pytest.fixture
def cam():
    c=Camera()
    c.call("sound_init",c.s)
    return c


def test_pcm_limits_and_saturation(cam):
    data = [-32768,-327,0,31,32767]
    raw = wav(data)
    cam.uc.mem_write(A,raw)
    for gain in range(1,9):
        assert cam.call("sound_convert",A,len(raw),B,gain)==120
        expected=[max(-32768,min(32767,v*gain//4)) for v in data for _ in range(12)]
        assert cam.uc.mem_read(B,120)==struct.pack("<60h",*expected)
    for off in range(0,44,4):
        cam.uc.mem_write(A+off,bytes([raw[off]^1]))
        assert not cam.call("sound_convert",A,len(raw),B,4)
        cam.uc.mem_write(A+off,raw[off:off+1])
    for n in (0,44,45,53,17326):
        assert not cam.call("sound_convert",A,n,B,4)
    cam.uc.mem_write(A,wav([303]*8640))
    assert cam.call("sound_convert",A,17324,B,4)==207360


def test_config_slots_reload_fallback(cam):
    c=cam
    assert c.read(c.s,4)==(0,4,0,0)
    c.action(0)
    assert c.read(c.s,4)==(1,4,0,0)
    c.action(0)
    assert c.read(c.s+12)==((len(demo(0))-44)*12,)
    c.action(1)
    assert c.read(c.s,2)==(2,5)
    restored=Camera()
    restored.files.update(c.files)
    restored.call("sound_init",restored.s)
    assert restored.read(restored.s,4)==c.read(c.s,4)
    for i in range(1,5):
        path=fr"A:\ZFC\SHUTTER\{i}.WAV"
        c.action(0)
        assert c.read(c.s+12)==(0,)
        c.files[path]=demo(i)
        c.action(3)
        assert c.read(c.s+12)==((len(demo(i))-44)*12,)
        c.files[path]=b"broken"
        c.action(3)
        assert c.read(c.s+12)==(0,)
    c.action(0)
    assert c.read(c.s)==(0,)
    restored.files[CFG]=c.files[CFG][:-1]+b"\x01"
    restored.call("sound_init",restored.s)
    assert restored.read(restored.s,2)==(0,4)


def test_trigger_queue_pcm_and_stock(cam):
    c=cam
    assert c.call("sound_trigger",c.s)==0
    c.action(0)
    c.action(0)
    for mode,silent in ((1,1),(0,1)):
        c.props.update({0x188c:mode,0x46c:silent})
        assert c.call("sound_trigger",c.s)==silent*(1-mode)
    assert c.queued==[(1,31,0,0,0,0,1,18,c.fn["callback"]|1)]
    assert not c.call("sound_trigger",c.s)
    c.action(1)
    assert c.read(c.s+4)==(4,)
    n,src=c.read(c.s+12,2)
    assert not src%64
    assert c.call(0x1006be2a,7)==1 and c.call(0x1006bddc,7)==1
    assert c.packets==[(0x01010502,n,0),(src+17344,n,1,0,0,0)]
    c.uc.mem_write(0xc21c0388,words(0))
    assert c.call("sound_route",c.s,7,1)==2
    c.uc.mem_write(A,words(18,0))
    c.call("callback",0x4180022,A)
    assert c.read(c.s+8)==(1,)
    c.call("callback",0x4180023,A)
    assert c.read(c.s+8)==(0,)
    c.action(0)
    c.accept=0
    c.action(2)
    assert len(c.freed)==2 and c.read(c.s+8,2)==(0,0)
    c.accept=1
    c.action(2)
    assert c.call("sound_route",c.s,7,0)==2


def test_shot_notification_preserves_event_and_result(cam):
    c=cam
    c.action(0)
    c.action(0)
    events=[]
    def stub(u, pc, size, unused):
        events.append((u.reg_read(R0),u.reg_read(R0+1)))
        u.reg_write(R0, 0x12345678)
        u.reg_write(PC,u.reg_read(LR))
    u=c.uc
    u.hook_add(UC_HOOK_CODE,stub,begin=B,end=B)
    u.reg_write(SP,STACK)
    u.reg_write(R0+2,B|1)
    u.emu_start(0x100725cb,0x10072526,count=10000)
    assert u.reg_read(PC)==0x10072526 and u.reg_read(SP)==STACK
    assert events==[(0x4190004,STACK)] and u.reg_read(R0)==0x12345678
    assert len(c.queued)==1

def test_efcs_saved_slot2_and_silent(cam):
    c=cam
    c.files[CFG]=words(0x31444e53,4,4,0xcebfb128)
    c.files[r"A:\ZFC\SHUTTER\2.WAV"]=wav([1600,-300]*4160)
    c.call("sound_init",c.s)
    assert c.read(c.s,4)==(4,4,0,199680)
    reads=c.reads
    for mode,silent in ((0,0),(0,1),(1,0),(1,1)):
        c.props.update({0x188c:mode,0x46c:silent})
        assert c.call("sound_trigger",c.s)==1-mode
        if not mode:
            assert c.call("sound_trigger",c.s)==0
            c.uc.mem_write(A,words(18,0))
            c.call("callback",0x4180023,A)
    assert len(c.queued)==2 and c.reads==reads
    c.props.update({0x188c:0,0x46c:0})
    c.action(0)  # missing WAV, natural mechanical shutter only
    assert not c.call("sound_trigger",c.s)
    assert c.read(c.s+80)==(2,)
