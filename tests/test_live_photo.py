# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Nikon Z fc C 1.81 Live Photo L1/L2 tests (hooks, ABI, LVP file, full Unicorn sessions).

Ported from wonder-lantern-z30 tests/test_live_photo.py (MIT). Pure Python struct +
ffmpeg/ffprobe (zero PIL dependency) so every test runs under the repo venv with 0 skips.
All Unicorn runs are offline simulations (camera_verified: false).
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)

from zfc_prism.loader import live_photo as lp
from zfc_prism.plan import Plan
from zfc_prism.wlcp import LINK_BASE

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
BASE = 0x10020000
TAIL, STACK, RETURN, SCRATCH = LINK_BASE, 0xC3700000, 0xC3600000, 0xC3500000
HEAP, HEAP_BYTES = 0xC8000000, 0x4000000
ID1D, ID2E, ID34 = 0xEDE3B000, 0xF0C63400, 0xDE000000
STREAM_BYTES = 0x1400000
KEYS, EVENT, PRE_MODE = SCRATCH, SCRATCH + 0x1000, SCRATCH + 0x5000
DIR_PATH = "A:\\DCIM\\100NZ_FC\\"
SRC_JPG = DIR_PATH + "DSC_0123.JPG"
DST_JPG = DIR_PATH + "LVP_0123.JPG"
DST_JPG_NEXT = DIR_PATH + "LVP_0124.JPG"

# Verified C 1.81 RAM coordinates (must match src/media/live_photo.h).
CLOCK = 0xC18EBB60
PROFILE = 0xC265D2E4
POOLS = 0xC265D1A4
HANDLE = 0xC18C7FD0
PHASE = 0xC18A9E01
KEEP = 0xC18A9E2E
PENDING = 0xC18AA618
FILE_SLOT = 0xC18895C0
CAPSVC_FLAG = 0xC239C9F0
ENC = 0xC180888C
ENC_ACK = 0xC1D6F6E8
UI_PHASE = 0xC1823D37
VIEW_KIND = 0xC182CF20
OVERLAY_BUSY0 = 0xC2016B20
OVERLAY_BUSY1 = 0xC2016B14

HALF, FULL = 0x80000000, 0x40000000
PHOTO_ID = (100 << 19) | (123 << 5)
OFF, PROBE, LIVE = 0, 1, 2
CFG_MAGIC = 0x3150564C
RESULT = dict(
    none=0, saved=1, probe=2, no_frames=3, not_ready=4, low_memory=5,
    enter=6, encoder=7, short=8, no_jpeg=9, clip=10, write=11, long=12,
)
_shared: dict = {}


def _build_exif_app1(user_comment: bytes, orientation: int = 6) -> bytes:
    """Build a valid big-endian EXIF APP1 segment with Orientation and UserComment."""
    # TIFF header (8 B) + IFD0 (2 + 2*12 + 4 = 30 B) -> ExifIFD at 38
    exif_off = 8 + 2 + 2 * 12 + 4
    # ExifIFD (2 + 1*12 + 4 = 18 B) -> UserComment bytes at exif_off + 18
    comment_off = exif_off + 2 + 12 + 4
    ifd0 = struct.pack(">H", 2)
    ifd0 += struct.pack(">HHII", 0x0112, 3, 1, orientation << 16)
    ifd0 += struct.pack(">HHII", 0x8769, 4, 1, exif_off)
    ifd0 += struct.pack(">I", 0)
    exif_ifd = struct.pack(">H", 1)
    exif_ifd += struct.pack(">HHII", 0x9286, 7, len(user_comment), comment_off)
    exif_ifd += struct.pack(">I", 0)
    payload = b"Exif\0\0MM\0*\x00\x00\x00\x08" + ifd0 + exif_ifd + user_comment
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def _build_jpeg(base_jpeg: bytes, user_comment: bytes) -> tuple[bytes, bytes]:
    """Wrap raw JPEG scan with EXIF, camera XMP, MPF, and trailing preview."""
    assert base_jpeg[:2] == b"\xff\xd8"
    exif_seg = _build_exif_app1(user_comment, orientation=6)
    xmp_body = b"http://ns.adobe.com/xap/1.0/\0<x:xmpmeta>camera</x:xmpmeta>"
    xmp_seg = b"\xff\xe1" + struct.pack(">H", len(xmp_body) + 2) + xmp_body
    mpf_seg = b"\xff\xe2" + struct.pack(">H", 10) + b"MPF\0MM\0*"
    clean = b"\xff\xd8" + exif_seg + xmp_seg + base_jpeg[2:]
    wrapped = b"\xff\xd8" + mpf_seg + exif_seg + xmp_seg + base_jpeg[2:] + b"\xff\xd8 preview \xff\xd9"
    return clean, wrapped


def _decode_rgb24(data: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "img.jpg"
        path.write_bytes(data)
        return subprocess.run(
            ["ffmpeg", "-v", "error", "-noautorotate", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True, check=True,
        ).stdout


def shared() -> dict:
    """Patched C 1.81 EG image, compiled Live Photo kernel, H.264 AUs, and synthetic JPEG."""
    if _shared:
        return _shared
    stock = FIRMWARE.read_bytes()
    lp.check(stock)
    compiled = lp.compile_kernel()
    plan = Plan(stock, tail_base=TAIL, card=True)
    lp.install(plan, compiled, alone=True, pre_mode_ptr=PRE_MODE)
    _shared.update(stock=stock, compiled=compiled, plan=plan, fields=compiled["fields"],
                   f=plan.features["live_photo"], **synthetic_media())
    return _shared


def synthetic_media() -> dict:
    """Generate a test image and encoder data, independent of the camera firmware."""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise RuntimeError("ffmpeg and ffprobe are required for Live Photo tests")
    stream = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1632x1088:rate=30",
            "-frames:v", "150", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "38",
            "-pix_fmt", "yuv420p", "-x264-params",
            "keyint=15:min-keyint=15:scenecut=0:bframes=0:aud=1:repeat-headers=1:slices=2",
            "-f", "h264", "-",
        ],
        capture_output=True, check=True,
    ).stdout
    starts = [m.start() for m in re.finditer(rb"\x00\x00\x00\x01\x09", stream)] + [len(stream)]
    units = [stream[a:b] for a, b in zip(starts, starts[1:])]
    header_re = re.compile(rb"\x00\x00\x00\x01[\x67\x68].*?(?=\x00\x00\x01|\x00\x00\x00\x01)", re.S)
    headers = b"".join(header_re.findall(units[0]))
    units[1:] = [header_re.sub(b"", unit) for unit in units[1:]]
    assert headers.count(b"\x00\x00\x00\x01") == 2 and not any(header_re.search(u) for u in units[1:])
    base_jpeg = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1200x800:rate=1",
            "-frames:v", "1", "-q:v", "3", "-f", "mjpeg", "-",
        ],
        capture_output=True, check=True,
    ).stdout
    clean_jpg, jpeg = _build_jpeg(base_jpeg, b"ASCII\0\0\0" + b" " * 36)
    _, jpeg_named = _build_jpeg(base_jpeg, b"ASCII\0\0\0KEEP_MY_NOTE_1234567890")
    return dict(
        units=units,
        headers=headers,
        jpeg=jpeg,
        jpeg_named=jpeg_named,
        pixels=_decode_rgb24(clean_jpg),
    )


def _cfg_bytes(mode: int) -> bytes:
    chk = (~(CFG_MAGIC + mode)) & 0xFFFFFFFF
    return struct.pack("<8I", CFG_MAGIC, mode, 0, 0, 0, 0, 0, chk)


class Camera:
    def __init__(self, script=(), *, runtime=None, **options):
        s = shared() if runtime is None else runtime
        self.plan, self.f, self.units = s["plan"], s["f"], s["units"]
        self.options = dict(
            stop_after=40, exit_refusals=0, heap=20 << 20, photo_at=900, shot_ms=600,
            frames=True, error_at=None, write_limit=None, beat=None,
            frame=(1632, 1088, 1664), enter_ok=True, photo_id=PHOTO_ID,
            id34=ID34, jpeg=s["jpeg"], card_ready=1, movie_attr=0,
            cfg_write_fail=False,
        )
        self.options.update(options)
        self.script = sorted(script)
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(0x10000000, 0x3000000)
        u.mem_map(TAIL, 0x20000)
        if self.plan is not None:
            u.mem_write(BASE, bytes(self.plan.source))
            for edit in self.plan.edits:
                u.mem_write(BASE + edit.offset, edit.replacement)
            u.mem_write(TAIL, bytes(self.plan.tail))
        else:
            u.mem_write(TAIL, s["kernel"])
        u.mem_map(0xC1800000, 0x2000000)
        u.mem_map(HEAP, HEAP_BYTES)
        u.mem_map(ID2E & ~0xFFF, STREAM_BYTES)
        self.state = self.f["state"]
        self.files = {SRC_JPG: self.options["jpeg"]}
        self.open: dict[int, list] = {}
        self.next_fd = 3
        self.blocks: dict[int, int] = {}
        self.top = HEAP
        self.events: list[tuple] = []
        self.unsafe: list[str] = []
        self.copies: list[tuple] = []
        self.fed = self.done = self.emitted = self.kicked = 0
        self.at = ID2E
        self.encoder: str | None = None
        self.stopping: int | None = None
        self.unacked: list[int] = []
        self.beats = 0
        self.frame_at = self.slot = self.exits = 0
        self.full_at: int | None = None
        self.task_started = 0
        self.pushed = None
        self.put(CLOCK, 1000)
        self.byte(PHASE, 9)
        self.byte(PROFILE, 2)
        self.byte(UI_PHASE, 1)
        self.byte(VIEW_KIND, 0)
        self.put(ENC + 4, EVENT + 0x800)
        self.put(ENC + 8, 0x10101011, 0x10101013)
        self.calls = {
            0x10217026: self.sleep,
            0x1019890C: self.zero,
            0x101989BC: self.copy,          # ARM
            0x1002C1E4: self.nothing,       # ARM clean
            0x1002C20C: self.nothing,       # ARM invalidate
            0x1020DA74: self.heap,
            0x1020DA86: self.release,
            0x101E072E: self.dma,
            0x101875D2: self.attr,
            0x101F2CEC: lambda: KEYS,
            0x10198112: lambda key: self.options["card_ready"],
            0x10216F52: self.task_create,
            0x101989A2: self.task_start,
            0x10150EDA: self.nothing,
            0x10140356: lambda r: int(self.options["enter_ok"]),
            0x101403C2: self.commit,
            0x10162FC8: self.exit,
            0x1006E334: self.push,
            0x101989A8: self.flag,
            0x10198B82: self.wait,
            0x10198B3E: self.nothing,
            0x10514E58: self.nothing,
            0x10514ED6: self.nothing,
            0x102BA478: self.callbacks,
            0x102BA47C: self.enc_open,
            0x102BA480: self.enc_stop,
            0x102BA48C: self.kick,
            0x102BA490: self.submit,
            0x102BA494: self.ack,
            0x102C63D4: self.file_open,
            0x102C644A: self.file_read,
            0x102C647A: self.file_write,
            0x102C64A8: self.file_seek,
            0x102C63FE: self.file_close,
            0x10337270: self.file_delete,
            0x10459E20: self.lookup,
            0x1045A182: lambda o: o + 0x6C,
            0x10459B00: self.nothing,
        }
        u.hook_add(UC_HOOK_CODE, self.firmware, begin=0x10000000, end=0x13000000 - 1)
        self.stock: set[int] = set()

    def put(self, address, *values):
        self.u.mem_write(address, struct.pack(f"<{len(values)}I", *(v & 0xFFFFFFFF for v in values)))

    def byte(self, address, value):
        self.u.mem_write(address, bytes([value]))

    def get(self, address, count=1):
        values = struct.unpack(f"<{count}I", self.u.mem_read(address, 4 * count))
        return values[0] if count == 1 else values

    def field(self, name, count=1):
        return self.get(self.state + self.f["fields"][name], count)

    def set(self, name, value):
        self.put(self.state + self.f["fields"][name], value)

    def text(self, address):
        return bytes(self.u.mem_read(address, 64)).split(b"\0")[0].decode("ascii")

    @property
    def now(self):
        return self.get(CLOCK)

    def _return_to(self, pc: int) -> None:
        self.u.reg_write(UC_ARM_REG_PC, pc)

    def firmware(self, u, pc, size, _):
        if pc in self.stock:
            return
        handler = self.calls.get(pc)
        if handler is None:
            self.unsafe.append(f"unexpected firmware call {pc:#x}")
            u.emu_stop()
            return
        count = handler.__code__.co_argcount - (1 if hasattr(handler, "__self__") else 0)
        regs = [u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        result = handler(*regs[:count])
        lr = u.reg_read(UC_ARM_REG_LR)
        if self.events and pc in (0x10217026, 0x102BA48C):
            target, *arguments = self.events.pop(0)
            for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), arguments):
                u.reg_write(reg, val)
            self._return_to(target | 1)
            return
        u.reg_write(UC_ARM_REG_R0, (result or 0) & 0xFFFFFFFF)
        self._return_to(lr)

    def call(self, address, *arguments, count=0, check_abi=False):
        u = self.u
        saved = {r: 0xA5A50000 + i for i, r in enumerate((
            UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
            UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        ))}
        if check_abi:
            for r, v in saved.items():
                u.reg_write(r, v)
        u.reg_write(UC_ARM_REG_SP, STACK)
        u.reg_write(UC_ARM_REG_LR, RETURN | 1)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), arguments):
            u.reg_write(reg, val)
        u.emu_start(address | 1, RETURN, count=count)
        if self.unsafe:
            raise AssertionError(self.unsafe)
        assert u.reg_read(UC_ARM_REG_PC) == RETURN, hex(u.reg_read(UC_ARM_REG_PC))
        if check_abi:
            assert u.reg_read(UC_ARM_REG_SP) == STACK
            for r, v in saved.items():
                assert u.reg_read(r) == v, (r, hex(u.reg_read(r)), hex(v))
        return u.reg_read(UC_ARM_REG_R0)

    def ticks(self, until):
        while self.now < until:
            self.call(self.f["functions"]["lp_tick"], self.state)
            self.advance(10)

    def advance(self, ms):
        for _ in range(ms):
            now = self.now + 1
            self.put(CLOCK, now)
            while self.script and self.script[0][0] <= now:
                _, value = self.script.pop(0)
                self.put(KEYS + 4, value)
                if value & FULL and self.full_at is None:
                    self.full_at = now
            if self.full_at is not None:
                since = now - self.full_at
                if since == 60:
                    self.byte(PHASE, 4)
                if since == self.options["shot_ms"]:
                    self.byte(PHASE, 9)
                if since == self.options["photo_at"] and self.options["photo_id"] is not None:
                    self.put(EVENT + 0x400 + 0xB0, self.options["photo_id"])
                    self.events.append((self.f["functions"]["lp_photo"], self.state, EVENT + 0x400))
            if (
                self.options["frames"]
                and self.u.mem_read(PROFILE, 1)[0] == 3
                and self.u.mem_read(PHASE, 1)[0] == 9
                and now >= self.frame_at
            ):
                beat = self.options["beat"]
                self.frame_at = now + (67 if beat else 33)
                self.beats += 1
                self.slot += beat[self.beats % len(beat)] if beat else 1
                for i in range(2):
                    slot = ID1D + (self.slot + i) % 5 * 0x339800
                    width, height, pitch = self.options["frame"]
                    self.u.mem_write(EVENT + i * 0x68 + 0x1A, struct.pack("<6H", pitch, pitch, 0, 0, width, height))
                    self.put(EVENT + i * 0x68 + 0x2C, slot, slot + 0x226500)
                if self.plan is None:
                    self.events.append((self.f["functions"]["lp_frames"], self.state, 3, EVENT, 2))
                else:
                    self.stock.update(range(0x100EDC2C, 0x100EDC5E))
                    self.events.append((0x100EDC2C, 3, EVENT, 2, SCRATCH + 0x3000))
            if self.options["error_at"] and self.encoder and now >= self.options["error_at"]:
                self.options["error_at"] = None
                self.byte(ENC, 7)
                self.encoder = "error"
                self.encoder_event(0x420B0082, 0)
            if self.stopping and self.encoder == "open" and now >= self.stopping and self.emitted == self.fed:
                self.encoder = "stopped"
                self.byte(ENC, 6)
                self.encoder_event(0x420B0001, 0)

    def encoder_event(self, event, arg):
        if self.plan is None:
            self.events.append((self.f["functions"]["lp_encoder"], self.state, event, arg))
        else:
            self.events.append((self.f["callback"], event, arg))

    def sleep(self, ms):
        self.advance(ms)

    def nothing(self):
        return 0

    def attr(self, key):
        return self.options["movie_attr"] if key == 0x188C else 0

    def task_create(self, task, entry, cfg):
        self.put(task, 1)
        return 0

    def task_start(self, task):
        self.task_started += 1
        return 0

    def zero(self, address, size):
        self.u.mem_write(address, bytes(size))

    def copy(self, to, source, size):
        self.u.mem_write(to, bytes(self.u.mem_read(source, size)))

    def heap(self, size):
        if size + sum(self.blocks.values()) > self.options["heap"]:
            return 0
        address = self.top if self.top + size < HEAP + HEAP_BYTES else HEAP
        if not self.blocks:
            address = HEAP
        self.top = (address + size + 15) & ~15
        self.blocks[address + 8] = size
        return address + 8

    def release(self, address):
        del self.blocks[address]

    def dma(self, to, source, size):
        if source >= ID2E:
            if self.profile() != 3:
                self.unsafe.append("copied from ID2E outside profile 3")
            self.copy(to, source, size)
        elif HEAP <= to < HEAP + HEAP_BYTES:
            self.copies.append((source, size))
        else:
            self.copies.append((source, to, size))
            self.advance(5)
        return 0

    def profile(self):
        return self.u.mem_read(PROFILE, 1)[0]

    def push(self, queue, item, size):
        copy = SCRATCH + 0x2000
        self.copy(copy, item, size)
        self.pushed = (self.get(copy) & ~1, copy)
        return 1

    def flag(self, target, value):
        if target == CAPSVC_FLAG:
            self.events.append(self.pushed)
        elif target == EVENT + 0x800 and value == 4:
            if self.encoder not in ("stopped", "error"):
                self.unsafe.append("encoder closed before its stop was confirmed")
            self.encoder = None
            self.byte(ENC, 0)

    def wait(self, target, mask):
        return 1

    def commit(self, request):
        self.byte(PROFILE, 3)
        self.put(POOLS + 0x1D * 4, ID1D)
        self.put(POOLS + 0x2E * 4, ID2E)
        self.put(POOLS + 0x34 * 4, self.options["id34"])
        self.put(HANDLE, 0x1234)
        return 1

    def exit(self):
        self.exits += 1
        if self.encoder:
            self.unsafe.append("left profile 3 with the encoder open")
        if self.u.mem_read(PHASE, 1)[0] != 9:
            self.unsafe.append("left profile 3 during the shot")
        if self.options["exit_refusals"] >= self.exits:
            return
        self.byte(PROFILE, 2)
        for pool in (0x1D, 0x2E, 0x34):
            self.put(POOLS + pool * 4, 0)
        self.put(HANDLE, 0)

    def callbacks(self, first, second):
        self.put(ENC + 8, first, second)

    def enc_open(self, config, memory):
        self.config, self.square = self.get(config, 5), self.field("square")
        self.encoder, self.stopping = "open", None
        self.at, self.fed, self.done, self.emitted, self.unacked = ID2E, 0, 0, 0, []
        self.byte(ENC, 1)

    def submit(self, frame):
        self.fed += 1
        width, height, pitch = self.options["frame"]
        size, y, y_pitch, uv, uv_pitch = self.get(frame, 5)
        if (size, y_pitch, uv_pitch) != ((height << 16) | width, pitch, pitch) or uv - y < pitch * height:
            self.unsafe.append(f"bad frame {size:#x} {y_pitch} {uv_pitch}")
        if self.fed - self.done > 9:
            self.unsafe.append("more frames in flight than stage slots")
        return 1

    def kick(self):
        if self.encoder != "open" or self.fed - self.emitted < 3:
            return 0
        batch = SCRATCH + 0x10000 + (self.emitted // 3 % 32) * 0x400
        self.zero(batch, 0x3F0)
        total = 0
        for i in range(3):
            unit = self.units[self.emitted % len(self.units)]
            self.u.mem_write(self.at, unit)
            self.put(batch + 8 + i * 16, self.at, len(unit), 0, 0)
            self.at += len(unit)
            total += len(unit)
            self.emitted += 1
        self.put(batch + 4, total)
        self.put(batch + 0x3C8, 3)
        self.unacked.append(total)
        self.encoder_event(0x420B0003, batch)
        for _ in range(3):
            self.done += 1
            self.encoder_event(0x420B0002, 0)
        return 1

    def ack(self, value):
        if not self.unacked or value != self.unacked.pop(0):
            self.unsafe.append("wrong acknowledgement")

    def enc_stop(self):
        self.stopping = self.now + self.options["stop_after"]

    def file_open(self, path, flags):
        name = self.text(path)
        if flags == 0x101:
            if name in self.files:
                return 0x80000002
            self.files[name] = b""
        elif flags == 0x301:
            if self.options["cfg_write_fail"] and name.endswith("LPV.BIN"):
                return -1
            self.files[name] = b""
        elif name not in self.files:
            return -1
        self.next_fd += 1
        self.open[self.next_fd] = [name, 0]
        return self.next_fd

    def file_read(self, fd, to, size, out):
        name, at = self.open[fd]
        data = self.files[name][at:at + size]
        self.u.mem_write(to, data)
        self.put(out, len(data))
        self.open[fd][1] += len(data)
        return 0

    def file_write(self, fd, source, size, out):
        name, at = self.open[fd]
        limit = self.options["write_limit"]
        if limit is not None and at + size > limit:
            self.put(out, 0)
            return 1
        self.files[name] += bytes(self.u.mem_read(source, size))
        self.open[fd][1] += size
        self.put(out, size)
        return 0

    def file_seek(self, fd, offset, whence, out):
        self.open[fd][1] = offset
        return 0

    def file_close(self, fd):
        del self.open[fd]
        return 0

    def file_delete(self, path):
        del self.files[self.text(path)]
        return 0

    def lookup(self, number):
        if number != PHOTO_ID:
            return 0
        self.u.mem_write(SCRATCH + 0x4000 + 0x6C, SRC_JPG.encode("ascii") + b"\0")
        return SCRATCH + 0x4000

    def finish(self) -> list[str]:
        problems = []
        if self.profile() != 2 or self.get(HANDLE) or self.u.mem_read(KEEP, 1)[0]:
            problems.append("still in profile 3")
        if self.encoder or self.get(ENC + 8, 2) != (0x10101011, 0x10101013):
            problems.append("encoder not given back")
        if self.blocks or self.open or self.field("armed") or self.field("step") or self.field("watch"):
            problems.append(f"left over: {self.blocks} {self.open} {self.field('step')}")
        return problems


def run(script, mode=LIVE, until=8000, **options) -> Camera:
    camera = Camera(script, **options)
    camera.set("mode", mode)
    camera.ticks(until)
    return camera


class LivePhotoTests(unittest.TestCase):
    SHOT = ((1100, HALF), (4500, HALF | FULL), (4700, 0))

    def result(self, camera: Camera, name: str):
        self.assertEqual(camera.field("result"), RESULT[name])

    def check_file(self, data: bytes, frames: int, first: int = 0,
                   expect_comment: bytes = b"ASCII\0\0\0oplus_8388608", *, runtime=None):
        s = shared() if runtime is None else runtime
        self.assertEqual(_decode_rgb24(data), s["pixels"])
        head = data[:data.index(b"\xff\xdb")]
        self.assertEqual(head.count(b"http://ns.adobe.com/xap/1.0/\0"), 1)
        self.assertNotIn(b"MPF\0", head)
        self.assertIn(expect_comment, head)
        length = int(re.search(rb"OpCamera:VideoLength='(\d+)'", head)[1])
        self.assertEqual(int(re.search(rb"Item:Length='(\d+)'", head)[1]), length + 32)
        mp4, tail = data[-length - 32:-32], data[-32:]
        self.assertEqual(data[-length - 56:-length - 32], b"\0\0\x30\x0a\x10\0\0\0MotionPhoto_Data")
        self.assertEqual(data[-length - 58:-length - 56], b"\xff\xd9")
        self.assertEqual(tail, b"SEFH" + struct.pack("<6I", 107, 1, 0x0A300000, length + 24, length + 24, 24) + b"SEFT")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "clip.mp4"
            path.write_bytes(mp4)
            info = json.loads(
                subprocess.run(
                    ["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_frames", "-of", "json", str(path)],
                    capture_output=True, check=True,
                ).stdout
            )
            decoded = subprocess.run(
                ["ffmpeg", "-v", "error", "-xerror", "-noautorotate", "-i", str(path),
                 "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                capture_output=True, check=True,
            )
            self.assertEqual(decoded.stderr, b"")
            raw = Path(temp) / "clip.h264"
            raw.write_bytes(s["headers"] + b"".join(s["units"][first:first + frames]))
            wanted = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(raw), "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                capture_output=True, check=True,
            ).stdout
        md5 = lambda text: [line.split(b",")[-1].strip() for line in text.splitlines() if not line.startswith(b"#")]
        self.assertEqual(md5(decoded.stdout), md5(wanted))
        stream = info["streams"][0]
        self.assertEqual((stream["width"], stream["height"], int(stream["nb_read_frames"])), (1632, 1088, frames))
        self.assertEqual(abs(int(stream["side_data_list"][0]["rotation"])), 90)
        key = int(re.search(rb"PresentationTimestampUs='(\d+)'", head)[1])
        self.assertLess(key, float(stream["duration"]) * 1e6)
        self.assertAlmostEqual(float(info["frames"][-1]["pts_time"]) * 1e6, key, delta=50)
        return stream

    def test_static_layout_and_abi_preservation(self):
        s = shared()
        self.assertEqual(s["fields"]["cfg"], 64)
        self.assertEqual(s["f"]["state"] % 64, 0)
        camera = Camera()
        camera.call(camera.f["functions"]["lp_init"], camera.state, camera.f["cfg_path"], PRE_MODE, check_abi=True)
        camera.call(camera.f["functions"]["lp_select"], camera.state, LIVE, check_abi=True)
        self.assertEqual(camera.field("mode"), LIVE)
        self.assertEqual(camera.task_started, 1)
        for fn in ("lp_tick", "lp_status", "lp_busy", "lp_icon"):
            camera.call(camera.f["functions"][fn], camera.state, check_abi=True)
        camera.call(camera.f["functions"]["lp_frames"], camera.state, 3, EVENT, 2, check_abi=True)
        camera.call(camera.f["functions"]["lp_photo"], camera.state, EVENT + 0x400, check_abi=True)
        camera.call(camera.f["functions"]["lp_encoder"], camera.state, 0x420B0002, 0, check_abi=True)
        camera.call(camera.f["functions"]["lp_select"], camera.state, OFF, check_abi=True)

    def test_config_persistence_and_rollback(self):
        camera = Camera()
        camera.call(camera.f["functions"]["lp_init"], camera.state, camera.f["cfg_path"], PRE_MODE, check_abi=True)
        self.assertEqual(camera.field("mode"), OFF)
        self.assertEqual(camera.call(camera.f["functions"]["lp_select"], camera.state, LIVE, check_abi=True), 1)
        self.assertEqual(camera.files["A:\\ZFC\\LPV.BIN"], _cfg_bytes(LIVE))
        # Cold boot restores saved mode.
        cold = Camera()
        cold.files["A:\\ZFC\\LPV.BIN"] = camera.files["A:\\ZFC\\LPV.BIN"]
        cold.call(cold.f["functions"]["lp_init"], cold.state, cold.f["cfg_path"], PRE_MODE, check_abi=True)
        self.assertEqual((cold.field("mode"), cold.field("installed"), cold.task_started), (LIVE, 2, 1))
        # Corrupt checksum falls back to OFF.
        bad = Camera()
        bad.files["A:\\ZFC\\LPV.BIN"] = _cfg_bytes(LIVE)[:-4] + b"\x00\x00\x00\x00"
        bad.call(bad.f["functions"]["lp_init"], bad.state, bad.f["cfg_path"], PRE_MODE, check_abi=True)
        self.assertEqual(bad.field("mode"), OFF)
        # Write failure rolls back RAM mode.
        fail = Camera(cfg_write_fail=True)
        fail.call(fail.f["functions"]["lp_init"], fail.state, fail.f["cfg_path"], PRE_MODE, check_abi=True)
        self.assertEqual(fail.call(fail.f["functions"]["lp_select"], fail.state, LIVE, check_abi=True), 0)
        self.assertEqual(fail.field("mode"), OFF)

    def test_m17_mutual_exclusion(self):
        camera = Camera()
        camera.put(PRE_MODE, 1)
        camera.files["A:\\ZFC\\LPV.BIN"] = _cfg_bytes(LIVE)
        camera.call(camera.f["functions"]["lp_init"], camera.state, camera.f["cfg_path"], PRE_MODE, check_abi=True)
        self.assertEqual(camera.field("mode"), OFF)
        self.assertEqual(camera.call(camera.f["functions"]["lp_select"], camera.state, LIVE, check_abi=True), 0)
        self.assertEqual(camera.field("mode"), OFF)
        # Control case: with M17 off, the same press enters Profile 3 (gen >= 1).
        c2 = run(self.SHOT, mode=LIVE, until=4000)
        self.assertGreaterEqual(c2.field("gen"), 1)
        c3 = Camera(self.SHOT)
        c3.put(PRE_MODE, 2)
        c3.set("mode", LIVE)
        c3.ticks(4000)
        self.result(c3, "not_ready")
        self.assertEqual(c3.field("gen"), 0)

    def test_shot_saves_the_last_three_seconds(self):
        camera = run(self.SHOT, until=9000)
        self.assertEqual(camera.finish(), [])
        self.result(camera, "saved")
        real, count, first = camera.field("real"), camera.field("clip_count"), camera.field("clip_first")
        self.assertGreater(real, 85)
        self.assertEqual(first % 15, 0)
        self.assertEqual(first + count, real)
        stream = self.check_file(camera.files[DST_JPG], count, first)
        rate = eval(stream["avg_frame_rate"])
        self.assertAlmostEqual(rate, 30, delta=1.2)
        self.assertEqual(camera.files[SRC_JPG], shared()["jpeg"])
        self.assertEqual(camera.fed % 3, 0)

    def test_full_package_relocated_session(self):
        from hashlib import sha256
        from zfc_prism.wlcp import relocate, unpack_wlcp

        out = ROOT / "outputs/phase4/live-photo/with-full"
        info = json.loads((out / "static.json").read_text())
        blob = (out / "WL.PAT").read_bytes()
        assert sha256(blob).hexdigest() == info["sha256"]
        patch = unpack_wlcp(blob)
        c = Camera(self.SHOT)
        base = 0xC4000000
        c.u.mem_map(base, 0x100000)
        c.u.mem_write(base, relocate(patch.tail, patch.relocs, base-LINK_BASE))
        for e in patch.edits:
            c.u.mem_write(e.address, relocate(e.replacement, e.relocs, base-LINK_BASE))
        offsets = info["offsets"]
        c.f = dict(fields=info["fields"], callback=base+offsets["callback"],
                   functions={k: base+offsets[k] for k in lp.EXPORTS})
        c.state = base+offsets["state"]
        c.call(c.f["functions"]["lp_init"], c.state, 0, 0, check_abi=True)
        self.assertEqual(c.field("pre_mode_ptr"), base+offsets["pre_mode"])
        c.set("mode", LIVE)
        c.files[DST_JPG] = b"prior"
        c.ticks(9000)
        self.assertEqual(c.finish(), [])
        self.result(c, "saved")
        self.assertEqual(c.files[DST_JPG], b"prior")
        self.check_file(c.files[DST_JPG_NEXT], c.field("clip_count"), c.field("clip_first"))
        c.call(c.f["functions"]["lp_status"], c.state, check_abi=True)

    def test_non_blank_user_comment_is_preserved(self):
        camera = run(self.SHOT, until=9000, jpeg=shared()["jpeg_named"])
        self.assertEqual(camera.finish(), [])
        self.result(camera, "saved")
        self.check_file(
            camera.files[DST_JPG],
            camera.field("clip_count"),
            camera.field("clip_first"),
            expect_comment=b"ASCII\0\0\0KEEP_MY_NOTE_1234567890",
        )

    def test_square_frames_and_encoder_switch(self):
        for frame, square in (((1632, 1088, 1664), 1), ((1920, 1080, 1920), 0)):
            camera = run(self.SHOT, until=9000, frame=frame)
            self.assertEqual(camera.finish(), [])
            self.result(camera, "saved")
            self.assertEqual((camera.square, camera.field("square"), camera.field("stopping")), (square, 0, 0))
            data = camera.files[DST_JPG]
            at = data.rindex(b"tkhd")
            self.assertEqual(struct.unpack(">2I", data[at + 80:at + 88]), (frame[0] << 16, frame[1] << 16))
            at = data.rindex(b"avc1")
            self.assertEqual(struct.unpack(">2H", data[at + 28:at + 32]), frame[:2])

    def test_unknown_layout_is_refused(self):
        for frame in ((1280, 720, 1280), (1632, 1088, 2048)):
            camera = run(self.SHOT, until=9000, frame=frame)
            self.assertEqual((camera.finish(), camera.fed), ([], 0))
            self.result(camera, "no_frames")

    def test_bad_id34_outside_pool16_is_refused(self):
        for bad_id34 in (0, 0xC0000000, 0xE5000000, 0xDE000040):
            camera = run(self.SHOT, until=6000, id34=bad_id34)
            self.assertEqual((camera.finish(), camera.fed), ([], 0))
            self.result(camera, "enter")

    def test_press_before_the_first_frame(self):
        camera = run(((1100, HALF), (1450, HALF | FULL), (1500, 0)), until=6000, frames=False)
        self.assertEqual((camera.finish(), camera.fed), ([], 0))
        self.result(camera, "short")

    def test_camera_cadence_of_24_fps(self):
        camera = run(((1100, HALF), (6500, HALF | FULL), (6600, 0)), until=11000, beat=(2, 2, 1, 2, 1))
        self.assertEqual(camera.finish(), [])
        self.result(camera, "saved")
        count, first = camera.field("clip_count"), camera.field("clip_first")
        self.assertTrue(72 <= count < 87, count)
        stream = self.check_file(camera.files[DST_JPG], count, first)
        self.assertAlmostEqual(eval(stream["avg_frame_rate"]), 24, delta=0.6)
        self.assertGreater(camera.field("real"), 115)

    def test_long_hold_keeps_only_the_end(self):
        camera = run(((1100, HALF), (9000, HALF | FULL), (9100, 0)), until=14000)
        self.result(camera, "saved")
        count, first = camera.field("clip_count"), camera.field("clip_first")
        self.assertTrue(72 <= count < 87 and first > 90, (first, count))
        self.assertIn(DST_JPG, camera.files)
        self.assertEqual(camera.finish(), [])

    def test_hold_past_the_limit_starts_a_new_clip(self):
        camera = run(((1100, HALF), (24500, HALF | FULL), (24600, 0)), until=30000)
        self.result(camera, "saved")
        self.assertEqual(camera.finish(), [])

    def test_release_without_a_shot(self):
        camera = run(((1100, HALF), (3000, 0)))
        self.result(camera, "none")
        self.assertEqual(camera.finish(), [])
        self.assertGreater(camera.fed, 9)
        self.assertEqual(len(camera.files), 1)

    def test_quick_press_does_not_touch_the_camera(self):
        camera = run(((1100, HALF), (1250, HALF | FULL), (1500, 0)))
        self.assertEqual((camera.fed, camera.exits, camera.field("gen")), (0, 0, 0))

    def test_too_short_clip(self):
        camera = run(((1100, HALF), (1650, HALF | FULL), (1800, 0)))
        self.result(camera, "short")
        self.assertEqual(camera.finish(), [])

    def test_mode_off(self):
        camera = run(self.SHOT, mode=OFF)
        self.assertEqual((camera.fed, camera.field("gen")), (0, 0))

    def test_late_stop_confirmation_holds_everything(self):
        camera = run(self.SHOT, until=22000, stop_after=9000)
        self.result(camera, "saved")
        self.assertEqual(camera.finish(), [])
        self.assertEqual(camera.field("hold"), 0)

    def test_profile_exit_is_retried(self):
        camera = run(self.SHOT, until=16000, exit_refusals=4)
        self.result(camera, "saved")
        self.assertEqual((camera.finish(), camera.exits), ([], 5))

    def test_profile_exit_keeps_failing(self):
        camera = run(((1100, HALF), (3000, 0), (30000, HALF), (32000, 0)), until=40000, exit_refusals=16)
        self.assertEqual(camera.finish(), [])
        self.assertGreater(camera.exits, 16)

    def test_profile_entry_refused(self):
        camera = run(self.SHOT, enter_ok=False)
        self.result(camera, "enter")
        self.assertEqual((camera.finish(), camera.fed), ([], 0))

    def test_low_memory(self):
        camera = run(self.SHOT, heap=3 << 20)
        self.result(camera, "low_memory")
        self.assertEqual((camera.finish(), camera.field("gen")), ([], 0))

    def test_encoder_error(self):
        camera = run(self.SHOT, error_at=3000)
        self.result(camera, "encoder")
        self.assertEqual(camera.finish(), [])

    def test_raw_only_photo(self):
        camera = run(self.SHOT, until=40000, photo_id=PHOTO_ID | 1)
        self.result(camera, "no_jpeg")
        self.assertEqual((camera.finish(), len(camera.files)), ([], 1))

    def test_full_card_removes_the_partial_file(self):
        camera = run(self.SHOT, until=9000, write_limit=300000)
        self.result(camera, "write")
        self.assertEqual((camera.finish(), len(camera.files)), ([], 1))

    def test_invalid_final_slot_never_reaches_dma(self):
        end = ID1D + 5 * 0x339800

        class OffsetCamera(Camera):
            def advance(self, ms):
                super().advance(ms)
                if self.events and self.events[-1][0] == 0x100EDC2C:
                    for i in range(2):
                        d = EVENT + i * 0x68 + 0x2C
                        if self.get(d) == end - 0x339800:
                            self.put(d, end - 256, end - 256 + 0x226500)

        for mode in (PROBE, LIVE):
            c = OffsetCamera(self.SHOT)
            c.set("mode", mode)
            c.ticks(9000)
            self.assertTrue(c.copies)
            for src, *_, length in c.copies:
                if ID1D <= src < ID2E:
                    self.assertLessEqual(src + length, end)
            self.assertEqual(c.finish(), [])

    def test_access_unit_overrun_fails_before_dma(self):
        class BadAU(Camera):
            def kick(self):
                rc = super().kick()
                if rc and self.emitted > 60:
                    batch = next(e[2] for e in self.events if len(e) == 3 and e[1] == 0x420B0003)
                    self.put(batch + 8, ID2E + (192 << 20) - 64, 128)
                return rc

        c = BadAU(self.SHOT)
        c.set("mode", LIVE)
        c.ticks(9000)
        self.result(c, "clip")
        self.assertEqual(c.finish(), [])
        self.assertNotIn(DST_JPG, c.files)

    def test_create_error_does_not_truncate_or_delete(self):
        class CreateError(Camera):
            def file_open(self, path, flags):
                if self.text(path) == DST_JPG:
                    if flags == 0:
                        return -1
                    if flags == 0x101:
                        return 0x80001001
                return super().file_open(path, flags)

        c = CreateError(self.SHOT)
        c.files[DST_JPG] = b"existing"
        c.set("mode", LIVE)
        c.ticks(9000)
        self.result(c, "write")
        self.assertEqual(c.files, {DST_JPG: b"existing", SRC_JPG: shared()["jpeg"]})
        self.assertEqual(c.finish(), [])

    def test_nonidle_profile_recovery_returns_to_worker(self):
        c = run(self.SHOT, shot_ms=30000, until=9000)
        self.assertLess(c.now, 9500)
        self.assertEqual((c.field("step"), c.field("owned"), c.exits, c.profile()), (0, 1, 0, 3))
        self.assertEqual(c.call(c.f["functions"]["lp_status"], c.state), 2)
        self.assertEqual(c.call(c.f["functions"]["lp_select"], c.state, OFF), 0)
        self.assertEqual(c.field("mode"), LIVE)
        c.ticks(39000)
        self.assertEqual(c.finish(), [])
        self.assertEqual(c.exits, 1)

    def test_stop_timeout_keeps_profile_until_confirmation(self):
        c = run(self.SHOT, stop_after=22000, until=21000)
        self.assertLess(c.now, 21500)
        self.assertEqual((c.field("hold"), c.field("owned"), c.exits, c.profile()), (1, 1, 0, 3))
        c.ticks(31000)
        self.assertEqual(c.finish(), [])
        self.assertEqual(c.field("hold"), 0)

    def test_probe_failures_do_not_report_success(self):
        for kind in ("open", "short", "write", "close", "dma", "heap"):
            with self.subTest(kind=kind):
                c = Camera(self.SHOT, heap=1 if kind == "heap" else HEAP_BYTES)
                c.set("mode", PROBE)
                if kind == "open":
                    c.calls[0x102C63D4] = lambda: -1
                elif kind == "short":
                    c.calls[0x102C647A] = lambda fd, buf, n, done: c.put(done, n-1)
                elif kind == "write":
                    c.options["write_limit"] = 0
                elif kind == "close":
                    c.calls[0x102C63FE] = lambda fd: c.file_close(fd) or 1
                elif kind == "dma":
                    c.calls[0x101E072E] = lambda: 1
                c.ticks(8000)
                self.result(c, "low_memory" if kind == "heap" else "write")
                self.assertEqual(c.finish(), [])
                self.assertNotIn(r"A:\WL_LIVE.YUV", c.files)

    def test_existing_file_is_kept(self):
        camera = Camera(self.SHOT)
        camera.files[DST_JPG] = b"old"
        camera.set("mode", LIVE)
        camera.ticks(9000)
        self.assertEqual(camera.files[DST_JPG], b"old")
        self.assertIn(DST_JPG_NEXT, camera.files)

    def test_probe(self):
        camera = run(((1100, HALF), (4000, 0)), mode=PROBE)
        self.result(camera, "probe")
        self.assertEqual((camera.finish(), camera.fed), ([], 0))
        self.assertEqual(len(camera.files["A:\\WL_LIVE.YUV"]), 0x339800)
        self.assertAlmostEqual(camera.field("fps10"), 300, delta=20)
        camera = run(((1100, HALF), (4000, 0)), mode=PROBE, frames=False)
        self.result(camera, "no_frames")
        self.assertEqual(camera.finish(), [])

    def test_busy_camera_is_left_alone(self):
        cases = (
            ("view_kind", lambda c: c.byte(VIEW_KIND, 1)),
            ("ui_phase", lambda c: c.byte(UI_PHASE, 0)),
            ("overlay0", lambda c: c.put(OVERLAY_BUSY0, 1)),
            ("overlay1", lambda c: c.put(OVERLAY_BUSY1, 1)),
            ("keep_p3", lambda c: c.byte(KEEP, 1)),
            ("enc", lambda c: c.byte(ENC, 1)),
            ("file_slot0", lambda c: c.put(FILE_SLOT, 1)),
            ("file_slot1", lambda c: c.put(FILE_SLOT + 4, 1)),
            ("pending", lambda c: c.put(PENDING, 1)),
            ("phase", lambda c: c.byte(PHASE, 4)),
            ("profile", lambda c: c.byte(PROFILE, 3)),
            ("pre_mode", lambda c: c.put(PRE_MODE, 1)),
            ("movie_attr", lambda c: c.options.__setitem__("movie_attr", 1)),
            ("card_ready", lambda c: c.options.__setitem__("card_ready", 0)),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                camera = Camera(self.SHOT)
                mutate(camera)
                camera.set("mode", LIVE)
                camera.ticks(4000)
                self.result(camera, "not_ready")
                self.assertEqual(camera.field("gen"), 0)

    def test_icon_and_status(self):
        camera = Camera()
        status = lambda: camera.call(camera.f["functions"]["lp_status"], camera.state)
        icon = lambda: camera.call(camera.f["functions"]["lp_icon"], camera.state)
        self.assertEqual((status(), icon()), (0, 0))
        camera.set("mode", LIVE)
        self.assertEqual((status(), icon()), (1, 1))
        for step in range(1, 7):
            camera.set("step", step)
            self.assertEqual((status(), icon()), (2, 1))
        camera.set("step", 0)
        camera.set("result", RESULT["no_jpeg"])
        self.assertEqual((status(), icon()), (3 + RESULT["no_jpeg"], 1))
        camera.set("mode", OFF)
        self.assertEqual(icon(), 0)
        camera.set("mode", LIVE)
        camera.set("hold", 1)
        self.assertEqual((status(), icon()), (3, 0))

    # --- Stock C 1.81 hook site replays ---
    def site(self, start, end, armed, stock=(), **registers):
        camera = Camera()
        camera.set("armed", armed)
        camera.seen = []
        for address, value in stock:
            def record(a, b, c, d, value=value):
                camera.seen.append((a, b, c, d))
                return value
            camera.calls[address] = record
        camera.stock.update(range(start, start + 16))
        reg_map = dict(
            r0=UC_ARM_REG_R0, r4=UC_ARM_REG_R4, r5=UC_ARM_REG_R5,
            r8=UC_ARM_REG_R8, r9=UC_ARM_REG_R9, r10=UC_ARM_REG_R10,
        )
        for name, value in registers.items():
            camera.u.reg_write(reg_map[name], value)
        camera.u.reg_write(UC_ARM_REG_SP, STACK)
        camera.u.emu_start(start | 1, end, count=4000)
        self.assertEqual(
            (camera.unsafe, camera.u.reg_read(UC_ARM_REG_PC), camera.u.reg_read(UC_ARM_REG_SP)),
            ([], end, STACK),
        )
        return camera

    def test_source_gate(self):
        for armed, wanted, calls in ((0, 0, 1), (1, 1, 0)):
            camera = self.site(lp.GATE, lp.GATE + 10, armed, ((0x100992C0, 0),), r5=SCRATCH, r4=SCRATCH)
            self.assertEqual((camera.u.reg_read(UC_ARM_REG_R0), len(camera.seen)), (wanted, calls))

    def test_rate_columns(self):
        # C 1.81 COL1/COL2 pass r9 (sb) as arg 0, NOT Z30's r10.
        for start, end, call, index in (
            (lp.COL1, lp.COL1 + 10, 0x1009AA80, 1),
            (lp.COL2, lp.COL2 + 10, 0x1009AA80, 1),
            (lp.COL3, lp.COL3 + 12, 0x100E6680, 2),
        ):
            for armed, wanted in ((0, 0), (1, 4)):
                camera = self.site(start, end, armed, ((call, 0x77),), r0=SCRATCH + 0x500, r4=SCRATCH + 0x600, r9=0x55)
                self.assertEqual(camera.seen[0][index], wanted)
                self.assertEqual(camera.seen[0][0], 0x55 if index == 1 else 0)
                self.assertEqual(camera.u.reg_read(UC_ARM_REG_R0), 0x77)

    def test_frame_hook(self):
        for armed, wanted in ((0, (1920, 1080)), (1, (1632, 1088))):
            camera = self.site(lp.FRAME, lp.FRAME + 12, armed, r8=1920)
            self.assertEqual(struct.unpack("<2H", camera.u.mem_read(STACK + 0x10, 4)), wanted)

    def test_stock_frame_descriptor_replay(self):
        for armed, expected in ((0, (1920, 1080, 1920, 0x226500)), (1, (1632, 1088, 1664, 0x226500))):
            camera = Camera()
            camera.set("armed", armed)
            camera.stock.update(range(0x10144CAC, 0x10144D98))
            camera.stock.update(range(0x101449B8, 0x10144B06))
            desc = SCRATCH + 0x6000
            pool_ptr = SCRATCH + 0x6100
            ctx = SCRATCH + 0x6200
            camera.zero(desc, 0x80)
            camera.zero(pool_ptr, 0x20)
            camera.zero(ctx, 0x500)
            camera.put(desc + 4, pool_ptr)
            camera.put(pool_ptr, 0xEDE3B000)
            camera.call(0x10144CAC, desc, ctx)
            pitch, _, _, _, width, height = struct.unpack("<6H", camera.u.mem_read(desc + 0x1A, 12))
            y, uv = camera.get(desc + 0x2C, 2)
            self.assertEqual((width, height, pitch, uv - y), expected)

    def test_encoder_size_hook(self):
        for square, wanted in ((0, (1920, 1080)), (1, (1632, 1088))):
            camera = Camera()
            camera.set("square", square)
            camera.stock.update(range(lp.ENCODER, lp.ENCODER + 20))
            camera.u.reg_write(UC_ARM_REG_SP, STACK)
            camera.u.emu_start(lp.ENCODER | 1, 0x102C75B0, count=100)
            self.assertEqual((camera.u.reg_read(UC_ARM_REG_LR), camera.u.reg_read(UC_ARM_REG_R3)), wanted)

    def test_stop_timer_hook(self):
        for stopping, wanted in ((0, 3000), (1, lp.STOP_MS)):
            camera = Camera()
            camera.set("stopping", stopping)
            camera.seen = []
            camera.calls[0x1020DA08] = lambda a, b: camera.seen.append((a, b))
            camera.stock.update(range(lp.TIMER, lp.TIMER + 14))
            camera.u.reg_write(UC_ARM_REG_SP, STACK)
            camera.u.emu_start(lp.TIMER | 1, lp.TIMER + 10, count=100)
            self.assertEqual(camera.seen, [(0xC1D6F704, wanted)])

    def test_queue_hook_keeps_the_stock_result(self):
        for armed in (0, 1):
            camera = Camera()
            camera.set("armed", armed)
            camera.stock.update(range(0x100EDC2C, 0x100EDC5E))
            for i in range(2):
                camera.put(EVENT + i * 0x68 + 0x2C, 0x1000 + i)
            camera.call(0x100EDC2C, 3, EVENT, 2, SCRATCH + 0x3000)
            self.assertEqual([camera.get(SCRATCH + 0x3000 + i * 0x40 + 12) for i in range(2)], [0x1000, 0x1001])
            self.assertEqual(camera.get(SCRATCH + 0x3000 + 0x100 + 12), 1)
            camera.call(0x100EDC2C, 3, 0, 2, SCRATCH + 0x3000)

    def test_photo_hook_keeps_the_stock_call(self):
        camera = Camera()
        camera.set("watch", 1)
        camera.seen = []
        camera.calls[0x10101010] = lambda a, b: camera.seen.append((a, b))
        camera.stock.update(range(lp.LEAVE, lp.LEAVE + 10))
        camera.put(EVENT + 0x14, 0x10101011)
        camera.put(EVENT + 0x400 + 0xB0, PHOTO_ID)
        camera.u.reg_write(UC_ARM_REG_R4, EVENT + 0x400)
        camera.u.reg_write(UC_ARM_REG_R5, EVENT)
        camera.u.reg_write(UC_ARM_REG_SP, STACK)
        camera.u.emu_start(lp.LEAVE | 1, lp.LEAVE + 10, count=2000)
        self.assertEqual(
            (camera.unsafe, camera.seen, camera.field("photo_id")),
            ([], [(0x041A0031, EVENT + 0x400)], PHOTO_ID),
        )

    def test_lp_osd_badge_and_cleanup(self):
        camera = Camera()
        u = camera.u
        u.mem_map(0x20144000, 0x2000)
        fb = 0xC6000000
        fb_hw = 0x35A5F200
        u.mem_map(fb, 720 * 480 * 4)
        u.mem_map(fb_hw & ~0xFFF, (720 * 480 * 4 + 0x2000 + 0xFFF) & ~0xFFF)
        dim = SCRATCH + 0x7000
        handle = 0x55
        u.mem_write(0x20145200, struct.pack("<I", 1))
        u.mem_write(0xC1825B01, b"\0")
        u.mem_write(0xC1823DA0, struct.pack("<I", handle))
        u.mem_write(dim, struct.pack("<I", 720 | (480 << 16)))
        # Neighbor pixel inside pc_icon area (x=50, y=45) must stay untouched.
        neighbor = fb + (45 * 720 + 50) * 4
        u.mem_write(neighbor, struct.pack("<I", 0xFF48FF80))
        flushes = []
        cleans = []
        cur_fb = [fb]
        camera.calls[0x1044B652] = lambda a: dim
        camera.calls[0x1021553E] = lambda h: cur_fb[0] if h == handle else 0
        camera.calls[0x1044DDF2] = lambda a: flushes.append(a) or 0
        camera.calls[0x1002C1E4] = lambda addr, n: cleans.append((addr, n)) or 0
        osd_fn = camera.f["functions"]["lp_osd"]
        # Mode OFF -> no draw, no flush, no clean.
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(flushes, [])
        self.assertEqual(cleans, [])
        # Mode LIVE -> green badge drawn at (70..83, 41..54), localized clean < 40 KiB.
        camera.set("mode", LIVE)
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(flushes, [])
        self.assertEqual(len(cleans), 1)
        self.assertLess(cleans[0][1], 40960)
        center = struct.unpack("<I", u.mem_read(fb + (47 * 720 + 76) * 4, 4))[0]
        self.assertEqual(center, 0xFF48FF80)
        # Unchanged repeat call -> zero cleans.
        cleans.clear()
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(cleans, [])
        # Real-HW cached LCD FB alias 0x35a5f200 -> accepted and cleaned locally.
        cur_fb[0] = fb_hw
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(len(cleans), 1)
        self.assertLess(cleans[0][1], 40960)
        self.assertEqual(struct.unpack("<I", u.mem_read(fb_hw + (47 * 720 + 76) * 4, 4))[0], 0xFF48FF80)
        cleans.clear()
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(cleans, [])
        # Switch back to RAM FB, mode PROBE -> cyan badge.
        cur_fb[0] = fb
        camera.set("mode", PROBE)
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(len(cleans), 1)
        center = struct.unpack("<I", u.mem_read(fb + (47 * 720 + 76) * 4, 4))[0]
        self.assertEqual(center, 0xFF48E0FF)
        # Step busy -> amber badge.
        cleans.clear()
        camera.set("step", 2)
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(len(cleans), 1)
        center = struct.unpack("<I", u.mem_read(fb + (47 * 720 + 76) * 4, 4))[0]
        self.assertEqual(center, 0xFFFFC820)
        # EVF active -> no-op.
        u.mem_write(0xC1825B01, b"\1")
        cleans.clear()
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(cleans, [])
        # LCD back, mode OFF -> clears both FBs without touching pc_icon neighbor.
        u.mem_write(0xC1825B01, b"\0")
        camera.set("step", 0)
        camera.set("mode", OFF)
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(len(cleans), 1)
        self.assertLess(cleans[0][1], 40960)
        center = struct.unpack("<I", u.mem_read(fb + (47 * 720 + 76) * 4, 4))[0]
        self.assertEqual(center, 0)
        self.assertEqual(struct.unpack("<I", u.mem_read(neighbor, 4))[0], 0xFF48FF80)
        cur_fb[0] = fb_hw
        cleans.clear()
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(len(cleans), 1)
        self.assertEqual(struct.unpack("<I", u.mem_read(fb_hw + (47 * 720 + 76) * 4, 4))[0], 0)
        cleans.clear()
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(cleans, [])
        self.assertEqual(flushes, [])

    def test_lp_export_lplog(self):
        camera = Camera()
        u = camera.u
        u.mem_write(0xC180FFE4, b"\1")
        camera.set("mode", LIVE)
        camera.set("installed", 1)
        camera.set("step", 3)
        camera.set("result", RESULT["saved"])
        camera.set("hold", 1)
        camera.set("owned", 2)
        camera.set("sessions", 5)
        camera.set("saved", 4)
        camera.set("fps10", 241)
        camera.set("id1d", 0xC4000000)
        camera.set("id2e", 0xC5000000)
        camera.set("id34", 0xD5000000)
        camera.set("fed", 72)
        camera.set("real", 70)
        camera.set("au_count", 68)
        camera.set("copy_errors", 1)
        camera.set("error", 7)
        # Populate 70 wrapped trace entries (indices 0..69 -> ring wraps over last 64: 6..69).
        th_addr = camera.state + camera.f["fields"]["trace_head"]
        tr_addr = camera.state + camera.f["fields"]["trace"]
        u.mem_write(th_addr, struct.pack("<4I", 0, 70, 0, 0))
        for seq in range(70):
            idx = seq & 511
            entry = (seq + 1, 1000 + seq, 0xAA00 + seq, seq, seq * 2, seq * 3, 0, 0)
            u.mem_write(tr_addr + idx * 32, struct.pack("<8I", *entry))
        log_path = camera.f["log_path"]
        rc = camera.call(camera.f["functions"]["lp_export"], camera.state, log_path, check_abi=True)
        self.assertEqual(rc, 1)
        data = camera.files["A:\\ZFC\\LPLOG.BIN"]
        self.assertEqual(len(data), 2176)
        w = struct.unpack("<" + "I" * (2176 // 4), data)
        self.assertEqual(w[0], 0x314C504C)
        self.assertEqual(w[1], 1)
        self.assertEqual(w[2], 2176)
        self.assertEqual(w[3:20], (LIVE, 1, 3, RESULT["saved"], 1, 2, 5, 4, 241,
                                    0xC4000000, 0xC5000000, 0xD5000000, 72, 70, 68, 1, 7))
        self.assertEqual(w[22], 70)
        self.assertEqual(w[23], 64)
        h = 0
        for i, val in enumerate(w):
            if i != 31:
                h = ((h * 33) ^ val) & 0xFFFFFFFF
        self.assertEqual(w[31], h)
        # Verify chronological ordering of the last 64 trace records (seq 6..69).
        for i in range(64):
            seq = 6 + i
            rec = w[32 + i * 8 : 32 + (i + 1) * 8]
            self.assertEqual(rec, (seq + 1, 1000 + seq, 0xAA00 + seq, seq, seq * 2, seq * 3, 0, 0))

    def test_chained_leave_hook_with_precapture(self):
        from zfc_prism.loader import precapture as pre
        s = shared()
        plan = Plan(s["stock"], tail_base=TAIL, card=True)
        lp.install(plan, s["compiled"], alone=False, defer_boot=True)
        pre_state = plan.alloc(bytes(0x100))
        pc_leave = plan.alloc(b"\x01\x20\x70\x47", is_code=True)  # movs r0,#1; bx lr
        pc_ack = plan.alloc(b"\x70\x47", is_code=True)            # bx lr
        # Stub precapture feature dict minimally to test LEAVE chaining bytes.
        plan.features["precapture"] = dict(state=pre_state)
        pre_calls = []
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(0x10000000, 0x3000000)
        u.mem_write(BASE, s["stock"])
        u.mem_map(TAIL, 0x20000)
        u.mem_map(0xC1800000, 0x2000000)
        # Assemble the exact precapture LEAVE chain directly with our compiled lp_photo.
        lp_f = plan.features["live_photo"]
        from zfc_prism.assembly import assemble, constant, invoke, jump
        stub = plan.address
        asm = (
            f"{constant('r0', lp_f['state'])} mov r1,r4; {invoke(lp_f['functions']['lp_photo'])}"
            f"{constant('r0', pre_state)} mov r1,r4; {invoke(pc_leave)}"
            f"push {{r0,r1}}; mov r1,r4; {constant('r0', 0x041A0031)}"
            f"ldr r2,[r5,#0x14]; blx r2; pop {{r1,r2}};"
            f"{constant('r0', pre_state)} {invoke(pc_ack)} {constant('lr', lp.LEAVE + 11)} bx lr;"
        )
        plan.alloc(assemble(asm, stub), is_code=True)
        plan.edit(lp.LEAVE, jump(lp.LEAVE, stub, 10), "chained_leave", expected=bytes.fromhex(lp.SITES[lp.LEAVE]), is_code=True)
        u.mem_write(TAIL, bytes(plan.tail))
        for edit in plan.edits:
            u.mem_write(BASE + edit.offset, edit.replacement)
        u.mem_write(lp_f["state"] + s["fields"]["watch"], struct.pack("<I", 1))
        u.mem_write(EVENT + 0x14, struct.pack("<I", 0x10101011))
        u.mem_write(EVENT + 0x400 + 0xB0, struct.pack("<I", PHOTO_ID))
        def on_code(uc, pc, size, _):
            if pc == 0x10101010:
                pre_calls.append(("stock", uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        u.hook_add(UC_HOOK_CODE, on_code, begin=0x10101010, end=0x10101010)
        u.reg_write(UC_ARM_REG_R4, EVENT + 0x400)
        u.reg_write(UC_ARM_REG_R5, EVENT)
        u.reg_write(UC_ARM_REG_SP, STACK)
        u.emu_start(lp.LEAVE | 1, lp.LEAVE + 10, count=4000)
        got_id = struct.unpack("<I", u.mem_read(lp_f["state"] + s["fields"]["photo_id"], 4))[0]
        self.assertEqual((got_id, pre_calls), (PHOTO_ID, [("stock", 0x041A0031, EVENT + 0x400)]))

    def test_lp_osd_visible_over_aspect_mask(self):
        camera = Camera()
        u = camera.u
        u.mem_map(0x20144000, 0x2000)
        fb = 0xC6000000
        u.mem_map(fb, 720 * 480 * 4)
        dim = SCRATCH + 0x7000
        handle = 0x55
        shade = 0xB8000000
        u.mem_write(dim, struct.pack("<I", 720 | (480 << 16)))
        u.mem_write(0xC1823DA0, struct.pack("<I", handle))
        u.mem_write(0xC1825B01, b"\0")
        u.mem_write(0x20145200, struct.pack("<I", 1))
        u.mem_write(fb, struct.pack("<I", shade) * (720 * 480))
        flushes = []
        cleans = []
        camera.calls[0x1044B652] = lambda a: dim
        camera.calls[0x1021553E] = lambda h: fb if h == handle else 0
        camera.calls[0x1044DDF2] = lambda a: flushes.append(a) or 0
        camera.calls[0x1002C1E4] = lambda addr, n: cleans.append((addr, n)) or 0
        osd_fn = camera.f["functions"]["lp_osd"]

        # Mode LIVE over XPAN top shade (0xb8000000) draws green badge visibly with partial clean only.
        camera.set("mode", LIVE)
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(flushes, [])
        self.assertEqual(len(cleans), 1)
        self.assertLess(cleans[0][1], 40960)
        px = lambda x, y: struct.unpack("<I", u.mem_read(fb + (y * 720 + x) * 4, 4))[0]
        self.assertEqual(px(76, 47), 0xFF48FF80)
        self.assertEqual(px(76, 41), 0xFF48FF80)
        self.assertEqual(px(70, 41), shade)  # corner outside ring stays shade

        # Repeat draw is skipped with zero cleans.
        cleans.clear()
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(cleans, [])

        # Mode OFF clears only badge pixels back to 0, leaving surrounding shade untouched.
        camera.set("mode", OFF)
        camera.call(osd_fn, camera.state, check_abi=True)
        self.assertEqual(len(cleans), 1)
        self.assertEqual(px(76, 47), 0)
        self.assertEqual(px(76, 41), 0)
        self.assertEqual(px(70, 41), shade)
        self.assertEqual(flushes, [])

    def test_lp_tick_idle_auto_export_and_evf_log(self):
        camera = Camera()
        u = camera.u
        u.mem_write(0xC180FFE4, b"\1")
        u.mem_write(0xC1823D37, b"\1")
        u.mem_write(0xC182CF20, b"\x12")
        u.mem_write(0xC18A9E01, b"\x09")
        u.mem_write(0xC18895C0, struct.pack("<II", 0, 0))
        u.mem_write(0xC18AA618, struct.pack("<I", 0))
        # Fake view struct with evf_calls at offset 152 and stubbed view_export function.
        view_ptr = SCRATCH + 0x7400
        u.mem_write(view_ptr + 152, struct.pack("<I", 0))
        view_fn = 0x1044B660
        view_calls = []
        camera.calls[view_fn] = lambda vp: view_calls.append(vp) or 1
        camera.set("view_ptr", view_ptr)
        camera.set("view_export_fn", view_fn | 1)
        camera.set("mode", LIVE)
        tick_fn = camera.f["functions"]["lp_tick"]

        # While holding half-press, idle auto-export must not run.
        camera.ms = 1000
        u.mem_write(0xC18EBB60, struct.pack("<I", camera.ms))
        u.mem_write(KEYS + 4, struct.pack("<I", HALF))
        camera.call(tick_fn, camera.state, check_abi=True)
        self.assertNotIn("A:\\ZFC\\LPLOG.BIN", camera.files)
        self.assertEqual(view_calls, [])

        # Release shutter while idle -> writes initial LPLOG.BIN with live gate telemetry.
        u.mem_write(KEYS + 4, struct.pack("<I", 0))
        camera.call(tick_fn, camera.state, check_abi=True)
        self.assertIn("A:\\ZFC\\LPLOG.BIN", camera.files)
        w = struct.unpack("<" + "I" * (2176 // 4), camera.files["A:\\ZFC\\LPLOG.BIN"])
        self.assertEqual(w[28], 1000)
        self.assertEqual((w[29] >> 8) & 0xFF, 0x12)
        self.assertEqual((w[29] >> 16) & 0xFF, 1)
        self.assertEqual(view_calls, [])

        # Advance trace_head[1] (with published trace entry seq=1) and evf_calls before throttle window.
        u.mem_write(camera.state + camera.f["fields"]["trace"], struct.pack("<8I", 1, 10, 2500, 0, 0, 0, 0, 0))
        u.mem_write(camera.state + camera.f["fields"]["trace_head"] + 4, struct.pack("<I", 1))
        u.mem_write(view_ptr + 152, struct.pack("<I", 3))
        del camera.files["A:\\ZFC\\LPLOG.BIN"]
        camera.ms = 2500
        u.mem_write(0xC18EBB60, struct.pack("<I", camera.ms))
        camera.call(tick_fn, camera.state, check_abi=True)
        self.assertNotIn("A:\\ZFC\\LPLOG.BIN", camera.files)
        # First EVF export runs immediately once evf_calls > 0.
        self.assertEqual(view_calls, [view_ptr])

        # After 2000 ms throttle, LPLOG.BIN auto-exports again with updated trace_head[1]=1.
        camera.ms = 3100
        u.mem_write(0xC18EBB60, struct.pack("<I", camera.ms))
        camera.call(tick_fn, camera.state, check_abi=True)
        w2 = struct.unpack("<" + "I" * (2176 // 4), camera.files["A:\\ZFC\\LPLOG.BIN"])
        self.assertEqual(w2[22], 1)
        self.assertEqual(w2[28], 3100)
        # EVF export is throttled for 5000 ms even if evf_calls grows.
        u.mem_write(view_ptr + 152, struct.pack("<I", 7))
        camera.ms = 7000
        u.mem_write(0xC18EBB60, struct.pack("<I", camera.ms))
        camera.call(tick_fn, camera.state, check_abi=True)
        self.assertEqual(view_calls, [view_ptr])
        camera.ms = 7600
        u.mem_write(0xC18EBB60, struct.pack("<I", camera.ms))
        camera.call(tick_fn, camera.state, check_abi=True)
        self.assertEqual(view_calls, [view_ptr, view_ptr])


if __name__ == "__main__":
    unittest.main()
