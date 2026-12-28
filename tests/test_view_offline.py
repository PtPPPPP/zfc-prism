"""Firmware-free display tests. Compile the combined menu, stub only the native APIs."""
from __future__ import annotations

from hashlib import sha256
import struct
from functools import lru_cache

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1

from test_m16 import CODE_BASE, MEDIA_DIR, RAM_BASE, _call, _make_uc
from zfc_prism.loader.lut_combo import compile_thumb_kernel

MENU = RAM_BASE + 0x10000
VIEW = MENU + 896
WORK = RAM_BASE + 0x20000
CTX = RAM_BASE + 0x30000
FB = 0x35A5F200
SCR = 0xC1825B01
PIPE = 0x20144000
HIST = 0xC182A3BC
Y = RAM_BASE + 0x100000
UV = RAM_BASE + 0x200000
CLEAN, DIM, CANVAS = 0x1002C1E4, 0x1044B652, 0x1021553E
SCALE, VIEWPORT, EVF_HANDLE = 0x10236174, 0xC2017738, 0xC1823D9C + 16
SHADE, LINE = 0xB8000000, 0xE8FFFFFF
RECT = ((475, 269, 675, 370), (617, 316, 817, 417))
# Complete canvases from 7754ec6 with Panel's deterministic NV16 input.
RGB_ORIGINAL = (
    ("a09f78c41649ebac604a20fc5f7f6259ab719a3456a3767465e181ca0c20ea7f",
     "dcd9012eb15749457cac3128558ef073a010eb5d3628900b650bf67900525f8a"),
    ("0e34a8115ddc0c9871d8340990511befc135629f7c298c335a8fb6db00bc51eb",
     "8bfe96977dee13808480bf6181e1ff1c8b53a7489d510be773a560441c1cc03e"),
)


@lru_cache(maxsize=1)
def menu_kernel():
    names = ("zfc_menu_action", "zfc_menu_fill_page", "view_mask_overlay", "view_scope_render", "view_export")
    return compile_thumb_kernel(
        MEDIA_DIR, ("zfc_menu16.c", "dma640_clean.S"), names[0], names,
        no_jump_tables=True, defines=("CAPTURE_OPTIONS", "FN_RECIPE", "M17", "BATCH3", "LIVE_PHOTO"),
    )


@pytest.fixture(scope="module")
def menu():
    return menu_kernel()


class Panel:
    def __init__(self, kernel, screen):
        raw, self.symbols = kernel
        self.screen = screen
        self.width, self.height = ((720, 480), (960, 540))[screen]
        self.size = self.width * self.height * 4
        self.cleaned = []
        self.writes = 0
        self.calls = {CLEAN: self.clean, DIM: lambda a, b: CTX + 64, CANVAS: lambda a, b: FB,
                      SCALE: self.scale}
        u = self.uc = _make_uc(raw, tuple(self.calls))
        for addr in self.calls:
            u.hook_add(UC_HOOK_CODE, self._stub, begin=addr, end=addr)
        u.mem_map(0xC1800000, 0x900000)
        u.mem_map(0x20140000, 0x10000)
        u.mem_map(FB & ~4095, 0x200000)
        self.put(CTX + 40, 1)
        self.put(CTX + 64, 720 | (480 << 16))
        self.put(VIEW + 60, 1, 0, WORK)
        self.put(VIEW + 104, WORK + 0x3000)
        u.mem_write(SCR, bytes([screen]))
        self.put(0xC1823D9C + (16 if screen else 4), 0x55)
        self.put(0xC182A3EC + 48, HIST)
        self.rect(*RECT[screen])
        self.put(PIPE + 0x1200, 0x11)
        self.put(PIPE + 0x110, 1)
        self.put(PIPE + 0x200, 0x10300100, 720 | (480 << 16))
        self.put(PIPE + 0x210, Y)
        self.put(PIPE + 0x220, UV)
        self.put(PIPE + 0x240, 768)
        self.put(PIPE + 0x250, 768)
        u.mem_write(Y, bytes(range(256)) * (768 * 480 // 256))
        u.mem_write(UV, b"\x60\xaa" * (768 * 480 // 2))

    def put(self, address, *values):
        self.uc.mem_write(address, struct.pack(f"<{len(values)}I", *values))

    def rect(self, *coords):
        self.uc.mem_write(HIST + 10 + self.screen * 8, struct.pack("<4H", *coords))

    def _write(self, u, access, address, size, value, data):
        self.writes += size

    def _stub(self, u, address, size, data):
        result = self.calls[address](u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))
        u.reg_write(UC_ARM_REG_R0, result or 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def clean(self, address, size):
        assert size and (address | size) & 63 == 0
        assert FB <= address < address + size <= FB + self.size
        self.cleaned.append((address, size))

    def scale(self, src, dst):
        # Identity for an EVF viewport already in native 960 x 540 coordinates.
        assert self.uc.mem_read(src, 4) == self.uc.mem_read(dst, 4) == struct.pack("<2H", 960, 540)
        self.uc.mem_write(dst + 4, bytes(self.uc.mem_read(src + 4, 8)))

    def draw(self, mask_only=False, *, watch_writes=True):
        self.cleaned.clear()
        self.writes = 0
        name = "view_mask_overlay" if mask_only else "view_scope_render"
        # Unicorn 2.1.4 can lose Thumb IT state on predicated stores under
        # a write hook. Check the mask and waveform by pixels and cache calls.
        if mask_only:
            return _call(self.uc, CODE_BASE + self.symbols[name], VIEW)
        if not watch_writes:
            return _call(self.uc, CODE_BASE + self.symbols[name], VIEW, CTX)
        monitor = self.uc.hook_add(UC_HOOK_MEM_WRITE, self._write, begin=FB, end=FB + self.size - 1)
        try:
            return _call(self.uc, CODE_BASE + self.symbols[name], VIEW, CTX)
        finally:
            self.uc.hook_del(monitor)

    def pixel(self, x, y):
        return struct.unpack("<I", self.uc.mem_read(FB + 4 * (y * self.width + x), 4))[0]


@pytest.mark.parametrize("screen", [0, 1])
def test_rgb_steady_frame_and_repaired_widget(menu, screen):
    p = Panel(menu, screen)
    assert p.draw() == 1
    first = bytes(p.uc.mem_read(FB, p.size))
    assert sha256(first).hexdigest() == RGB_ORIGINAL[screen][0]
    assert sum(n for _, n in p.cleaned) == 101 * 224 * 4
    assert p.draw() == 1
    assert (p.writes, p.cleaned) == (0, [])
    x0, y0, x1, y1 = RECT[screen]
    pixel = FB + 4 * ((y0 + 5) * p.width + x0 + 6)
    p.put(pixel, 0)
    assert p.draw() == 1
    assert p.writes == 4 and p.cleaned == [(pixel & ~63, 64)]
    assert p.uc.mem_read(FB, p.size) == first
    p.uc.mem_write(Y, b"\x20" * (768 * 480))
    assert p.draw() == 1 and p.writes
    assert sha256(p.uc.mem_read(FB, p.size)).hexdigest() == RGB_ORIGINAL[screen][1]
    assert p.pixel(x0, y0) == p.pixel(x1 - 1, y1 - 1) == 0xFFA0A0A0


@pytest.mark.parametrize("screen", [0, 1])
@pytest.mark.parametrize("fault", ["full_canvas", "odd_nv12", "invalid_scope", "panel_flip"])
def test_transition_keeps_native_canvas(menu, screen, fault):
    p = Panel(menu, screen)
    if fault == "full_canvas":
        p.rect(0, 0, p.width, p.height)
    elif fault == "odd_nv12":
        p.put(PIPE + 0x200, 0x30300104, 720 | (479 << 16))
    elif fault == "invalid_scope":
        p.put(VIEW + 60, 5)
    else:
        def switch(a, b):
            p.uc.mem_write(SCR, bytes([1 - screen]))
            return FB
        p.calls[CANVAS] = switch
    assert p.draw() == 0
    assert not p.writes and not p.cleaned


@pytest.mark.parametrize("fault", ["handle", "bounds", "entry", "screen", "output", "channel"])
def test_rgb_revalidates_after_sampling_and_can_resume(menu, fault):
    p = Panel(menu, 1)

    def change(uc, access, addr, size, value, data):
        if fault == "bounds":
            p.rect(0, 0, p.width, p.height)
        elif fault == "entry":
            p.put(0xC182A3EC + 48, 0)
        elif fault == "handle":
            p.put(0xC1823D9C + 16, 0x66)
        elif fault == "screen":
            uc.mem_write(SCR, b"\0")
        elif fault == "channel":
            p.put(PIPE + 0x110, 0)
        else:
            p.put(PIPE + 0x1200, 0)

    hook = p.uc.hook_add(UC_HOOK_MEM_READ, change, begin=Y, end=Y)
    assert p.draw() == 0 and not p.writes and not p.cleaned
    p.uc.hook_del(hook)
    p.rect(*RECT[1])
    p.put(0xC182A3EC + 48, HIST)
    p.put(0xC1823D9C + 16, 0x55)
    p.uc.mem_write(SCR, b"\x01")
    p.put(PIPE + 0x1200, 0x11)
    p.put(PIPE + 0x110, 1)
    assert p.draw() == 1 and p.writes


@pytest.mark.parametrize("screen", [0, 1])
def test_other_scope_modes_respect_scratch_and_native_bounds(menu, screen):
    p = Panel(menu, screen)
    x0, y0, x1, y1 = RECT[screen]
    guard = bytes(range(64))  # mask history immediately follows the workspace
    p.uc.mem_write(WORK + 8192, guard)
    for scope in (1, 2, 3, 4):
        p.put(VIEW + 60, scope)
        assert p.draw(watch_writes=False) == 1
        assert p.pixel(x0, y0) == p.pixel(x1-1, y1-1) == 0xFFA0A0A0
        assert p.pixel(x0-1, y0) == p.pixel(x1, y1-1) == 0
        assert p.uc.mem_read(WORK + 8192, 64) == guard


@pytest.mark.parametrize("screen", [0, 1])
def test_mask_repair_hud_and_retirement(menu, screen):
    p = Panel(menu, screen)
    w, h = p.width, p.height
    y0 = 30 if screen else 0
    icon = FB + 4 * ((y0 + 12) * w + 11)
    p.put(icon, 0xFFDDCCBB)
    p.put(VIEW + 60, 0, 1)
    p.draw(True)
    assert p.pixel(w // 2, h // 2) == 0
    assert p.pixel(1, y0) == SHADE and p.pixel(1, y0 + 108) == LINE
    pixels = p.uc.mem_read(FB, p.size)
    p.draw(True)
    assert not p.cleaned and p.uc.mem_read(FB, p.size) == pixels
    holes = [FB + 4 * ((y0 + 4 + i) * w + 19) for i in range(4)]
    for addr in holes:
        p.put(addr, 0)
    for _ in range(4):
        p.draw(True)
    assert all(p.pixel(19, y0 + 4 + i) == SHADE for i in range(4))
    p.put(VIEW + 64, 0)
    p.draw(True)
    assert p.pixel(11, y0 + 12) == 0xFFDDCCBB
    p.put(icon, 0)
    assert not any(p.uc.mem_read(FB, p.size))


@pytest.mark.parametrize("interruption", ["handle", "output", "movie", "viewport"])
def test_evf_mask_never_paints_a_retired_canvas_during_viewport_update(menu, interruption):
    p = Panel(menu, 1)
    p.put(VIEW + 60, 0, 1)
    p.uc.mem_write(VIEWPORT, struct.pack("<6H", 960, 540, 60, 60, 900, 480))

    def interrupt(src, dst):
        p.scale(src, dst)
        if interruption == "handle":
            p.put(EVF_HANDLE, 0x66)
        elif interruption == "output":
            p.put(PIPE + 0x1200, 0)
        elif interruption == "movie":
            p.uc.mem_write(0xC2016CC4, b"\1")
        else:
            p.uc.mem_write(VIEWPORT, bytes(12))

    p.calls[SCALE] = interrupt
    p.draw(True)
    assert not p.cleaned and not any(p.uc.mem_read(FB, p.size))
    assert not any(p.uc.mem_read(WORK + 8192, 64))
    p.calls[SCALE] = p.scale
    p.put(EVF_HANDLE, 0x55)
    p.put(PIPE + 0x1200, 0x11)
    p.uc.mem_write(0xC2016CC4, b"\0")
    p.uc.mem_write(VIEWPORT, struct.pack("<6H", 960, 540, 60, 60, 900, 480))
    p.draw(True)
    assert p.pixel(59, 60) == 0 and p.pixel(60, 60) == SHADE
    assert p.pixel(480, 270) == 0
    p.uc.mem_write(VIEWPORT, bytes(12))
    p.draw(True)
    assert p.pixel(59, 60) == SHADE and p.pixel(480, 138) == LINE
    p.put(VIEW + 64, 0)
    p.draw(True)
    assert not any(p.uc.mem_read(FB, p.size))
