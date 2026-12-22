"""Relocated M15 Thumb, simulated lens, SD and DISP snapshot."""
import pytest

from test_m14 import Camera, ROOT, SP, LR, R0, PC, STACK, END, words
from zfc_prism.loader.view_assist import SITES

CFG = r"A:\ZFC\VIEWCFG.BIN"
DESC, ENTRY = 0xc182bf28, 0xc182bef8
SNAP = 0xc2016c84


@pytest.fixture
def view():
    c = Camera(ROOT/"outputs/phase4/m15", "view", SITES)
    c.call("view_init", c.s)
    return c


def run(c, start, end, **regs):
    u = c.uc
    u.reg_write(SP, STACK)
    u.reg_write(LR, END | 1)
    for reg, val in regs.items():
        u.reg_write(R0+int(reg[1:]), val)
    u.emu_start(start | 1, end, count=500)
    assert u.reg_read(PC) == end
    assert u.reg_read(SP) == STACK - (8 if start == 0x10447f4c else 0)


def test_display(view):
    c = view
    c.uc.mem_write(DESC+48, words(ENTRY))
    c.uc.mem_write(ENTRY+36, words(0xc2010000))
    for mm, visible in ((160, 1), (505, 1), (0, 0), (0xffffffff, 0)):
        run(c, 0x10329b22, 0x10329b2c, r4=mm)
        assert c.uc.mem_read(ENTRY+1, 1)[0] == visible
        assert c.uc.reg_read(R0) == 59 and c.read(STACK+4, 3) == (0, 0, 0)
    for mask in (12, 15, 0, 4):
        assert c.read(0xc182a3f0, 9) == (mask*0x111,)*9
        for page in range(4):
            on = mask & (1 << page)
            c.uc.mem_write(SNAP+0x192, bytes([page]))
            run(c, 0x10447f4c, 0x10447f5a if on else 0x10447f80)
            run(c, 0x1036da14, 0x1036da1e if on else 0x1036da26, r0=SNAP)
        c.call("view_action", c.s, 3)


def test_photo_video_and_settings(view):
    c = view
    c.uc.mem_write(0x10163232, bytes.fromhex("00207047"))  # simulated native check
    for pattern in (0, 1, 2):
        for movie, flags in ((0, 0), (0, 0x20), (1, 0)):
            enabled = movie or (pattern and not flags)
            c.uc.mem_write(STACK+60, words(1))
            run(c, 0x101765d4, 0x101765e0 if enabled else 0x10176608,
                r0=3, r5=movie, r6=flags)
            request = c.read(STACK+60)[0]
            assert request == (pattern+512 if enabled and not movie else 1)
            run(c, 0x101766fe, 0x1017670c if enabled else 0x10176734,
                r0=3, r5=movie, r6=flags)
            run(c, 0x1044739e, 0x104473aa, r0=request, r8=7)
            assert c.uc.reg_read(R0+8) == (1 if request > 255 else 7)
            assert c.uc.reg_read(R0) == request & 255
        c.call("view_action", c.s, 1)
    for row in (0, 1, 2, 3):
        c.call("view_action", c.s, row)
    cfg = c.files[CFG]
    c.call("view_init", c.s)
    assert c.read(c.s+8, 6) == (0x301, 15, 2, 1, 2, 2)
    for bad in (cfg[:-1], cfg[:-1]+b"\0", cfg+b"x"):
        c.files[CFG] = bad
        c.call("view_init", c.s)
        assert c.read(c.s+8, 6) == (0, 12, 1, 0, 1, 1)
