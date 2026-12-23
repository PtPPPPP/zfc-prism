"""Relocated M15.2 Thumb, simulated lens, SD, DISP snapshot, hardware scopes & aspect masks."""
import struct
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


@pytest.fixture
def view():
    c = Camera(ROOT / "outputs/phase4/m15", "view", SITES)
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
    c.uc.mem_write(0x20148000 + 0x1200, words(0))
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
    """Switch from the saved LCD settings to non-LCD routes and back."""
    c = view
    _setup_scope_env(c)
    u = c.uc
    c.call("view_action", c.s, 3)  # histogram on all LCD pages
    u.mem_write(c.s+60, words(1, 3))  # RGB, 16:9
    u.mem_write(DESC+48, words(ENTRY))
    u.mem_write(ENTRY+36, words(0xc2010000))
    c.call("view_focal", c.s, 160)
    assert u.mem_read(ENTRY+1, 1)[0] == 1
    for screen in (2, 1, 255):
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
    # Transition with an EVF-sized surface and a stale LCD identifier.
    u.mem_write(0xc1825b01, bytes([0]))
    u.mem_write(SCR_DIM, struct.pack("<2H", 1280, 960))
    _run_hist_hook(c, expect_handled=False)
    assert not any(u.mem_read(OSD_FB, CW*CH*4))
    assert c.read(c.s+116, 2) == (15, 4)
    u.mem_write(SCR_DIM, struct.pack("<2H", CW, CH))
    c.call("view_focal", c.s, 160)
    assert c.read(HIST_DESC+4, 9) == (0xfff,)*9
    _run_hist_hook(c, expect_handled=True)
    assert c.read(c.s+76)[0] == 1
    assert u.mem_read(ENTRY+1, 1)[0] == 1
