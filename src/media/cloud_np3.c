/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * Copyright (c) 2026 Z fc Prism contributors
 * https://github.com/WonderLantern/wonder-lantern-z30
 * See licenses/Wonder-Lantern.txt, licenses/Z30-Direct-ISP-Tool-MIT.txt, and THIRD_PARTY_NOTICES.md.
 *
 * Cloud Color (NP3 Direct-ISP 1 KiB .YF4) runtime for Nikon Z fc C 1.81.
 * Reads A:\ZFC\NP3\B01..16.YF4, locks Picture Control (0x0526) to Standard (1)
 * while active, stays mutually exclusive with Photo LUT, and composes CMAT,
 * RGB65 (or TONE17), Y2C_GAIN, and 32-sector HS01 directly via Z fc's verified
 * MIPU writers (0x1011D39C / 0x1011D44C / 0x1011D63A / 0x1011D7AC / 0x1011D8FA).
 *
 * Freestanding Thumb-2 C: zero .rodata, zero .data, zero VFP, zero udiv/sdiv/__aeabi.
 */
#include <stddef.h>
#include <stdint.h>

typedef uint32_t U;
#define RD(a)   (*(volatile const U *)(uintptr_t)(a))
#define WR(a,v) (*(volatile U *)(uintptr_t)(a) = (v))
#define HALF(a) (*(volatile const uint16_t *)(uintptr_t)(a))
#define BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))
#define PTR(p)  ((U)(uintptr_t)(p))
#define FN1(a)  ((U(*)(U))(uintptr_t)((a)|1u))
#define FN2(a)  ((U(*)(U,U))(uintptr_t)((a)|1u))
#define FN3(a)  ((U(*)(U,U,U))(uintptr_t)((a)|1u))
#define FN4(a)  ((U(*)(U,U,U,U))(uintptr_t)((a)|1u))

/* Verified Z fc C 1.81 firmware anchors */
#define OK                    0x04370080u
#define UNKNOWN               0xFFFFFFFFu
#define PROP_GET_FN           0x1045D964u
#define PROP_SET_FN           0x1045D970u
#define PC_KEY                0x0526u
#define PC_STANDARD           1u

#define MIPU_APPLY_SITE       0x100C9092u
#define MIPU_LATCH            0x1011BD12u
#define MIPU_WRITE_CMAT       0x1011D39Cu
#define MIPU_WRITE_TONE       0x1011D44Cu
#define MIPU_WRITE_RGB65      0x1011D63Au
#define MIPU_WRITE_HSL        0x1011D7ACu
#define MIPU_WRITE_Y2C        0x1011D8FAu

#define MIPU_LV_SITE_0        (0x100C9784u + 5u)
#define MIPU_LV_SITE_1        (0x100C98BEu + 5u)
#define MIPU_LV_SITE_2        (0x100C98CEu + 5u)
#define MIPU_LV_SITE_3        (0x100C9C9Au + 5u)
#define MIPU_LV_SITE_4        (0x100C9CAEu + 5u)
#define MIPU_STILL_SITE_0     (0x100C9730u + 5u)
#define MIPU_STILL_SITE_1     (0x100C984Eu + 5u)
#define MIPU_STILL_SITE_2     (0x100C9864u + 5u)
#define MIPU_STILL_SITE_3     (0x100C9876u + 5u)

/* Direct-ISP .YF4 layout */
#define NP3_SLOTS             16u
#define YF4_MAGIC             0x3446595Au /* 'ZYF4' */
#define YF4_HEADER_BYTES      512u
#define MP01_OFFSET           0x60u
#define MP01_BYTES            144u
#define MP01_MAGIC            0x3130504Du /* 'MP01' */
#define MP01_FLAG_BW          2u
#define MP01_FLAG_DIRECT_ISP  4u
#define MP01_FLAG_RGB65       8u
#define HS01_OFFSET           0xF0u
#define HS01_BYTES            264u
#define HS01_MAGIC            0x31305348u /* 'HS01' */
#define HS01_FLAG_VALID       1u
#define RG01_MAGIC            0x31304752u /* 'RG01' */
#define RG01_FLAG_VALID       1u
#define RG01_BYTES            400u
#define YS01_BYTES            40u
#define MIPU_TOTAL_BYTES      (MP01_BYTES + HS01_BYTES) /* 408 */
#define MIPU_EXT_BYTES        (MIPU_TOTAL_BYTES + RG01_BYTES + YS01_BYTES) /* 848 */
#define MIPU_Y2C_MAX          16383u

struct np3_entry {
    U flags; /* bit 0 = exists, bit 1 = valid Direct-ISP */
    char name[32];
    uint8_t params[MIPU_EXT_BYTES];
};

struct np3_snap {
    U gen_applied;
    U snap_flags; /* bit 0=TONE, 1=Y2C, 2=HSL, 3=CMAT, 4=RGB65 */
    U tone_mask;
    U rgb65_mask;
    U y2c_mask;
    U hsl_mask;
    int16_t cmat[10];
    uint16_t tone[6][206];
    uint16_t rgb65[6][66];
    uint16_t y2c[2][258];
    int16_t hsl[12][32];
};

struct np3_box {
    U scanned;
    U found_count;
    U slot;          /* 0=OFF, 1..16 */
    U saved_pc;      /* 0=none, else original PC + 1 */
    U gen;
    volatile U lv_applied;
    volatile U still_applied;
    volatile U restores;
    volatile U busy;
    U active_valid;
    uint8_t active_buf[MIPU_EXT_BYTES];
    uint8_t io_buf[1024];
    struct np3_entry entries[NP3_SLOTS];
    struct np3_snap snap[2];
};

_Static_assert(sizeof(struct np3_entry) == 884u, "np3_entry size");
_Static_assert(offsetof(struct np3_box, slot) == 8u, "np3 slot");
_Static_assert(offsetof(struct np3_box, active_buf) == 40u, "np3 active_buf");

static inline int16_t ssat12(int32_t v) {
    int32_t r;
    __asm__("ssat %0, #12, %1" : "=r"(r) : "r"(v));
    return (int16_t)r;
}

static inline int16_t ssat13(int32_t v) {
    int32_t r;
    __asm__("ssat %0, #13, %1" : "=r"(r) : "r"(v));
    return (int16_t)r;
}

static inline int16_t rd_s16(const uint8_t *p) {
    return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static inline uint16_t rd_u16(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static inline U rd_u32(const uint8_t *p) {
    return (U)p[0] | ((U)p[1] << 8) | ((U)p[2] << 16) | ((U)p[3] << 24);
}

/* Compute floor((num << 16) / den) without hardware udiv. */
static inline U np3_div_q16(U num, U den) {
    if (!den) return 0u;
    U q = 0u;
    for (int i = 16; i >= 0; i--) {
        if (num >= den) {
            num -= den;
            q |= (1u << i);
        }
        num <<= 1;
    }
    return q;
}

static U open_file(U path, U mode, U *fd) {
    FN2(0x1019890Cu)(PTR(fd), 64u);
    FN2(0x103370AEu)(PTR(fd), path);
    return FN3(0x103370B2u)(PTR(fd), mode, 0u) == OK ? fd[2] : UNKNOWN;
}

static int close_file(U fd) {
    return FN1(0x102C63FEu)(fd) == 0u;
}

static U read_file(U path, uint8_t *dst, U max_bytes) {
    U obj[16], fd = open_file(path, 0u, obj);
    if (fd == UNKNOWN) return 0u;
    ((void(*)(U,U))0x1002C20Cu)(PTR(dst), max_bytes);
    U got = 0u;
    U rc = FN4(0x10337224u)(PTR(obj), PTR(dst), max_bytes, PTR(&got));
    close_file(fd);
    ((void(*)(U,U))0x1002C20Cu)(PTR(dst), max_bytes);
    __asm__ volatile("dsb sy" ::: "memory");
    return (rc == OK) ? got : 0u;
}

static void build_np3_path(char *dst, U slot) {
    U tens = (slot >= 10u) ? 1u : 0u;
    U ones = slot - tens * 10u;
    dst[0]='A'; dst[1]=':'; dst[2]='\\';
    dst[3]='Z'; dst[4]='F'; dst[5]='C'; dst[6]='\\';
    dst[7]='N'; dst[8]='P'; dst[9]='3'; dst[10]='\\';
    dst[11]='B'; dst[12]=(char)('0' + tens); dst[13]=(char)('0' + ones);
    dst[14]='.'; dst[15]='Y'; dst[16]='F'; dst[17]='4'; dst[18]=0;
}

U np3_scan_slots(struct np3_box *box) {
    if (!box) return 0u;
    char path[20];
    U found = 0u;
    for (U s = 1u; s <= NP3_SLOTS; s++) {
        struct np3_entry *e = &box->entries[s - 1u];
        e->flags = 0u;
        e->name[0] = 0;
        build_np3_path(path, s);
        U got = read_file(PTR(path), box->io_buf, 1024u);
        if (got < YF4_HEADER_BYTES + RG01_BYTES) continue;
        if (rd_u32(box->io_buf) != YF4_MAGIC) continue;
        const uint8_t *mp = box->io_buf + MP01_OFFSET;
        if (rd_u32(mp) != MP01_MAGIC) continue;
        if (!(rd_u32(mp + 4u) & MP01_FLAG_DIRECT_ISP)) continue;
        for (U i = 0; i < 31u; i++) {
            char ch = (char)box->io_buf[48u + i];
            e->name[i] = (ch >= 0x20 && ch <= 0x7e) ? ch : 0;
            if (!e->name[i]) break;
        }
        e->name[31] = 0;
        for (U i = 0; i < MIPU_TOTAL_BYTES; i++) e->params[i] = box->io_buf[MP01_OFFSET + i];
        for (U i = 0; i < RG01_BYTES; i++) e->params[MIPU_TOTAL_BYTES + i] = box->io_buf[YF4_HEADER_BYTES + i];
        U ys_n = (got >= 1024u) ? YS01_BYTES : 0u;
        for (U i = 0; i < ys_n; i++) e->params[MIPU_TOTAL_BYTES + RG01_BYTES + i] = box->io_buf[YF4_HEADER_BYTES + RG01_BYTES + i];
        for (U i = ys_n; i < YS01_BYTES; i++) e->params[MIPU_TOTAL_BYTES + RG01_BYTES + i] = 0u;
        e->flags = 3u;
        found++;
    }
    box->found_count = found;
    box->scanned = 1u;
    return found;
}

U np3_select_slot(struct np3_box *box, U slot, U m11_box, U fn_m11_select_slot) {
    if (!box || slot > NP3_SLOTS) return 0u;
    if (slot && !(box->entries[slot - 1u].flags & 2u)) return 0u;
    /* The hook reads all 848 bytes through the last MIPU write. Never spin
     * inside the camera callback or publish half a preset on contention. */
    if (__atomic_exchange_n(&box->busy, 1u, __ATOMIC_ACQUIRE)) return 0u;
    if (slot == 0u) {
        box->slot = 0u;
        box->active_valid = 0u;
        for (U i = 0; i < 8u; i++) box->active_buf[i] = 0u;
        if (box->saved_pc) {
            FN2(PROP_SET_FN)(PC_KEY, box->saved_pc - 1u);
            box->saved_pc = 0u;
        }
        box->gen++;
        __atomic_store_n(&box->busy, 0u, __ATOMIC_RELEASE);
        return 1u;
    }
    struct np3_entry *e = &box->entries[slot - 1u];
    /* Mutual exclusion: clear Photo LUT slot if active. */
    if (m11_box && fn_m11_select_slot) {
        FN2(fn_m11_select_slot)(m11_box, 0u);
    }
    if (!box->saved_pc) {
        U cur = FN1(PROP_GET_FN)(PC_KEY);
        if (cur <= 255u) box->saved_pc = cur + 1u;
    }
    if (FN1(PROP_GET_FN)(PC_KEY) != PC_STANDARD) {
        FN2(PROP_SET_FN)(PC_KEY, PC_STANDARD);
    }
    for (U i = 0; i < MIPU_EXT_BYTES; i++) box->active_buf[i] = e->params[i];
    box->slot = slot;
    box->active_valid = 1u;
    box->gen++;
    __atomic_store_n(&box->busy, 0u, __ATOMIC_RELEASE);
    return 1u;
}

static int is_lv_site(U lr) {
    return lr == MIPU_LV_SITE_0 || lr == MIPU_LV_SITE_1 || lr == MIPU_LV_SITE_2 ||
           lr == MIPU_LV_SITE_3 || lr == MIPU_LV_SITE_4;
}

static int is_still_site(U lr) {
    return lr == MIPU_STILL_SITE_0 || lr == MIPU_STILL_SITE_1 ||
           lr == MIPU_STILL_SITE_2 || lr == MIPU_STILL_SITE_3;
}

static void snap_stock(struct np3_snap *sn, U desc) {
    U cmat = RD(desc + 0x54u);
    if (cmat) {
        for (U i = 0; i < 10u; i++) sn->cmat[i] = (int16_t)HALF(cmat + i * 2u);
        sn->snap_flags |= 8u;
    }
    U tone_ptrs = RD(desc + 0x5Cu);
    if (tone_ptrs) {
        for (U s = 0; s < 6u; s++) {
            U p = RD(tone_ptrs + s * 4u);
            if (p) {
                for (U i = 0; i < 206u; i++) sn->tone[s][i] = HALF(p + i * 2u);
                sn->tone_mask |= (1u << s);
                sn->snap_flags |= 1u;
            }
        }
    }
    U rgb65_ptrs = RD(desc + 0x64u);
    if (rgb65_ptrs) {
        for (U s = 0; s < 6u; s++) {
            U p = RD(rgb65_ptrs + s * 4u);
            if (p) {
                for (U i = 0; i < 66u; i++) sn->rgb65[s][i] = HALF(p + i * 2u);
                sn->rgb65_mask |= (1u << s);
                sn->snap_flags |= 16u;
            }
        }
    }
    U y2c_ptrs = RD(desc + 0x78u);
    if (y2c_ptrs) {
        for (U b = 0; b < 2u; b++) {
            U p = RD(y2c_ptrs + (b + 2u) * 4u);
            if (p) {
                for (U i = 0; i < 258u; i++) sn->y2c[b][i] = HALF(p + i * 2u);
                sn->y2c_mask |= (1u << b);
                sn->snap_flags |= 2u;
            }
        }
    }
    U hsl_ptrs = RD(desc + 0x68u);
    if (hsl_ptrs) {
        for (U s = 0; s < 12u; s++) {
            U p = RD(hsl_ptrs + s * 4u);
            if (p) {
                for (U i = 0; i < 32u; i++) sn->hsl[s][i] = (int16_t)HALF(p + i * 2u);
                sn->hsl_mask |= (1u << s);
                sn->snap_flags |= 4u;
            }
        }
    }
}

static int restore_hsl(U handle, const struct np3_snap *sn) {
    for (U s = 0; s < 12u; s++)
        if (sn->hsl_mask & (1u << s)) FN3(MIPU_WRITE_HSL)(handle, s, PTR(sn->hsl[s]));
    return sn->hsl_mask != 0;
}

static void restore_stock(U handle, struct np3_snap *sn) {
    if (sn->snap_flags & 8u) FN2(MIPU_WRITE_CMAT)(handle, PTR(sn->cmat));
    if (sn->snap_flags & 1u) {
        for (U s = 0; s < 6u; s++)
            if (sn->tone_mask & (1u << s)) FN4(MIPU_WRITE_TONE)(handle, s & 1u, s >> 1, PTR(sn->tone[s]));
    }
    if (sn->snap_flags & 16u) {
        for (U s = 0; s < 6u; s++)
            if (sn->rgb65_mask & (1u << s)) FN4(MIPU_WRITE_RGB65)(handle, s & 1u, s >> 1, PTR(sn->rgb65[s]));
    }
    if (sn->snap_flags & 2u) {
        for (U b = 0; b < 2u; b++)
            if (sn->y2c_mask & (1u << b)) FN4(MIPU_WRITE_Y2C)(handle, b, 1u, PTR(sn->y2c[b]));
    }
    if (sn->snap_flags & 4u) restore_hsl(handle, sn);
}

static int apply_direct_isp(U handle, U desc, struct np3_snap *sn, const uint8_t *prm, int force_all) {
    U mp_flags = rd_u32(prm + 4u);
    int wrote = 0;
    /* 1. CMAT (3x3 Q10 left-multiply) */
    U cmat_desc = RD(desc + 0x54u);
    const uint16_t *st_cmat = (const uint16_t *)(uintptr_t)cmat_desc;
    if (!st_cmat && force_all && (sn->snap_flags & 8u)) st_cmat = (const uint16_t *)sn->cmat;
    if (st_cmat && (cmat_desc || force_all)) {
        int16_t out_cmat[10];
        for (U r = 0; r < 3u; r++) {
            for (U c = 0; c < 3u; c++) {
                int32_t acc = (int32_t)rd_s16(prm + 8u + (r * 3u + 0u) * 2u) * (int32_t)(int16_t)st_cmat[c] +
                              (int32_t)rd_s16(prm + 8u + (r * 3u + 1u) * 2u) * (int32_t)(int16_t)st_cmat[3u + c] +
                              (int32_t)rd_s16(prm + 8u + (r * 3u + 2u) * 2u) * (int32_t)(int16_t)st_cmat[6u + c];
                out_cmat[r * 3u + c] = ssat13((acc + 512) >> 10);
            }
        }
        out_cmat[9] = (int16_t)st_cmat[9];
        FN2(MIPU_WRITE_CMAT)(handle, PTR(out_cmat));
        wrote = 1;
    }

    /* 2. RGB65 (RG01) preferred when valid; otherwise 17-pt MP01 TONE */
    const uint8_t *rg = prm + MIPU_TOTAL_BYTES;
    int has_rg = (mp_flags & MP01_FLAG_RGB65) && rd_u32(rg) == RG01_MAGIC && (rd_u32(rg + 4u) & RG01_FLAG_VALID);
    if (has_rg) {
        U rg_ptrs = RD(desc + 0x64u);
        if (rg_ptrs || force_all) {
            for (U s = 0; s < 6u; s++) {
                const uint16_t *st = rg_ptrs ? (const uint16_t *)(uintptr_t)RD(rg_ptrs + s * 4u) : 0;
                if (!st && force_all && (sn->rgb65_mask & (1u << s))) st = sn->rgb65[s];
                if (!st) continue;
                const uint8_t *curve = rg + 8u + (s >> 1) * 130u;
                U cnt = (st[65] && st[65] >= st[64]) ? 66u : ((st[64] && st[64] >= st[63]) ? 65u : 63u);
                uint16_t out_rg[66];
                uint16_t prev = 0u;
                for (U i = 0; i < cnt; i++) {
                    U v = st[i];
                    U o;
                    if (v >= 4095u) {
                        o = rd_u16(curve + 128u);
                    } else {
                        U idx = v >> 6, frac = v & 63u;
                        int32_t a = (int32_t)rd_u16(curve + idx * 2u);
                        int32_t b = (int32_t)rd_u16(curve + (idx + 1u) * 2u);
                        int32_t interp = a + (((b - a) * (int32_t)frac + 32) >> 6);
                        o = (interp < 0) ? 0u : (interp > 4095 ? 4095u : (U)interp);
                    }
                    if (o < prev) o = prev;
                    prev = (uint16_t)o;
                    out_rg[i] = prev;
                }
                for (U i = cnt; i < 66u; i++) out_rg[i] = 0u;
                FN4(MIPU_WRITE_RGB65)(handle, s & 1u, s >> 1, PTR(out_rg));
                wrote = 1;
            }
        }
    } else {
        U tn_ptrs = RD(desc + 0x5Cu);
        if (tn_ptrs || force_all) {
            for (U s = 0; s < 6u; s++) {
                const uint16_t *st = tn_ptrs ? (const uint16_t *)(uintptr_t)RD(tn_ptrs + s * 4u) : 0;
                if (!st && force_all && (sn->tone_mask & (1u << s))) st = sn->tone[s];
                if (!st) continue;
                U m = st[204];
                if (m < 256u) continue;
                const uint8_t *curve = prm + 28u + (s >> 1) * 34u;
                uint16_t out_tn[206];
                uint16_t prev = 0u;
                for (U i = 0; i < 205u; i++) {
                    U pos = np3_div_q16(st[i], m);
                    U o;
                    if (pos >= 65536u) {
                        o = rd_u16(curve + 32u);
                    } else {
                        U idx = pos >> 12, frac = pos & 4095u;
                        int32_t a = (int32_t)rd_u16(curve + idx * 2u);
                        int32_t b = (int32_t)rd_u16(curve + (idx + 1u) * 2u);
                        o = (U)(a + (((b - a) * (int32_t)frac) >> 12));
                    }
                    o = (o * m + 2048u) >> 12;
                    if (o < prev) o = prev;
                    if (o > m) o = m;
                    prev = (uint16_t)o;
                    out_tn[i] = prev;
                }
                out_tn[205] = 0u;
                FN4(MIPU_WRITE_TONE)(handle, s & 1u, s >> 1, PTR(out_tn));
                wrote = 1;
            }
        }
    }

    /* 3. Y2C_GAIN (5 Q10 anchors interpolated to 257 points) */
    U y2_ptrs = RD(desc + 0x78u);
    if (y2_ptrs || force_all) {
        int is_bw = (mp_flags & MP01_FLAG_BW) != 0u;
        uint16_t anch[5];
        for (U k = 0; k < 5u; k++) anch[k] = rd_u16(prm + 130u + k * 2u);
        for (U b = 0; b < 2u; b++) {
            const uint16_t *st = y2_ptrs ? (const uint16_t *)(uintptr_t)RD(y2_ptrs + (b + 2u) * 4u) : 0;
            if (!st && force_all && (sn->y2c_mask & (1u << b))) st = sn->y2c[b];
            if (!st) continue;
            uint16_t out_y2[258];
            if (is_bw) {
                for (U i = 0; i < 258u; i++) out_y2[i] = 0u;
            } else {
                for (U i = 0; i < 257u; i++) {
                    int32_t g;
                    if (i <= 32u) g = anch[0];
                    else if (i <= 64u) g = (int32_t)anch[0] + ((((int32_t)anch[1] - (int32_t)anch[0]) * (int32_t)(i - 32u)) >> 5);
                    else if (i <= 128u) g = (int32_t)anch[1] + ((((int32_t)anch[2] - (int32_t)anch[1]) * (int32_t)(i - 64u)) >> 6);
                    else if (i <= 192u) g = (int32_t)anch[2] + ((((int32_t)anch[3] - (int32_t)anch[2]) * (int32_t)(i - 128u)) >> 6);
                    else if (i <= 224u) g = (int32_t)anch[3] + ((((int32_t)anch[4] - (int32_t)anch[3]) * (int32_t)(i - 192u)) >> 5);
                    else g = anch[4];
                    U v = ((U)g * (U)st[i] + 512u) >> 10;
                    if (v > MIPU_Y2C_MAX) v = MIPU_Y2C_MAX;
                    out_y2[i] = (uint16_t)v;
                }
                out_y2[257] = 0u;
            }
            FN4(MIPU_WRITE_Y2C)(handle, b, 1u, PTR(out_y2));
            wrote = 1;
        }
    }

    /* 4. 32-sector HS01 per-hue Q8 3x3 left-multiply */
    const uint8_t *hs = prm + MP01_BYTES;
    U hs_ptrs = RD(desc + 0x68u);
    int has_hs = rd_u32(hs) == HS01_MAGIC && (rd_u32(hs + 4u) & HS01_FLAG_VALID);
    if (force_all && !has_hs) {
        /* A preset without HS01 must not retain the last preset's hue transform. */
        wrote |= restore_hsl(handle, sn);
    } else if (has_hs && (hs_ptrs || force_all)) {
        for (U b = 0; b < 2u; b++) {
            const int16_t *st[6];
            int ok = 1;
            for (U s = 0; s < 6u; s++) {
                U idx = b + (s << 1);
                const int16_t *p = hs_ptrs ? (const int16_t *)(uintptr_t)RD(hs_ptrs + idx * 4u) : 0;
                if (!p && force_all && (sn->hsl_mask & (1u << idx))) p = sn->hsl[idx];
                if (!p) { ok = 0; break; }
                st[s] = p;
            }
            if (!ok) continue;
            int16_t out_hs[6][32];
            for (U k = 0; k < 32u; k++) {
                int32_t A = rd_s16(hs + 8u + k * 8u);
                int32_t B = rd_s16(hs + 10u + k * 8u);
                int32_t E = rd_s16(hs + 12u + k * 8u);
                int32_t F = rd_s16(hs + 14u + k * 8u);
                int32_t a = st[0][k], c = st[2][k], e = st[4][k];
                int32_t bv = st[1][k], d = st[3][k], f = st[5][k];
                out_hs[0][k] = ssat12((A * a + B * c + 128) >> 8);
                out_hs[2][k] = ssat12((A * c - B * a + 128) >> 8);
                out_hs[4][k] = ssat12(e + ((E * a + F * c + 128) >> 8));
                out_hs[1][k] = ssat12((A * bv + B * d + 128) >> 8);
                out_hs[3][k] = ssat12((A * d - B * bv + 128) >> 8);
                out_hs[5][k] = ssat12(f + ((E * bv + F * d + 128) >> 8));
            }
            for (U s = 0; s < 6u; s++) {
                FN3(MIPU_WRITE_HSL)(handle, b + (s << 1), PTR(out_hs[s]));
            }
            wrote = 1;
        }
    }
    return wrote;
}

void np3_mipu_hook(struct np3_box *box, U mipu_handle, U mipu_desc, U caller_lr) {
    if (!box || !mipu_handle || !mipu_desc) return;
    int lv = is_lv_site(caller_lr);
    int still = is_still_site(caller_lr);
    if (!lv && !still) return;

    if (__atomic_exchange_n(&box->busy, 1u, __ATOMIC_ACQUIRE)) return;

    U inst = BYTE(mipu_handle + 4u) & 1u;
    struct np3_snap *sn = &box->snap[inst];
    if (lv) snap_stock(sn, mipu_desc);

    U cur_gen = box->gen;
    if (!box->active_valid || box->slot == 0u) {
        if (lv && sn->gen_applied != cur_gen && sn->snap_flags) {
            restore_stock(mipu_handle, sn);
            U latch = (RD(mipu_desc + 0xCCu) && RD(mipu_desc + 0xD0u)) ? 1u : 0u;
            FN2(MIPU_LATCH)(mipu_handle, latch);
            sn->gen_applied = cur_gen;
            box->restores++;
        }
        __atomic_store_n(&box->busy, 0u, __ATOMIC_RELEASE);
        return;
    }
    if (rd_u32(box->active_buf) != MP01_MAGIC ||
        !(rd_u32(box->active_buf + 4u) & MP01_FLAG_DIRECT_ISP)) {
        __atomic_store_n(&box->busy, 0u, __ATOMIC_RELEASE);
        return;
    }

    /* Only a Live View preset change may fill missing blocks from its saved
     * parameters. A still descriptor owns its tables, even on the same ISP. */
    int force_all = lv && sn->gen_applied != cur_gen;
    int wrote = apply_direct_isp(mipu_handle, mipu_desc, sn, box->active_buf, force_all);
    if (wrote) {
        U latch = (RD(mipu_desc + 0xCCu) && RD(mipu_desc + 0xD0u)) ? 1u : 0u;
        FN2(MIPU_LATCH)(mipu_handle, latch);
    }
    if (lv) {
        sn->gen_applied = cur_gen;
        box->lv_applied++;
    } else {
        box->still_applied++;
    }
    __atomic_store_n(&box->busy, 0u, __ATOMIC_RELEASE);
}
