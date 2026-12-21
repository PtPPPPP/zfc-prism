/* LV2 (M12): 60fps Liveview LVIIP/LVMIPU parameter redirector & full LVR2 stock table dumper.
 * Supports both LVL1 (legacy 1D/hue) and LVL2 (chroma33 + 3x3 CMAT + 17-word TONE17).
 * Read-only on hl_params/lut_payload/[hl_params+0x35C]; only redirects transient mipu_desc slots. */
#include <stddef.h>
#include <stdint.h>

typedef uint32_t U;
#define RD(a) (*(volatile const U *)(uintptr_t)(a))
#define BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))
#define HALF(a) (*(volatile const uint16_t *)(uintptr_t)(a))
#define PTR(p) ((U)(uintptr_t)(p))
#define FN2(address) ((U(*)(U,U))(uintptr_t)((address)|1u))
#define FN3(address) ((U(*)(U,U,U))(uintptr_t)((address)|1u))
#define FN4(address) ((U(*)(U,U,U,U))(uintptr_t)((address)|1u))
#define CALL(fn,a) (((U(*)(U))(uintptr_t)((fn)|1u))(a))

#define OK 0x04370080u
#define UNKNOWN 0xffffffffu
#define LVLUT_BYTES 5120u
#define LVREF_BYTES 4096u
#define LVLUT_MAGIC  0x314c564cu /* 'LVL1' */
#define LVLUT2_MAGIC 0x324c564cu /* 'LVL2' */
#define LVREF2_MAGIC 0x3252564cu /* 'LVR2' */
#define GAMMA_BYTES 412u
#define TONE_BYTES 516u
#define HUE_BYTES 36u
#define CMAT_BLOCK_BYTES 176u
#define TONE17_BYTES 68u
#define T88_BYTES 516u

enum { LV_UNINIT = 0, LV_READY = 1, LV_MISSING = 2, LV_BAD_SIZE = 3, LV_BAD_MAGIC = 4, LV_IO_ERR = 5 };

extern void dma_clean(U, U);
static inline void barrier(void) { __asm__ volatile("dmb ish":::"memory"); }
static inline void dsb(void) { __asm__ volatile("dsb sy":::"memory"); }

static int enter(U *p) {
    U value, rc;
    __asm__ volatile("ldrex %0,[%2]\n movs %1,#1\n cmp %0,#0\n bne 1f\n"
                     "strex %1,%3,[%2]\n1: clrex\n dmb ish"
                     : "=&r"(value), "=&r"(rc) : "r"(p), "r"(1) : "cc", "memory");
    return !rc;
}

static U checksum(const U *p, U n) {
    U h = 0;
    while (n--) h = h * 33u ^ *p++;
    return h;
}

static int32_t clamp_s(int32_t v, int32_t lo, int32_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static int16_t read_s16_le(const unsigned char *p) {
    return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static void write_s16_le(unsigned char *p, int16_t v) {
    uint16_t u = (uint16_t)v;
    p[0] = (unsigned char)(u & 0xffu);
    p[1] = (unsigned char)((u >> 8) & 0xffu);
}

static U open_file(U path, U mode, U *fd) {
    FN2(0x1019890c)(PTR(fd), 64);
    FN2(0x103370ae)(PTR(fd), path);
    return FN3(0x103370b2)(PTR(fd), mode, 0) == OK ? fd[2] : UNKNOWN;
}

static int close_file(U fd) { return CALL(0x102c63fe, fd) == 0; }

static U write_file(U fd, U data, U n, U clean_n) {
    U done = 0;
    dma_clean(data, clean_n);
    U rc = FN4(0x102c647a)(fd, data, n, PTR(&done));
    return !rc && done == n;
}

static U read_file(U fd, U data, U n, U expected) {
    U got = 0;
    return FN4(0x10337224)(fd, data, n, PTR(&got)) == OK && got == expected;
}

struct lv_lut_file {
    U magic, version, bytes, flags;
    U gamma_mask, tone_mask, hue_mask, bit_depth;
    U reserved[7];
    U hash;
    unsigned char gamma[6][GAMMA_BYTES];
    unsigned char tone[4][TONE_BYTES];
    unsigned char hue[HUE_BYTES];
    /* LVL2 extension block (484 B total, previously pad[484]) */
    U cmat_flags;
    U cmat_shift;
    U tone17_mask;
    U ext_reserved;
    int16_t cmat[3][9];
    int16_t cmat_pad;
    unsigned char tone17[2][TONE17_BYTES];
    unsigned char pad[276];
};

struct lv_ref_file {
    U magic, version, bytes, lut_status;
    U lut_flags, lut_hash, seen_commits, applied_frames;
    U ref_captured, last_mipu_id, gamma_slots_seen, tone_slots_seen;
    U hue_seen, desc_seen_lo, desc_seen_hi, hash;
    unsigned char stock_gamma[GAMMA_BYTES];
    unsigned char stock_tone[TONE_BYTES];
    unsigned char stock_hue[HUE_BYTES];
    /* LVR2 extension block (3068 B total, previously pad[3068]) */
    U cmat_seen;
    U tone17_seen;
    U t88_seen;
    U cmat_applied;
    unsigned char stock_cmat[CMAT_BLOCK_BYTES];
    unsigned char stock_tone17[2][TONE17_BYTES];
    unsigned char stock_t88[T88_BYTES];
    unsigned char pad[2224];
};

struct lv_box {
    /* First 13 words (offsets 0..51) MUST remain unchanged for m11_sel.c */
    U lut_status, lut_flags, lut_hash;
    U seen_commits, applied_frames, ref_captured, last_mipu_id;
    U gamma_slots_seen, tone_slots_seen, hue_seen;
    U locked, logged, writer;
    unsigned char stock_gamma[GAMMA_BYTES];
    unsigned char stock_tone[TONE_BYTES];
    unsigned char stock_hue[HUE_BYTES];
    /* LVR2 runtime state & read-only captures */
    U desc_seen_lo, desc_seen_hi;
    U cmat_seen, tone17_seen, t88_seen, cmat_applied;
    unsigned char stock_cmat[CMAT_BLOCK_BYTES];
    unsigned char stock_tone17[2][TONE17_BYTES];
    unsigned char stock_t88[T88_BYTES];
    unsigned char cmat_stage[CMAT_BLOCK_BYTES];
    _Alignas(512) union {
        struct lv_lut_file f;
        unsigned char raw[LVLUT_BYTES + 512];
    } lut;
    _Alignas(512) struct lv_ref_file ref_wire, readback;
    _Alignas(512) char text[512];
};

_Static_assert(sizeof(struct lv_lut_file) == LVLUT_BYTES, "lv_lut_file size");
_Static_assert(sizeof(struct lv_ref_file) == LVREF_BYTES, "lv_ref_file size");
_Static_assert(offsetof(struct lv_box, lut_status) == 0u &&
               offsetof(struct lv_box, writer) == 48u, "m11_sel ABI offsets");
_Static_assert(offsetof(struct lv_box, lut) == 2048u &&
               offsetof(struct lv_box, ref_wire) == 7680u &&
               offsetof(struct lv_box, readback) == 11776u &&
               offsetof(struct lv_box, text) == 15872u &&
               sizeof(struct lv_box) == 16384u, "lv_box offsets");

static void copy_bytes(unsigned char *dst, U src_addr, U n) {
    for (U i = 0; i < n; i++) dst[i] = BYTE(src_addr + i);
}

static void apply_cmat_slot(unsigned char *stage, U off, const int16_t *mat, int compose, U shift, int32_t lim) {
    unsigned char *dst = stage + off;
    if (!compose) {
        for (U i = 0; i < 9u; i++) {
            write_s16_le(dst + i * 2u, (int16_t)clamp_s((int32_t)mat[i], -lim, lim));
        }
        return;
    }
    int32_t s[9];
    for (U i = 0; i < 9u; i++) s[i] = (int32_t)read_s16_le(dst + i * 2u);
    int32_t half = shift ? (1 << (shift - 1u)) : 0;
    for (U r = 0; r < 3u; r++) {
        for (U c = 0; c < 3u; c++) {
            int32_t acc = (int32_t)mat[r * 3u + 0u] * s[0u + c] +
                          (int32_t)mat[r * 3u + 1u] * s[3u + c] +
                          (int32_t)mat[r * 3u + 2u] * s[6u + c];
            int32_t val = (acc + half) >> shift;
            write_s16_le(dst + (r * 3u + c) * 2u, (int16_t)clamp_s(val, -lim, lim));
        }
    }
}

void lv_init(struct lv_box *x, U lut_path) {
    x->lut_hash = 0;
    x->lut_flags = 0;
    if (!lut_path) {
        x->lut_status = LV_MISSING;
        return;
    }
    U obj[16], fd = open_file(lut_path, 0, obj);
    if (fd == UNKNOWN) {
        x->lut_status = LV_MISSING;
        return;
    }
    ((void(*)(U, U))0x1002c20c)(PTR(x->lut.raw), LVLUT_BYTES + 512u);
    U cur = PTR(x->lut.raw), rem = LVLUT_BYTES + 1u, status = LV_READY;
    while (rem) {
        U got = 0;
        U rc = FN4(0x10337224)(PTR(obj), cur, rem, PTR(&got));
        if (rc != OK || got > rem) {
            status = LV_IO_ERR;
            break;
        }
        if (got == 0) {
            if (rem != 1u) status = LV_BAD_SIZE;
            break;
        }
        cur += got;
        rem -= got;
        if (rem == 0) {
            status = LV_BAD_SIZE;
            break;
        }
    }
    if (!close_file(fd)) status = LV_IO_ERR;
    if (status == LV_READY) {
        ((void(*)(U, U))0x1002c20c)(PTR(x->lut.raw), LVLUT_BYTES + 512u);
        dsb();
        const struct lv_lut_file *lf = &x->lut.f;
        const U *words = (const U *)lf;
        U h = checksum(words, 15) ^ checksum(words + 16, LVLUT_BYTES / 4u - 16u);
        int hdr_ok = ((lf->magic == LVLUT_MAGIC && lf->version == 1u) ||
                      (lf->magic == LVLUT2_MAGIC && lf->version == 2u));
        if (!hdr_ok || lf->bytes != LVLUT_BYTES || lf->hash != h) {
            status = LV_BAD_MAGIC;
        } else {
            x->lut_flags = lf->flags;
            x->lut_hash = lf->hash;
        }
    }
    x->lut_status = status;
}

void lv_hook(struct lv_box *x, U mipu_id, U mipu_desc) {
    if (!mipu_desc) return;
    if (!enter(&x->writer)) return;
    x->seen_commits++;
    x->last_mipu_id = mipu_id;

    /* Record which mipu_desc slots are populated on hardware (0x00..0xCC). */
    U lo = 0, hi = 0;
    for (U idx = 0; idx < 32u; idx++) {
        if (RD(mipu_desc + idx * 4u)) lo |= (1u << idx);
    }
    for (U idx = 0; idx < 20u; idx++) {
        if (RD(mipu_desc + (32u + idx) * 4u)) hi |= (1u << idx);
    }
    x->desc_seen_lo |= lo;
    x->desc_seen_hi |= hi;

    U cmat_ptr = RD(mipu_desc + 0x54u);
    U gamma_ptrs = RD(mipu_desc + 0x5cu);
    U tone_ptrs = RD(mipu_desc + 0x78u);
    U t88_ptr = RD(mipu_desc + 0x88u);
    U hue_ptr = RD(mipu_desc + 0xa8u);
    U tone17_ptrs = RD(mipu_desc + 0xc0u);

    if (cmat_ptr) {
        x->cmat_seen++;
        if (!(x->ref_captured & 8u)) {
            copy_bytes(x->stock_cmat, cmat_ptr, CMAT_BLOCK_BYTES);
            x->ref_captured |= 8u;
        }
    }

    if (gamma_ptrs) {
        U mask = 0;
        for (U i = 0; i < 6u; i++) {
            U ptr = RD(gamma_ptrs + i * 4u);
            if (ptr) {
                mask |= (1u << i);
                if (!(x->ref_captured & 1u)) {
                    copy_bytes(x->stock_gamma, ptr, GAMMA_BYTES);
                    x->ref_captured |= 1u;
                }
            }
        }
        x->gamma_slots_seen |= mask;
    }

    if (tone_ptrs) {
        U mask = 0;
        for (U i = 0; i < 4u; i++) {
            U ptr = RD(tone_ptrs + i * 4u);
            if (ptr) {
                mask |= (1u << i);
                if (!(x->ref_captured & 2u)) {
                    copy_bytes(x->stock_tone, ptr, TONE_BYTES);
                    x->ref_captured |= 2u;
                }
            }
        }
        x->tone_slots_seen |= mask;
    }

    if (t88_ptr) {
        U ptr = RD(t88_ptr);
        if (ptr) {
            x->t88_seen++;
            if (!(x->ref_captured & 32u)) {
                copy_bytes(x->stock_t88, ptr, T88_BYTES);
                x->ref_captured |= 32u;
            }
        }
    }

    if (hue_ptr) {
        U ptr = RD(hue_ptr);
        if (ptr) {
            x->hue_seen = 1u;
            if (!(x->ref_captured & 4u)) {
                copy_bytes(x->stock_hue, ptr, HUE_BYTES);
                x->ref_captured |= 4u;
            }
        }
    }

    if (tone17_ptrs) {
        U mask = 0;
        for (U i = 0; i < 2u; i++) {
            U ptr = RD(tone17_ptrs + i * 4u);
            if (ptr) {
                mask |= (1u << i);
                if (!(x->ref_captured & 16u)) {
                    copy_bytes(x->stock_tone17[i], ptr, TONE17_BYTES);
                }
            }
        }
        if (mask) {
            x->tone17_seen |= mask;
            if (!(x->ref_captured & 16u)) x->ref_captured |= 16u;
        }
    }

    if (x->lut_status == LV_READY) {
        const struct lv_lut_file *lf = &x->lut.f;
        U applied = 0;
        if ((lf->flags & 1u) && gamma_ptrs) {
            for (U i = 0; i < 6u; i++) {
                if ((lf->gamma_mask & (1u << i)) && RD(gamma_ptrs + i * 4u)) {
                    *(volatile U *)(uintptr_t)(gamma_ptrs + i * 4u) = PTR(lf->gamma[i]);
                    applied = 1u;
                }
            }
        }
        if ((lf->flags & 2u) && tone_ptrs) {
            for (U i = 0; i < 4u; i++) {
                if ((lf->tone_mask & (1u << i)) && RD(tone_ptrs + i * 4u)) {
                    *(volatile U *)(uintptr_t)(tone_ptrs + i * 4u) = PTR(lf->tone[i]);
                    applied = 1u;
                }
            }
        }
        if ((lf->flags & 4u) && hue_ptr && (lf->hue_mask & 1u) && RD(hue_ptr)) {
            *(volatile U *)(uintptr_t)hue_ptr = PTR(lf->hue);
            applied = 1u;
        }
        if (lf->magic == LVLUT2_MAGIC) {
            if ((lf->flags & 16u) && tone17_ptrs) {
                for (U i = 0; i < 2u; i++) {
                    if ((lf->tone17_mask & (1u << i)) && RD(tone17_ptrs + i * 4u)) {
                        *(volatile U *)(uintptr_t)(tone17_ptrs + i * 4u) = PTR(lf->tone17[i]);
                        applied = 1u;
                    }
                }
            }
            if ((lf->flags & 8u) && cmat_ptr && (lf->cmat_flags & 7u)) {
                copy_bytes(x->cmat_stage, cmat_ptr, CMAT_BLOCK_BYTES);
                int compose = (lf->cmat_flags & 8u) != 0u;
                U shift = lf->cmat_shift <= 16u ? lf->cmat_shift : 10u;
                if (lf->cmat_flags & 1u) apply_cmat_slot(x->cmat_stage, 0x00u, lf->cmat[0], compose, shift, 4095);
                if (lf->cmat_flags & 2u) apply_cmat_slot(x->cmat_stage, 0x14u, lf->cmat[1], compose, shift, 2047);
                if (lf->cmat_flags & 4u) apply_cmat_slot(x->cmat_stage, 0x88u, lf->cmat[2], compose, shift, 4095);
                *(volatile U *)(uintptr_t)(mipu_desc + 0x54u) = PTR(x->cmat_stage);
                x->cmat_applied++;
                applied = 1u;
            }
        }
        if (applied) {
            dsb();
            x->applied_frames++;
        }
    }
    barrier();
    x->writer = 0;
}

static int binary_ref(struct lv_box *x, U path) {
    U obj[16], fd = open_file(path, 0x301, obj);
    if (fd == UNKNOWN) return 0;
    int ok = write_file(fd, PTR(&x->ref_wire), sizeof x->ref_wire, sizeof x->ref_wire);
    if (!close_file(fd) || !ok) return 0;
    fd = open_file(path, 0, obj);
    if (fd == UNKNOWN) return 0;
    U dst = PTR(&x->readback);
    ((void(*)(U, U))0x1002c20c)(dst, sizeof x->ref_wire);
    ok = read_file(PTR(obj), dst, sizeof x->ref_wire, sizeof x->ref_wire);
    if (!close_file(fd) || !ok) return 0;
    for (U i = 0; i < sizeof x->ref_wire; i += 4u)
        if (RD(dst + i) != RD(PTR(&x->ref_wire) + i)) return 0;
    return 1;
}

static U format_lv_log(struct lv_box *x) {
    char *p = x->text;
    *p++ = 'L'; *p++ = 'V'; *p++ = '1';
    for (U i = 3; i < 16; i++) {
        U v = ((const U *)&x->ref_wire)[i];
        *p++ = ' ';
        for (int sh = 28; sh >= 0; sh -= 4) {
            U d = (v >> sh) & 15u;
            *p++ = (char)(d < 10u ? '0' + d : 'A' + d - 10u);
        }
    }
    *p++ = '\r'; *p++ = '\n';
    return PTR(p) - PTR(x->text);
}

static int summary_lv(struct lv_box *x, U path) {
    U obj[16], fd = open_file(path, 2, obj);
    if (fd == UNKNOWN) return 0;
    U buf = PTR(&x->readback);
    int ok = read_file(PTR(obj), buf, 7, 6) && RD(buf) == 0x31303d53 && HALF(buf + 4) == 0x0a0d;
    if (ok) ok = write_file(fd, PTR(x->text), format_lv_log(x), sizeof x->text);
    return close_file(fd) && ok;
}

U lv_export(struct lv_box *x, U ref_path, U log_path) {
    U er = 0x4c560000u | ((x->lut_status & 15u) << 12) | (x->applied_frames & 255u);
    if (!enter(&x->locked)) return er | 0x400u;
    if (!enter(&x->writer)) { barrier(); x->locked = 0; return er | 0x400u; }

    struct lv_ref_file *w = &x->ref_wire;
    for (U k = 0; k < sizeof *w / 4u; k++) ((U *)w)[k] = 0;
    w->magic = LVREF2_MAGIC;
    w->version = 2u;
    w->bytes = sizeof *w;
    w->lut_status = x->lut_status;
    w->lut_flags = x->lut_flags;
    w->lut_hash = x->lut_hash;
    w->seen_commits = x->seen_commits;
    w->applied_frames = x->applied_frames;
    w->ref_captured = x->ref_captured;
    w->last_mipu_id = x->last_mipu_id;
    w->gamma_slots_seen = x->gamma_slots_seen;
    w->tone_slots_seen = x->tone_slots_seen;
    w->hue_seen = x->hue_seen;
    w->desc_seen_lo = x->desc_seen_lo;
    w->desc_seen_hi = x->desc_seen_hi;
    for (U i = 0; i < GAMMA_BYTES; i++) w->stock_gamma[i] = x->stock_gamma[i];
    for (U i = 0; i < TONE_BYTES; i++) w->stock_tone[i] = x->stock_tone[i];
    for (U i = 0; i < HUE_BYTES; i++) w->stock_hue[i] = x->stock_hue[i];
    w->cmat_seen = x->cmat_seen;
    w->tone17_seen = x->tone17_seen;
    w->t88_seen = x->t88_seen;
    w->cmat_applied = x->cmat_applied;
    for (U i = 0; i < CMAT_BLOCK_BYTES; i++) w->stock_cmat[i] = x->stock_cmat[i];
    for (U j = 0; j < 2u; j++)
        for (U i = 0; i < TONE17_BYTES; i++) w->stock_tone17[j][i] = x->stock_tone17[j][i];
    for (U i = 0; i < T88_BYTES; i++) w->stock_t88[i] = x->stock_t88[i];
    w->hash = checksum((const U *)w, 15) ^ checksum((const U *)w + 16, sizeof *w / 4u - 16u);
    barrier();
    x->writer = 0;

    if (!BYTE(0xc180ffe4)) { er |= 0x300u; goto done; }
    if (!binary_ref(x, ref_path)) er |= 0x100u;
    if (log_path && !x->logged) {
        if (summary_lv(x, log_path)) x->logged = 1;
        else er |= 0x200u;
    }
done:
    barrier();
    x->locked = 0;
    return er;
}
