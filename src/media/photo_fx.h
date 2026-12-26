/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * Copyright (c) 2026 Z fc Prism contributors
 * https://github.com/WonderLantern/wonder-lantern-z30
 * See licenses/Wonder-Lantern.txt, licenses/Z5-Extensions-MIT.txt, and THIRD_PARTY_NOTICES.md.
 *
 * Unified M16 photo effects strip-pipeline runtime for Nikon Z fc C 1.81:
 *   1. Photo LUT Strength (100% / 75% / 50% / 25% linear YUV blend)
 *   2. Soft Focus (White Mist / Black Mist, Low / Mid / Strong)
 *   3. Film Grain (FUJI400 / HP5, strength 1..6, ARMv7 SIMD) + NEF XMP crd:Grain*
 *   4. Date Stamp (5 formats, 4 colors + glow, orientation & aspect-crop aware)
 *
 * Freestanding Thumb-2 C: zero .rodata, zero .data, zero VFP, zero udiv/sdiv/__aeabi.
 * All large tables (grain_data, stamp_table, soft_scratch) are supplied via pointers.
 */
#ifndef ZFC_PHOTO_FX_H
#define ZFC_PHOTO_FX_H

#include <stddef.h>
#include <stdint.h>

#define FX_CFG_MAGIC 0x31435846u /* 'FXC1' */
#define FX_CFG_BYTES 64u

/* Verified Z fc C 1.81 capture metadata & NEF XMP offsets (eg1985_018100.bi) */
#define FX_ENCODE_GATEWAY     0x10096F7Eu
#define FX_INFO_FIELD         0x3A4u
#define FX_DATE_OFFSET        0x261Cu /* u16 year, u8 month, day, hour, minute, second */
#define FX_ORIENT_OFFSET      0x260Du /* 0=Landscape, 1=CCW(EXIF 8), 2=CW(EXIF 6) */
#define FX_CRD_SITE           0x101B806Eu
#define FX_CRD_ELEMENT_FN     0x101B809Au
#define FX_CRD_ROOM           160u

/* Soft focus constants (matches zfc_prism.host.soft_focus) */
#define FX_SOFT_T_HI          176
#define FX_SOFT_GRID_MAX      76800u
#define FX_SOFT_SIDE_MAX      512u
#define FX_SOFT_W_MAX         6144u
#define FX_SOFT_SCRATCH_BYTES 0x31000u /* 196 KiB */

/* Film grain constants (matches zfc_prism.host.film_grain) */
#define FX_GRAIN_STRENGTHS    6u
#define FX_GRAIN_FIELD_BYTES  65536u
#define FX_GRAIN_LUT_BYTES    1024u
#define FX_GRAIN_LUTS_OFFSET  (2u * FX_GRAIN_FIELD_BYTES)
#define FX_GRAIN_DATA_BYTES   (FX_GRAIN_LUTS_OFFSET + 2u * FX_GRAIN_STRENGTHS * 2u * FX_GRAIN_LUT_BYTES)
#define FX_GRAIN_SEED_ROW     0x9E3779B1u
#define FX_GRAIN_SEED_COLUMN  0x85EBCA6Bu

/* Date stamp table offsets (matches zfc_prism.host.date_stamp) */
#define FX_DS_CORE_PAD        3u
#define FX_DS_HALO_PAD        14u
#define FX_DS_CORE_W          37u
#define FX_DS_CORE_H          48u
#define FX_DS_HALO_W          29u
#define FX_DS_HALO_H          35u
#define FX_DS_CORE_BYTES      (FX_DS_CORE_W * FX_DS_CORE_H)     /* 1776 */
#define FX_DS_HALO_BYTES      (FX_DS_HALO_W * FX_DS_HALO_H)     /* 1015 */
#define FX_DS_GLYPH_BYTES     ((FX_DS_CORE_BYTES + FX_DS_HALO_BYTES + 3u) & ~3u) /* 2792 */
#define FX_DS_GLYPH_COUNT     13u
#define FX_DS_FORMAT_COUNT    5u
#define FX_DS_FORMAT_BYTES    12u
#define FX_DS_SPACE           10u
#define FX_DS_APOSTROPHE      11u
#define FX_DS_COLON           12u
#define FX_DS_GLYPH_HEIGHT    42u
#define FX_DS_TRAILING_GAP    4u
#define FX_DS_SCALE_DIVISOR   2088u
#define FX_DS_MIN_SCALE       696u
#define FX_DS_MARGIN_X_DIV    28u
#define FX_DS_MARGIN_Y_DIV    20u
#define FX_DS_Y_WHITE         235u
#define FX_DS_PROBE_ROW       11u
#define FX_DS_TABLE_ADVANCES  (FX_DS_GLYPH_BYTES * FX_DS_GLYPH_COUNT)
#define FX_DS_TABLE_FORMATS   (FX_DS_TABLE_ADVANCES + 16u)
#define FX_DS_TABLE_ALPHA     (FX_DS_TABLE_FORMATS + FX_DS_FORMAT_BYTES * FX_DS_FORMAT_COUNT)
#define FX_DS_TABLE_LIGHT     (FX_DS_TABLE_ALPHA + 256u)
#define FX_DS_TABLE_RAMPS     (FX_DS_TABLE_LIGHT + 256u)
#define FX_DS_RAMP_BYTES      (3u * 256u + 4u)

#ifdef FN_RECIPE
#define FX_STRENGTH(job,fx) ((job)->shot_recipe & 3u)
#else
#define FX_STRENGTH(job,fx) ((fx)->lut_strength)
#endif

struct fx_state {
    U magic;           /* 0: 'FXC1' */
    U saved;           /* 4: 1 if last save succeeded */
    U lut_strength;    /* 8: 0=100%, 1=75%, 2=50%, 3=25% */
    U soft_style;      /* 12: 0=OFF, 1=White Mist, 2=Black Mist */
    U soft_level;      /* 16: 0=Low, 1=Mid, 2=Strong */
    U grain_style;     /* 20: 0=OFF, 1=FUJI400, 2=HP5 */
    U grain_strength;  /* 24: 1..6 (default 3) */
    U grain_nef;       /* 28: 0=OFF, 1=ON (write crd:Grain* to NEF XMP) */
    U stamp_mode;      /* 32: 0=OFF, 1..5 */
    U stamp_style;     /* 36: 0..7 (color 0..3 | glow 4) */
    U np3_slot;        /* 40: 0=OFF, 1..16 (mirrored for menu/persistence) */
    U aspect_override; /* 44: optional override (0 = read view_mask_ptr) */

    U grain_data;      /* 48: pointer to 155,648 B film_grain.data_blob() */
    U stamp_table;     /* 52: pointer to date_stamp.font_table() */
    U soft_scratch;    /* 56: pointer to 196 KiB scratch buffer */
    U view_mask_ptr;   /* 60: optional pointer to M15 view->mask word */

    uint16_t shot_year;/* 64 */
    uint8_t shot_month;/* 66 */
    uint8_t shot_day;  /* 67 */
    uint8_t shot_hour; /* 68 */
    uint8_t shot_min;  /* 69 */
    uint8_t shot_orient;/* 70: 0=land, 1=CCW, 2=CW */
    uint8_t shot_valid;/* 71: 1 if valid latched capture time */
    U shot_seq;        /* 72 */
    U fx_seed;         /* 76: per-shot grain seed */

    volatile U soft_hits;  /* 80 */
    volatile U grain_hits; /* 84 */
    volatile U stamp_hits; /* 88 */
    volatile U crd_hits;   /* 92 */
    volatile U fx_shots;   /* 96 */
    U pad0;                /* 100 */

    /* Soft focus per-frame plan (valid between fx_soft_prepare & join) */
    U soft_lb, soft_passes, soft_step, soft_n;   /* 104..119 */
    U soft_gw, soft_gh, soft_k, soft_w;          /* 120..135 */

    U cfg_path;            /* 136 */
    U pad1;                /* 140 */
#ifdef BATCH3
    U b3, prepare, row;    /* 144..155, outside the config wire */
#endif
    _Alignas(64) U cfg_wire[32]; /* 192..319: 128 B guarantees an aligned 64 B DMA slice at any load base */
};

_Static_assert(offsetof(struct fx_state, lut_strength) == 8u, "fx lut_strength");
_Static_assert(offsetof(struct fx_state, soft_style) == 12u, "fx soft_style");
_Static_assert(offsetof(struct fx_state, grain_style) == 20u, "fx grain_style");
_Static_assert(offsetof(struct fx_state, stamp_mode) == 32u, "fx stamp_mode");
_Static_assert(offsetof(struct fx_state, grain_data) == 48u, "fx grain_data");
_Static_assert(offsetof(struct fx_state, shot_year) == 64u, "fx shot_year");
_Static_assert(offsetof(struct fx_state, soft_hits) == 80u, "fx soft_hits");
_Static_assert(offsetof(struct fx_state, cfg_wire) == 192u, "fx cfg_wire");
_Static_assert(sizeof(struct fx_state) == 320u, "fx_state size");

#ifndef FX_DECLS_ONLY

/* Pure Thumb-2 unsigned division (zero udiv / __aeabi_uidiv). */
static inline U fx_udiv(U num, U den) {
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

static inline U fx_hash32(U v) {
    v ^= v >> 16;
    v *= 0x7FEB352Du;
    v ^= v >> 15;
    v *= 0x846CA68Bu;
    return v ^ (v >> 16);
}

static inline U fx_usat8(int32_t v) {
    U r;
    __asm__("usat %0, #8, %1" : "=r"(r) : "r"(v));
    return r;
}

static inline U fx_uxtb16_ror8(U v) {
    U r;
    __asm__("uxtb16 %0, %1, ror #8" : "=r"(r) : "r"(v));
    return r;
}

static inline U fx_soft_pair(U r0, U r2) {
    U q;
    __asm__("pkhtb %0, %1, %2, asr #4" : "=r"(q) : "r"(r2 << 12), "r"(r0));
    return q;
}

static inline U fx_soft_glow(U A, U k, U c) {
    U r;
    __asm__("smlatb %0, %1, %2, %3" : "=r"(r) : "r"(A), "r"(k), "r"(c));
    return r;
}

/* --------------------------------------------------------------------------
 * 0. Helpers: active checks & shot metadata latch
 * -------------------------------------------------------------------------- */
static inline int fx_soft_on(const struct fx_state *fx) {
    return fx && fx->soft_scratch && (fx->soft_style == 1u || fx->soft_style == 2u) && fx->soft_level <= 2u;
}

static inline int fx_grain_on(const struct fx_state *fx) {
    return fx && fx->grain_data && (fx->grain_style == 1u || fx->grain_style == 2u) &&
           fx->grain_strength >= 1u && fx->grain_strength <= FX_GRAIN_STRENGTHS;
}

static inline int fx_stamp_on(const struct fx_state *fx) {
    return fx && fx->stamp_table && fx->stamp_mode >= 1u && fx->stamp_mode <= 5u &&
           fx->stamp_style <= 7u && fx->shot_valid;
}

static inline int fx_any_pixel_effect(const struct fx_state *fx) {
#ifdef BATCH3
    if (fx && fx->b3 && RD(fx->b3) && RD(fx->b3+16)) return 1;
#endif
    return fx_soft_on(fx) || fx_grain_on(fx) || fx_stamp_on(fx);
}

static inline void fx_latch_shot(struct fx_state *fx, U ctx) {
    if (!fx || ctx < 0x80000000u) return;
    U info = RD(ctx + FX_INFO_FIELD);
    if (info < 0x80000000u) return;
    U y = HALF(info + FX_DATE_OFFSET);
    U m = BYTE(info + FX_DATE_OFFSET + 2u);
    U d = BYTE(info + FX_DATE_OFFSET + 3u);
    U hr = BYTE(info + FX_DATE_OFFSET + 4u);
    U mn = BYTE(info + FX_DATE_OFFSET + 5u);
    U ori = BYTE(info + FX_ORIENT_OFFSET);
    if (y >= 2000u && y <= 2099u && m >= 1u && m <= 12u && d >= 1u && d <= 31u && hr <= 23u && mn <= 59u) {
        fx->shot_year = (uint16_t)y;
        fx->shot_month = (uint8_t)m;
        fx->shot_day = (uint8_t)d;
        fx->shot_hour = (uint8_t)hr;
        fx->shot_min = (uint8_t)mn;
        fx->shot_orient = (uint8_t)((ori == 1u || ori == 2u) ? ori : 0u);
        fx->shot_valid = 1u;
    }
    fx->shot_seq++;
    fx->fx_seed = fx_hash32(fx->shot_seq ^ ((U)y << 16) ^ ((U)m << 8) ^ d ^ ((U)hr << 20) ^ ((U)mn << 12)) | 1u;
}

/* --------------------------------------------------------------------------
 * 1. LUT Strength Linear Blend (Y + UV, strength_idx: 0=100%, 1=75%, 2=50%, 3=25%)
 * -------------------------------------------------------------------------- */
static void fx_lut_blend_row(U in_y, U in_uv, U out_y, U out_uv, U width, U strength_idx) {
    if (strength_idx == 0u || strength_idx > 3u) return;
    U w = 4u - strength_idx;   /* 3, 2, 1 */
    U inv = strength_idx;      /* 1, 2, 3 */
    uint8_t *iy = (uint8_t *)(uintptr_t)in_y;
    uint8_t *iuv = (uint8_t *)(uintptr_t)in_uv;
    uint8_t *oy = (uint8_t *)(uintptr_t)out_y;
    uint8_t *ouv = (uint8_t *)(uintptr_t)out_uv;
    for (U i = 0; i < width; i++) {
        oy[i] = (uint8_t)(((U)iy[i] * inv + (U)oy[i] * w + 2u) >> 2);
        ouv[i] = (uint8_t)(((U)iuv[i] * inv + (U)ouv[i] * w + 2u) >> 2);
    }
}

/* --------------------------------------------------------------------------
 * 2. Soft Focus (White Mist / Black Mist) — bit-exact with host/soft_focus.py
 * Scratch layout inside 196 KiB (0x31000 B) soft_scratch:
 *   0x00000..0x257FF: uint16_t grid[76800] (153,600 B)
 *   0x25800..0x25BFF: uint16_t tmp[512]    (1,024 B)
 *   0x25C00..0x25FFF: uint16_t rv[0][512]  (1,024 B)
 *   0x26000..0x263FF: uint16_t rv[1][512]  (1,024 B)
 *   0x26400..0x26BFF: uint32_t acc[512]    (2,048 B)
 *   0x26C00..0x2CBFF: uint32_t xt[6144]    (24,576 B)
 *   0x2CC00..0x2E3FF: uint8_t  row[6144]   (6,144 B)
 * -------------------------------------------------------------------------- */
static inline uint16_t *fx_sf_grid(const struct fx_state *fx) { return (uint16_t *)(uintptr_t)(fx->soft_scratch + 0x00000u); }
static inline uint16_t *fx_sf_tmp(const struct fx_state *fx)  { return (uint16_t *)(uintptr_t)(fx->soft_scratch + 0x25800u); }
static inline uint16_t *fx_sf_rv(const struct fx_state *fx, U who) { return (uint16_t *)(uintptr_t)(fx->soft_scratch + 0x25C00u + (who & 1u) * 1024u); }
static inline U *fx_sf_acc(const struct fx_state *fx) { return (U *)(uintptr_t)(fx->soft_scratch + 0x26400u); }
static inline U *fx_sf_xt(const struct fx_state *fx)  { return (U *)(uintptr_t)(fx->soft_scratch + 0x26C00u); }
static inline uint8_t *fx_sf_rowbuf(const struct fx_state *fx) { return (uint8_t *)(uintptr_t)(fx->soft_scratch + 0x2CC00u); }

static U fx_soft_k(U style, U level) {
    if (style == 1u) return level == 0u ? 51u : (level == 1u ? 90u : 128u);
    return level == 0u ? 96u : (level == 1u ? 160u : 224u);
}

static void fx_soft_plan(U width, U *lb_o, U *passes_o, U *step_o, U *n_o) {
    U lb = 5u;
    while (lb && (width >> lb) < 150u) lb--;
    U gw = width >> lb;
    U passes = (gw * gw * 118u + (1u << 19)) >> 20;
    if (!passes) passes = 1u;
    U cell = 1u << lb;
    U step = cell >> 3;
    if (!step) step = 1u;
    *lb_o = lb;
    *passes_o = passes;
    *step_o = step;
    *n_o = cell >= 8u ? 8u : cell;
}

static U fx_soft_coord(U v, U lb, U gn) {
    int32_t c = (int32_t)(((2u * v + 1u) << 7) >> lb) - 128;
    if (c < 0) c = 0;
    U i = (U)c >> 8, f = (U)c & 255u;
    if (i >= gn - 1u) { i = gn - 1u; f = 0u; }
    return i | (f << 16);
}

static void fx_soft_blur(uint16_t *g, U gw, U gh, U passes, uint16_t *tmp) {
    for (U y = 0; y < gh; y++) {
        uint16_t *r = g + y * gw;
        for (U p = 0; p < passes; p++) {
            for (U x = 0; x < gw; x++) tmp[x] = r[x];
            for (U x = 0; x < gw; x++) {
                U a = tmp[x ? x - 1u : 0u];
                U c = tmp[x + 1u < gw ? x + 1u : gw - 1u];
                r[x] = (uint16_t)((a + 2u * tmp[x] + c + 2u) >> 2);
            }
        }
    }
    for (U x = 0; x < gw; x++) {
        for (U p = 0; p < passes; p++) {
            for (U y = 0; y < gh; y++) tmp[y] = g[y * gw + x];
            for (U y = 0; y < gh; y++) {
                U a = tmp[y ? y - 1u : 0u];
                U c = tmp[y + 1u < gh ? y + 1u : gh - 1u];
                g[y * gw + x] = (uint16_t)((a + 2u * tmp[y] + c + 2u) >> 2);
            }
        }
    }
}

static int fx_soft_prepare(struct fx_state *fx, U src_y, U stride, U width, U height) {
    if (!fx_soft_on(fx) || !width || !height || width > FX_SOFT_W_MAX) {
        if (fx) fx->soft_gw = 0u;
        return 0;
    }
    U lb, passes, step, n;
    fx_soft_plan(width, &lb, &passes, &step, &n);
    U cell = 1u << lb;
    U gw = (width + cell - 1u) >> lb;
    U gh = (height + cell - 1u) >> lb;
    if (gw > FX_SOFT_SIDE_MAX || gh > FX_SOFT_SIDE_MAX || gw * gh > FX_SOFT_GRID_MAX) {
        fx->soft_gw = 0u;
        return 0;
    }
    fx->soft_lb = lb;
    fx->soft_passes = passes;
    fx->soft_step = step;
    fx->soft_n = n;
    fx->soft_gw = gw;
    fx->soft_gh = gh;
    fx->soft_k = fx_soft_k(fx->soft_style, fx->soft_level);
    fx->soft_w = width;

    uint16_t *grid = fx_sf_grid(fx);
    uint16_t *tmp = fx_sf_tmp(fx);
    U *acc = fx_sf_acc(fx);
    U *xt = fx_sf_xt(fx);
    uint8_t *rowbuf = fx_sf_rowbuf(fx);
    int black = (fx->soft_style == 2u);
    U sh = 0u;
    while ((1u << sh) < n) sh++;
    sh <<= 1;

    for (U g = 0; g < gw; g++) acc[g] = 0u;
    for (U gy = 0; gy < gh; gy++) {
        for (U j = 0; j < n; j++) {
            U y = (gy << lb) + (step >> 1) + j * step;
            if (y >= height) y = height - 1u;
            const volatile uint8_t *src = (const volatile uint8_t *)(uintptr_t)(src_y + y * stride);
            for (U i = 0; i < width; i++) rowbuf[i] = src[i];
            for (U g = 0; g < gw; g++) {
                U x = (g << lb) + (step >> 1), sum = 0u;
                for (U s = 0; s < n; s++, x += step) {
                    int32_t v = (int32_t)rowbuf[x < width ? x : width - 1u];
                    if (black) {
                        v = ((v - FX_SOFT_T_HI) * 826) >> 8;
                        if (v < 0) v = 0;
                        if (v > 255) v = 255;
                    }
                    sum += (U)v;
                }
                acc[g] += sum;
            }
        }
        uint16_t *grow = grid + gy * gw;
        for (U g = 0; g < gw; g++) {
            grow[g] = (uint16_t)((acc[g] << 4) >> sh);
            acc[g] = 0u;
        }
    }
    fx_soft_blur(grid, gw, gh, passes, tmp);
    for (U x = 0; x < width; x++) xt[x] = fx_soft_coord(x, lb, gw);
    return 1;
}

static inline U fx_soft_px(U y, int32_t G, U mode, int32_t k) {
    if (mode == 1u) return fx_usat8((int32_t)y + ((k * (G - 16 * (int32_t)y) + 2048) >> 12));
    return fx_usat8((int32_t)y + ((k * G * (255 - (int32_t)y)) >> 20));
}

static void fx_soft_white4(U *p, U n, U A, U dA, U k) {
    U m = 256u - k;
    do {
        U r0 = fx_soft_glow(A, k, 2048u); A += dA;
        U r1 = fx_soft_glow(A, k, 2048u); A += dA;
        U r2 = fx_soft_glow(A, k, 2048u); A += dA;
        U r3 = fx_soft_glow(A, k, 2048u); A += dA;
        U w = *p;
        U even = ((w & 0x00FF00FFu) * m) + fx_soft_pair(r0, r2);
        U odd = (fx_uxtb16_ror8(w) * m) + fx_soft_pair(r1, r3);
        *p++ = fx_uxtb16_ror8(even) | (odd & 0xFF00FF00u);
    } while (--n);
}

static void fx_soft_black4(U *p, U n, U A, U dA, U k) {
    do {
        U w = *p, z = ~w;
        U g0 = fx_soft_glow(A, k, 0u); A += dA;
        U g1 = fx_soft_glow(A, k, 0u); A += dA;
        U g2 = fx_soft_glow(A, k, 0u); A += dA;
        U g3 = fx_soft_glow(A, k, 0u); A += dA;
        w += (g0 * (z & 255u)) >> 20;
        w += ((g1 * ((z >> 8) & 255u)) >> 20) << 8;
        w += ((g2 * ((z >> 16) & 255u)) >> 20) << 16;
        w += ((g3 * (z >> 24)) >> 20) << 24;
        *p++ = w;
    } while (--n);
}

static void fx_soft_run(uint8_t *p, U cnt, int32_t acc, int32_t dacc, U mode, int32_t k) {
    while (cnt && ((U)(uintptr_t)p & 3u)) {
        *p = (uint8_t)fx_soft_px(*p, acc >> 8, mode, k);
        p++; cnt--; acc += dacc;
    }
    U n = cnt >> 2;
    if (n) {
        if (mode == 1u) fx_soft_white4((U *)(void *)p, n, (U)acc << 8, (U)dacc << 8, (U)k);
        else fx_soft_black4((U *)(void *)p, n, (U)acc << 8, (U)dacc << 8, (U)k);
        p += n << 2; cnt &= 3u; acc += dacc * (int32_t)(n << 2);
    }
    for (; cnt; cnt--, p++, acc += dacc) {
        *p = (uint8_t)fx_soft_px(*p, acc >> 8, mode, k);
    }
}

static void fx_soft_row(const struct fx_state *fx, U row_addr, U y, U width, U who) {
    U gw = fx->soft_gw;
    if (!gw || width != fx->soft_w) return;
    U gh = fx->soft_gh, lb = fx->soft_lb, mode = fx->soft_style, k = fx->soft_k;
    const uint16_t *grid = fx_sf_grid(fx);
    const U *xt = fx_sf_xt(fx);
    uint16_t *rv = fx_sf_rv(fx, who);
    U cy = fx_soft_coord(y, lb, gh);
    U iy = cy & 0xFFFFu, fy = cy >> 16, jy = (iy + 1u < gh) ? iy + 1u : gh - 1u;
    const uint16_t *ra = grid + iy * gw, *rb = grid + jy * gw;
    for (U g = 0; g < gw; g++) rv[g] = (uint16_t)((ra[g] * (256u - fy) + rb[g] * fy) >> 8);

    uint8_t *row = (uint8_t *)(uintptr_t)row_addr;
    U st = 256u >> lb, sh = 8u - lb, x = 0u;
    while (x < width) {
        U c = xt[x], i = c & 0xFFFFu, f = c >> 16;
        U j = (i + 1u < gw) ? i + 1u : gw - 1u;
        int32_t a = (int32_t)rv[i], d = (int32_t)rv[j] - a;
        U cnt;
        if (i + 1u >= gw) {
            cnt = width - x;
            d = 0;
        } else if (!f && (x + 1u >= width || xt[x + 1u] == c)) {
            cnt = 1u;
            while (x + cnt < width && xt[x + cnt] == c) cnt++;
            d = 0;
        } else {
            cnt = (256u - f + st - 1u) >> sh;
            if (cnt > width - x) cnt = width - x;
        }
        U top = rv[i] > rv[j] ? rv[i] : rv[j];
        if (mode != 2u || top * k * 255u >= (1u << 20)) {
            fx_soft_run(row + x, cnt, a * 256 + d * (int32_t)f + 128, d * (int32_t)st, mode, (int32_t)k);
        }
        x += cnt;
    }
}

/* --------------------------------------------------------------------------
 * 3. Film Grain (FUJI400 / HP5, strength 1..6) — bit-exact with host/film_grain.py
 * -------------------------------------------------------------------------- */
static inline U fx_grain_word(U v, U n, const uint8_t *lut) {
    U sum, step, even, odd, delta, res;
    __asm__("usad8 %0, %1, %2" : "=r"(sum) : "r"(v), "r"(0u));
    step = lut[sum];
    even = (n & 0x00FF00FFu) * (step << 4) + 0x00800080u;
    odd = fx_uxtb16_ror8(n) * (step << 4) + 0x00800080u;
    __asm__("usub8 %0, %1, %2" : "=r"(delta) : "r"(fx_uxtb16_ror8(even) | (odd & 0xFF00FF00u)), "r"(step * 0x02020202u));
    __asm__("qadd8 %0, %1, %2" : "=r"(res) : "r"(v ^ 0x80808080u), "r"(delta));
    return res ^ 0x80808080u;
}

static void fx_grain_row(const struct fx_state *fx, U row_addr, U y, U width, U seed, int is_preview) {
    if (!fx_grain_on(fx)) return;
    U style = fx->grain_style, strength = fx->grain_strength;
    const uint8_t *data = (const uint8_t *)(uintptr_t)fx->grain_data;
    const uint8_t *field = data + (style - 1u) * FX_GRAIN_FIELD_BYTES;
    const uint8_t *lut = data + FX_GRAIN_LUTS_OFFSET +
                         (((style - 1u) * FX_GRAIN_STRENGTHS + (strength - 1u)) * 2u + (is_preview ? 1u : 0u)) *
                         FX_GRAIN_LUT_BYTES;
    U *row = (U *)(uintptr_t)row_addr;
    U words = width >> 2;
    seed |= 1u;
    const U *tile = (const U *)(const void *)field;
    U offset = 0u;
    for (U x = 0; x < words; x++) {
        if ((x & 63u) == 0u) {
            U phase = fx_hash32(seed ^ ((y >> 8) * FX_GRAIN_SEED_ROW) ^ (x * FX_GRAIN_SEED_COLUMN));
            tile = (const U *)(const void *)(field + (((y + (phase >> 8)) & 255u) << 8));
            offset = phase & 56u;
        }
        row[x] = fx_grain_word(row[x], tile[(x + offset) & 63u], lut);
    }
}

/* --------------------------------------------------------------------------
 * 4. NEF XMP crd:Grain* writer hook (called from 0x101B806E)
 * -------------------------------------------------------------------------- */
struct fx_crd_writer {
    U cursor;
    U left;
    U overflow;
};

static void fx_crd_hook(struct fx_state *fx, struct fx_crd_writer *w) {
    if (!fx || !w || !fx->grain_nef) return;
    if (fx->grain_style != 1u && fx->grain_style != 2u) return;
    if (fx->grain_strength < 1u || fx->grain_strength > FX_GRAIN_STRENGTHS) return;
    if (w->overflow || w->left < FX_CRD_ROOM) return;

    U s = fx->grain_strength;
    U amount = (fx->grain_style == 1u) ? (8u * (s + 1u)) : fx_udiv(28u * (s + 1u) + 1u, 3u);
    U size = (fx->grain_style == 1u) ? 40u : 33u;
    U freq = 65u;

    /* Build ASCII tag names on stack so .rodata stays strictly empty! */
    char n_amt[16];
    n_amt[0]='G'; n_amt[1]='r'; n_amt[2]='a'; n_amt[3]='i'; n_amt[4]='n';
    n_amt[5]='A'; n_amt[6]='m'; n_amt[7]='o'; n_amt[8]='u'; n_amt[9]='n'; n_amt[10]='t'; n_amt[11]=0;
    char n_sz[12];
    n_sz[0]='G'; n_sz[1]='r'; n_sz[2]='a'; n_sz[3]='i'; n_sz[4]='n';
    n_sz[5]='S'; n_sz[6]='i'; n_sz[7]='z'; n_sz[8]='e'; n_sz[9]=0;
    char n_fq[16];
    n_fq[0]='G'; n_fq[1]='r'; n_fq[2]='a'; n_fq[3]='i'; n_fq[4]='n';
    n_fq[5]='F'; n_fq[6]='r'; n_fq[7]='e'; n_fq[8]='q'; n_fq[9]='u';
    n_fq[10]='e'; n_fq[11]='n'; n_fq[12]='c'; n_fq[13]='y'; n_fq[14]=0;

#ifdef M17
    /* 101b809a passes r2 as the format and &stacked_r3 as the va_list. */
    typedef void (*crd_el_fn)(U, U, U, U);
    char fmt[4];
    fmt[0]='%'; fmt[1]='u'; fmt[2]=0;
#else
    typedef void (*crd_el_fn)(U, U, U);
#endif
    crd_el_fn emit = (crd_el_fn)(uintptr_t)(FX_CRD_ELEMENT_FN | 1u);
#ifdef M17
    emit(PTR(w), PTR(n_amt), PTR(fmt), amount);
    emit(PTR(w), PTR(n_sz), PTR(fmt), size);
    emit(PTR(w), PTR(n_fq), PTR(fmt), freq);
#else
    emit(PTR(w), PTR(n_amt), amount);
    emit(PTR(w), PTR(n_sz), size);
    emit(PTR(w), PTR(n_fq), freq);
#endif
    fx->crd_hits++;
}

/* --------------------------------------------------------------------------
 * 5. Film-Style Date Stamp — bit-exact with host/date_stamp.py
 * -------------------------------------------------------------------------- */
static U fx_ds_sample(const uint8_t *tbl, U base, U w, U h, U origin, U shift, int32_t gx, int32_t gy) {
    int32_t tx = ((gx + (int32_t)(origin << 16)) >> shift) - 0x8000;
    int32_t ty = ((gy + (int32_t)(origin << 16)) >> shift) - 0x8000;
    int32_t ix = tx >> 16, iy = ty >> 16;
    if (ix < 0 || iy < 0 || ix >= (int32_t)(w - 1u) || iy >= (int32_t)(h - 1u)) return 0u;
    int32_t fx = (tx >> 8) & 0xFF, fy = (ty >> 8) & 0xFF;
    U at = base + (U)iy * w + (U)ix;
    int32_t a = tbl[at], b = tbl[at + 1u];
    int32_t c = tbl[at + w], d = tbl[at + w + 1u];
    int32_t top = a + (((b - a) * fx) >> 8);
    int32_t bot = c + (((d - c) * fx) >> 8);
    return (U)(top + (((bot - top) * fy) >> 8));
}

static void fx_ds_two(uint8_t *out, U *cnt, U val) {
    U tens = fx_udiv(val, 10u);
    U ones = val - tens * 10u;
    out[(*cnt)++] = (uint8_t)tens;
    out[(*cnt)++] = (uint8_t)ones;
}

static void fx_crop_window(U width, U height, U aspect_mask, U *ox, U *oy, U *cw, U *ch) {
    *ox = 0u; *oy = 0u; *cw = width; *ch = height;
    if (aspect_mask == 0u || aspect_mask > 4u) return;
    if (aspect_mask == 4u) {
        U side = (width < height ? width : height) & ~15u;
        if (side >= 64u) {
            *ox = ((width - side) >> 1) & ~15u;
            *cw = side;
            *oy = ((height - side) >> 1) & ~1u;
            *ch = side;
        }
        return;
    }
    U num = (aspect_mask == 1u) ? 2048u : (aspect_mask == 2u ? 2368u : 3120u);
    U target_h = fx_udiv(height * num, 3712u) & ~15u;
    if (target_h >= 64u && target_h < height) {
        *oy = ((height - target_h) >> 1) & ~1u;
        *ch = target_h;
    }
}

static int fx_date_stamp_plane(
    struct fx_state *fx, U y_base, U uv_base, U ys, U cs,
    U width, U height, U aspect_mask
) {
    if (!fx_stamp_on(fx) || width < 320u || height < 240u) return 0;
    const uint8_t *tbl = (const uint8_t *)(uintptr_t)fx->stamp_table;
    U ox, oy, cw, ch;
    fx_crop_window(width, height, aspect_mask, &ox, &oy, &cw, &ch);

    /* Expand format tokens into glyph codes */
    uint8_t text[16];
    U len = 0u;
    const uint8_t *fmt = tbl + FX_DS_TABLE_FORMATS + (fx->stamp_mode - 1u) * FX_DS_FORMAT_BYTES;
    for (U i = 0; i < FX_DS_FORMAT_BYTES && len < 14u; i++) {
        U tok = fmt[i];
        if (tok == 8u) break; /* TOKEN_END */
        if (tok == 6u) text[len++] = FX_DS_SPACE;
        else if (tok == 7u) text[len++] = FX_DS_COLON;
        else if (tok == 0u) {
            text[len++] = FX_DS_APOSTROPHE;
            fx_ds_two(text, &len, (U)(fx->shot_year >= 2000u ? fx->shot_year - 2000u : 0u));
        } else if (tok == 2u) fx_ds_two(text, &len, fx->shot_month);
        else if (tok == 3u) fx_ds_two(text, &len, fx->shot_day);
        else if (tok == 4u) fx_ds_two(text, &len, fx->shot_hour);
        else if (tok == 5u) fx_ds_two(text, &len, fx->shot_min);
    }
    if (!len) return 0;

    U color = fx->stamp_style & 3u;
    U glow = (fx->stamp_style & 4u) != 0u;
    U ori = (fx->shot_orient == 1u || fx->shot_orient == 2u) ? fx->shot_orient : 0u;
    U pad = glow ? FX_DS_HALO_PAD : FX_DS_CORE_PAD;
    U scale = (cw > FX_DS_MIN_SCALE) ? cw : FX_DS_MIN_SCALE;
    const uint8_t *adv = tbl + FX_DS_TABLE_ADVANCES;
    int32_t cursors[16];
    U grid_w = 0u;
    for (U i = 0; i < len; i++) {
        cursors[i] = (int32_t)grid_w;
        grid_w += adv[text[i]];
    }
    grid_w = grid_w - FX_DS_TRAILING_GAP + 2u * pad;
    U tw = fx_udiv(grid_w * scale, FX_DS_SCALE_DIVISOR);
    U th = fx_udiv((FX_DS_GLYPH_HEIGHT + 2u * pad) * scale, FX_DS_SCALE_DIVISOR);
    U bw = ori ? th : tw, bh = ori ? tw : th;
    U mx = fx_udiv(cw, FX_DS_MARGIN_X_DIV);
    U my = fx_udiv(ch, FX_DS_MARGIN_Y_DIV);
    int32_t x0 = (ori == 1u) ? (int32_t)mx : (int32_t)cw - (int32_t)mx - (int32_t)bw;
    int32_t y0 = (ori == 2u) ? (int32_t)my : (int32_t)ch - (int32_t)my - (int32_t)bh;
    if (x0 < 0 || y0 < 0 || (U)x0 + bw > cw || (U)y0 + bh > ch) return 0;
    x0 = (int32_t)(((U)x0 & ~1u) + ox);
    y0 = (int32_t)(((U)y0 & ~1u) + oy);

    int32_t step = (int32_t)fx_udiv(FX_DS_SCALE_DIVISOR << 16, scale);
    const uint8_t *alpha_tbl = tbl + FX_DS_TABLE_ALPHA;
    const uint8_t *light_tbl = tbl + FX_DS_TABLE_LIGHT;
    const uint8_t *ramp = tbl + FX_DS_TABLE_RAMPS + color * FX_DS_RAMP_BYTES;
    int32_t halo_cb = (int32_t)ramp[768];
    int32_t halo_cr = (int32_t)ramp[769];

    uint8_t *yp = (uint8_t *)(uintptr_t)y_base;
    uint8_t *cp = (uint8_t *)(uintptr_t)uv_base;

    /* Probe row to prevent double-stamping on codec quality retries */
    U probe_v = fx_udiv((pad + FX_DS_PROBE_ROW) * scale, FX_DS_SCALE_DIVISOR);
    U seen = 0u, miss = 0u;
    if (probe_v < th) {
        int32_t gy = (int32_t)probe_v * step + (step >> 1) - (int32_t)(pad << 16);
        U k = 0u;
        for (U u = 0; u < tw; u++) {
            int32_t gx = (int32_t)u * step + (step >> 1) - (int32_t)(pad << 16);
            while (k + 1u < len && gx >= (cursors[k + 1u] << 16)) k++;
            U core = 0u;
            for (int32_t off = -1; off <= 1; off++) {
                int32_t n = (int32_t)k + off;
                if (n >= 0 && (U)n < len) {
                    U base = (U)text[n] * FX_DS_GLYPH_BYTES;
                    core += fx_ds_sample(tbl, base, FX_DS_CORE_W, FX_DS_CORE_H, FX_DS_CORE_PAD, 0u, gx - (cursors[n] << 16), gy);
                }
            }
            if (core > 255u) core = 255u;
            if (alpha_tbl[core] != 255u) continue;
            U px = (ori == 2u) ? (U)x0 + probe_v : (ori == 1u ? (U)x0 + th - 1u - probe_v : (U)x0 + u);
            U py = (ori == 2u) ? (U)y0 + tw - 1u - u : (ori == 1u ? (U)y0 + u : (U)y0 + probe_v);
            U e = core * 3u;
            if (yp[py * ys + px] != ramp[e] ||
                (!(px & 1u) && (cp[py * cs + px] != ramp[e + 1u] || cp[py * cs + px + 1u] != ramp[e + 2u]))) {
                miss = 1u;
                break;
            }
            seen++;
        }
        if (seen && !miss) return 1;
    }

    for (U v = 0; v < th; v++) {
        int32_t gy = (int32_t)v * step + (step >> 1) - (int32_t)(pad << 16);
        U k = 0u;
        for (U u = 0; u < tw; u++) {
            int32_t gx = (int32_t)u * step + (step >> 1) - (int32_t)(pad << 16);
            while (k + 1u < len && gx >= (cursors[k + 1u] << 16)) k++;
            U core = 0u, halo = 0u;
            for (int32_t off = -1; off <= 1; off++) {
                int32_t n = (int32_t)k + off;
                if (n >= 0 && (U)n < len) {
                    U base = (U)text[n] * FX_DS_GLYPH_BYTES;
                    int32_t local = gx - (cursors[n] << 16);
                    core += fx_ds_sample(tbl, base, FX_DS_CORE_W, FX_DS_CORE_H, FX_DS_CORE_PAD, 0u, local, gy);
                    if (glow) {
                        halo += fx_ds_sample(tbl, base + FX_DS_CORE_BYTES, FX_DS_HALO_W, FX_DS_HALO_H, FX_DS_HALO_PAD, 1u, local, gy);
                    }
                }
            }
            if (!core && !halo) continue;
            if (core > 255u) core = 255u;
            if (halo > 255u) halo = 255u;
            U px = (ori == 2u) ? (U)x0 + v : (ori == 1u ? (U)x0 + th - 1u - v : (U)x0 + u);
            U py = (ori == 2u) ? (U)y0 + tw - 1u - u : (ori == 1u ? (U)y0 + u : (U)y0 + v);
            U at = py * ys + px;
            int32_t luma = (int32_t)yp[at];
            int32_t tint = 0;
            if (halo && luma < (int32_t)FX_DS_Y_WHITE) {
                int32_t added = (((int32_t)FX_DS_Y_WHITE - luma) * (int32_t)light_tbl[halo]) >> 8;
                luma += added;
                tint = (int32_t)fx_udiv((U)(added << 8), (U)(luma + 1));
                if (tint > 255) tint = 255;
            }
            U alpha = alpha_tbl[core];
            U e = core * 3u;
            if (alpha == 255u) luma = (int32_t)ramp[e];
            else if (alpha) luma += (((int32_t)ramp[e] - luma) * (int32_t)alpha) >> 8;
            yp[at] = (uint8_t)luma;
            if (!(px & 1u)) {
                U pat = py * cs + px;
                int32_t cb = (int32_t)cp[pat], cr = (int32_t)cp[pat + 1u];
                if (tint) {
                    cb += ((halo_cb - cb) * tint) >> 8;
                    cr += ((halo_cr - cr) * tint) >> 8;
                }
                if (alpha == 255u) {
                    cb = (int32_t)ramp[e + 1u];
                    cr = (int32_t)ramp[e + 2u];
                } else if (alpha) {
                    cb += (((int32_t)ramp[e + 1u] - cb) * (int32_t)alpha) >> 8;
                    cr += (((int32_t)ramp[e + 2u] - cr) * (int32_t)alpha) >> 8;
                }
                cp[pat] = (uint8_t)cb;
                cp[pat + 1u] = (uint8_t)cr;
            }
        }
    }
    fx->stamp_hits++;
    return 1;
}

#endif /* FX_DECLS_ONLY */
#endif /* ZFC_PHOTO_FX_H */
