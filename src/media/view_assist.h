/* C 1.81 live view & M15.2 hardware scopes / aspect masks.
 * Only the menu thread does file I/O. Zero floats, zero .rodata, zero jump tables. */
#define VIEW_PAGE 963u
#define VIEW_TITLE 270u
#define S_VIEW 51u
#define S_ALL 61u
#define S_NATIVE 63u
#define S_SCOPE 67u
#define S_MASK 69u
#define S_RGB 71u
#define S_WAVE 73u
#define S_PARADE 75u
#define S_FCOLOR 77u
#define S_XPAN 79u
#define S_CINE 81u
#define S_WIDE 83u
#define S_SQUARE 85u
#define VIEW_CFG 0x31574556u
#define VIEW_CFG2 0x32574556u
#define FOCAL_DESC 0xc182bf28u
#define HIST_DESC  0xc182a3ecu
#define VIEW_SCR_FN 0x1044b652u
#define VIEW_FB_FN  0x1021553eu
#define VIEW_FLUSH_FN 0x1044ddf2u
#define VIEW_DISP_CTX 0xc1823d9cu
#define VIEW_SCR_ADDR 0xc1825b01u
#define VIEW_MASK_SHADE 0xb8000000u
#define VIEW_MASK_LINE  0xe8ffffffu
#define VIEW_SCOPE_BG   0x90000000u
#define VIEW_SCOPE_GRID 0xff585858u
#define VIEW_SCOPE_BDR  0xffa0a0a0u

struct view {
    U cfg_path, log_path;
    volatile U zebra, pages;   /* photo request and histogram page bits for Thumb hooks */
    U focal, pattern, level, hist, saved, owned;
    volatile U updates, last_mm10, photo_calls, hist_calls, last_disp;
    U scope, mask, scratch;
    volatile U render_calls, scope_hits, plane_misses, fail_stage, last_fb, last_fmt, last_dim, last_ya;
    U crop_buf;
    volatile U crop_hits;
    U thumb_buf;
    volatile U seen_screens, native_draws, last_canvas, exif_main, exif_count;
    U layout_screen;
    U mask_state;
    volatile U idx_count;
    volatile U pb_hits;
    uint8_t buffer[160]; /* 96 bytes even after aligning to a cache line */
};
_Static_assert(offsetof(struct view,zebra)==8 && offsetof(struct view,pages)==12,"view hooks");
_Static_assert(offsetof(struct view,photo_calls)==48 && offsetof(struct view,last_disp)==56,"view log");
_Static_assert(offsetof(struct view,scratch)==68,"view scratch");
_Static_assert(offsetof(struct view,render_calls)==72 && offsetof(struct view,plane_misses)==80,"view diag");
_Static_assert(offsetof(struct view,crop_buf)==104 && offsetof(struct view,crop_hits)==108 &&
               offsetof(struct view,thumb_buf)==112,"view crop");
_Static_assert(sizeof(struct view)<=320,"view storage");

struct lv_plane {
    U ya, ua, ys, us, w, h, nv12;
};

static U *view_buffer(struct view *v) {
    return (U *)(uintptr_t)((PTR(v->buffer)+63u)&~63u);
}

static U view_udiv(U num, U den) {
    if (!den) return 0u;
    U q = 0u, bit = 1u;
    while (den <= (num >> 1) && (den & 0x80000000u) == 0u) {
        den <<= 1;
        bit <<= 1;
    }
    while (bit) {
        if (num >= den) {
            num -= den;
            q |= bit;
        }
        den >>= 1;
        bit >>= 1;
    }
    return q;
}

static U view_cfg2_crc(U w1, U w2) {
    return 0xa55a5aa5u ^ w1 ^ ((w2 << 7) | (w2 >> 25));
}

static int view_va_in(U addr, U size, U lo, U hi) {
    return size > 0u && addr >= lo && addr <= hi && (size - 1u) <= (hi - addr);
}

/* Validated against C 1.81 MMU L1 table at 0x10030000:
 *  - 0x14000000..0x19AFFFFF: cached GUI/aux alias
 *  - 0x34000000..0x3A3FFFFF: cached preview alias
 *  - 0x80100000..0xFFFFFFFF: full 2 GiB DRAM */
static int view_valid_va(U addr, U size) {
    if (view_va_in(addr, size, 0x14000000u, 0x19afffffu)) return 1;
    if (view_va_in(addr, size, 0x34000000u, 0x3a3fffffu)) return 1;
    if (view_va_in(addr, size, 0x80100000u, 0xffffffffu)) return 1;
    return 0;
}

static int view_try_bank(U base, U bank, U ybytes, U ubytes, U *ya_out, U *ua_out) {
    U ya = RD(base + 0x210u + (bank & 3u) * 4u);
    U ua = RD(base + 0x220u + (bank & 3u) * 4u);
    if (!view_valid_va(ya, ybytes) || !view_valid_va(ua, ubytes)) return 0;
    *ya_out = ya;
    *ua_out = ua;
    return 1;
}

static int view_probe_base(struct view *v, U base, struct lv_plane *pl) {
    if ((RD(base + 0x1200u) & 1u) == 0u || (RD(base + 0x110u) & 1u) == 0u) return 0;
    U fmt = RD(base + 0x200u);
    U dim = RD(base + 0x204u);
    if (v->scope_hits == 0u) {
        v->last_fmt = fmt;
        v->last_dim = dim;
        v->last_ya = RD(base + 0x210u);
    }
    if (fmt == 0u) return 0;
    U pfmt = fmt & 0x1fu;
    U nv12 = 0u;
    if (pfmt == 4u) nv12 = 1u;
    else if (pfmt != 0u) return 0;
    U w = dim & 0xffffu;
    U h = (dim >> 16) & 0x3fffu;
    if (w < 160u || w > 1920u || h < 120u || h > 1280u) return 0;
    U ys = RD(base + 0x240u);
    U us = RD(base + 0x250u);
    U uvh = nv12 ? (h >> 1) : h;
    if (ys < w || ys > 8192u || us < w || us > 8192u || (ys & 1u) || (us & 1u)) return 0;
    U ybytes = ys * h;
    U ubytes = us * uvh;
    U reg260 = RD(base + 0x260u);
    U b_act = (reg260 >> 16) & 3u;
    U b_req = (reg260 >> 8) & 3u;
    U ya = 0u, ua = 0u;
    int ok = view_try_bank(base, b_act, ybytes, ubytes, &ya, &ua);
    if (!ok) ok = view_try_bank(base, b_req, ybytes, ubytes, &ya, &ua);
    if (!ok) {
        for (U b = 0u; b < 4u; b++) {
            if (view_try_bank(base, b, ybytes, ubytes, &ya, &ua)) {
                ok = 1;
                break;
            }
        }
    }
    if (!ok) return 0;
    pl->ya = ya; pl->ua = ua; pl->ys = ys; pl->us = us;
    pl->w = w; pl->h = h; pl->nv12 = nv12;
    v->last_fmt = fmt;
    v->last_dim = dim;
    v->last_ya = ya;
    return 1;
}

/* Only probe the display pipe owned by the active panel. Never probe 0x20148000. */
static int view_find_plane(struct view *v, U scr, struct lv_plane *pl) {
    if (scr == 1u) {
        if (view_probe_base(v, 0x20140000u, pl)) return 1;
    }
    if (view_probe_base(v, 0x20144000u, pl)) return 1;
    v->plane_misses++;
    return 0;
}

static U view_screen(struct view *v) {
    U screen=BYTE(VIEW_SCR_ADDR);
    v->seen_screens |= screen<3u ? (1u<<screen) : 8u;
    return screen;
}

static inline void view_sample_rgb(const struct lv_plane *pl, U sx, U sy, U *ro, U *go, U *bo) {
    U sx2 = sx & ~1u;
    U uvy = pl->nv12 ? (sy >> 1) : sy;
    const volatile uint8_t *yp = (const volatile uint8_t *)(uintptr_t)pl->ya;
    const volatile uint8_t *up = (const volatile uint8_t *)(uintptr_t)pl->ua;
    U y = yp[sy * pl->ys + sx];
    U u = up[uvy * pl->us + sx2];
    U vr = up[uvy * pl->us + sx2 + 1u];
    int c = (int)y - 16; if (c < 0) c = 0;
    int d = (int)u - 128;
    int e = (int)vr - 128;
    int r = (298 * c + 409 * e + 128) >> 8;
    int g = (298 * c - 100 * d - 208 * e + 128) >> 8;
    int b = (298 * c + 516 * d + 128) >> 8;
    if (r < 0) r = 0; else if (r > 255) r = 255;
    if (g < 0) g = 0; else if (g > 255) g = 255;
    if (b < 0) b = 0; else if (b > 255) b = 255;
    *ro = (U)r; *go = (U)g; *bo = (U)b;
}

static U view_ire_color(U y) {
    if (y < 18u)  return 0xffb02090u; /* <5%    purple */
    if (y < 42u)  return 0xffe05020u; /* 5-15%  blue */
    if (y < 98u)  return 0xff505050u; /* 15-38% dark gray */
    if (y < 122u) return 0xff30c030u; /* 38-48% middle gray green */
    if (y < 148u) return 0xff909090u; /* 48-58% mid gray */
    if (y < 178u) return 0xffb080f8u; /* 58-70% skin pink */
    if (y < 216u) return 0xffd0d0d0u; /* 70-85% light gray */
    if (y < 240u) return 0xff20e8f8u; /* 85-95% yellow */
    return 0xff2828ffu;               /* >95%   clip red */
}

static U view_band_color(U band) {
    if (band == 0u) return 0xff2828ffu;
    if (band == 1u) return 0xff20e8f8u;
    if (band == 2u) return 0xffd0d0d0u;
    if (band == 3u) return 0xffb080f8u;
    if (band == 4u) return 0xff909090u;
    if (band == 5u) return 0xff30c030u;
    if (band == 6u) return 0xff505050u;
    if (band == 7u) return 0xffe05020u;
    return 0xffb02090u;
}

static U view_rgb_blend(U bits) {
    if (bits == 1u) return 0xff3030ffu; /* R */
    if (bits == 2u) return 0xff30e830u; /* G */
    if (bits == 3u) return 0xff30e8ffu; /* R+G */
    if (bits == 4u) return 0xffff6030u; /* B */
    if (bits == 5u) return 0xffe840ffu; /* R+B */
    if (bits == 6u) return 0xffffe830u; /* G+B */
    if (bits == 7u) return 0xfff0f0f0u; /* R+G+B */
    return 0u;
}

static void view_active_rect(U scr, U cw, U ch, U *ix0, U *iy0, U *iw, U *ih) {
    if (scr == 1u) {
        /* C 1.81 EVF live-view viewport at 0xC2017738: 6 int16_t (src_w, src_h, rx0, ry0, rx1, ry1) */
        U sw = (U)HALF(0xc2017738u);
        U sh = (U)HALF(0xc201773au);
        int rx0 = (int)(int16_t)HALF(0xc201773cu);
        int ry0 = (int)(int16_t)HALF(0xc201773eu);
        int rx1 = (int)(int16_t)HALF(0xc2017740u);
        int ry1 = (int)(int16_t)HALF(0xc2017742u);
        if (sw >= 320u && sh >= 240u && rx0 >= 0 && ry0 >= 0 &&
            rx1 > rx0 && ry1 > ry0 && (U)rx1 <= cw && (U)ry1 <= 484u &&
            (U)(rx1 - rx0) >= 320u && (U)(ry1 - ry0) >= 240u) {
            *ix0 = (U)rx0;
            *iy0 = (U)ry0;
            *iw = (U)(rx1 - rx0);
            *ih = (U)(ry1 - ry0);
            return;
        }
        /* Fallback 3:2 active area inside 960x540 EVF, clear of bottom bar (y=484..528) */
        *ix0 = 132u; *iy0 = 15u; *iw = 696u; *ih = 464u;
        return;
    }
    *ix0 = 0u; *iy0 = 0u; *iw = cw; *ih = ch;
}

static void view_clear_mask_pixels(volatile U *fb, U cw, U ch, U ix0, U iy0, U iw, U ih) {
    U ix1 = ix0 + iw, iy1 = iy0 + ih;
    if (ix1 > cw) ix1 = cw;
    if (iy1 > ch) iy1 = ch;
    for (U y = iy0; y < iy1; y++) {
        volatile U *row = fb + y * cw;
        for (U x = ix0; x < ix1; x++) {
            U px = row[x];
            if (px == VIEW_MASK_SHADE || px == VIEW_MASK_LINE) row[x] = 0u;
        }
    }
}

static void view_draw_mask_rect(volatile U *fb, U cw, U ix0, U iy0, U iw, U ih, U mask) {
    U cx0 = ix0, cy0 = iy0, cx1 = ix0 + iw, cy1 = iy0 + ih;
    U horiz = 1u;
    /* Exact JPEG-aligned crop fractions for 5568x3712 outputs */
    if (mask == 1u) {
        U ch_c = view_udiv(ih * 2048u, 3712u);
        if (ch_c < ih && ch_c >= 2u) {
            cy0 = iy0 + ((ih - ch_c) >> 1);
            cy1 = cy0 + ch_c;
        }
    } else if (mask == 2u) {
        U ch_c = view_udiv(ih * 2368u, 3712u);
        if (ch_c < ih && ch_c >= 2u) {
            cy0 = iy0 + ((ih - ch_c) >> 1);
            cy1 = cy0 + ch_c;
        }
    } else if (mask == 3u) {
        U ch_c = view_udiv(ih * 3120u, 3712u);
        if (ch_c < ih && ch_c >= 2u) {
            cy0 = iy0 + ((ih - ch_c) >> 1);
            cy1 = cy0 + ch_c;
        }
    } else if (mask == 4u) {
        U cw_c = view_udiv(iw * 3712u, 5568u);
        if (cw_c < iw && cw_c >= 2u) {
            cx0 = ix0 + ((iw - cw_c) >> 1);
            cx1 = cx0 + cw_c;
        }
        horiz = 0u;
    } else {
        return;
    }
    U ix1 = ix0 + iw, iy1 = iy0 + ih;
    if (horiz) {
        for (U y = iy0; y < cy0; y++) {
            volatile U *row = fb + y * cw;
            for (U x = ix0; x < ix1; x++) if ((row[x] & 0xff000000u) == 0u) row[x] = VIEW_MASK_SHADE;
        }
        for (U y = cy1; y < iy1; y++) {
            volatile U *row = fb + y * cw;
            for (U x = ix0; x < ix1; x++) if ((row[x] & 0xff000000u) == 0u) row[x] = VIEW_MASK_SHADE;
        }
        volatile U *top = fb + cy0 * cw;
        volatile U *bot = fb + (cy1 - 1u) * cw;
        for (U x = ix0; x < ix1; x++) {
            U vt = top[x];
            if ((vt & 0xff000000u) == 0u || vt == VIEW_MASK_SHADE) top[x] = VIEW_MASK_LINE;
            U vb = bot[x];
            if ((vb & 0xff000000u) == 0u || vb == VIEW_MASK_SHADE) bot[x] = VIEW_MASK_LINE;
        }
    } else {
        for (U y = iy0; y < iy1; y++) {
            volatile U *row = fb + y * cw;
            for (U x = ix0; x < cx0; x++) if ((row[x] & 0xff000000u) == 0u) row[x] = VIEW_MASK_SHADE;
            for (U x = cx1; x < ix1; x++) if ((row[x] & 0xff000000u) == 0u) row[x] = VIEW_MASK_SHADE;
            U vl = row[cx0];
            if ((vl & 0xff000000u) == 0u || vl == VIEW_MASK_SHADE) row[cx0] = VIEW_MASK_LINE;
            U vr = row[cx1 - 1u];
            if ((vr & 0xff000000u) == 0u || vr == VIEW_MASK_SHADE) row[cx1 - 1u] = VIEW_MASK_LINE;
        }
    }
}

/* Self-clearing framing mask tracked per panel (bits 0..3 LCD, bits 4..7 EVF). */
static void view_apply_mask(struct view *v, volatile U *fb, U scr, U cw, U ch) {
    U shift = scr * 4u;
    U old_m = (v->mask_state >> shift) & 0xfu;
    U new_m = (v->mask > 0u && v->mask <= 4u) ? v->mask : 0u;
    if (old_m == 0u && new_m == 0u) return;
    U ix0 = 0u, iy0 = 0u, iw = cw, ih = ch;
    view_active_rect(scr, cw, ch, &ix0, &iy0, &iw, &ih);
    if (old_m != 0u && old_m != new_m) {
        view_clear_mask_pixels(fb, cw, ch, ix0, iy0, iw, ih);
    }
    if (new_m != 0u) {
        view_draw_mask_rect(fb, cw, ix0, iy0, iw, ih, new_m);
    }
    U state = v->mask_state & ~(0xfu << shift);
    state |= (new_m << shift);
    v->mask_state = state;
}

static volatile U *view_get_canvas(struct view *v, U *scr_out, U *cw_out, U *ch_out) {
    U scr = view_screen(v);
    if (scr > 1u) {
        v->native_draws++;
        v->fail_stage = 7u;
        return 0;
    }
    U cw = 0u, ch = 0u, handle_off = 4u;
    if (scr == 1u) {
        cw = 960u;
        ch = 540u;
        handle_off = 16u;
    } else {
        U dimp = CALL1(VIEW_SCR_FN, 0u);
        if (!dimp) { v->fail_stage = 3u; return 0; }
        cw = HALF(dimp);
        ch = HALF(dimp + 2u);
        if (cw != 720u || ch != 480u) {
            v->last_canvas = cw | (ch << 16);
            v->native_draws++;
            v->fail_stage = 3u;
            return 0;
        }
    }
    v->last_canvas = cw | (ch << 16);
    U handle = RD(VIEW_DISP_CTX + handle_off);
    if (!handle) {
        v->native_draws++;
        v->fail_stage = 3u;
        return 0;
    }
    U fb_addr = CALL1(VIEW_FB_FN, handle);
    v->last_fb = fb_addr;
    if (!view_valid_va(fb_addr, cw * ch * 4u) || BYTE(VIEW_SCR_ADDR) != scr ||
        RD(VIEW_DISP_CTX + handle_off) != handle) {
        v->fail_stage = 4u;
        return 0;
    }
    *scr_out = scr;
    *cw_out = cw;
    *ch_out = ch;
    return (volatile U *)(uintptr_t)fb_addr;
}

static void view_clear_scope_box(volatile U *fb, U cw, U x0, U y0, U x1, U y1) {
    for (U y = y0; y < y1; y++) {
        volatile U *row = fb + y * cw;
        for (U x = x0; x < x1; x++) row[x] = VIEW_SCOPE_BG;
    }
}

static void view_border_box(volatile U *fb, U cw, U x0, U y0, U x1, U y1) {
    volatile U *top = fb + y0 * cw;
    volatile U *bot = fb + (y1 - 1u) * cw;
    for (U x = x0; x < x1; x++) { top[x] = VIEW_SCOPE_BDR; bot[x] = VIEW_SCOPE_BDR; }
    for (U y = y0; y < y1; y++) {
        volatile U *row = fb + y * cw;
        row[x0] = VIEW_SCOPE_BDR;
        row[x1 - 1u] = VIEW_SCOPE_BDR;
    }
}

static inline U view_scratch_buf(const struct view *v) {
    return (v->scratch + 63u) & ~63u;
}

static void view_draw_rgb_hist(struct view *v, const struct lv_plane *pl,
                               volatile U *fb, U cw, U x0, U y0, U x1, U y1) {
    U bw = x1 - x0, bh = y1 - y0;
    uint16_t *bins = (uint16_t *)(uintptr_t)view_scratch_buf(v);
    for (U i = 0u; i < 300u; i++) bins[i] = 0u;
    U step_y = view_udiv(pl->h << 16, 48u);
    U step_x = view_udiv(pl->w << 16, 100u);
    for (U ry = 0u; ry < 48u; ry++) {
        U sy = (ry * step_y) >> 16;
        for (U rx = 0u; rx < 100u; rx++) {
            U sx = (rx * step_x) >> 16;
            U r, g, b;
            view_sample_rgb(pl, sx, sy, &r, &g, &b);
            U br = (r * 25443u) >> 16; /* r * 99 / 255 */
            U bg = (g * 25443u) >> 16;
            U bb = (b * 25443u) >> 16;
            if (br > 99u) br = 99u;
            if (bg > 99u) bg = 99u;
            if (bb > 99u) bb = 99u;
            bins[br]++;
            bins[100u + bg]++;
            bins[200u + bb]++;
        }
    }
    U sum = 0u, nz = 0u, mx = 0u;
    for (U i = 0u; i < 300u; i++) {
        U c = bins[i];
        if (c > mx) mx = c;
        if (c) { sum += c; nz++; }
    }
    U scale = mx;
    if (nz) {
        U cap = view_udiv(sum, nz) * 4u;
        if (cap > 0u && cap < scale) scale = cap;
    }
    if (scale == 0u) scale = 1u;
    /* Subtle 25/50/75% vertical guide lines */
    for (U y = y0 + 1u; y < y1 - 1u; y++) {
        volatile U *row = fb + y * cw;
        row[x0 + (bw >> 2)] = VIEW_SCOPE_GRID;
        row[x0 + (bw >> 1)] = VIEW_SCOPE_GRID;
        row[x0 + ((bw * 3u) >> 2)] = VIEW_SCOPE_GRID;
    }
    U plot_h = bh - 2u;
    U h_scale = view_udiv(plot_h << 16, scale);
    for (U i = 0u; i < 100u; i++) {
        U px = x0 + view_udiv(i * bw, 100u);
        U px_end = x0 + view_udiv((i + 1u) * bw, 100u);
        if (px_end <= px) px_end = px + 1u;
        if (px_end > x1) px_end = x1;
        U hr = ((U)bins[i] * h_scale) >> 16;
        U hg = ((U)bins[100u + i] * h_scale) >> 16;
        U hb = ((U)bins[200u + i] * h_scale) >> 16;
        if (hr > plot_h) hr = plot_h;
        if (hg > plot_h) hg = plot_h;
        if (hb > plot_h) hb = plot_h;
        for (U dy = 0u; dy < plot_h; dy++) {
            U bits = (dy < hr ? 1u : 0u) | (dy < hg ? 2u : 0u) | (dy < hb ? 4u : 0u);
            if (!bits) continue;
            U col = view_rgb_blend(bits);
            volatile U *row = fb + (y1 - 2u - dy) * cw;
            for (U x = px; x < px_end; x++) row[x] = col;
        }
    }
}

static void view_draw_waveform(struct view *v, const struct lv_plane *pl,
                               volatile U *fb, U cw, U x0, U y0, U x1, U y1) {
    U bw = x1 - x0, bh = y1 - y0;
    uint8_t *wf = (uint8_t *)(uintptr_t)view_scratch_buf(v);
    for (U i = 0u; i < 96u * 64u; i++) wf[i] = 0u;
    const volatile uint8_t *yp = (const volatile uint8_t *)(uintptr_t)pl->ya;
    U step_x = view_udiv(pl->w << 16, 96u);
    U step_y = view_udiv(pl->h << 16, 64u);
    for (U col = 0u; col < 96u; col++) {
        U sx = (col * step_x) >> 16;
        uint8_t *dst = wf + col * 64u;
        for (U r = 0u; r < 64u; r++) {
            U sy = (r * step_y) >> 16;
            int yv = (int)yp[sy * pl->ys + sx] - 16;
            if (yv < 0) yv = 0;
            U yb = ((U)yv * 18853u) >> 16; /* yv * 63 / 219 */
            if (yb > 63u) yb = 63u;
            if (dst[yb] < 255u) dst[yb]++;
        }
    }
    /* 25/50/75% horizontal graticule */
    for (U k = 1u; k <= 3u; k++) {
        U gy = y0 + ((bh * k) >> 2);
        volatile U *row = fb + gy * cw;
        for (U x = x0 + 1u; x < x1 - 1u; x++) row[x] = VIEW_SCOPE_GRID;
    }
    U ox = x0 + (bw > 192u ? (bw - 192u) >> 1 : 0u);
    U ph = bh - 4u;
    U ph_scale = view_udiv(ph << 16, 63u);
    for (U col = 0u; col < 96u; col++) {
        const uint8_t *src = wf + col * 64u;
        U px = ox + col * 2u;
        for (U yb = 0u; yb < 64u; yb++) {
            U cnt = src[yb];
            if (!cnt) continue;
            U color;
            if (yb >= 61u) color = 0xff4040ffu; /* >95% IRE clip warning */
            else if (cnt == 1u) color = 0xff186018u;
            else if (cnt == 2u) color = 0xff28a828u;
            else if (cnt <= 5u) color = 0xff48f048u;
            else color = 0xffd8ffd8u;
            U py = y1 - 3u - ((yb * ph_scale) >> 16);
            volatile U *row = fb + py * cw;
            if (px < x1 - 1u) row[px] = color;
            if (px + 1u < x1 - 1u) row[px + 1u] = color;
        }
    }
}

static U view_parade_color(U ch, U cnt) {
    if (ch == 0u) {
        if (cnt == 1u) return 0xff181870u;
        if (cnt == 2u) return 0xff2828b8u;
        return 0xff5858ffu;
    }
    if (ch == 1u) {
        if (cnt == 1u) return 0xff186818u;
        if (cnt == 2u) return 0xff28b828u;
        return 0xff58ff58u;
    }
    if (cnt == 1u) return 0xff702018u;
    if (cnt == 2u) return 0xffb84028u;
    return 0xffff7858u;
}

static void view_draw_parade(struct view *v, const struct lv_plane *pl,
                             volatile U *fb, U cw, U x0, U y0, U x1, U y1) {
    U bh = y1 - y0;
    uint8_t *par = (uint8_t *)(uintptr_t)view_scratch_buf(v);
    for (U i = 0u; i < 3u * 32u * 64u; i++) par[i] = 0u;
    U step_x = view_udiv(pl->w << 16, 64u);
    U step_y = view_udiv(pl->h << 16, 48u);
    for (U col = 0u; col < 64u; col++) {
        U sx = (col * step_x) >> 16;
        U pcol = col >> 1;
        for (U ry = 0u; ry < 48u; ry++) {
            U sy = (ry * step_y) >> 16;
            U r, g, b;
            view_sample_rgb(pl, sx, sy, &r, &g, &b);
            U idx_r = pcol * 64u + (r >> 2);
            U idx_g = 2048u + pcol * 64u + (g >> 2);
            U idx_b = 4096u + pcol * 64u + (b >> 2);
            if (par[idx_r] < 255u) par[idx_r]++;
            if (par[idx_g] < 255u) par[idx_g]++;
            if (par[idx_b] < 255u) par[idx_b]++;
        }
    }
    for (U k = 1u; k <= 3u; k++) {
        U gy = y0 + ((bh * k) >> 2);
        volatile U *row = fb + gy * cw;
        for (U x = x0 + 1u; x < x1 - 1u; x++) row[x] = VIEW_SCOPE_GRID;
    }
    /* Panel dividers at x0+67 and x0+133 */
    for (U y = y0 + 1u; y < y1 - 1u; y++) {
        volatile U *row = fb + y * cw;
        if (x0 + 67u < x1) row[x0 + 67u] = VIEW_SCOPE_GRID;
        if (x0 + 133u < x1) row[x0 + 133u] = VIEW_SCOPE_GRID;
    }
    U ph = bh - 4u;
    U ph_scale = view_udiv(ph << 16, 63u);
    for (U ch = 0u; ch < 3u; ch++) {
        U panel_x = x0 + 2u + ch * 66u;
        const uint8_t *base = par + ch * 2048u;
        for (U col = 0u; col < 32u; col++) {
            U px = panel_x + col * 2u;
            const uint8_t *src = base + col * 64u;
            for (U yb = 0u; yb < 64u; yb++) {
                U cnt = src[yb];
                if (!cnt) continue;
                U color = view_parade_color(ch, cnt);
                U py = y1 - 3u - ((yb * ph_scale) >> 16);
                volatile U *row = fb + py * cw;
                if (px < x1 - 1u) row[px] = color;
                if (px + 1u < x1 - 1u) row[px + 1u] = color;
            }
        }
    }
}

static void view_draw_false_color(const struct lv_plane *pl,
                                  volatile U *fb, U cw, U x0, U y0, U x1, U y1) {
    U bh = y1 - y0;
    const volatile uint8_t *yp = (const volatile uint8_t *)(uintptr_t)pl->ya;
    U fw = 150u;
    if (fw + 10u > (x1 - x0)) fw = (x1 - x0) - 10u;
    U cols = fw >> 1;
    U rows = (bh - 2u) >> 1;
    U step_x = view_udiv(pl->w << 16, cols);
    U step_y = view_udiv(pl->h << 16, rows);
    for (U r = 0u; r < rows; r++) {
        U sy = (r * step_y) >> 16;
        U py = y0 + 1u + r * 2u;
        volatile U *row0 = fb + py * cw;
        volatile U *row1 = fb + (py + 1u) * cw;
        const volatile uint8_t *ysrc = yp + sy * pl->ys;
        for (U c = 0u; c < cols; c++) {
            U sx = (c * step_x) >> 16;
            U col = view_ire_color(ysrc[sx]);
            U px = x0 + 1u + c * 2u;
            row0[px] = col; row0[px + 1u] = col;
            row1[px] = col; row1[px + 1u] = col;
        }
    }
    /* Vertical separator + 9-band IRE legend bar (top = Red >95%, bottom = Purple <5%) */
    U lx0 = x0 + fw + 3u;
    U lx1 = x1 - 2u;
    U leg_h = bh - 2u;
    for (U y = y0 + 1u; y < y1 - 1u; y++) {
        volatile U *row = fb + y * cw;
        row[x0 + fw + 1u] = VIEW_SCOPE_GRID;
        U rel = y - (y0 + 1u);
        U band = view_udiv(rel * 9u, leg_h);
        if (band > 8u) band = 8u;
        U col = view_band_color(band);
        for (U x = lx0; x < lx1; x++) row[x] = col;
    }
}

/* Called right after LiveView synchronous OSD commit 0x1032402E -> 0x1044C1DC on LCD & EVF. */
void view_mask_overlay(struct view *v) {
    if (!v) return;
    U scr_now = BYTE(VIEW_SCR_ADDR);
    if (scr_now > 1u) return;
    U shift = scr_now * 4u;
    U old_m = (v->mask_state >> shift) & 0xfu;
    U new_m = (v->mask > 0u && v->mask <= 4u) ? v->mask : 0u;
    if (new_m == 0u && old_m == 0u) return;
    U scr = 0u, cw = 0u, ch = 0u;
    volatile U *fb = view_get_canvas(v, &scr, &cw, &ch);
    if (!fb) return;
    view_apply_mask(v, fb, scr, cw, ch);
    CALL1(VIEW_FLUSH_FN, scr == 1u ? 1u : 0u);
}

/* Called from Thumb hook at 0x10323556. Returns 1 if scope replaced stock draw, 0 to fall through. */
U view_scope_render(struct view *v, U ctx) {
    if (!v) return 0u;
    v->render_calls++;
    if (!ctx || !RD(ctx + 0x28u)) { v->fail_stage = 1u; return 0u; }
    if (v->scope == 0u && v->mask == 0u && v->mask_state == 0u) { v->fail_stage = 2u; return 0u; }
    U scr = 0u, cw = 0u, ch = 0u;
    volatile U *fb = view_get_canvas(v, &scr, &cw, &ch);
    if (!fb) return 0u;
    U flush_id = scr == 1u ? 1u : 0u;
    view_apply_mask(v, fb, scr, cw, ch);
    if (v->scope == 0u) {
        v->fail_stage = 0u;
        CALL1(VIEW_FLUSH_FN, flush_id);
        return 0u;
    }
    U entry = RD(HIST_DESC + 0x30u);
    if (!entry) {
        v->fail_stage = 5u;
        CALL1(VIEW_FLUSH_FN, flush_id);
        return 0u;
    }
    U roff = entry + 0x0au + scr * 8u;
    U x0 = (U)HALF(roff);
    U y0 = (U)HALF(roff + 2u);
    U x1 = (U)HALF(roff + 4u);
    U y1 = (U)HALF(roff + 6u);
    if (x0 >= x1 || y0 >= y1 || x1 > cw || y1 > ch || (x1 - x0) < 64u || (y1 - y0) < 48u) {
        v->fail_stage = 5u;
        CALL1(VIEW_FLUSH_FN, flush_id);
        return 0u;
    }
    struct lv_plane pl;
    if (!v->scratch || !view_find_plane(v, scr, &pl)) {
        v->fail_stage = 6u;
        CALL1(VIEW_FLUSH_FN, flush_id);
        return 0u;
    }
    v->fail_stage = 0u;
    v->scope_hits++;
    view_clear_scope_box(fb, cw, x0, y0, x1, y1);
    if (v->scope == 1u) view_draw_rgb_hist(v, &pl, fb, cw, x0, y0, x1, y1);
    else if (v->scope == 2u) view_draw_waveform(v, &pl, fb, cw, x0, y0, x1, y1);
    else if (v->scope == 3u) view_draw_parade(v, &pl, fb, cw, x0, y0, x1, y1);
    else if (v->scope == 4u) view_draw_false_color(&pl, fb, cw, x0, y0, x1, y1);
    view_border_box(fb, cw, x0, y0, x1, y1);
    CALL1(VIEW_FLUSH_FN, flush_id);
    return 1u;
}

/* The EXIF writers receive separate, uncropped descriptors. Keep the actual
 * input/output pairs outside the 184 bytes copied on each encoder retry. */
struct crop_work {
    U params[46];
    volatile U original[3], encoded[3];
};
_Static_assert(sizeof(struct crop_work)<=256,"crop workspace");

/* Return cropped main-JPEG dimensions for Playback file index & MakerNote 0x0016. */
U view_main_size(struct view *v, U stock_size) {
    if (!v || !v->crop_buf) return stock_size;
    v->idx_count++;
    struct crop_work *work = (struct crop_work *)(uintptr_t)v->crop_buf;
    U encoded = work->encoded[0];
    if (encoded && work->original[0] == stock_size) return encoded;
    return stock_size;
}

static U view_m15_mask_for_main(U mw, U mh, U allow_sq) {
    if ((mw == 5568u && mh == 2048u) || (mw == 4176u && mh == 1536u) || (mw == 2784u && mh == 1024u)) return 1u;
    if ((mw == 5568u && mh == 2368u) || (mw == 4176u && mh == 1776u) || (mw == 2784u && mh == 1184u)) return 2u;
    if ((mw == 5568u && mh == 3120u) || (mw == 4176u && mh == 2336u) || (mw == 2784u && mh == 1552u)) return 3u;
    if (allow_sq && ((mw == 3712u && mh == 3712u) || (mw == 2784u && mh == 2784u) || (mw == 1856u && mh == 1856u))) return 4u;
    return 0u;
}

static U view_m15_preview_for_mask(U mask, U small) {
    if (small) {
        if (mask == 1u) return 640u | (224u << 16);
        if (mask == 2u) return 640u | (272u << 16);
        if (mask == 3u) return 640u | (352u << 16);
        if (mask == 4u) return 416u | (416u << 16);
    } else {
        if (mask == 1u) return 1620u | (592u << 16);
        if (mask == 2u) return 1620u | (688u << 16);
        if (mask == 3u) return 1620u | (896u << 16);
        if (mask == 4u) return 1072u | (1072u << 16);
    }
    return 0u;
}

/* Playback preview size lookup (0x1033FB00 standard & 0x1033FB80 extended). */
U view_pb_preview(struct view *v, U pb_obj, U area, U small) {
    if (!v || !pb_obj) return 0u;
    if (BYTE(pb_obj + 4u) != 0u) return 0u; /* JPEG only; keep RAW/NEF stock */
    U desc = RD(pb_obj + 12u);
    if (!desc) return 0u;
    U allow_sq = 0u;
    if (area == 0u || area == 1u) allow_sq = 1u; /* 0x1033FB5C maps DX area 9 -> 1 */
    else if (area != 0xffu) return 0u;           /* 0x1033FB80 passes 0xff: non-square only */
    U mw = (U)HALF(desc + 0x398u);
    U mh = (U)HALF(desc + 0x39au);
    U mask = view_m15_mask_for_main(mw, mh, allow_sq);
    if (!mask) return 0u;
    v->pb_hits++;
    return view_m15_preview_for_mask(mask, small);
}

/* Playback JPEG SOF0 validator (0x1033F85A): accept actual cropped MP[1]/MP[2]/main dims & sync desc. */
U view_pb_sof_match(struct view *v, U desc, U aw, U ah) {
    if (!v || !desc || !aw || !ah) return 0u;
    U mw = (U)HALF(desc + 0x398u);
    U mh = (U)HALF(desc + 0x39au);
    U mask = view_m15_mask_for_main(mw, mh, 1u);
    if (!mask) return 0u;
    U act = aw | (ah << 16);
    if (act != view_m15_preview_for_mask(mask, 1u) &&
        act != view_m15_preview_for_mask(mask, 0u) &&
        !(aw == mw && ah == mh)) {
        return 0u;
    }
    WR16(desc + 0x39cu, aw);
    WR16(desc + 0x39eu, ah);
    v->pb_hits++;
    return 1u;
}

/* Playback decoder buffer geometry (0x1034448C & 0x10344A48) for DX cropped JPEGs. */
U view_pb_small_dim(struct view *v, U entry, U raw_area) {
    if (!v || !entry) return 0u;
    if (raw_area != 9u && raw_area != 0u) return 0u;
    U mw = CALL1(0x10378678u, entry);
    U mh = CALL1(0x10378682u, entry);
    U mask = view_m15_mask_for_main(mw, mh, 1u);
    if (!mask) return 0u;
    v->pb_hits++;
    return view_m15_preview_for_mask(mask, 1u);
}

U view_exif_size(struct view *v, U context, U job) {
    U id=BYTE(job+0x18u);
    U table=RD(context+12u);
    U desc=RD(table+(id==6u ? 12u : id==7u ? 16u : 0u));
    U size=HALF(desc+2u) | ((U)HALF(desc+4u)<<16);
    if(!v->crop_buf || (id!=1u && id!=6u && id!=7u)) return size;
    struct crop_work *work=(struct crop_work *)(uintptr_t)v->crop_buf;
    U index=id==1u ? 0u : id-5u;
    U encoded=work->encoded[index];
    if (encoded && work->original[index]==size) size=encoded;
    if (id==1u) {
        v->exif_main=size;
        v->exif_count++;
    }
    return size;
}

/* The small DCF thumbnail must stay 160x120. Mask its native letterboxed
 * NV16 copy, leaving both the input and any LUT lease intact. */
static U view_thumbnail(struct view *v,U ya,U ua) {
    U out=(v->thumb_buf+63u)&~63u;
    /* 30, 26, 15, 6 rows per edge. Pack into an immediate so GCC cannot
     * introduce an absolute .rodata pointer into the relocatable kernel. */
    U top=(0x060f1a1eu >> ((v->mask-1u)*8u)) & 255u;
    U side=v->mask==4u ? 26u : 0u;
    for(U y=0;y<120u;y++) {
        U row=y*160u;
        for(U x=0;x<160u;x+=2u) {
            U pos=row+x;
            int show=y>=top && y<120u-top && x>=side && x<160u-side;
            WR16(out+pos,show ? HALF(ya+pos) : 0u);
            WR16(out+19200u+pos,show ? HALF(ua+pos) : 0x8080u);
        }
    }
    dma_clean(out,38400u);
    return out;
}

/* post_bind sees the final source, including any applied LUT. */
U view_crop_jpeg(struct view *v, U p) {
    if (!v || !p || !v->crop_buf) return p;
    U w=HALF(p+0x1au), h=HALF(p+0x1cu);
    U thumb=w==160u && h==120u;
    if (!thumb && (w<640u || h<400u)) return p;
    struct crop_work *work=(struct crop_work *)(uintptr_t)v->crop_buf;
    U index=w==640u ? 1u : w==1620u ? 2u : 0u;
    if (!thumb) work->encoded[index]=0;
    if (!v->mask || v->mask>4u || BYTE(p+0x18u)!=1u || BYTE(p+0x56u)!=0u) return p;
    U sy = RD(p + 0x78u);
    U su = RD(p + 0x7cu);
    U ya = RD(p + 0x70u);
    U ua = RD(p + 0x74u);
    if (sy < w || su < w || sy > 8192u || su > 8192u) return p;
    if (!view_valid_va(ya, sy * h) || !view_valid_va(ua, su * h)) return p;
    U cw = w, ch = h, x0 = 0u, y0 = 0u;
    if (thumb) {
        if (!v->thumb_buf || sy!=160u || su!=160u || ua!=ya+19200u || (ya&63u)) return p;
        ya=view_thumbnail(v,ya,ua);
        ua=ya+19200u;
    } else if (v->mask == 1u) {
        ch = view_udiv(w * 24u, 65u) & ~15u;
        y0 = ((h - ch) >> 1) & ~3u;
    } else if (v->mask == 2u) {
        ch = view_udiv(w * 100u, 235u) & ~15u;
        y0 = ((h - ch) >> 1) & ~3u;
    } else if (v->mask == 3u) {
        ch = ((w * 9u) >> 4) & ~15u;
        y0 = ((h - ch) >> 1) & ~3u;
    } else {
        cw = h & ~15u;
        ch = cw;
        x0 = ((w - cw) >> 1) & ~63u;
        y0 = ((h - ch) >> 1) & ~3u;
    }
    if (cw < 64u || ch < 64u || cw > w || ch > h || (!thumb && cw == w && ch == h) ||
        x0 + cw > w || y0 + ch > h) {
        return p;
    }
    U dst = v->crop_buf;
    const volatile U *src = (const volatile U *)(uintptr_t)p;
    volatile U *out = (volatile U *)(uintptr_t)dst;
    for (U i = 0u; i < 46u; i++) out[i] = src[i];
    WR16(dst + 0x1au, cw);
    WR16(dst + 0x1cu, ch);
    WR(dst + 0x70u, ya + y0 * sy + x0);
    WR(dst + 0x74u, ua + y0 * su + x0);
    if (!thumb) {
        work->original[index]=w | (h<<16);
        work->encoded[index]=cw | (ch<<16);
        v->crop_hits++;
    }
    return dst;
}

/* Entry 0 is the stock mm label. Only undo a visibility bit we set ourselves. */
static void view_label(struct view *v,U mm10) {
    U entry=RD(FOCAL_DESC+0x30);
    if(entry!=0xc182bef8u) return;
    volatile uint8_t *show=(volatile uint8_t *)(uintptr_t)(entry+1);
    if(BYTE(VIEW_SCR_ADDR)<=1u && v->focal && mm10 && mm10<=30000 && RD(entry+0x24)) {
        if(!*show) {
            *show=1;
            v->owned=1;
        }
    } else if(v->owned) {
        if(*show==1) *show=0;
        v->owned=0;
    }
}

/* The descriptor table is shared. Restore stock masks on HDMI output,
 * and reapply saved preferences on LCD (0) and EVF (1). */
static U view_layout(struct view *v) {
    U screen=view_screen(v);
    U active=screen<=1u;
    U pages=active ? v->pages : 4u;
    if (v->layout_screen!=screen+1u) {
        U focal=active && v->focal==2u ? 0xfffu : 0x111u;
        for(U i=4;i<=36;i+=4) {
            WR(HIST_DESC+i,pages*0x111u);
            WR(FOCAL_DESC+i,focal);
        }
        v->layout_screen=screen+1u;
        if (!active && v->owned) view_label(v,0u);
    }
    return pages;
}

U view_hist_allowed(struct view *v,U page) {
    v->hist_calls++;
    v->last_disp=page;
    U pages=view_layout(v);
    return page<4u && ((pages>>page)&1u);
}

void view_focal(struct view *v,U mm10) {
    v->updates++;
    v->last_mm10=mm10;
    view_layout(v);
    view_label(v,mm10);
}

static void view_apply(struct view *v) {
    v->zebra=v->pattern ? v->pattern | ((v->level+1)<<8) : 0;
    v->pages=v->hist==0 ? 4 : v->hist==1 ? 12 : v->hist==2 ? 15 : 0;
    v->layout_screen=0;
    view_layout(v);
    if(!v->focal && v->owned) view_label(v,0);
}

void view_init(struct view *v) {
    U *p=view_buffer(v);
    v->focal=1;
    v->pattern=0;
    v->level=1;
    v->hist=1;
    v->scope=1;
    v->mask=0;
    v->saved=1;
    U n=sound_io(v->cfg_path,PTR(p),64,0);
    if(n==16 && p[0]==VIEW_CFG2) {
        U w1=p[1], w2=p[2];
        U focal=w1&255u, scope=(w1>>8)&255u, mask=(w1>>16)&255u;
        U pattern=w2&255u, level=(w2>>8)&255u, hist=(w2>>16)&255u;
        if(focal<3u && scope<5u && mask<5u && pattern<3u && level<8u && hist<4u &&
           p[3]==view_cfg2_crc(w1,w2)) {
            v->focal=focal;
            v->scope=scope;
            v->mask=mask;
            v->pattern=pattern;
            v->level=level;
            v->hist=hist;
        }
    } else if(n==16 && p[0]==VIEW_CFG && p[1]<3 && p[2]<3 && (p[3]&255)<8 &&
       ((p[3]>>8)&255)<4 && (p[3]>>16)==(0xa55au^p[1]^(p[2]<<4)^(p[3]&65535))) {
        v->focal=p[1];
        v->pattern=p[2];
        v->level=p[3]&255;
        v->hist=(p[3]>>8)&255;
    }
    view_apply(v);
}

void view_action(struct view *v,U row) {
    if(row==0) v->focal=v->focal==2 ? 0 : v->focal+1;
    else if(row==1) v->pattern=v->pattern==2 ? 0 : v->pattern+1;
    else if(row==2) v->level=(v->level+1)&7;
    else if(row==3) v->hist=(v->hist+1)&3;
    else if(row==4) v->scope=v->scope>=4 ? 0 : v->scope+1;
    else if(row==5) v->mask=v->mask>=4 ? 0 : v->mask+1;
    else return;
    view_apply(v);
    U *p=view_buffer(v);
    U w1=v->focal | (v->scope<<8) | (v->mask<<16);
    U w2=v->pattern | (v->level<<8) | (v->hist<<16);
    p[0]=VIEW_CFG2;
    p[1]=w1;
    p[2]=w2;
    p[3]=view_cfg2_crc(w1,w2);
    v->saved=sound_io(v->cfg_path,PTR(p),16,1)==16;
}

static void view_export(struct view *v) {
    U *p=view_buffer(v);
    p[0]=VIEW_CFG2;
    p[1]=v->updates;
    p[2]=v->last_mm10;
    p[3]=v->photo_calls;
    p[4]=v->zebra;
    p[5]=v->hist_calls;
    p[6]=v->last_disp;
    p[7]=v->pages;
    p[8]=v->render_calls;
    p[9]=v->scope_hits;
    p[10]=v->plane_misses;
    p[11]=(v->fail_stage & 0xffu) | (v->crop_hits << 8);
    p[12]=v->last_fb;
    p[13]=v->last_fmt;
    p[14]=v->last_dim;
    p[15]=v->last_ya;
    p[16]=v->seen_screens;
    p[17]=v->native_draws;
    p[18]=v->last_canvas;
    p[19]=v->exif_main;
    p[20]=v->exif_count;
    struct crop_work *work=(struct crop_work *)(uintptr_t)v->crop_buf;
    p[21]=work->original[0];
    p[22]=work->encoded[0];
    p[23]=v->mask;
    sound_io(v->log_path,PTR(p),96,1);
}
