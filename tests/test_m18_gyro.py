"""Run the relocated WLCP bytes with deterministic, synthetic firmware services."""
from hashlib import sha256
import json
import struct

import pytest
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
import unicorn.arm_const as arm

from build_m18 import OUT
from m18_sim import (MOVFS, IMU, CFG, META, FRAME, HOLDER, ROOT_IMU, REC, CLIP, START,
                     movie, probe, verify_movie)
from zfc_prism.loader.imu_embed import FIRST_FRAME_COPY, LIVE_FOCAL, FRAME_SITE, IMU_HOOK_SITE
from zfc_prism.wlcp import unpack_wlcp, relocate, LINK_BASE

BASE, SP, END = 0xC5000000, 0xC401E000, 0x10080000
SAVED = list(range(arm.UC_ARM_REG_R4, arm.UC_ARM_REG_R11 + 1))
STOCK = {0x75: 0x42, 0x4C: 0x30, 0x4E: 2, 0x4F: 6, 0x16: 0, 0x5F: 0, 0x50: 0x6B}
OPEN, CLOSE, READ, WRITE, SEEK, REMOVE = 0x102C63D4, 0x102C63FE, 0x102C644A, 0x102C647A, 0x102C64D6, 0x102C655A


class Camera:
    def __init__(self, combo=False):
        out = OUT / "with-fn-lut" if combo else OUT
        blob = (out / "WL.PAT").read_bytes()
        assert sha256(blob).hexdigest() == json.loads((out / "static.json").read_text())["sha256"]
        patch = unpack_wlcp(blob)
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        for a, n in [(0x10020000, 0x500000), (0xC1800000, 0x100000), (0xC2016000, 0x1000),
                     (0xC2900000, 0x4000), (MOVFS, 0x20000), (BASE, 0x100000)]:
            u.mem_map(a, n)
        u.mem_write(BASE, relocate(patch.tail, patch.relocs, BASE - LINK_BASE))
        for e in patch.edits:
            if e.address in (FRAME_SITE, IMU_HOOK_SITE):
                u.mem_write(e.address, relocate(e.replacement, e.relocs, BASE - LINK_BASE))
        for a in (0x1021911C, 0x1046C9F4, 0x101D6708, 0x101DCF30, 0x101DCF72, 0x101DCFAC,
                  0x1002C1E4, 0x1002C20C, OPEN, CLOSE, READ, WRITE, SEEK, REMOVE):
            u.hook_add(UC_HOOK_CODE, self.service, begin=a, end=a)
        self.files, self.handles, self.regs = {}, {}, STOCK.copy()
        self.fd, self.now, self.accel, self.count = 4, START, 1, 0
        self.fifo, self.fail, self.limit, self.short = bytearray(), None, None, False
        for a, v in [(HOLDER, MOVFS), (ROOT_IMU+4, IMU), (ROOT_IMU+44, 1), (CFG+32, 50),
                     (IMU+0x1A8, CFG), (FRAME+0x144, META), (META, 1), (LIVE_FOCAL, 160)]:
            self.word(a, v)
        u.mem_write(IMU+0x22, struct.pack(">hhh", 0, 0, 16384))
        self.call(BASE + patch.init[-1], END)

    def word(self, a, v):
        self.u.mem_write(a, struct.pack("<I", v))

    def call(self, entry, end, r4=ROOT_IMU):
        u = self.u
        saved = [r4, *range(0x22222221, 0x22222228)]
        for reg, v in zip(SAVED, saved, strict=True):
            u.reg_write(reg, v)
        u.reg_write(arm.UC_ARM_REG_SP, SP)
        u.reg_write(arm.UC_ARM_REG_LR, END | 1)
        u.reg_write(arm.UC_ARM_REG_R0, IMU + 32)
        u.emu_start(entry | 1, end, count=8_000_000)
        assert u.reg_read(arm.UC_ARM_REG_PC) == end
        assert u.reg_read(arm.UC_ARM_REG_SP) == SP
        assert [u.reg_read(r) for r in SAVED] == saved

    def service(self, u, addr, size, _):
        sp = u.reg_read(arm.UC_ARM_REG_SP)
        assert sp % 8 == 0
        a, b, c, d = [u.reg_read(arm.UC_ARM_REG_R0+i) for i in range(4)]
        rc = 0
        if addr == 0x1021911C:
            assert a == IMU + 32
            rc = self.accel
        elif addr == 0x1046C9F4:
            assert a == FRAME
            self.word(REC, self.count)
        elif addr == 0x101D6708:
            u.mem_write(a, struct.pack("<Q", self.now))
        elif addr == 0x101DCFAC:
            op, dev, tx, rx, nt, nr = struct.unpack("<BxHIIII", u.mem_read(b, 20))
            assert (op, dev, a) == (1, 0x68, 1)
            reg = u.mem_read(tx, 1)[0]
            if self.fail == (reg, bool(nr)):
                self.fail, rc = None, 1
            elif nr:
                assert nt == 1 and nr <= 16
                if reg == 0x2E:
                    data = struct.pack(">H", len(self.fifo))
                elif reg == 0x30:
                    data = bytes(self.fifo[:nr])
                    del self.fifo[:nr]
                else:
                    data = bytes([self.regs[reg]])
                assert len(data) == nr
                u.mem_write(rx, data)
            else:
                assert nt == 2
                if reg == 0x4B:
                    self.fifo.clear()
                else:
                    self.regs[reg] = u.mem_read(tx+1, 1)[0]
        elif addr in (OPEN, REMOVE):
            path = bytes(u.mem_read(a, 48)).split(b"\0")[0].decode()
            if addr == REMOVE:
                del self.files[path]
            elif b != 0x301 and path not in self.files:
                rc = -1
            else:
                assert b in (0, 2, 0x301) and c == 32
                if b == 0x301:
                    self.files[path] = bytearray()
                self.fd += 1
                self.handles[self.fd] = [path, 0, b]
                rc = self.fd
        elif addr == CLOSE:
            del self.handles[a]
        elif addr in (SEEK, READ, WRITE):
            path, pos, mode = self.handles[a]
            data = self.files[path]
            if addr == SEEK:
                whence, ptr = struct.unpack("<II", u.mem_read(sp, 8))
                assert whence in (0, 2)
                pos = (len(data) if whence else 0) + c + (d << 32)
                u.mem_write(ptr, struct.pack("<Q", pos))
                rc = 1
            else:
                if addr == READ:
                    chunk = bytes(data[pos:pos+c])
                    if self.short and path.endswith(".~GY"):
                        chunk = chunk[:-1]
                    u.mem_write(b, chunk)
                    n = len(chunk)
                else:
                    assert mode in (2, 0x301)
                    n = c if mode != 2 or self.limit is None else min(c, max(0, self.limit-pos))
                    data[pos:pos+n] = u.mem_read(b, n)
                    rc = 0 if n == c else -1
                self.word(d, n)
                pos += n
            self.handles[a][1] = pos
        elif addr in (0x1002C1E4, 0x1002C20C):
            assert a % 64 == b % 64 == 0
        u.reg_write(arm.UC_ARM_REG_R0, rc & 0xffffffff)
        u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

    def tick(self):
        self.call(IMU_HOOK_SITE, 0x1021984C if self.accel else 0x102197B6)
        self.now += 10000

    def open(self, name=CLIP, ext="~OV", slot=1):
        self.word(MOVFS, slot)
        self.word(MOVFS+4, slot)
        self.u.mem_write(MOVFS + slot*0x88 + 0x454, f"{name}.{ext}\0".encode())
        self.tick()
        assert name+".~GY" not in self.files
        self.tick()
        assert name+".~GY" in self.files

    def record(self, frames=30, drop=False, late=0):
        start = self.now
        k = 0
        for i in range(round(frames*1001/300)+10):
            t = self.now-start
            if k < frames and t >= k*1001000//30:
                self.count += 1
                stamp = struct.pack("<Q", start+k*1001000//30)
                self.u.mem_write(META+0x1758, stamp)
                if not k:
                    self.u.mem_write(FIRST_FRAME_COPY+0x1758, stamp)
                if k >= late:
                    self.call(FRAME_SITE, 0x1015D426, FRAME)
                    if not k:
                        self.call(FRAME_SITE, 0x1015D426, FRAME)
                if k == frames//2:
                    self.word(LIVE_FOCAL, 240)
                k += 1
            if drop and i == 70:
                self.fail = (0x30, True)
            if not drop or i != 80:
                self.fifo.extend(struct.pack(">BhhhB", 0x20, 131, -262, 655+(524 if t >= 600000 else 0), 0)*2)
            self.tick()
        assert k == frames

    def close(self):
        self.word(MOVFS, 0)
        self.tick()

    def restored(self):
        assert self.regs == STOCK and not self.handles
        assert struct.unpack("<I", self.u.mem_read(CFG+32, 4)) == (50,)


@pytest.mark.parametrize("ratio,rate", [(1, 30000), (2, 60000), (4, 120000), (4, 30000)])
def test_telemetry(ratio, rate):
    cam = Camera(combo=rate == 60000)
    cam.open()
    assert cam.regs[0x4F] == 0x47 and cam.regs[0x16] == 0x40
    cam.record(drop=ratio == 2, late=3 if rate == 120000 else 0)
    cam.close()  # stock rename is not visible yet
    assert CLIP+".~GY" in cam.files
    n = 30*ratio
    original = movie(n, rate)
    cam.files[CLIP+".MOV"] = bytearray(original)
    cam.tick()
    cam.restored()
    assert list(cam.files) == [CLIP+".MOV"]
    path = OUT / f"unicorn-{ratio}-{rate}.MOV"
    path.write_bytes(cam.files[CLIP+".MOV"])
    header, frames, samples = verify_movie(path, original, n)
    assert header.record_frame_rate == pytest.approx(30000*ratio/1001, abs=.001)
    assert header.file_frame_rate == pytest.approx(rate/1001, abs=.001)
    assert [f.lens[0].focal_length_mm for f in (frames[0], frames[-1])] == [16, 24]
    assert all(not f.HasField("exposure_time_us") for f in frames)
    assert 185 <= len(samples) <= 205
    assert all(s.gyroscope_x == s.gyroscope_y == 0 for s in samples)
    assert all(s.accelerometer_z == pytest.approx(9.80665) for s in samples)
    assert all(s.gyroscope_z == 0 for s in samples[:90])
    assert all(s.gyroscope_z == 8 for s in samples[-60:])


@pytest.mark.parametrize("short", [False, True])
def test_failed_embed(short):
    cam = Camera()
    cam.open()
    cam.record()
    original = movie(30)
    cam.files[CLIP+".MOV"] = bytearray(original)
    cam.short = short
    cam.limit = len(original)+3016
    cam.close()
    cam.restored()
    data = cam.files[CLIP+".MOV"]
    assert data[:len(original)] == original and cam.files[CLIP+".~GY"]
    tail = data[len(original):]
    assert len(tail) == (16 if short else 3016)
    assert struct.unpack_from(">I4s", tail) == (len(tail), b"free")
    path = OUT / f"free-{len(tail)}.MOV"
    path.write_bytes(data)
    probe(path, 30)


def test_split_and_diagnostics():
    cam = Camera()
    cam.files[r"A:\WL-GLOG.ON"] = bytearray()
    cam.open()
    cam.record()
    second = CLIP[:-1]+"2"
    cam.open(second, "~P4", 2)
    cam.record()
    pending = r"A:\WL-GLOG-DSC_0001.TXT"
    assert set(cam.files) == {r"A:\WL-GLOG.ON", CLIP+".~GY", second+".~GY", pending}
    assert b"embed_code,2," in cam.files[pending]
    original = {CLIP+".MOV": movie(30), second+".MP4": movie(30, ext="mp4")}
    cam.files.update({p: bytearray(v) for p, v in original.items()})
    cam.close()
    cam.tick()
    cam.restored()
    for name, stock in original.items():
        path = OUT / name.split("\\")[-1]
        path.write_bytes(cam.files[name])
        verify_movie(path, stock, 30)
        assert name[:-4]+".~GY" not in cam.files
        assert "A:\\WL-GLOG-"+path.stem+".TXT" in cam.files


def test_nack_backoff_and_stock_failure():
    cam = Camera()
    cam.accel = 0
    cam.tick()
    cam.accel = 1
    cam.fail = (0x4F, False)
    cam.open()
    assert cam.fail is None and cam.regs[0x4F] == STOCK[0x4F]
    for _ in range(9):
        cam.tick()
    assert cam.regs[0x4F] == STOCK[0x4F]
    cam.tick()
    assert cam.regs[0x4F] == 0x47
    cam.fail = (0x4F, False)
    cam.close()
    assert cam.fail is None and cam.regs[0x4F] == 0x47
    for _ in range(10):
        cam.tick()
    cam.restored()


def test_stale_path_and_nctg():
    cam = Camera()
    cam.word(MOVFS, 1)
    cam.word(MOVFS+4, 1)
    cam.u.mem_write(MOVFS+0x4dc, b"A:\\DCIM\\OLD.~OV\0")
    cam.tick()
    cam.open()
    assert list(cam.files) == [CLIP+".~GY"]
    cam.record()
    raw = movie(30)
    at = raw.index(b"moov")-4
    assert at + struct.unpack_from(">I", raw, at)[0] == len(raw)
    tags = b"".join(struct.pack(">IHHII", tag, 5, 1, num, den)
                    for tag, num, den in [(0x0110920a, 35, 1), (0x0110829a, 1, 50)])
    for kind in (b"NCTG", b"NCDT", b"udta"):
        tags = struct.pack(">I4s", len(tags)+8, kind)+tags
    # First udta holds synthetic Nikon tags. Leave original media offsets intact.
    pos = raw.find(b"udta", at)
    pos = len(raw) if pos < 0 else pos-4
    original = raw[:at]+struct.pack(">I", len(raw)-at+len(tags))+raw[at+4:pos]+tags+raw[pos:]
    cam.files[CLIP+".MOV"] = bytearray(original)
    cam.close()
    path = OUT/"nctg.MOV"
    path.write_bytes(cam.files[CLIP+".MOV"])
    _, frames, _ = verify_movie(path, original, 30)
    assert all(f.lens[0].focal_length_mm == 35 and f.exposure_time_us == 20000 for f in frames)


class SparseClip:
    """Seekable synthetic file with a large, unallocated trailing free box."""
    def __init__(self, file, length):
        self.file = file
        raw = movie(30)
        self.prefix = raw + struct.pack(">I4sQ", 1, b"free", length-len(raw))
        file.write(self.prefix)
        file.truncate(length)

    def __len__(self):
        return self.file.seek(0, 2)

    def __getitem__(self, key):
        self.file.seek(key.start)
        return self.file.read(key.stop-key.start)

    def __setitem__(self, key, data):
        assert key.start >= len(self.prefix)
        self.file.seek(key.start)
        self.file.write(data)


@pytest.mark.parametrize("delta", [-65536, -32, 65536])
def test_seek64_boundary(delta):
    import tempfile
    from m18_sim import READER, load_py
    length = (1 << 32) + delta
    with tempfile.NamedTemporaryFile(dir=OUT, suffix=".MOV") as file:
        cam = Camera()
        cam.open()
        cam.record()
        if delta == -65536:
            second = CLIP[:-1]+"2"
            cam.open(second, slot=2)
            cam.record()
            cam.files[second+".MOV"] = bytearray(movie(30))
        clip = SparseClip(file, length)
        cam.files[CLIP+".MOV"] = clip
        cam.close()
        cam.tick()
        cam.restored()
        assert clip[0:len(clip.prefix)] == clip.prefix
        if delta == -32:
            assert len(clip) == length and CLIP+".~GY" in cam.files
            return
        file.flush()
        readback = load_py(READER).Clip(file.name)
        assert readback.track["off"] == length+16
        assert not readback.bad and readback.track["n"] == 30
        assert CLIP+".~GY" not in cam.files
        if delta == -65536:
            assert second+".~GY" not in cam.files
            assert b"GyroflowTelemetry" in cam.files[second+".MOV"]
