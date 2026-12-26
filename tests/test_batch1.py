"""Exercise relocated edits from the exact Batch 1 card image."""
import json
import struct
from hashlib import sha256
from pathlib import Path

import pytest
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_CPSR)

from zfc_prism.loader import capture_options as cap, capture_native as native
from zfc_prism.platform.fonts import missing_hans_glyphs
from zfc_prism.wlcp import LINK_BASE, unpack_wlcp, relocate

ROOT = Path(__file__).resolve().parents[1]
import os
OUT = ROOT / "outputs/phase4" / os.environ.get("ZFC_BATCH_PROFILE", "batch1")


@pytest.fixture(scope="module", autouse=True)
def built_image():
    if not all((OUT / name).exists() for name in ("WL.PAT", "static.json")):
        import sys
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            if OUT.name == "fn-lut":
                from build_fn_lut import build
            else:
                from build_batch1 import build
            build()
        finally:
            sys.path.pop(0)


def test_batch_integrity():
    blob = (OUT / "WL.PAT").read_bytes()
    info = json.loads((OUT / "static.json").read_text())
    patch = unpack_wlcp(blob)
    assert sha256(blob).hexdigest() == info["sha256"]
    assert not missing_hans_glyphs("".join(zh for _, zh in cap.LABELS))
    assert {e.address:e.expected.hex() for e in patch.edits if e.address in cap.SITES} == cap.SITES
    assert cap.SLOW_MS * 5 < 1798001


BASE, RAM, SP, STOP = 0x31230000, 0x41000000, 0x4101F000, 0x4101FF00


@pytest.fixture(scope="module")
def firmware():
    return (ROOT.parent/"zfc-qemu/.local/firmware/eg1985_018100.bi").read_bytes()


class Camera:
    def __init__(self, fw, out=OUT):
        self.uc = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.mem, self.write = u.mem_read, u.mem_write
        self.info = json.loads((out/"static.json").read_text())
        patch = unpack_wlcp((out/"WL.PAT").read_bytes())
        for base, length in ((BASE,0x100000), (RAM,0x20000), (0x10020000,0x740000),
                             (0x116DB000,0x1000), (0xC1800000,0x30000),
                             (0xC1D41000,0x2000), (0xC29B7000,0x1000), (0x20140000,0x8000)):
            u.mem_map(base, length)
            if base < 0x20000000:
                u.mem_write(base,fw[base-0x10020000:base-0x10020000+length])
        self.write(BASE, relocate(patch.tail,patch.relocs,BASE-LINK_BASE))
        for e in patch.edits:
            if e.address in cap.SITES:
                self.write(e.address,relocate(e.replacement,e.relocs,BASE-LINK_BASE))
        self.state = BASE + self.info["capture"]["state"]

    def choice(self, row, value):
        self.write(self.state+row,bytes([value]))

    def put(self, addr, value):
        self.write(addr,struct.pack("<I",value))

    def get(self, addr):
        return int.from_bytes(self.mem(addr,4),"little")

    def reg(self, n):
        return self.uc.reg_read(UC_ARM_REG_R0+n)

    def run(self, site, regs=None, stop=STOP, frame=0, count=10000):
        u = self.uc
        values = {i:0x12340000+i for i in range(13)}
        values.update(regs or {})
        for i,v in values.items():
            u.reg_write(UC_ARM_REG_R0+i,v)
        u.reg_write(UC_ARM_REG_SP, SP)
        u.reg_write(UC_ARM_REG_LR, STOP|1)
        u.emu_start(site|1,stop,count=count)
        assert u.reg_read(UC_ARM_REG_PC)==stop
        assert u.reg_read(UC_ARM_REG_SP)==SP-frame
        if not frame:
            assert [self.reg(i) for i in range(4,12)] == [values[i] for i in range(4,12)]
        return self.reg(0)


@pytest.fixture
def cam(firmware):
    return Camera(firmware)


def test_all_native_movie_modes(cam):
    dst=RAM+0x100
    modes=[(0,i) for i in (2,3,4)]+[(1,i) for i in range(10)]
    for profile in (0,1,2,255):
        cam.choice(0,profile)
        for i,(fmt,fps) in enumerate(modes):
            for quality in (0,1):
                row=i*2+quality+(4 if i>=10 else 0)
                cam.write(RAM,bytes([fmt,fps,quality]))
                cam.run(0x103544c4,{0:RAM,1:dst})
                record=cam.mem(cap.MODE_TABLE+row*28,28)
                if profile in (1,2) and not quality and i<8:
                    rates=(((168,140),(84,70),(48,40)),((200,168),(108,90),(72,60)))
                    pair=rates[profile-1][0 if i<3 else 1 if i<5 else 2]
                    record[20:]=struct.pack("<II",*(v*1000000 for v in pair))
                assert cam.mem(dst,28)==record,(profile,i,row,quality)


def test_slow_motion_and_special_mode(cam):
    media=RAM+128
    cam.write(RAM+4,bytes([1,5]))
    for enabled in (0,1):
        cam.choice(1,enabled)
        for slow, special in ((1,0),(0,0),(0,1),(1,1)):
            cam.put(RAM+8,slow)
            cam.put(RAM+16,special)
            limit=cam.run(0x102a03fe,{0:0,1:RAM})
            extended=enabled and slow and not special
            assert limit==(300000 if extended else 180000 if slow or special else 1799000)
            for exfat in (0,1):
                cam.write(media+0x1c,bytes([exfat]))
                cam.run(0x102a02a2,{0:0,1:RAM,2:media,3:RAM+64})
                assert cam.get(RAM+64)==(1 if exfat or special or (slow and not enabled) else 8)
                cam.put(RAM+0x104,RAM)
                cam.put(RAM+0x108,media)
                cam.put(SP+0x54,0)
                cam.run(0x1029f55e,{4:RAM+0x100,6:1},0x1029f57c)
                assert cam.get(SP+0x54)==int(exfat and not special and (not slow or enabled))


def test_mux_latches_at_start(cam):
    ctx=RAM+0x1000
    cam.put(native.ORIENTATION_ROOT+12,1)
    cam.put(RAM+12,50000)
    for enabled,pose in ((0,1),(1,0),(1,1),(1,2),(1,3),(1,4)):
        cam.choice(2,enabled)
        cam.write(0xc1d41fa8,bytes([pose]))
        assert cam.run(native.CONFIGURE,{0:ctx,1:RAM})==0
        expected=native.POSE_MATRICES[pose if enabled and pose<4 else 0]
        assert cam.mem(ctx+0x109,36)==expected
        cam.write(0xc1d41fa8,b"\x03")
        cam.run(native.VIDEO_MATRIX_COPY,{4:ctx,2:36},native.VIDEO_COPY_RESUME)
        assert cam.mem(SP+44,36)==expected
        assert cam.mem(native.MATRIX_ADDRESS,36)==native.EXPECTED_MATRIX
    assert cam.run(native.CONFIGURE,{0:0,1:RAM})==3
    assert cam.run(native.CONFIGURE,{0:ctx,1:0})==3
    cam.run(native.VIDEO_MATRIX_COPY,{4:0,2:36},native.VIDEO_COPY_RESUME)
    assert cam.mem(SP+44,36)==native.EXPECTED_MATRIX


def test_nef_pipeline(cam):
    cam.put(RAM+0x3a4,RAM)
    cam.write(RAM+3,b"\x01\x77")
    cam.write(RAM+0x251,b"\x66\x01")
    cam.put(SP+4,0x777)
    for choice,expected in ((0,1),(1,2),(2,0),(3,1)):
        cam.choice(3,choice)
        args={0:RAM,1:RAM,4:RAM,5:RAM,6:RAM,10:RAM}
        cam.run(0x101e510c,args,0x101e5114)
        assert cam.reg(1)==0x77 and cam.mem(RAM+0x25a,1)[0]==expected
        for site,end,r0 in [(0x101523ce,0x101523da,RAM),(0x1015e672,0x1015e67c,0x777)]:
            cam.write(RAM+0x224,b"\xff")
            assert cam.run(site,args,end)==r0
            assert cam.mem(RAM+0x224,1)[0]==expected
        assert cam.run(0x10152736,args,0x10152742)==0x66
        assert cam.mem(RAM+0x24,1)[0]==expected
        cam.write(RAM+0x224,b"\x01")
        cam.run(0x1014240e,args,0x10142418,frame=0x180)
        assert cam.mem(RAM+0x224,1)[0]==expected
        assert cam.reg(4)==cam.reg(6)==RAM and cam.reg(5)==0
        assert [cam.get(SP-16+i*4) for i in range(4)]==[RAM,RAM,RAM,STOP|1]


def test_af_lookup_and_displaced_flags(cam):
    for enabled in (0,1):
        cam.choice(6,enabled)
        for row in range(29):
            for col in range(11):
                cam.run(0x1039cd32,{0:RAM,2:row,12:col},0x1039cd4c)
                assert bool(cam.uc.reg_read(UC_ARM_REG_CPSR)&(1<<30))==(col==5)
                word=cam.mem(cap.af.TABLE+row*22+col*2,2)
                if enabled:
                    for r,c,_,after in cap.af.EDITS:
                        if (row,col)==(r,c):
                            word=struct.pack("<H",after)
                assert cam.mem(RAM+10,2)==word


def test_mtp_lifetime(cam):
    seen=[]
    body=native.BUILDER+8
    # Only mock the FS services and the original builder body after its prologue.
    cam.write(body,bytes.fromhex("bde8f09f"))  # pop.w {r4-r12,pc}
    def service(u,pc,size,data):
        seen.append(pc)
        if pc==body:
            assert (cam.reg(0),cam.reg(1),cam.reg(2))==(handle,123,456)
            u.reg_write(UC_ARM_REG_R0,99)
            return
        if pc==native.RELEASE_RECORD:
            assert cam.reg(0)==record
        u.reg_write(UC_ARM_REG_R0,record if pc==native.ACQUIRE_RECORD else 42)
        u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    for target in (body,native.HANDLE_TO_FILE,native.ACQUIRE_RECORD,native.RELEASE_RECORD):
        cam.uc.hook_add(UC_HOOK_CODE,service,begin=target,end=target)
    for enabled,kind,count,record in ((0,1,0,1),(1,2,0,1),(1,7,0,1),(1,1,1,1),
                                      (1,1,0,0),(1,1,0,0x3344)):
        seen.clear()
        cam.choice(5,enabled)
        cam.put(native.COUNT_ONLY,count)
        handle=kind<<27|8
        assert cam.run(native.BUILDER,{0:handle,1:123,2:456})==99
        if enabled and kind==1 and not count:
            assert seen==[native.HANDLE_TO_FILE,native.ACQUIRE_RECORD,body]+([native.RELEASE_RECORD] if record else [])
        else:
            assert seen==[body]


def test_lcd_gamma_and_osd_restore(cam):
    ctx=RAM+512
    cam.put(0xc180818c,ctx)
    cam.put(ctx+4,0x4000)
    colors=struct.pack("<33H",*range(0,257,8))
    for offset in (0,80,160):
        cam.write(RAM+offset,colors)
    cam.put(SP,RAM+160)
    stock=BASE+cam.info["capture"]["stock_gamma"]
    def gamma(u,pc,size,data):
        r,g,b=cam.reg(2),cam.reg(3),cam.get(u.reg_read(UC_ARM_REG_SP))
        assert cam.mem(r,66)==struct.pack("<33H",*(v*scale>>8 for v in range(0,257,8)))
        assert cam.mem(g,66)==cam.mem(b,66)==(bytes(66) if filtered else colors)
        u.reg_write(UC_ARM_REG_R0,17)
        u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    cam.uc.hook_add(UC_HOOK_CODE,gamma,begin=stock,end=stock)
    for mode in range(6):
        cam.choice(4,mode)
        for panel in (ctx,ctx+32):
            filtered=panel==ctx and 1<=mode<=3
            scale=(256,256,140,72)[mode] if filtered else 256
            assert cam.run(0x10299644,{0:panel,1:0,2:RAM,3:RAM+80})==17
    tick=BASE+cam.info["capture"]["cpu"]+cam.info["menu_symbols"]["capture_tick"]
    matrix=0x20146840
    original=struct.pack("<3I",91,92,93)
    cam.write(matrix,original)
    cam.put(0x20146100,1)
    for mode in (4,5,5,0):
        cam.choice(4,mode)
        cam.run(tick,{0:cam.state})
        assert cam.mem(matrix,12)==(struct.pack("<3I",64 if mode==4 else 35,0,0) if mode else original)
        cam.write(matrix,original)


def test_capture_restore_is_atomic(cam):
    decode = BASE + cam.info["capture"]["cpu"] + cam.info["menu_symbols"]["capture_decode"]
    valid = bytes([2,1,1,2,5,1,1])

    def record(choices):
        body = b"CAP1" + choices + bytes(17)
        h = 0x31504143
        for word in struct.unpack("<7I",body):
            h = ((h*33)^word)&0xffffffff
        return body + struct.pack("<I",h)

    data = record(valid)
    for n in (0,1,31,33,64):
        cam.write(RAM,data)
        assert cam.run(decode,{0:cam.state,1:RAM,2:n})==0
    for bad in (bytes(32),data[:-1]+bytes([data[-1]^1]),record(valid[:-1]+b"\x02")):
        cam.write(RAM,bad)
        assert cam.run(decode,{0:cam.state,1:RAM,2:32})==0
        assert cam.mem(cam.state,7)==bytes(7)
    cam.write(RAM,data)
    assert cam.run(decode,{0:cam.state,1:RAM,2:32})==1
    assert cam.mem(cam.state,7)==valid
