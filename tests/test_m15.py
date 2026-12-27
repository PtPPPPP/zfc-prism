"""Relocated M15.2 Thumb, simulated lens, SD, DISP snapshot, hardware scopes & aspect masks."""
import json
import struct
from functools import lru_cache
import pytest

from test_m14 import Camera, ROOT, SP, LR, R0, PC, STACK, END, words
from zfc_prism.loader.view_assist import SITES

CFG = r"A:\ZFC\VIEWCFG.BIN"
DESC, ENTRY = 0xc182bf28, 0xc182bef8
HIST_DESC, HIST_ENTRY = 0xc182a3ec, 0xc182a3bc
SNAP = 0xc2016c84
DISP_MMIO = 0x20144000
OSD_FB = 0x14200000  # Real C 1.81 cached GUI VA alias returned by 0x1021553E
SCR_DIM = 0xc2d80000
LV_Y_DEFAULT = 0xcea00000
LV_UV_DEFAULT = 0xcea80000
LV_Y_POOL0 = 0x8a600000
LV_UV_POOL0 = 0x8a680000
CTX = 0xc2d90000
CW, CH = 720, 480
W, H, YS, US = 720, 480, 768, 768


@lru_cache(maxsize=1)
def _stock():
    return (ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi").read_bytes()


def _native(c, start, stop):
    """Load a native region around the already relocated WLCP edits."""
    pos = start
    for site, raw in sorted(SITES.items()):
        if start <= site < stop:
            c.uc.mem_write(pos, _stock()[pos-0x10020000:site-0x10020000])
            pos = site + len(bytes.fromhex(raw))
    if pos < stop:
        c.uc.mem_write(pos, _stock()[pos-0x10020000:stop-0x10020000])


class ViewCamera(Camera):
    def __init__(self, *args):
        self.cleans = []
        super().__init__(*args)

    def stub(self, u, pc, size, data):
        if pc == 0x1002C1E4:
            assert size == 4  # ARM, not Thumb
            self.cleans.append((u.reg_read(R0), u.reg_read(R0+1)))
        super().stub(u, pc, size, data)

    def viewlog(self):
        symbols = json.loads((ROOT/"outputs/phase4/m15/static.json").read_text())["menu_symbols"]
        self.call(self.fn["view_init"] + symbols["view_export"] - symbols["view_init"], self.s)
        return self.files[r"A:\ZFC\VIEWLOG.BIN"]


@pytest.fixture
def view():
    c = ViewCamera(ROOT / "outputs/phase4/m15", "view", SITES)
    c.call("view_init", c.s)
    return c


def run(c, start, end, **regs):
    u = c.uc
    u.reg_write(SP, STACK)
    u.reg_write(LR, END | 1)
    for reg, val in regs.items():
        u.reg_write(R0 + int(reg[1:]), val)
    u.emu_start(start | 1, end, count=500)
    assert u.reg_read(PC) == end
    assert u.reg_read(SP) == STACK - (8 if start == 0x10447f4c else 0)


def _setup_scope_env(c, *, nv12=False, pool0=False):
    u = c.uc
    _native(c, 0x10236118, 0x102364FE)
    _native(c, 0x1027C000, 0x1027D214)
    lv_y = LV_Y_POOL0 if pool0 else LV_Y_DEFAULT
    lv_uv = LV_UV_POOL0 if pool0 else LV_UV_DEFAULT
    # Map display controller MMIO, scratch buffers, liveview Y/UV, and cached GUI OSD framebuffer.
    for addr, size in (
        (0x20140000, 0x10000),
        (0xc1823000, 0x4000),
        (0xc2d80000, 0x20000),
        (OSD_FB, CW * CH * 4),
        (lv_y, YS * H + 0x1000),
        (lv_uv, US * H + 0x1000),
    ):
        try:
            u.mem_map(addr, (size + 0xfff) & ~0xfff)
        except Exception:
            pass

    # Stub 0x1044b652 (returns ptr to {cw, ch}), 0x1021553e (returns OSD_FB), 0x1044ddf2 (flush noop)
    u.mem_write(SCR_DIM, struct.pack("<2H", CW, CH))
    # movw r0, lo; movt r0, hi; bx lr
    def ret_const(val):
        lo, hi = val & 0xffff, (val >> 16) & 0xffff
        from zfc_prism.assembly import assemble
        return assemble(f"movw r0,#{lo}; movt r0,#{hi}; bx lr;", 0)

    u.mem_write(0x1044b652, ret_const(SCR_DIM))
    u.mem_write(0x1021553e, ret_const(OSD_FB))
    u.mem_write(0x1044ddf2, bytes.fromhex("00207047"))  # movs r0, #0; bx lr

    # LCD screen = 0, disp_ctx[+4] = nonzero handle
    u.mem_write(0xc1825b01, bytes([0]))
    u.mem_write(0xc1823d9c + 4, words(0x12345678))

    # Histogram descriptor rect for LCD: (475, 269)-(675, 370) [200x101]
    u.mem_write(HIST_DESC + 0x30, words(HIST_ENTRY))
    u.mem_write(HIST_ENTRY + 0x0a, struct.pack("<4h", 475, 269, 675, 370))

    # Context visible flag at ctx + 0x28
    u.mem_write(CTX + 0x28, words(1))

    # Configure display controller at 0x20144000, active bank 2 in bits [17:16],
    # and upper flip/mirror/order bits set on +0x200 (like rotated Z fc LCD).
    u.mem_write(DISP_MMIO + 0x1200, words(1))
    u.mem_write(DISP_MMIO + 0x110, words(1))
    u.mem_write(DISP_MMIO + 0x200, words(0x30300104 if nv12 else 0x10300100))
    u.mem_write(DISP_MMIO + 0x204, words(W | (H << 16)))
    u.mem_write(DISP_MMIO + 0x260, words(2 << 16))
    u.mem_write(DISP_MMIO + 0x210 + 8, words(lv_y))
    u.mem_write(DISP_MMIO + 0x220 + 8, words(lv_uv))
    u.mem_write(DISP_MMIO + 0x240, words(YS))
    u.mem_write(DISP_MMIO + 0x250, words(US))

    # Build 8 vertical SMPTE-like color bars (Y, Cb, Cr) from bright left to dark right.
    bars = [
        (235, 128, 128),  # White
        (210, 16, 146),   # Yellow
        (170, 166, 16),   # Cyan
        (145, 54, 34),    # Green
        (106, 202, 222),  # Magenta
        (81, 90, 240),    # Red
        (41, 240, 110),   # Blue
        (16, 128, 128),   # Black
    ]
    yb = bytearray(YS * H)
    uvh = H // 2 if nv12 else H
    ub = bytearray(US * uvh)
    for y in range(H):
        row_y = y * YS
        for x in range(0, W, 2):
            bar = bars[min(7, (x * 8) // W)]
            yb[row_y + x] = bar[0]
            yb[row_y + x + 1] = bar[0]
    for y in range(uvh):
        row_u = y * US
        for x in range(0, W, 2):
            bar = bars[min(7, (x * 8) // W)]
            ub[row_u + x] = bar[1]
            ub[row_u + x + 1] = bar[2]
    u.mem_write(lv_y, bytes(yb))
    u.mem_write(lv_uv, bytes(ub))

    # Ensure scratch buffer is mapped (it's in WLCP arena, already mapped by Camera)
    assert c.read(c.s + 68)[0] != 0


def _clear_osd(c):
    c.uc.mem_write(OSD_FB, bytes(CW * CH * 4))


def _read_osd_words(c):
    raw = c.uc.mem_read(OSD_FB, CW * CH * 4)
    return struct.unpack(f"<{CW * CH}I", raw)


def _run_hist_hook(c, expect_handled):
    u = c.uc
    u.reg_write(SP, STACK)
    u.reg_write(LR, END | 1)
    u.reg_write(R0, CTX)
    target = END if expect_handled else 0x10323562
    u.emu_start(0x10323556 | 1, target, count=5_000_000)
    assert u.reg_read(PC) == target
    if expect_handled:
        assert u.reg_read(SP) == STACK
        assert u.reg_read(R0) == 1
    else:
        assert u.reg_read(SP) == STACK - 56  # push.w {r0-r12, lr} = 14 words


def test_display(view):
    c = view
    c.uc.mem_write(DESC + 48, words(ENTRY))
    c.uc.mem_write(ENTRY + 36, words(0xc2010000))
    for mm, visible in ((160, 1), (505, 1), (0, 0), (0xffffffff, 0)):
        run(c, 0x10329b22, 0x10329b2c, r4=mm)
        assert c.uc.mem_read(ENTRY + 1, 1)[0] == visible
        assert c.uc.reg_read(R0) == 59 and c.read(STACK + 4, 3) == (0, 0, 0)
    for mask in (12, 15, 0, 4):
        assert c.read(0xc182a3f0, 9) == (mask * 0x111,) * 9
        for page in range(4):
            on = mask & (1 << page)
            c.uc.mem_write(SNAP + 0x192, bytes([page]))
            run(c, 0x10447f4c, 0x10447f5a if on else 0x10447f80)
            run(c, 0x1036da14, 0x1036da1e if on else 0x1036da26, r0=SNAP)
        c.call("view_action", c.s, 3)


def test_photo_video_and_settings(view):
    c = view
    c.uc.mem_write(0x10163232, bytes.fromhex("00207047"))  # simulated native check
    for pattern in (0, 1, 2):
        for movie, flags in ((0, 0), (0, 0x20), (1, 0)):
            enabled = movie or (pattern and not flags)
            c.uc.mem_write(STACK + 60, words(1))
            run(c, 0x101765d4, 0x101765e0 if enabled else 0x10176608,
                r0=3, r5=movie, r6=flags)
            request = c.read(STACK + 60)[0]
            assert request == (pattern + 512 if enabled and not movie else 1)
            run(c, 0x101766fe, 0x1017670c if enabled else 0x10176734,
                r0=3, r5=movie, r6=flags)
            run(c, 0x1044739e, 0x104473aa, r0=request, r8=7)
            assert c.uc.reg_read(R0 + 8) == (1 if request > 255 else 7)
            assert c.uc.reg_read(R0) == request & 255
        c.call("view_action", c.s, 1)
    # Cycle rows 0..5 (focal, pattern, level, hist, scope, mask)
    for row in (0, 1, 2, 3, 4, 5):
        c.call("view_action", c.s, row)
    cfg = c.files[CFG]
    assert struct.unpack("<I", cfg[:4])[0] == 0x32574556
    c.call("view_init", c.s)
    assert c.read(c.s + 8, 6) == (0x301, 15, 2, 1, 2, 2)
    assert c.read(c.s + 60, 2) == (2, 1)  # scope=Waveform, mask=XPAN
    # Legacy VEW1 backward compatibility (defaults scope=1, mask=0)
    w1, w2, w3 = 1, 2, (1 | (2 << 8))
    w3 |= (0xa55a ^ w1 ^ (w2 << 4) ^ w3) << 16
    c.files[CFG] = struct.pack("<4I", 0x31574556, w1, w2, w3)
    c.call("view_init", c.s)
    assert c.read(c.s + 16, 4) == (1, 2, 1, 2)
    assert c.read(c.s + 60, 2) == (1, 0)
    # Corrupted configs fall back to safe defaults
    for bad in (cfg[:-1], cfg[:-1] + b"\0", cfg + b"x"):
        c.files[CFG] = bad
        c.call("view_init", c.s)
        assert c.read(c.s + 8, 6) == (0, 12, 1, 0, 1, 1)
        assert c.read(c.s + 60, 2) == (1, 0)


@pytest.mark.parametrize("nv12,pool0", [(False, False), (True, False), (True, True)])
def test_scope_and_mask_render(view, nv12, pool0):
    c = view
    _setup_scope_env(c, nv12=nv12, pool0=pool0)

    # 1) ctx->visible == 0 falls through cleanly
    _clear_osd(c)
    c.uc.mem_write(CTX + 0x28, words(0))
    _run_hist_hook(c, expect_handled=False)
    c.uc.mem_write(CTX + 0x28, words(1))

    # 2) scope == 0, mask == 0 falls through cleanly
    c.uc.mem_write(c.s + 60, words(0, 0))
    _run_hist_hook(c, expect_handled=False)

    # 3) scope == 1 (True RGB Histogram): distinct R, G, B, W inside box, zero outside
    _clear_osd(c)
    c.uc.mem_write(c.s + 60, words(1, 0))
    _run_hist_hook(c, expect_handled=True)
    fb = _read_osd_words(c)
    inside = set()
    outside_nz = 0
    for y in range(CH):
        row = y * CW
        for x in range(CW):
            px = fb[row + x]
            if 475 <= x < 675 and 269 <= y < 370:
                inside.add(px)
            elif px:
                outside_nz += 1
    assert outside_nz == 0
    assert {0xff3030ff, 0xff30e830, 0xffff6030} & inside  # at least distinct RGB primaries
    assert len(inside) >= 5

    # 4) scope == 2 (Luma Waveform): bright on left, dark on right, zero outside
    _clear_osd(c)
    c.uc.mem_write(c.s + 60, words(2, 0))
    _run_hist_hook(c, expect_handled=True)
    fb = _read_osd_words(c)
    left_high = sum(1 for y in range(270, 300) for x in range(480, 520) if fb[y * CW + x] not in (0x90000000, 0xff585858))
    right_low = sum(1 for y in range(340, 368) for x in range(620, 668) if fb[y * CW + x] not in (0x90000000, 0xff585858))
    assert left_high > 0 and right_low > 0
    assert sum(1 for y in range(CH) for x in range(CW) if not (475 <= x < 675 and 269 <= y < 370) and fb[y * CW + x]) == 0

    # 5) scope == 3 (RGB Parade): R panel left, G panel middle, B panel right
    _clear_osd(c)
    c.uc.mem_write(c.s + 60, words(3, 0))
    _run_hist_hook(c, expect_handled=True)
    fb = _read_osd_words(c)
    r_hits = sum(1 for y in range(271, 369) for x in range(477, 541) if fb[y * CW + x] in (0xff181870, 0xff2828b8, 0xff5858ff))
    g_hits = sum(1 for y in range(271, 369) for x in range(543, 607) if fb[y * CW + x] in (0xff186818, 0xff28b828, 0xff58ff58))
    b_hits = sum(1 for y in range(271, 369) for x in range(609, 673) if fb[y * CW + x] in (0xff702018, 0xffb84028, 0xffff7858))
    assert r_hits > 0 and g_hits > 0 and b_hits > 0

    # 6) scope == 4 (False Color): red/yellow on left white bar, purple/blue on right black bar + 9-band legend
    _clear_osd(c)
    c.uc.mem_write(c.s + 60, words(4, 0))
    _run_hist_hook(c, expect_handled=True)
    fb = _read_osd_words(c)
    assert fb[310 * CW + 482] in (0xff2828ff, 0xff20e8f8)   # white bar -> yellow/red
    assert fb[310 * CW + 615] in (0xffb02090, 0xffe05020)   # black bar -> purple/blue
    assert fb[272 * CW + 670] == 0xff2828ff                  # legend top -> red
    assert fb[366 * CW + 670] == 0xffb02090                  # legend bottom -> purple

    # 7) Aspect masks 1..4 preserve opaque HUD icons and shade only transparent pixels
    for mask in (1, 2, 3, 4):
        _clear_osd(c)
        # Seed an opaque HUD icon inside shaded region (top-left for horizontal, left-center for 1:1)
        hud_x, hud_y = (20, 20) if mask != 4 else (20, 240)
        c.uc.mem_write(OSD_FB + (hud_y * CW + hud_x) * 4, words(0xffffffff))
        c.uc.mem_write(c.s + 60, words(0, mask))
        _run_hist_hook(c, expect_handled=False)
        fb = _read_osd_words(c)
        assert fb[hud_y * CW + hud_x] == 0xffffffff  # HUD preserved!
        assert 0xb8000000 in fb and 0xe8ffffff in fb

    # 8) Disabled display plane falls back gracefully to stock & increments plane_misses
    c.uc.mem_write(DISP_MMIO + 0x1200, words(0))
    c.uc.mem_write(0x20140000 + 0x1200, words(0))
    c.uc.mem_write(c.s + 60, words(1, 0))
    before = c.read(c.s + 80)[0]
    _run_hist_hook(c, expect_handled=False)
    assert c.read(c.s + 80)[0] == before + 1
    assert c.read(c.s + 84)[0] == 6  # fail_stage == no_plane
    assert c.read(c.s + 88)[0] == OSD_FB  # last_fb captured


def test_jpeg_aspect_crop(view):
    c = view
    u = c.uc
    p_addr = 0xc2da0000
    try:
        u.mem_map(p_addr, 0x1000)
    except Exception:
        pass
    crop_buf = c.read(c.s + 104)[0]
    assert crop_buf != 0

    def make_params(w, h, sy, su, ya, ua, mode=1, shift=0):
        buf = bytearray(184)
        buf[0x18] = mode
        buf[0x56] = shift
        struct.pack_into("<HH", buf, 0x1a, w, h)
        struct.pack_into("<IIII", buf, 0x70, ya, ua, sy, su)
        return bytes(buf)

    ya, ua = 0x8a600000, 0x8ba00000
    cases = [
        # (w, h, sy, su, mask, exp_w, exp_h, exp_x0, exp_y0)
        (5568, 3712, 5568, 5568, 0, 5568, 3712, 0, 0),
        (5568, 3712, 5568, 5568, 1, 5568, 2048, 0, 832),
        (5568, 3712, 5568, 5568, 2, 5568, 2368, 0, 672),
        (5568, 3712, 5568, 5568, 3, 5568, 3120, 0, 296),
        (5568, 3712, 5568, 5568, 4, 3712, 3712, 896, 0),
        (4176, 2784, 4176, 4176, 1, 4176, 1536, 0, 624),
        (1620, 1080, 1664, 1664, 1, 1620, 592, 0, 244),
        (1620, 1080, 1664, 1664, 2, 1620, 688, 0, 196),
        (1620, 1080, 1664, 1664, 3, 1620, 896, 0, 92),
        (1620, 1080, 1664, 1664, 4, 1072, 1072, 256, 4),
        (640, 424, 640, 640, 1, 640, 224, 0, 100),
        (640, 424, 640, 640, 4, 416, 416, 64, 4),
        # Unrecognized thumbnail stride must pass through unchanged
        (160, 120, 192, 192, 1, 160, 120, 0, 0),
    ]
    hits = 0
    for w, h, sy, su, mask, ew, eh, ex0, ey0 in cases:
        orig = make_params(w, h, sy, su, ya, ua)
        u.mem_write(p_addr, orig)
        u.mem_write(c.s + 64, words(mask))
        res = c.call("view_crop_jpeg", c.s, p_addr)
        # Original param block must NEVER be mutated (safe for m9_bind quality retries!)
        assert bytes(u.mem_read(p_addr, len(orig))) == orig
        if (ew, eh) == (w, h):
            assert res == p_addr
        else:
            hits += 1
            assert res == crop_buf
            cw, ch = struct.unpack("<HH", u.mem_read(res + 0x1a, 4))
            nya, nua, nsy, nsu = struct.unpack("<IIII", u.mem_read(res + 0x70, 16))
            assert (cw, ch) == (ew, eh)
            assert (nsy, nsu) == (sy, su)
            assert nya == ya + ey0 * sy + ex0
            assert nua == ua + ey0 * su + ex0
            assert (nya - ya) % 64 == 0 and (nua - ua) % 64 == 0
    assert c.read(c.s + 108)[0] == hits


def test_crop_exif_and_dcf_thumbnail(view):
    """C 1.81 selectors 1, 6 and 7 use different objects from post_bind."""
    c = view
    u = c.uc
    tag, ctx, job, table, desc, params = (0xc1b00000 + i*256 for i in range(6))
    u.mem_write(ctx+12, words(table))
    u.mem_write(table, words(desc, 0, 0, desc+8, desc+16))

    def exif(selector):
        u.mem_write(job+24, bytes([selector]))
        result = []
        for site in (0x102d2ad8, 0x102d2af6):
            u.mem_write(tag, b"\xaa"*12)
            assert c.call(site, tag, ctx, job) == tag+8
            assert u.mem_read(tag, 8) == b"\xaa"*8
            assert u.mem_read(tag+10, 2) == b"\xaa"*2
            result.append(int.from_bytes(u.mem_read(tag+8, 2), "little"))
        return tuple(result)

    def encode(w, h, pitch, y):
        block = bytearray(184)
        block[24] = 1
        struct.pack_into("<HH", block, 26, w, h)
        struct.pack_into("<IIII", block, 112, y, y+pitch*h, pitch, pitch)
        u.mem_write(params, bytes(block))
        return c.call("view_crop_jpeg", c.s, params)

    for i, (w, h) in enumerate(((5568, 3712), (640, 424), (1620, 1080))):
        u.mem_write(desc+8*i+2, struct.pack("<HH", w, h))
    assert exif(1) == (5568, 3712)
    y = 0xcedf8800
    u.mem_map(y & ~4095, 0xb000)
    planes = b"\x7f"*19200 + b"\x56\x78"*9600
    u.mem_write(y, planes)
    for mode, size, top in ((1, (5568, 2048), 30), (2, (5568, 2368), 26),
                            (3, (5568, 3120), 15), (4, (3712, 3712), 6)):
        u.mem_write(c.s+64, words(mode))
        encode(5568, 3712, 5568, 0x8a600000)
        encode(1620, 1080, 1664, 0xcea84800)
        encode(640, 424, 640, 0xcea00000)
        cropped = encode(160, 120, 160, y)
        assert cropped != params
        dst = c.read(cropped+112)[0]
        assert dst != y and dst % 64 == 0
        assert u.mem_read(dst, 160*top) == bytes(160*top)
        assert u.mem_read(dst+19200, 160*top) == b"\x80"*(160*top)
        assert u.mem_read(dst+160*top+80, 2) == b"\x7f\x7f"
        assert u.mem_read(dst+160*top, 2) == (bytes(2) if mode == 4 else b"\x7f\x7f")
        assert u.mem_read(y, 38400) == planes
        assert exif(1) == size and exif(0) == (5568, 3712)
        if mode == 1:
            assert exif(6) == (640, 224) and exif(7) == (1620, 592)
    u.mem_write(c.s+64, words(0))
    assert encode(5568, 3712, 5568, 0x8a600000) == params
    assert exif(1) == (5568, 3712)
    assert encode(160, 120, 160, y) == params


def test_panel_handoff_keeps_native_evf(view):
    """Switch from LCD to HDMI (native fallback) and EVF (supported) and back."""
    c = view
    _setup_scope_env(c)
    u = c.uc
    c.call("view_action", c.s, 3)  # histogram on all pages
    u.mem_write(c.s+60, words(1, 3))  # RGB, 16:9
    u.mem_write(DESC+48, words(ENTRY))
    u.mem_write(ENTRY+36, words(0xc2010000))
    c.call("view_focal", c.s, 160)
    assert u.mem_read(ENTRY+1, 1)[0] == 1
    for screen in (2, 255):
        u.mem_write(0xc1825b01, bytes([screen]))
        u.mem_write(0xc1823d9c+16, words(0x98765432))
        for page in (0, 2):
            u.mem_write(SNAP+0x192, bytes([page]))
            run(c, 0x10447f4c, 0x10447f5a if page==2 else 0x10447f80)
            run(c, 0x1036da14, 0x1036da1e if page==2 else 0x1036da26, r0=SNAP)
        assert c.read(HIST_DESC+4, 9) == (0x444,)*9
        c.call("view_focal", c.s, 160)
        assert u.mem_read(ENTRY+1, 1)[0] == 0
        _run_hist_hook(c, expect_handled=False)
    # Transition with an unexpected surface size and a stale LCD identifier.
    u.mem_write(0xc1825b01, bytes([0]))
    u.mem_write(SCR_DIM, struct.pack("<2H", 1280, 960))
    _run_hist_hook(c, expect_handled=False)
    assert not any(u.mem_read(OSD_FB, CW*CH*4))
    assert c.read(c.s+116, 2) == (13, 3)
    u.mem_write(SCR_DIM, struct.pack("<2H", CW, CH))
    c.call("view_focal", c.s, 160)
    assert c.read(HIST_DESC+4, 9) == (0xfff,)*9
    _run_hist_hook(c, expect_handled=True)
    assert c.read(c.s+76)[0] == 1
    assert u.mem_read(ENTRY+1, 1)[0] == 1


def test_file_index_and_mn16_hooks(view):
    """Playback file index (0x102B0850) and MakerNote 0x0016 (0x102D3934) track cropped main JPEG."""
    c = view
    u = c.uc
    base = 0xc2db0000
    try:
        u.mem_map(base, 0x2000)
    except Exception:
        pass
    r5_obj, ptr_blk, desc, params, mn_r3, mn_r4 = (base + i * 0x100 for i in range(6))
    u.mem_write(r5_obj + 0x0c, words(ptr_blk))
    u.mem_write(ptr_blk, words(desc))
    # Stub 0x102D6EAA to return count=4
    u.mem_write(0x102D6EAA, bytes.fromhex("04207047"))

    def encode_main(w, h, mode):
        u.mem_write(c.s + 64, words(mode))
        blk = bytearray(184)
        blk[0x18] = 1
        struct.pack_into("<HH", blk, 0x1a, w, h)
        struct.pack_into("<IIII", blk, 0x70, 0x8a600000, 0x8ba00000, w, w)
        u.mem_write(params, bytes(blk))
        c.call("view_crop_jpeg", c.s, params)

    def check_hooks(sw, sh, ew, eh, *, raw=False):
        u.mem_write(desc + 2, struct.pack("<HH", sw, sh))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0 + 5, r5_obj)
        u.emu_start(0x102B0850 | 1, 0x102B085C, count=5000)
        assert u.reg_read(PC) == 0x102B085C
        assert u.reg_read(SP) == STACK
        assert u.reg_read(R0 + 1) == ew
        assert u.reg_read(R0 + 6) == eh

        u.mem_write(mn_r3, struct.pack("<HH", sw, sh))
        u.mem_write(mn_r4, bytes([1 if raw else 0]))
        u.mem_write(mn_r4 + 0x10, words(0x12340000))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0, 0xdeadbeef)
        u.reg_write(R0 + 3, mn_r3)
        u.reg_write(R0 + 4, mn_r4)
        u.emu_start(0x102D3934 | 1, 0x102D3940, count=5000)
        assert u.reg_read(PC) == 0x102D3940
        assert u.reg_read(SP) == STACK
        got_w, got_h = struct.unpack("<HH", u.mem_read(mn_r3, 4))
        assert (got_w, got_h) == ((sw, sh) if raw else (ew, eh))
        assert u.reg_read(R0) == 3 + (4 << 3)
        assert u.reg_read(R0 + 1) == 3
        assert u.reg_read(R0 + 2) == 0x12340000

    for mode, ew, eh in ((1, 5568, 2048), (3, 5568, 3120), (4, 3712, 3712), (0, 5568, 3712)):
        encode_main(5568, 3712, mode)
        check_hooks(5568, 3712, ew, eh)
        if mode == 1:
            # Mismatched descriptor and RAW entry pass through unchanged
            check_hooks(4176, 2784, 4176, 2784)
            check_hooks(5568, 3712, 5568, 2048, raw=True)


def _native_panel(c, panel):
    """Stock device lookup, timing selection and register programming on simulated MMIO."""
    from unicorn import UC_HOOK_CODE
    u = c.uc
    for start, stop in ((0x1027E49E, 0x1027E750), (0x10280660, 0x10280A74),
                        (0x10297650, 0x10297EB0), (0x1068E6C4, 0x1068E6D4)):
        _native(c, start, stop)
    # Scatter copy of device table and descriptors. Stub the OS registry only.
    table = 0xC18014C0
    off = 0x120893D4 - 0x10020000 + 0x14C0
    u.mem_write(table, _stock()[off:off+64])
    devices = {}

    def registry(uc, pc, size, data):
        key = uc.reg_read(R0)
        if pc == 0x101D66E6:
            devices[key] = uc.reg_read(R0+1)
        else:
            uc.reg_write(R0, devices[key])
        uc.reg_write(PC, uc.reg_read(LR))

    for pc in (0x101D66E6, 0x101D66FC):
        u.hook_add(UC_HOOK_CODE, registry, begin=pc, end=pc)
    c.call(0x10297650)
    run(c, 0x1027E49E, 0x1027E4B4)
    assert c.read(0xC1808170+0x1C) == (devices[0x143],)
    assert c.read(devices[0x143]+4) == (0x4000,)

    # Skip panel power, unrelated colour processing and delay services.
    for pc in (0x10363AB0, 0x1029CFF0, 0x1027D4B4, 0x10298480,
               0x10298C1A, 0x10298DC6, 0x10217026):
        u.mem_write(pc, bytes.fromhex("00207047"))
    u.mem_write(0x102825F4, bytes.fromhex("01207047"))
    u.mem_write(0xC1808170+0x34, words(CTX))
    u.mem_write(DISP_MMIO+0x1100, words(1))
    u.mem_write(DISP_MMIO+0x110, words(0))
    u.mem_write(DISP_MMIO+0x1200, words(0))
    u.reg_write(SP, STACK)
    u.reg_write(R0, panel)
    u.reg_write(R0+1, 0)
    u.emu_start(0x10280855, 0x1028095C, count=3000)
    assert u.reg_read(PC) == 0x1028095C
    timing = u.reg_read(SP)+0xC
    assert struct.unpack("<HH", u.mem_read(timing+0x2E, 4)) == ((768, 1024) if panel else (480, 720))
    assert c.read(DISP_MMIO+0x110) == c.read(DISP_MMIO+0x1220) == (1,)
    assert c.read(0x20140110) == (0,)
    u.reg_write(SP, STACK)
    assert c.call(0x1029790C, devices[0x143], 8, 1) == 0
    assert c.read(DISP_MMIO+0x1200) == (0x11,)
    assert c.read(0x20141200) == (0,)


def test_self_clearing_mask_and_overlay_without_hist(view):
    """LiveView OSD commit (0x1032402E) self-clears stale mask pixels on LCD & EVF without histogram."""
    c = view
    _setup_scope_env(c)
    u = c.uc
    from unicorn import UC_HOOK_CODE
    from zfc_prism.assembly import assemble
    u.mem_write(c.s + 60, words(0, 0))  # scope=0 (histogram off)
    # Load real C 1.81 bytes for 0x10324038..0x1032407B into Unicorn & stub inner helpers
    fw = _stock()
    u.mem_write(0x10324038, fw[0x10324038 - 0x10020000:0x1032407C - 0x10020000])
    for stub in (0x10323E50, 0x10323DD4, 0x1032A6E8):
        u.mem_write(stub, bytes.fromhex("7047"))  # bx lr
    u.mem_write(0x1044C1DC, assemble("movs r0,#0x42; bx lr;", 0x1044C1DC))
    # Map EVF framebuffer and install a single handle-aware 0x1021553E stub BEFORE first exec
    ecw, ech, evf_fb = 960, 540, 0x14600000
    for addr, size in ((evf_fb, ecw * ech * 4), (0xC2017000, 0x1000)):
        try:
            u.mem_map(addr, (size + 0xfff) & ~0xfff)
        except Exception:
            pass
    lo_l, hi_l = OSD_FB & 0xffff, (OSD_FB >> 16) & 0xffff
    lo_e, hi_e = evf_fb & 0xffff, (evf_fb >> 16) & 0xffff
    u.mem_write(0x1021553E, assemble(
        f"movw r1,#0x4321; movt r1,#0x8765; cmp r0,r1; beq is_evf;"
        f"movw r0,#{lo_l}; movt r0,#{hi_l}; bx lr;"
        f"is_evf: movw r0,#{lo_e}; movt r0,#{hi_e}; bx lr;",
        0x1021553E,
    ))

    def forbid_flush(*_):
        pytest.fail("mask invoked full-screen flush")

    u.hook_add(UC_HOOK_CODE, forbid_flush, begin=0x1044DDF2, end=0x1044DDF2)

    def run_commit(scr=0):
        c.cleans.clear()
        u.mem_write(0xC1825B01, bytes([scr]))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.emu_start(0x1032402E | 1, END, count=5_000_000)
        assert u.reg_read(PC) == END
        assert u.reg_read(SP) == STACK
        assert u.reg_read(R0) == 0x42

    _clear_osd(c)
    # Seed opaque HUD icons in horizontal and vertical shaded areas
    hud_pts = ((20, 20), (20, 240), (700, 460))
    for hx, hy in hud_pts:
        u.mem_write(OSD_FB + (hy * CW + hx) * 4, words(0xffffffff))

    # XPAN: ch=480*2048//3712=264 -> cy0=108, cy1=372
    u.mem_write(c.s + 64, words(1))
    run_commit(0)
    fb = _read_osd_words(c)
    assert fb[108 * CW + 360] == 0xe8ffffff and fb[371 * CW + 360] == 0xe8ffffff
    assert fb[10 * CW + 360] == 0xb8000000 and fb[240 * CW + 360] == 0
    for hx, hy in hud_pts:
        assert fb[hy * CW + hx] == 0xffffffff

    assert sum(n for _, n in c.cleans) == 218 * CW * 4
    run_commit()
    assert not c.cleans
    assert len(c.viewlog()) == 96

    # Simulate a widget clearing a transparent hole inside the shaded region; next commit re-shades it
    u.mem_write(OSD_FB + (10 * CW + 360) * 4, words(0))
    run_commit(0)
    assert _read_osd_words(c)[10 * CW + 360] == 0xb8000000
    assert c.cleans == [((OSD_FB + (10*CW+360)*4) & ~63, 64)]

    # Switch to 16:9: ch=480*3120//3712=403 -> cy0=38, cy1=441; stale XPAN line at y=108 cleared!
    u.mem_write(c.s + 64, words(3))
    run_commit(0)
    fb = _read_osd_words(c)
    assert fb[38 * CW + 360] == 0xe8ffffff and fb[440 * CW + 360] == 0xe8ffffff
    assert fb[108 * CW + 360] == 0
    for hx, hy in hud_pts:
        assert fb[hy * CW + hx] == 0xffffffff

    # Switch to 1:1: cw=720*3712//5568=480 -> cx0=120, cx1=600; stale 16:9 line at y=38 cleared!
    u.mem_write(c.s + 64, words(4))
    run_commit(0)
    fb = _read_osd_words(c)
    assert all(length <= 512 and (addr-OSD_FB) % (CW*4) in (0,448,2368)
               for addr,length in c.cleans if OSD_FB+100*CW*4 <= addr < OSD_FB+380*CW*4)
    assert fb[240 * CW + 120] == 0xe8ffffff and fb[240 * CW + 599] == 0xe8ffffff
    assert fb[38 * CW + 360] == 0
    for hx, hy in hud_pts:
        assert fb[hy * CW + hx] == 0xffffffff

    # Switch to OFF: zero mask pixels remain anywhere; HUD preserved!
    u.mem_write(c.s + 64, words(0))
    run_commit(0)
    fb = _read_osd_words(c)
    assert 0xb8000000 not in fb and 0xe8ffffff not in fb
    for hx, hy in hud_pts:
        assert fb[hy * CW + hx] == 0xffffffff

    # EVF commit path (scr == 1) through 0x1032402E with SCR_DIM still 720x480
    u.mem_write(0xC1823D9C + 16, words(0x87654321))
    u.mem_write(0xC2017738, bytes(12))
    u.mem_write(evf_fb, bytes(ecw * ech * 4))
    u.mem_write(c.s + 64, words(1))
    _native_panel(c, 1)
    run_commit(1)
    assert sum(n for _, n in c.cleans) == 218 * ecw * 4
    log = c.viewlog()
    assert len(log) == 128 and struct.unpack_from("<I", log, 92) == (1,)
    assert struct.unpack_from("<8I", log, 96) == (
        1, 1 << 24, 0x111, 30 << 16, ecw | (480 << 16), 1, evf_fb, 5)
    run_commit(1)
    assert not c.cleans
    assert struct.unpack_from("<8I", c.viewlog(), 96)[5:] == (1, evf_fb, 4)
    efb = struct.unpack(f"<{ecw * ech}I", u.mem_read(evf_fb, ecw * ech * 4))
    assert efb[30 * ecw + 480] == efb[509 * ecw + 100] == 0xb8000000
    assert not any(efb[:30 * ecw]) and not any(efb[510 * ecw:])

    # The output control, not the channel-1 configuration byte, gates OSD.
    u.mem_write(DISP_MMIO+0x110, words(0))
    u.mem_write(evf_fb + (42*ecw + 99)*4, words(0))
    for _ in range(4):
        run_commit(1)
        if c.cleans:
            break
    assert c.cleans == [(evf_fb + (42*ecw + 96)*4, 64)]
    assert struct.unpack_from("<8I", c.viewlog(), 96)[2] == 0x11

    # Transient viewport would put the EVF centre inside the bottom band.
    for rect in ((960, 540, 0, 0, 960, 300), (960, 540, 0, 0, -1, 540)):
        u.mem_write(0xC2017738, struct.pack("<6h", *rect))
        run_commit(1)
        assert not any(u.mem_read(evf_fb, ecw*ech*4))
    assert not c.cleans


def test_mask_read_budget_and_repair(view):
    from unicorn import UC_HOOK_MEM_READ
    c, u = view, view.uc
    _setup_scope_env(c)
    u.mem_write(c.s+60, words(0, 1))
    reads = 0

    def count_bytes(uc, access, addr, size, value, data):
        nonlocal reads
        reads += size

    u.hook_add(UC_HOOK_MEM_READ, count_bytes, begin=OSD_FB, end=OSD_FB+CW*CH*4-1)
    _run_hist_hook(c, expect_handled=False)
    holes = [OSD_FB + (y*CW+17)*4 for y in range(4)]
    for addr in holes:
        u.mem_write(addr, words(0))
    c.cleans.clear()
    for _ in range(4):
        reads = 0
        _run_hist_hook(c, expect_handled=False)
        assert reads == 0
        c.call("view_mask_overlay", c.s)
        assert 0 < reads < 218 * CW * 4 // 3
    assert all(c.read(addr) == (0xb8000000,) for addr in holes)
    assert sorted(c.cleans) == [(addr & ~63, 64) for addr in holes]
    _clear_osd(c)
    c.call("view_mask_overlay", c.s)
    assert sum(p != 0 for p in _read_osd_words(c)) == 218 * CW


def test_evf_scope_and_mask(view):
    """EVF (screen==1, 960x540) uses shared internal pipe 0x20144000, EVF hist rect, viewport 0xC2017738 & local clean."""
    c = view
    _setup_scope_env(c)
    u = c.uc
    ecw, ech = 960, 540
    evf_fb = 0x14600000
    flush_log = 0xc2dc0000
    for addr, size in (
        (evf_fb, ecw * ech * 4),
        (0xc2017000, 0x1000),
        (flush_log, 0x1000),
    ):
        try:
            u.mem_map(addr, (size + 0xfff) & ~0xfff)
        except Exception:
            pass

    from unicorn import UC_HOOK_CODE
    from zfc_prism.assembly import assemble
    lo_f, hi_f = flush_log & 0xffff, (flush_log >> 16) & 0xffff
    # Record r0 passed to VIEW_FLUSH_FN (0x1044ddf2) and return 0
    u.mem_write(0x1044ddf2, assemble(
        f"movw r1,#{lo_f}; movt r1,#{hi_f}; str r0,[r1]; movs r0,#0; bx lr;", 0x1044ddf2
    ))
    lo_b, hi_b = evf_fb & 0xffff, (evf_fb >> 16) & 0xffff
    u.mem_write(0x1021553e, assemble(
        f"movw r0,#{lo_b}; movt r0,#{hi_b}; bx lr;", 0x1021553e
    ))

    # Configure EVF screen=1, handle at +16, SCR_DIM stays 720x480 (real HW behavior of 0x1044B652!),
    # The separate device 0x142 stays idle.
    u.mem_write(0xc1825b01, bytes([1]))
    u.mem_write(0xc1823d9c + 16, words(0x87654321))
    u.mem_write(SCR_DIM, struct.pack("<2H", 720, 480))
    u.mem_write(HIST_ENTRY + 0x12, struct.pack("<4h", 617, 316, 817, 417))
    # Case A: 0xC2017738 empty -> centred 3:2 fit on a 4:3 EVF
    u.mem_write(0xc2017738, bytes(12))
    u.mem_write(evf_fb, bytes(ecw * ech * 4))
    u.mem_write(flush_log, words(0xdead))
    u.mem_write(c.s + 60, words(1, 1))  # RGB + XPAN
    _run_hist_hook(c, expect_handled=True)
    assert c.read(flush_log)[0] == 0xdead
    assert c.cleans[-101:] == [(evf_fb + (y*ecw+608)*4, 224*4) for y in range(316, 417)]
    efb = struct.unpack(f"<{ecw * ech}I", u.mem_read(evf_fb, ecw * ech * 4))
    # Scope drawn inside EVF hist rect (617,316)-(817,417)
    assert any(efb[y * ecw + x] in (0xff3030ff, 0xff30e830, 0xffff6030)
               for y in range(317, 416) for x in range(618, 816))
    assert efb[30 * ecw + 480] == efb[509 * ecw + 100] == 0xb8000000
    assert not any(efb[:30 * ecw]) and not any(efb[510 * ecw:])

    # Real stock fixed-point conversion. No intervening FB clear: moving
    # the viewport must retire the old geometry even with the same mask.
    u.mem_write(0xc2017738, struct.pack("<6h", 1920, 1080, 120, 120, 1800, 960))
    u.mem_write(c.s + 60, words(0, 1))
    _run_hist_hook(c, expect_handled=False)
    efb = struct.unpack(f"<{ecw * ech}I", u.mem_read(evf_fb, ecw * ech * 4))
    assert efb[60 * ecw + 60] == 0xb8000000 and efb[60 * ecw + 59] == 0
    assert efb[479 * ecw + 899] == 0xb8000000 and efb[479 * ecw + 900] == 0
    assert efb[30 * ecw + 480] == efb[509 * ecw + 100] == 0

    # Case C: HDMI screen=2 falls back natively
    u.mem_write(0xc1825b01, bytes([2]))
    u.mem_write(c.s + 60, words(1, 1))
    _run_hist_hook(c, expect_handled=False)


def test_playback_hooks_m152g(view):
    """M15.2g still-index (0x102B0454) + all 5 Playback preview/SOF/buffer hooks."""
    c = view
    u = c.uc
    from unicorn import UC_HOOK_CODE
    from zfc_prism.assembly import assemble
    base = 0xc2dd0000
    try:
        u.mem_map(base, 0x4000)
    except Exception:
        pass
    log_w, log_h, pb_r4, pb_desc, out_wh, si_r4, si_r6, params, entry = (
        base + i * 0x100 for i in range(9)
    )
    # Use pb_desc + 0x400 for real offset 0x398..0x39e
    pb_desc = base + 0x1000
    u.mem_write(pb_r4 + 0x0c, words(pb_desc))

    def stub_store(addr, dst):
        lo, hi = dst & 0xffff, (dst >> 16) & 0xffff
        u.mem_write(addr, assemble(f"movw r2,#{lo}; movt r2,#{hi}; str r1,[r2]; bx lr;", addr))

    def stub_ret_mem(addr, src):
        lo, hi = src & 0xffff, (src >> 16) & 0xffff
        u.mem_write(addr, assemble(f"movw r2,#{lo}; movt r2,#{hi}; ldr r0,[r2]; bx lr;", addr))

    # 1) 0x102B0454 (still_index)
    stub_store(0x1037867E, log_w)
    stub_store(0x10378688, log_h)
    u.mem_write(c.s + 64, words(1))  # XPAN
    blk = bytearray(184)
    blk[0x18] = 1
    struct.pack_into("<HH", blk, 0x1a, 5568, 3712)
    struct.pack_into("<IIII", blk, 0x70, 0x8a600000, 0x8ba00000, 5568, 5568)
    u.mem_write(params, bytes(blk))
    c.call("view_crop_jpeg", c.s, params)
    u.mem_write(si_r6, struct.pack("<HH", 5568, 3712))
    for is_raw, exp in ((0, (5568, 2048)), (1, (5568, 3712))):
        u.mem_write(si_r4, bytes([is_raw]))
        u.mem_write(log_w, words(0))
        u.mem_write(log_h, words(0))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0 + 4, si_r4)
        u.reg_write(R0 + 6, si_r6)
        u.reg_write(R0 + 10, entry)
        u.emu_start(0x102B0454 | 1, 0x102B0468, count=5000)
        assert u.reg_read(PC) == 0x102B0468
        assert u.reg_read(SP) == STACK
        assert u.reg_read(R0 + 4) == si_r4
        assert (c.read(log_w)[0], c.read(log_h)[0]) == exp

    # 2) 0x1033FB00 (pb_prev_std) & 3) 0x1033FB80 (pb_prev_ext)
    def run_prev(site, caller, area, small, mw, mh, *, is_raw=0):
        u.mem_write(pb_r4 + 4, bytes([is_raw]))
        u.mem_write(pb_desc + 0x398, struct.pack("<HH", mw, mh))
        u.mem_write(out_wh, words(0))
        u.reg_write(SP, STACK)
        u.reg_write(LR, caller)
        u.reg_write(R0, out_wh)
        u.reg_write(R0 + 1, area)
        u.reg_write(R0 + 2, small)
        u.reg_write(R0 + 4, pb_r4)
        stock_end = (0x1033FB34 if site == 0x1033FB00 else 0x1033FBBC) if small == 0 else site + 10
        # Stop at either caller (with LSB cleared) or stock resume
        def stop_hook(uc, addr, size, _):
            if addr in (caller & ~1, stock_end):
                uc.emu_stop()
        h = u.hook_add(UC_HOOK_CODE, stop_hook)
        try:
            u.emu_start(site | 1, 0, count=5000)
        finally:
            u.hook_del(h)
        return u.reg_read(PC), u.reg_read(SP), struct.unpack("<HH", u.mem_read(out_wh, 4)), u.reg_read(R0 + 4)

    std_cases = (
        (5568, 2048, (640, 224), (1620, 592)),
        (5568, 2368, (640, 272), (1620, 688)),
        (5568, 3120, (640, 352), (1620, 896)),
        (3712, 3712, (416, 416), (1072, 1072)),
    )
    for mw, mh, s_exp, l_exp in std_cases:
        for caller in (0x1033FEB9, 0x103464BF, 0x103464F7):
            pc, sp, got, r4 = run_prev(0x1033FB00, caller, 1, 1, mw, mh)
            assert (pc, sp, got, r4) == (caller & ~1, STACK, s_exp, pb_r4)
            pc, sp, got, r4 = run_prev(0x1033FB00, caller, 1, 0, mw, mh)
            assert (pc, sp, got, r4) == (caller & ~1, STACK, l_exp, pb_r4)
    # Fallthroughs: native 1:1 (area=3), RAW, stock DX, non-whitelisted caller
    for args in ((0x1033FEB9, 3, 1, 3712, 3712, 0),
                 (0x1033FEB9, 1, 1, 5568, 2048, 1),
                 (0x1033FEB9, 1, 1, 5568, 3712, 0),
                 (0x1033FEB9, 1, 0, 5568, 3712, 0),
                 (0x10331235, 1, 1, 5568, 2048, 0)):
        caller, area, small, mw, mh, raw = args
        pc, sp, _, r4 = run_prev(0x1033FB00, caller, area, small, mw, mh, is_raw=raw)
        assert pc == (0x1033FB34 if small == 0 else 0x1033FB0A)
        assert sp == STACK - 12 and r4 == pb_r4  # displaced push {r4,r5,lr}
    # Extended 0x1033FB80: XPAN handled, 3712x3712 falls through (no native 1:1 collision)
    pc, sp, got, r4 = run_prev(0x1033FB80, 0x1033FE3B, 1, 1, 5568, 2048)
    assert (pc, sp, got, r4) == (0x1033FE3A, STACK, (640, 224), pb_r4)
    pc, sp, got, r4 = run_prev(0x1033FB80, 0x10346455, 1, 0, 5568, 2048)
    assert (pc, sp, got, r4) == (0x10346454, STACK, (1620, 592), pb_r4)
    pc, sp, _, r4 = run_prev(0x1033FB80, 0x10346415, 1, 1, 3712, 3712)
    assert pc == 0x1033FB8A and sp == STACK - 8 and r4 == pb_r4

    # 4) 0x1033F85A (pb_sof)
    sof_r5 = base + 0x500
    u.mem_write(sof_r5 + 0x34, words(pb_desc))
    for mw, mh, exp_w, exp_h, aw, ah, ok in (
        (5568, 2048, 1620, 1080, 1620, 592, True),
        (5568, 2048, 640, 424, 640, 224, True),
        (5568, 2048, 1620, 1080, 123, 456, False),
    ):
        u.mem_write(pb_desc + 0x398, struct.pack("<HHHH", mw, mh, exp_w, exp_h))
        u.mem_write(STACK + 0x10, words(aw, ah))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0 + 5, sof_r5)
        u.reg_write(R0 + 4, 0x5555)
        target = 0x1033F874 if ok else 0x1033F870
        def stop_sof(uc, addr, size, _):
            if addr in (0x1033F870, 0x1033F874):
                uc.emu_stop()
        h = u.hook_add(UC_HOOK_CODE, stop_sof)
        try:
            u.emu_start(0x1033F85A | 1, 0, count=5000)
        finally:
            u.hook_del(h)
        assert u.reg_read(PC) == target
        assert u.reg_read(SP) == STACK
        assert u.reg_read(R0 + 4) == 0x5555
        if ok:
            assert struct.unpack("<HH", u.mem_read(pb_desc + 0x39c, 4)) == (aw, ah)

    # 5) 0x1034448C (pb_buf1) & 6) 0x10344A48 (pb_buf2)
    # 6-byte stubs reading entry+0 (raw_area), entry+4 (mw), entry+8 (mh) — no 10-byte overlap!
    u.mem_write(0x103786CC, assemble("ldr r0,[r0,#0]; bx lr;", 0x103786CC))
    u.mem_write(0x10378678, assemble("ldr r0,[r0,#4]; bx lr;", 0x10378678))
    u.mem_write(0x10378682, assemble("ldr r0,[r0,#8]; bx lr;", 0x10378682))
    for raw_area, mw, mh, exp_custom in (
        (9, 5568, 2048, (640, 640, 640, 224, 640, 224)),
        (9, 3712, 3712, (416, 416, 416, 416, 416, 416)),
        (9, 5568, 3712, None),
        (11, 3712, 3712, None),
    ):
        u.mem_write(entry, words(raw_area, mw, mh))
        u.mem_write(STACK + 0x44, words(entry))
        u.mem_write(STACK + 0x0e, bytes(12))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0 + 4, 0x7777)
        def stop_b1(uc, addr, size, _):
            if addr in (0x10344508, 0x10344498):
                uc.emu_stop()
        h = u.hook_add(UC_HOOK_CODE, stop_b1)
        try:
            u.emu_start(0x1034448C | 1, 0, count=5000)
        finally:
            u.hook_del(h)
        assert u.reg_read(SP) == STACK and u.reg_read(R0 + 4) == 0x7777
        if exp_custom:
            assert u.reg_read(PC) == 0x10344508
            assert struct.unpack("<6H", u.mem_read(STACK + 0x0e, 12)) == exp_custom
        else:
            assert u.reg_read(PC) == 0x10344498
            assert u.reg_read(R0) == 0x1e0 and u.reg_read(R0 + 1) == raw_area - 3

        u.mem_write(STACK + 0x18, words(entry))
        u.reg_write(SP, STACK)
        u.reg_write(LR, END | 1)
        u.reg_write(R0 + 4, 0x8888)
        u.emu_start(0x10344A48 | 1, 0x10344A54, count=5000)
        assert u.reg_read(PC) == 0x10344A54 and u.reg_read(SP) == STACK
        assert u.reg_read(R0 + 4) == 0x8888
        assert u.reg_read(R0) == 0x1e0
        assert u.reg_read(R0 + 2) == (0 if exp_custom else raw_area)


# Main, MP[1], MP[2], native DCF active box, grid intermediate.
CROPS = (
    ((5568, 2048), (640, 224), (1620, 592), (160, 58), (384, 142)),
    ((5568, 2368), (640, 272), (1620, 688), (160, 68), (384, 164)),
    ((5568, 3120), (640, 352), (1620, 896), (160, 90), (384, 216)),
    ((3712, 3712), (416, 416), (1072, 1072), (120, 120), (256, 256)),
)
OBJ, INDEX, PB, PACK, TMP = (0x30060000 + n * 0x1000 for n in range(5))


def _wh(w, h):
    return struct.pack("<HH", w, h)


def _dimensions(u, addr):
    return struct.unpack("<HH", u.mem_read(addr, 4))


def _playback(c):
    """Native C 1.81 functions with file/cache services and GPU replaced."""
    from unicorn import UC_HOOK_CODE
    u = c.uc
    _native(c, 0x1033F700, 0x10347900)
    _native(c, 0x103785BE, 0x10378908)
    _native(c, 0x10390A56, 0x10390D00)
    _native(c, 0x103914DC, 0x10391518)
    _native(c, 0x1020C87A, 0x1020CA64)
    # Map the literal table read by the unmodified native thumbnail path.
    u.mem_map(0x116B9000, 4096)
    u.mem_map(0xC299A000, 0x10000)
    _native(c, 0x116B9000, 0x116BA000)
    u.mem_write(OBJ, words(123, 0, 0, PB))
    u.mem_write(OBJ + 0x1c, words(PACK))
    u.mem_write(INDEX, bytes([9 << 4 | 1]))
    u.mem_write(INDEX + 16, _wh(160, 120))
    u.mem_write(INDEX + 22, b"\x03")
    streams = {}
    grid = []

    def boundary(uc, pc, size, data):
        a, b, d, e = (uc.reg_read(R0+i) for i in range(4))
        result = 0
        assert uc.reg_read(SP) % 8 == 0
        if pc == 0x1033F8B2:
            uc.mem_write(b, words(0))
            uc.mem_write(d, words(INDEX))
            result = 1
        elif pc == 0x103A2958:
            result = 1
        elif pc == 0x103A2510:
            assert d == 123 and b in (0, 1, 2) and a in (4, 5)
            if a in streams:
                uc.mem_write(e, _wh(*streams[a]))
            else:
                result = 0x41F0001
        elif pc in (0x1038F2F0, 0x1038F2F8):
            grid.append((_dimensions(uc, a+24), _dimensions(uc, a+28)) if pc == 0x1038F2F0
                        else (_dimensions(uc, a+4), _dimensions(uc, a+8)))
        elif pc == 0x10198A44:
            uc.mem_write(a, bytes(uc.mem_read(b, d)))
        uc.reg_write(R0, result)
        uc.reg_write(PC, uc.reg_read(LR))

    for pc in (0x1033F8B2, 0x1033FC22, 0x10390988, 0x10390DF0, 0x10390EE8,
               0x103A2958, 0x103A2510, 0x10390414, 0x103908FC, 0x1039091E,
               0x1038F2F0, 0x1038F2F8, 0x10198A44):
        u.hook_add(UC_HOOK_CODE, boundary, begin=pc, end=pc)
    return streams, grid


def test_native_classifier_thumbnail_and_grid(view):
    c, u = view, view.uc
    _, grid = _playback(c)
    # Execute the original UXTB and both original grid consumers separately.
    u.mem_write(TMP, _stock()[0x1033FBEE-0x10020000:0x1033FC22-0x10020000])
    for main, _, _, thumb, fit in CROPS:
        u.mem_write(PB + 0x398, _wh(*main))
        if main[1] in (2048, 2368):
            assert c.call(TMP, PB+0x398) == 4
        cls = c.call(0x1033FBEE, PB+0x398)
        assert cls == (4 if main[0] == main[1] else 1)
        c.call(0x1033FA7C, OBJ, INDEX, 1)
        assert _dimensions(u, PB+0x39c) == thumb
        u.mem_write(STACK, words(TMP+256, cls))
        u.mem_write(TMP+128, _wh(640, 424))
        c.call(0x10342DE6, OBJ, 0x8a600000, TMP+128, 0x8b000000)
        c.call(0x1034776C, OBJ, TMP+256, 0x8b000000, cls)
        assert grid[-2:] == [(fit, fit), (fit, fit)]
    for main, cls in (((5568, 3712), 0), ((5568, 3128), 1), ((4000, 1600), 4)):
        u.mem_write(PB + 0x398, _wh(*main))
        assert c.call(0x1033FBEE, PB+0x398) == c.call(TMP, PB+0x398) == cls


@pytest.mark.parametrize("extended", [False, True])
def test_native_file_preparation_and_decoder_cache(view, extended):
    c, u = view, view.uc
    streams, _ = _playback(c)
    u.mem_write(INDEX+4, words(1 << 11 if extended else 0))
    for main, small, large, thumb, _ in CROPS:
        u.mem_write(INDEX+12, _wh(*main))
        for fmt in (0, 2):
            u.mem_write(OBJ+4, bytes([fmt]))
            streams.update({4: small, 5: large})
            u.mem_write(PACK, bytes(144))
            c.call(0x103462AA, OBJ)
            for off, kind, wh in ((24, 1, main), (48, 4, small), (72, 5, large)):
                assert c.read(PACK+off, 4) == (kind, 1, *wh)
            for selector, wh in ((1, small), (2, large), (4, thumb)):
                u.mem_write(OBJ+6, struct.pack("<H", selector))
                u.mem_write(PB+0x394, words(1))
                u.mem_write(c.s+64, words((selector+fmt) % 5))
                c.call(0x1033FC82, OBJ)
                assert u.mem_read(OBJ+0x24, 1) == b"\0"
                assert _dimensions(u, PB+0x398) == main
                assert _dimensions(u, PB+0x39c) == wh
                if selector != 1:
                    continue
                # Continue through 1034481c -> case 0 -> 10390a56 cache
                # registration. Stop before the hardware decoder request.
                u.mem_write(TMP, words(123, 1 << 16, fmt, 1))
                u.mem_write(TMP+0x34, words(PB))
                u.mem_write(STACK, words(TMP+256, TMP+512))
                u.reg_write(SP, STACK)
                for i, val in enumerate((TMP, 4, 0x8a600000, TMP+768)):
                    u.reg_write(R0+i, val)
                # The stock cache advances its index, with 61*16 bytes
                # per record. Inspect the newly registered slot, not slot 0.
                bank = 0xC299A8C0
                slot = bank + _dimensions(u, bank)[1] * 976
                u.emu_start(0x1034481D, 0x10344B68, count=10000)
                assert u.reg_read(PC) == 0x10344B68
                assert _dimensions(u, slot+0x18) == small
                assert _dimensions(u, slot+0x1c) == small
                assert _dimensions(u, slot+0x20+0x398) == main
                assert _dimensions(u, slot+0x20+0x39c) == small


def test_raw_and_native_file_fallback(view):
    c, u = view, view.uc
    streams, _ = _playback(c)
    for fmt, main, area, expected in (
            (0, (5568, 3712), 9, (640, 424)),
            (0, (5568, 3128), 11, (640, 360)),
            (0, (3712, 3712), 14, (480, 480)),
            (1, (5568, 3712), 9, (640, 424)),
            (2, (5568, 2368), 9, (640, 424))):
        u.mem_write(OBJ+4, words(fmt | (1 << 16)))
        u.mem_write(INDEX, bytes([area << 4 | 1]))
        u.mem_write(INDEX+12, _wh(*main))
        for bad in (None, (0, 0), (641, 480), (640, 360)):
            streams.clear()
            if bad:
                streams[4] = bad
            c.call(0x1033FC82, OBJ)
            assert _dimensions(u, PB+0x39c) == expected


def test_panel_flip_retirement_and_evf_pixel_aspect(view):
    from zfc_prism.assembly import assemble, constant
    c, u = view, view.uc
    _setup_scope_env(c)
    panels = ((OSD_FB, 0x14400000), (0x14600000, 0x14800000))
    for addr in (*panels[0][1:], *panels[1]):
        u.mem_map(addr, 0x200000)
    u.mem_write(0x1021553E, assemble(constant("r0", SCR_DIM+4) + "ldr r0,[r0]; bx lr;", 0x1021553E))
    u.mem_write(0xC1823D9C+16, words(42))
    _native_panel(c, 0)
    u.mem_write(0xC2017738, struct.pack("<6h", 1920, 1080, 0, 60, 1920, 1020))
    u.mem_write(c.s+60, words(0))

    def draw(scr, bank, mask):
        addr = panels[scr][bank]
        u.mem_write(SCR_DIM+4, words(addr))
        u.mem_write(c.s+64, words(mask))
        u.mem_write(0xC1825B01, bytes([scr]))
        _run_hist_hook(c, expect_handled=False)
        w, h = (960, 540) if scr else (720, 480)
        return memoryview(u.mem_read(addr, w*h*4)).cast("I")

    shade, line = 0xB8000000, 0xE8FFFFFF
    for mask in (1, 4, 2, 3):
        for bank in range(2):
            lcd = draw(0, bank, mask)
            evf = draw(1, bank, mask)
            assert not any(evf[:30*960]) and not any(evf[510*960:])
            # 960 x 480 raster on a 4:3 panel. Effective width is 720.
            if mask == 4:
                assert list(evf[270*960:271*960]) == [shade]*160 + [line] + [0]*638 + [line] + [shade]*160
                assert list(lcd[240*720:241*720]) == [shade]*120 + [line] + [0]*478 + [line] + [shade]*120
                assert evf[30*960+480] == 0
            else:
                rows = (0, 264, 306, 403)[mask]
                y0 = (480-rows)//2
                col = [shade]*y0 + [line] + [0]*(rows-2) + [line] + [shade]*(480-rows-y0)
                assert list(evf[30*960+480:510*960:960]) == col
                assert list(lcd[360::720]) == col
                assert evf[270*960+160] == 0
    for scr in (1, 0):
        assert not any(draw(scr, 0, 0))
        # The inactive buffer belongs to Nikon until it becomes current.
        assert c.read(panels[scr][1]+(30*960*4 if scr else 0))[0] == shade
        assert not any(draw(scr, 1, 0))
    assert c.read(c.s+140) == (0,)
    # Device 0x142 alone cannot authorize an overlay on either internal panel.
    u.mem_write(0x20141200, words(1))
    u.mem_write(0x20140110, words(1))
    for addr, val in ((0xC182CF20, 9), (0xC2016CC4, 1), (DISP_MMIO+0x1200, 0)):
        assert any(draw(1, 0, 1))
        u.mem_write(addr, bytes([val]))
        assert not any(draw(1, 0, 1))
        assert not any(draw(1, 1, 1))
        u.mem_write(addr, bytes([int(val == 0)]))


def test_playback_destination_rectangles(view):
    from zfc_prism.assembly import assemble
    from zfc_prism.loader.view_assist import resume
    c, u = view, view.uc
    _native(c, 0x103ADEA4, 0x103AE442)
    _native(c, 0x103A8B76, 0x103A8C30)
    _native(c, 0x103B08BC, 0x103B08D6)
    u.mem_map(0x116E1000, 4096)
    _native(c, 0x116E1000, 0x116E2000)
    # Compare native fallbacks against an independent original entry.
    addr = 0x103AE39A
    u.mem_write(TMP, _stock()[addr-0x10020000:addr-0x10020000+10] +
                assemble(resume(addr+10), TMP+10))

    def fit(main, active, w, h, rot=0, limit=0, native=False):
        u.mem_write(PB+0x398, _wh(*main) + _wh(*active))
        u.mem_write(OBJ, _wh(6, 8) + _wh(w, h))
        c.call(TMP if native else 0x103AE41C, OBJ, PB, limit, rot)
        return struct.unpack("<4h", u.mem_read(OBJ, 8))

    for scr, w, h in ((0, 720, 480), (1, 960, 540), (1, 1024, 768), (0, 160, 120)):
        u.mem_write(0xC1825B01, bytes([scr]))
        for main, small, large, thumb, _ in CROPS:
            for active in (small, large, thumb, main):
                if main[0] == main[1] and active in (thumb, main):
                    continue  # indistinguishable from a native square
                for rot in range(4):
                    x, y, dw, dh = fit(main, active, w, h, rot)
                    assert x == 6+(w-dw)//2 and y == 8+(h-dh)//2
                    assert 0 < dw <= w and 0 < dh <= h and (dw == w or dh == h)
                    mw, mh = main[::-1] if rot & 1 else main
                    if w == 960:
                        mw, mh = mw*4, mh*3
                    assert abs(dw*mh-dh*mw) <= max(mw, mh)//2
    u.mem_write(0xC1825B01, b"\0")
    assert fit(CROPS[0][0], (640, 224), 720, 480, native=True)[3] == 270
    assert fit(CROPS[0][0], (640, 224), 720, 480)[3] == 265
    for main, active, limit in (((5568, 3712), (640, 424), 0), ((5568, 3128), (640, 360), 0),
                               ((3712, 3712), (480, 480), 0), ((5568, 2048), (640, 424), 0),
                               ((5568, 2368), (640, 272), 1)):
        assert fit(main, active, 720, 480, limit=limit) == fit(main, active, 720, 480, limit=limit, native=True)


def test_evf_fit_wrap_reference(view):
    """Run the native second output fit with synthetic panel parameters."""
    c, u = view, view.uc
    for start, end in ((0x10189500, 0x1018A000), (0x10198900, 0x10198C00),
                       (0x101D44CC, 0x101D4500), (0x1020C826, 0x1020CA64),
                       (0x10235F00, 0x10236500), (0x1027C000, 0x1027D214)):
        _native(c, start, end)
    u.mem_map(0xC237C000, 0x1000)
    u.mem_map(0x116B9000, 4096)
    _native(c, 0x116B9000, 0x116BA000)
    u.mem_write(0xC18C886C, words(TMP+16))
    u.mem_write(TMP+16, _wh(5568, 3712))
    u.mem_write(0xC237CA3C, struct.pack("<6h", 960, 540, 0, 0, 960, 540))
    u.mem_write(0xC237CAAA, _wh(960, 540))
    u.mem_write(0xC237CAB8, words(3, 4))
    c.call(0x10189DC8, TMP, 2)
    for addr in (0xC237CAC0, 0xC237CE30):
        assert struct.unpack("<4h", u.mem_read(addr, 8)) == (0, 30, 960, 510)
