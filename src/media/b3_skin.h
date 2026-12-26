/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * https://github.com/WonderLantern/wonder-lantern-z30
 * F5 port for the Z fc M16 private luma rows. */
#include <arm_acle.h>

typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef short s16;
typedef unsigned char u8;

#define F5_BLOCK      4
#define F5_MAX_W      1024u
#define F5_SCRATCH    0x5000u   /* one core's f5_ctx and row buffers */
#define F5_OUTSIDE    4096      /* r2 from here on: alpha 0 */
#define F5_FULL       2007      /* r2 up to here: alpha 255 */
#define F5_ROW_STEP   32u       /* rows per par_for chunk */
#define F5_HALO       16
#define F5_MS_PER_MPX 474u
#define F5_BUDGET     255000000u
#define F5_MAX_FACES  4u
#define F5_MOD3(j)    ((j) - 3u * (((j) * 43691u) >> 17))
#define F5_DIV24(n)   (((u32)(n) * 43691u) >> 20)

typedef struct { s32 x0, x1, y0, y1, s, u0, t, v0; } f5_ell;
typedef struct { u32 left, top, w, h, scale, cost; f5_ell e; } f5_pick_t;

typedef struct {
    const u8 *img;       /* source rows: the cached copy of the region, or the plane itself */
    u8 *dst;             /* the region in the plane */
    u32 ipitch, dpitch, copied, cached;
    u32 w, h, sw, sh, cw, fw, passes, thr, k, no, changed;
    f5_ell e;
    u8 *orig, *stage[3], *raw, *edge, *out;
    s16 *delta;
    s32 *uu, *mix;
    s32 mid;             /* uu falls up to mid - 1 and rises from mid on */
    u32 weight[25];      /* op * k by gate where alpha is 255 */
    s32 otag[9], stag[3][3], dtag[2], rtag[4], etag[3];
} f5_ctx;

static u32 f5_div(u32 n, u32 d)
{
    u32 q = 0u, rem = 0u;
    for (s32 i = 31; i >= 0; --i) {
        rem = (rem << 1) | ((n >> i) & 1u);
        if (rem >= d) { rem -= d; q |= 1u << i; }
    }
    return q;
}

static u32 f5_same_ratio(u32 w, u32 h, u32 other_w, u32 other_h)
{
    u32 a = w * other_h, b = h * other_w;
    return 50u * (a > b ? a - b : b - a) < b;
}

static u32 f5_scratch_bytes(u32 w, u32 passes)
{
    u32 cw = (((w + 3u) >> 2) + 3u) & ~3u, fw = (w + 3u) & ~3u;
    return ((sizeof(f5_ctx) + 3u) & ~3u) + (2u * passes + 3u) * cw + passes * 3u * cw + 2u * 2u * cw +
           4u * fw + 3u * fw + fw + 4u * fw + 4u * (cw + 2u);
}

/* Whole words, eight per bus transfer (the plane is usually uncached). */
static void f5_copy(void *dst, const void *src, u32 words)
{
    u32 *d = (u32 *)dst;
    const u32 *s = (const u32 *)src;
    for (; words >= 8u; words -= 8u, d += 8, s += 8)
        __asm__ volatile ("ldmia %0, {r2-r6, r8, r9, r12}\n\tstmia %1, {r2-r6, r8, r9, r12}"
                          :: "r"(s), "r"(d) : "r2", "r3", "r4", "r5", "r6", "r8", "r9", "r12", "memory");
    for (; words; --words) *(volatile u32 *)d++ = *(const volatile u32 *)s++;
}

/* Per-byte maximum. */
static inline __attribute__((always_inline)) u32 f5_max4(u32 a, u32 b)
{
    u32 r;
    __asm__("usub8 %0, %1, %2\n\tsel %0, %1, %2" : "=&r"(r) : "r"(a), "r"(b) : "cc");
    return r;
}

/* Per-byte absolute difference. */
static inline __attribute__((always_inline)) u32 f5_diff4(u32 a, u32 b)
{
    return __uqsub8(a, b) | __uqsub8(b, a);
}

/* Repeat the last cell of a block row up to its word boundary. */
static void f5_pad(const f5_ctx *c, u8 *row)
{
    for (u32 x = c->sw; x < c->cw; ++x) row[x] = row[c->sw - 1u];
}

/* b where |b - m| <= thr, else m, per byte. */
static inline __attribute__((always_inline)) u32 f5_near4(u32 b, u32 m, u32 thr)
{
    u32 r, d = f5_diff4(b, m);
    __asm__("usub8 %0, %1, %2\n\tsel %0, %3, %4" : "=&r"(r) : "r"(thr), "r"(d), "r"(b), "r"(m) : "cc");
    return r;
}

/* Two halfwords: (s + 2 - (s < 4 m)) >> 2, the mean of four neighbours rounded half away from m. */
static inline __attribute__((always_inline)) u32 f5_mean2(u32 s, u32 m)
{
    u32 t;
    __asm__("usub16 %0, %1, %2\n\tsel %0, %3, %4" : "=&r"(t) : "r"(s), "r"(m << 2), "r"(0x00020002u), "r"(0x00010001u) : "cc");
    return ((s + t) >> 2) & 0x00FF00FFu;
}

static u8 *f5_orig(f5_ctx *c, s32 j)
{
    u32 slot = (u32)j;
    while (slot >= c->no) slot -= c->no;
    u8 *row = c->orig + slot * c->cw;
    if (c->otag[slot] != j) {
        const volatile u32 *src[4];
        for (u32 dy = 0u; dy < 4u; ++dy) {
            u32 yy = ((u32)j << 2) + dy;
            src[dy] = (const volatile u32 *)(c->img + (yy < c->h ? yy : c->h - 1u) * c->ipitch);
        }
        const volatile u32 *p0 = src[0], *p1 = src[1], *p2 = src[2], *p3 = src[3];
        for (u32 bx = 0u; bx < c->sw; ++bx) {
            u32 sum = __usad8(p0[bx], 0u);
            sum = __usada8(p1[bx], 0u, sum);
            sum = __usada8(p2[bx], 0u, sum);
            sum = __usada8(p3[bx], 0u, sum);
            row[bx] = (u8)((sum + 8u) >> 4);
        }
        f5_pad(c, row);
        c->otag[slot] = j;
    }
    return row;
}

static u8 *f5_stage(f5_ctx *c, u32 s, s32 j);

static u8 *f5_prev(f5_ctx *c, u32 s, s32 j)
{
    return s ? f5_stage(c, s, j) : f5_orig(c, j);
}

static u8 *f5_stage(f5_ctx *c, u32 s, s32 j)
{
    u32 slot = F5_MOD3((u32)j);
    u8 *row = c->stage[s - 1u] + slot * c->cw;
    if (c->stag[s - 1u][slot] != j) {
        const u8 *top = f5_prev(c, s - 1u, j > 0 ? j - 1 : 0);
        const u8 *mid = f5_prev(c, s - 1u, j);
        const u8 *bot = f5_prev(c, s - 1u, j + 1 < (s32)c->sh ? j + 1 : (s32)c->sh - 1);
        /* Four cells at a time. With t = each neighbour within thr of m, else m, and s their sum:
         * m + round((s - 4 m) / 4), halves away from zero, is (s + 2) >> 2 for s >= 4 m and
         * (s + 1) >> 2 below. */
        const u32 *tw = (const u32 *)top, *mw = (const u32 *)mid, *bw = (const u32 *)bot;
        u32 *o = (u32 *)row, n = c->cw >> 2, thr = c->thr * 0x01010101u;
        u32 m = mw[0], left = m & 255u;
        for (u32 i = 0u; i < n; ++i) {
            u32 next = i + 1u < n ? mw[i + 1u] : m >> 24;
            u32 a = f5_near4(tw[i], m, thr), b = f5_near4(bw[i], m, thr);
            u32 l = f5_near4((m << 8) | left, m, thr), r = f5_near4((m >> 8) | (next << 24), m, thr);
            u32 even = __uxtb16(a) + __uxtb16(b) + __uxtb16(l) + __uxtb16(r);
            u32 odd = __uxtb16(a >> 8) + __uxtb16(b >> 8) + __uxtb16(l >> 8) + __uxtb16(r >> 8);
            o[i] = f5_mean2(even, __uxtb16(m)) | (f5_mean2(odd, __uxtb16(m >> 8)) << 8);
            left = m >> 24;
            m = next;
        }
        f5_pad(c, row);
        c->stag[s - 1u][slot] = j;
    }
    return row;
}

static s16 *f5_delta(f5_ctx *c, s32 j)
{
    u32 slot = (u32)j & 1u;
    s16 *row = c->delta + slot * c->cw;
    if (c->dtag[slot] != j) {
        const u8 *fin = f5_prev(c, c->passes, j);
        const u8 *org = f5_orig(c, j);
        for (u32 x = 0u; x < c->sw; ++x) row[x] = (s16)(fin[x] - org[x]);
        c->dtag[slot] = j;
    }
    return row;
}

static const u8 *f5_raw(f5_ctx *c, s32 j)
{
    if (c->copied) return c->img + (u32)j * c->ipitch;
    u32 slot = (u32)j & 3u;
    u8 *row = c->raw + slot * c->fw;
    if (c->rtag[slot] != j) {
        f5_copy(row, c->img + (u32)j * c->ipitch, c->w >> 2);
        c->rtag[slot] = j;
    }
    return row;
}

/* Between rows j and j + 1: the larger of the vertical and the horizontal step of each pixel,
 * then the maximum over the pixel and its two neighbours. Each result serves three rows. */
static const u8 *f5_edge(f5_ctx *c, s32 j)
{
    u32 slot = F5_MOD3((u32)j), n = c->w >> 2;
    u8 *row = c->edge + slot * c->fw;
    if (c->etag[slot] != j) {
        const u32 *a = (const u32 *)f5_raw(c, j);
        const u32 *b = (const u32 *)f5_raw(c, j + 1 < (s32)c->h ? j + 1 : (s32)c->h - 1);
        u32 *o = (u32 *)row, prev = 0u, g = 0u, wd = a[0];
        for (u32 i = 0u; i < n; ++i) {
            u32 next = i + 1u < n ? a[i + 1u] : wd >> 24;       /* the last pixel has no right step */
            u32 cur = f5_max4(f5_diff4(b[i], wd), f5_diff4((wd >> 8) | (next << 24), wd));
            if (i) {
                o[i - 1u] = f5_max4(f5_max4(g, (g << 8) | (prev >> 24)), (g >> 8) | (cur << 24));
                prev = g;
            }
            g = cur;
            wd = next;
        }
        o[n - 1u] = f5_max4(f5_max4(g, (g << 8) | (prev >> 24)), g >> 8);
        c->etag[slot] = j;
    }
    return row;
}

/* One core's context at scr; the rows are independent once the source is a copy. */
static f5_ctx *f5_setup(u8 *scr, const u8 *img, u32 ipitch, u32 copied, u8 *dst, u32 dpitch, u32 cached,
                        const f5_pick_t *pk, u32 passes, u32 thr, u32 k)
{
    f5_ctx *c = (f5_ctx *)scr;
    u32 w = pk->w;
    c->img = img; c->ipitch = ipitch; c->copied = copied; c->dst = dst; c->dpitch = dpitch; c->cached = cached;
    c->w = w; c->h = pk->h; c->passes = passes; c->thr = thr; c->k = k; c->changed = 0u;
    c->sw = (w + 3u) >> 2; c->sh = (pk->h + 3u) >> 2;
    c->cw = (c->sw + 3u) & ~3u; c->fw = (w + 3u) & ~3u; c->no = 2u * passes + 3u;
    c->e.x0 = pk->e.x0; c->e.x1 = pk->e.x1; c->e.y0 = pk->e.y0; c->e.y1 = pk->e.y1;
    c->e.s = pk->e.s; c->e.u0 = pk->e.u0; c->e.t = pk->e.t; c->e.v0 = pk->e.v0;
    u8 *p = scr + ((sizeof(f5_ctx) + 3u) & ~3u);
    c->orig = p; p += c->no * c->cw;
    for (u32 s = 0u; s < 3u; ++s) { c->stage[s] = p; if (s < passes) p += 3u * c->cw; }
    c->delta = (s16 *)p; p += 2u * 2u * c->cw;
    c->raw = p; p += 4u * c->fw;
    c->edge = p; p += 3u * c->fw;
    c->out = p; p += c->fw;
    c->uu = (s32 *)p; p += 4u * c->fw;
    c->mix = (s32 *)p;
    for (u32 i = 0u; i < 9u; ++i) c->otag[i] = -1;
    for (u32 s = 0u; s < 3u; ++s) for (u32 i = 0u; i < 3u; ++i) c->stag[s][i] = -1;
    c->dtag[0] = c->dtag[1] = -1;
    for (u32 i = 0u; i < 4u; ++i) c->rtag[i] = -1;
    for (u32 i = 0u; i < 3u; ++i) c->etag[i] = -1;
    c->mid = (s32)w;
    for (s32 x = (s32)w - 1; x >= 0; --x) {
        s32 u = (c->e.u0 + (x - c->e.x0) * c->e.s) >> 12;
        if (x >= c->e.x0 && u >= 0) c->mid = x;
        /* Outside the ellipse's box and on the region's border columns: never softened. */
        c->uu[x] = x < 1 || x + 1 >= (s32)w || x < c->e.x0 || x >= c->e.x1 ? F5_OUTSIDE << 12 : u * u;
    }
    for (u32 g = 0u; g < 25u; ++g) c->weight[g] = F5_DIV24(255u * g + 12u) * k;
    return c;
}

/* op * k of one pixel from its u * u + v * v and gate (0..24). */
static inline __attribute__((always_inline)) u32 f5_weight(s32 sum, u32 gate, u32 k)
{
    s32 a = ((F5_OUTSIDE - (sum >> 12)) * 8000) >> 16;
    if (a <= 0) return 0u;
    if (a > 255) a = 255;
    return F5_DIV24((u32)a * gate + 12u) * k;
}

/* Add the smoothing delta lin / 64 (rounded away from zero at the half) times weight / 65536. */
static inline __attribute__((always_inline)) u32 f5_pixel(u8 *out, u32 px, s32 lin, u32 weight)
{
    s32 sign = lin >> 31, mag = ((lin ^ sign) - sign + 32) >> 6;
    s32 adj = (s32)((u32)mag * weight + 32768u) >> 16;
    s32 v = __usat((s32)px + ((adj ^ sign) - sign), 8);
    *out = (u8)v;
    return (u32)v != px;
}

static void f5_row(f5_ctx *c, s32 r)
{
    const f5_ell *e = &c->e;
    s32 last = (s32)c->sh - 1, x0 = e->x0 > 1 ? e->x0 : 1, x1 = e->x1 < (s32)c->w - 1 ? e->x1 : (s32)c->w - 1;
    if (r <= 0 || r + 1 >= (s32)c->h || r < e->y0 || r >= e->y1 || x0 >= x1) return;
    s32 v = (e->v0 + (r - e->y0) * e->t) >> 12, vv = v * v;
    s32 t = 2 * r + 1 - F5_BLOCK + 8, j = (t >> 3) - 1, fy = t & 7;
    const s16 *a = f5_delta(c, j > 0 ? j : 0);
    const s16 *b = f5_delta(c, j + 1 < last ? j + 1 : last);
    /* The two block rows mixed for this row; mix[0] and mix[sw + 1] repeat the edge blocks. */
    s32 *mix = c->mix;
    for (u32 i = 0u; i < c->sw; ++i) mix[i + 1u] = a[i] * (8 - fy) + b[i] * fy;
    mix[0] = mix[1];
    mix[c->sw + 1u] = mix[c->sw];
    const u8 *g0 = f5_edge(c, r - 1), *g1 = f5_edge(c, r), *g2 = f5_edge(c, r + 1);
    const u8 *cur = f5_raw(c, r);
    const s32 *uu = c->uu;
    u8 *out = c->out;
    u32 changed = 0u, k = c->k;
    s32 lo = x0 & ~3, hi = (x1 + 3) & ~3;
    /* uu is a valley, so whole words left and right of the ellipse's chord drop out by one test. */
    while (lo + 4 <= c->mid && lo < hi && (uu[lo + 3] + vv) >> 12 >= F5_OUTSIDE) lo += 4;
    while (hi - 4 >= c->mid && lo < hi && (uu[hi - 4] + vv) >> 12 >= F5_OUTSIDE) hi -= 4;
    for (s32 x = lo; x < hi; x += 4) {
        u32 px = *(const u32 *)(cur + x);
        *(u32 *)(out + x) = px;
        u32 edge = f5_max4(f5_max4(*(const u32 *)(g0 + x), *(const u32 *)(g1 + x)), *(const u32 *)(g2 + x));
        u32 gate = __uqsub8(0x2C2C2C2Cu, edge);         /* 44 - edge, at least 0 */
        if (!gate) continue;
        gate -= __uqsub8(gate, 0x18181818u);            /* at most 24 */
        u32 w0, w1, w2, w3;
        if ((uu[x] + vv) >> 12 <= F5_FULL && (uu[x + 3] + vv) >> 12 <= F5_FULL) {
            const u32 *weight = c->weight;
            w0 = weight[gate & 255u];
            w1 = weight[(gate >> 8) & 255u];
            w2 = weight[(gate >> 16) & 255u];
            w3 = weight[gate >> 24];
        } else {
            w0 = f5_weight(uu[x] + vv, gate & 255u, k);
            w1 = f5_weight(uu[x + 1] + vv, (gate >> 8) & 255u, k);
            w2 = f5_weight(uu[x + 2] + vv, (gate >> 16) & 255u, k);
            w3 = f5_weight(uu[x + 3] + vv, gate >> 24, k);
        }
        /* Eighths between block centres: 5, 7 of this block pair, then 1, 3 of the next. */
        const s32 *m = mix + (x >> 2);
        s32 d0 = m[1] - m[0], d1 = m[2] - m[1], l0 = 8 * m[0] + 5 * d0, l2 = 8 * m[1] + d1;
        changed += f5_pixel(out + x, px & 255u, l0, w0);
        changed += f5_pixel(out + x + 1, (px >> 8) & 255u, l0 + 2 * d0, w1);
        changed += f5_pixel(out + x + 2, (px >> 16) & 255u, l2, w2);
        changed += f5_pixel(out + x + 3, px >> 24, l2 + 2 * d1, w3);
    }
    if (changed) {
        u8 *dst = c->dst + (u32)r * c->dpitch + lo;
        f5_copy(dst, out + lo, (u32)(hi - lo) >> 2);
        c->changed += changed;
    }
}
static u32 f5_pick(u32 W, u32 H, s32 x0, s32 x1, s32 y0, s32 y1, u32 budget, f5_pick_t *o)
{
    if (x0 < 0 || y0 < 0 || x1 <= x0 || y1 <= y0 || x1 > (s32)W || y1 > (s32)H || (W & 3u)) return 0u;
    for (u32 scale = 100u; scale >= 75u; --scale) {
        s32 bw = (s32)f5_div((u32)(x1 - x0) * scale, 100u);
        s32 bh = (s32)f5_div((u32)(y1 - y0) * scale, 100u);
        s32 x = (x0 + x1 - bw) >> 1, y = (y0 + y1 - bh) >> 1;
        s32 left = x - F5_HALO > 0 ? (x - F5_HALO) & ~3 : 0;
        s32 top = y - F5_HALO > 0 ? y - F5_HALO : 0;
        s32 right = (x + bw + F5_HALO + 3) & ~3;
        s32 bottom = y + bh + F5_HALO;
        if (right > (s32)W) right = (s32)W;
        if (bottom > (s32)H) bottom = (s32)H;
        u32 w = (u32)(right - left), h = (u32)(bottom - top);
        if (w > F5_MAX_W || w < 4u || h < 4u || bw < 4 || bh < 4) continue;
        u32 cost = w * h * F5_MS_PER_MPX;
        if (cost > budget) continue;
        u32 s = f5_div(1u << 25, (u32)bw), t = f5_div(1u << 25, (u32)bh);
        o->left = (u32)left; o->top = (u32)top; o->w = w; o->h = h; o->scale = scale; o->cost = cost;
        o->e.x0 = x - left; o->e.x1 = x - left + bw; o->e.y0 = y - top; o->e.y1 = y - top + bh;
        o->e.s = (s32)s; o->e.u0 = -(s32)(((u32)(bw - 1) * s) >> 1);
        o->e.t = (s32)t; o->e.v0 = -(s32)(((u32)(bh - 1) * t) >> 1);
        return 1u;
    }
    return 0u;
}
/* Map packed detector-grid faces to image coordinates [x0, x1, y0, y1]. */
static u32 map_boxes(u32 gw, u32 gh, const u32 *packed, u32 cnt, u32 W, u32 H, s32 (*b)[4])
{
    u32 n = 0u;
    if (cnt > F5_MAX_FACES) cnt = F5_MAX_FACES;
    for (u32 i = 0u; i < cnt; ++i) {
        u32 p = packed[2u * i], q = packed[2u * i + 1u];
        s32 cx = (s16)(p & 0xFFFFu), cy = (s16)(p >> 16);
        s32 fw = (s16)(q & 0xFFFFu), fh = (s16)(q >> 16);
        if (fw <= 0 || fh <= 0 || cx < 0 || cy < 0 || cx >= (s32)gw || cy >= (s32)gh) continue;
        s32 x0 = cx - (fw >> 1), y0 = cy - (fh >> 1), x1 = x0 + fw, y1 = y0 + fh;
        if (x0 < 0) x0 = 0;
        if (y0 < 0) y0 = 0;
        if (x1 > (s32)gw) x1 = (s32)gw;
        if (y1 > (s32)gh) y1 = (s32)gh;
        x0 = (s32)f5_div((u32)x0 * W, gw);
        x1 = (s32)f5_div((u32)x1 * W + gw - 1u, gw);
        y0 = (s32)f5_div((u32)y0 * H, gh);
        y1 = (s32)f5_div((u32)y1 * H + gh - 1u, gh);
        if (x1 > (s32)W) x1 = (s32)W;
        if (y1 > (s32)H) y1 = (s32)H;
        if (x1 - x0 < 4 || y1 - y0 < 4) continue;
        b[n][0] = x0; b[n][1] = x1; b[n][2] = y0; b[n][3] = y1;
        ++n;
    }
    return n;
}
