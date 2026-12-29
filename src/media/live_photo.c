// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Wonder Lantern Z30 contributors
// https://github.com/WonderLantern/wonder-lantern-z30
// Nikon Z fc C 1.81 Live Photo. The session order, encoder pacing, exit guards and
// file layout follow wonder-lantern-z30 (MIT) and wonder-lantern-z5 (C140, MIT,
// Copyright (c) 2026 Z5 Extensions contributors, licenses/Z5-Extensions-MIT.txt),
// relocated to Z fc C 1.81 verified addresses and dynamic Profile 3 Pool 16 ID34.
//
// Half-press in photo mode -> memory profile 3 (movie layout) without leaving photo
// mode -> 1080p source frames feed the hardware H.264 encoder into ID2E. Full press
// -> stop feeding at once; stock shot runs untouched. Encoder is stopped and closed
// only after stop confirmation, profile 3 is left, and LVP_nnnn.JPG = JPEG + XMP +
// MP4 + Samsung MotionPhoto_Data/SEFT trailer.
#include "live_photo.h"

static void lp_sleep(u32 ms) { LP_FW(LP_FN_SLEEP, void, u32)(ms); }
static u32 lp_attr(u32 key) { return LP_FW(LP_FN_ATTR, u32, u32)(key); }
static u32 lp_keys(void) {
    return LP_WORD(LP_FW(LP_FN_KEYS_PTR, u32, void)() + 4u) & (LP_HALF | LP_FULL);
}
static void lp_zero(void *p, u32 n) { LP_FW(LP_FN_ZERO, void, void *, u32)(p, n); }
static void lp_copy(void *d, const void *s, u32 n) {
    if (n) LP_ARM(LP_FN_COPY_ARM, void, void *, const void *, u32)(d, s, n);
}
static void lp_clean(const void *p, u32 n) { LP_ARM(LP_FN_CLEAN_ARM, void, const void *, u32)(p, n); }
static void lp_invalidate(const void *p, u32 n) { LP_ARM(LP_FN_INVAL_ARM, void, const void *, u32)(p, n); }
static u32 lp_heap(u32 n) { return LP_FW(LP_FN_HEAP, u32, u32, u32)(n, 0); }
static void lp_release(u32 p) { if (p) LP_FW(LP_FN_RELEASE, void, u32)(p); }
static u32 lp_dma(u32 d, u32 s, u32 n) { return LP_FW(LP_FN_DMA, u32, u32, u32, u32)(d, s, n); }
static u32 lp_file_open(const char *path, u32 flags) {
    return LP_FW(LP_FN_FILE_OPEN, u32, const char *, u32, u32)(path, flags, 0x20u);
}
static u32 lp_file_close(u32 fd) { return LP_FW(LP_FN_FILE_CLOSE, u32, u32)(fd); }
static int lp_ram(u32 p) { return p >= 0xc0000000u && p < 0xe0000000u && !(p & 3u); }
/* Validate both ends before forming DMA addresses. No wrapping pools. */
static int lp_range(u32 base, u32 size, u32 p, u32 bytes) {
    return base && size <= ~base && bytes && bytes <= size &&
           p >= base && p - base <= size - bytes;
}
_Static_assert(LP_STAGE + LP_STAGES * LP_STAGE_STRIDE <= LP_ID34_BYTES, "stage capacity");
static int lp_id34_valid(u32 base) {
    return !(base & 255u) && base >= LP_POOL16_LO &&
           base <= LP_POOL16_HI - LP_ID34_BYTES;
}
static u32 lp_div(u32 a, u32 b) {
    u32 q = 0, bit = 1;
    if (!b) return 0;
    while (b < a && !(b & 0x80000000u)) { b <<= 1; bit <<= 1; }
    for (; bit; bit >>= 1, b >>= 1) if (a >= b) { a -= b; q |= bit; }
    return q;
}
static int lp_pre_active(struct live *s) {
    u32 ptr = LP_LOAD(s->pre_mode_ptr);
    return ptr && lp_ram(ptr) && LP_WORD(ptr) != 0u;
}

static void lp_trace(struct live *s, u32 type, u32 a, u32 b, u32 c, u32 d, u32 e) {
    u32 n = __atomic_fetch_add(&s->trace_head[1], 1u, __ATOMIC_ACQ_REL);
    u32 *x = s->trace + (n & (LP_TRACE_ENTRIES - 1u)) * 8u;
    LP_STORE(x[0], 0u);
    x[1] = type; x[2] = LP_NOW; x[3] = a; x[4] = b; x[5] = c; x[6] = d; x[7] = e;
    LP_STORE(x[0], n + 1u);
}

// ---- Config persistence (A:\ZFC\LPV.BIN, 32 B wire format) ----

static int lp_config(struct live *s, int write) {
    u32 path = s->cfg_path;
    if (!path) return 0;
    u32 *p = s->cfg, actual = 0;
    u32 fd = lp_file_open((const char *)(uintptr_t)path, write ? 0x301u : 0u);
    if ((int)fd < 0) return 0;
    if (write) {
        p[0] = LP_MAGIC;
        p[1] = LP_LOAD(s->mode);
        for (u32 i = 2; i < 7; i++) p[i] = 0u;
        p[7] = ~(p[0] + p[1]);
        lp_clean(p, 64u);
    } else {
        lp_invalidate(p, 64u);
    }
    u32 rc = LP_FW(write ? LP_FN_FILE_WRITE : LP_FN_FILE_READ,
                   u32, u32, void *, u32, u32 *)(fd, p, write ? LP_CFG_BYTES : 64u, &actual);
    if (!write) lp_invalidate(p, 64u);
    u32 crc = lp_file_close(fd);
    if (crc || rc || actual != LP_CFG_BYTES) return 0;
    if (p[0] != LP_MAGIC || p[1] > LP_LIVE || p[7] != ~(p[0] + p[1])) return 0;
    for (u32 i = 2; i < 7; i++) if (p[i]) return 0;
    if (!write) LP_STORE(s->mode, p[1]);
    return 1;
}

// ---- Hook handlers: return at once unless armed by an active session. ----

// 0x100edc2c(kind, descriptors, count, out): 1080p source write queue.
void lp_frames(struct live *s, u32 kind, u32 list, int count) {
    if (kind != 3u || !LP_LOAD(s->armed) || count <= 0 || !lp_ram(list)) return;
    u32 lo = s->id1d ? s->id1d : LP_POOL_BASE(0x1du), now[4];
    struct lp_shape is[4];
    now[0] = now[1] = now[2] = now[3] = 0u;
    if (count > 4) count = 4;
    for (int i = 0; i < count; i++) {
        u32 d = list + (u32)i * 0x68u, a = LP_WORD(d + 0x2cu);
        if (!lp_range(lo, LP_ID1D_BYTES, a, LP_ID1D_STRIDE)) continue;
        now[i] = a;
        is[i].size = ((u32)LP_SHORT(d + 0x24u) << 16) | LP_SHORT(d + 0x22u);
        is[i].pitch = LP_SHORT(d + 0x1au);
        is[i].uv = LP_WORD(d + 0x30u) - a;
    }
    for (u32 i = 0; i < 4; i++) {
        u32 a = s->prev[i], seen = !a;
        for (u32 j = 0; j < i; j++) seen |= a == s->prev[j];
        for (u32 j = 0; j < 4; j++) seen |= a == now[j];
        if (seen) continue;
        u32 n = s->wr;
        s->ring[n & 15u] = a;
        s->pub[n & 15u] = LP_NOW;
        s->shape[n & 15u] = s->was[i];
        LP_STORE(s->wr, n + 1u);
    }
    for (u32 i = 0; i < 4; i++) {
        s->prev[i] = now[i];
        if (now[i]) s->was[i] = is[i];
    }
    s->calls++;
}

// Photo file completion hook (0x100a6f10): first JPEG after full press owns this clip.
void lp_photo(struct live *s, u32 request) {
    if (!LP_LOAD(s->watch) || !lp_ram(request)) return;
    u32 id = LP_WORD(request + 0xb0u);
    if (id & 15u) LP_STORE(s->other_id, id);
    else if (!LP_LOAD(s->photo_id)) LP_STORE(s->photo_id, id);
}

// H.264 encoder callback (codec task): record AUs, acks, stop confirm, and errors.
void lp_encoder(struct live *s, u32 event, u32 arg) {
    if (event == 0x420b0002u) {
        __atomic_fetch_add(&s->returned, 1u, __ATOMIC_ACQ_REL);
    } else if (event == 0x420b0003u && lp_ram(arg)) {
        u32 n = LP_WORD(arg + 0x3c8u), at = s->au_count, head = s->ack_head;
        if (n > 60u) { n = 0u; LP_STORE(s->error, 1u); }
        for (u32 i = 0; i < n; i++) {
            u32 p = arg + 8u + i * 16u;
            s->au[(at + i) & (LP_AUS - 1u)].addr = LP_WORD(p);
            // Split access unit indicates ring wrap: clip cannot use it.
            s->au[(at + i) & (LP_AUS - 1u)].bytes = LP_WORD(p + 12u) ? 0u : LP_WORD(p + 4u);
        }
        if (!at && n) s->head = s->au[0];
        LP_STORE(s->au_count, at + n);
        if (head - LP_LOAD(s->ack_tail) < 16u) {
            s->acks[head & 15u] = LP_WORD(arg + 4u);
            LP_STORE(s->ack_head, head + 1u);
        } else {
            LP_STORE(s->error, 2u);
        }
        s->batches++;
        lp_trace(s, LP_T_EVENT, 3u, n, s->fed, s->returned, LP_BYTE(LP_ENC));
    } else if (event == 0x420b0001u) {
        lp_trace(s, LP_T_EVENT, 1u, s->au_count, s->fed, s->returned, LP_BYTE(LP_ENC));
        LP_STORE(s->stopped, 1u);
    } else if (event == 0x420b0081u || event == 0x420b0082u) {
        LP_STORE(s->error, event);
    }
}

// ---- Memory profile switching (runs strictly inside CaptureService task) ----

static int lp_left(void) {
    return LP_PROFILE == 2u && !LP_POOL_BASE(0x2eu) && !LP_POOL_BASE(0x34u) && !LP_P3_HANDLE;
}

static u32 lp_enter(void) {
    if (LP_PROFILE != 2u || LP_KEEP_P3 || LP_PHASE != 9u) return LP_P3_REFUSED;
    u32 req[8];
    for (u32 i = 0; i < 8; i++) ((volatile u32 *)req)[i] = 0u;
    LP_FW(LP_FN_P3_INIT_REQ, void, u32, u32, u32 *)(3u, 0u, req);
    if (!LP_FW(LP_FN_P3_CHECK, u32, u32 *)(req)) return LP_P3_REFUSED;
    u32 ok = LP_FW(LP_FN_P3_COMMIT, u32, u32 *)(req);
    if (!ok || LP_PROFILE != 3u || !LP_POOL_BASE(0x1du) || !LP_POOL_BASE(0x2eu) ||
        !LP_POOL_BASE(0x34u) || !LP_P3_HANDLE)
        return LP_P3_PARTIAL;
    LP_KEEP_P3 = 3u;
    return LP_P3_OK;
}

static u32 lp_leave(void) {
    if (LP_PROFILE == 2u) {
        LP_KEEP_P3 = 0u;
        return lp_left() ? LP_P3_OK : LP_P3_RETRY;
    }
    if (LP_PROFILE != 3u) {
        LP_KEEP_P3 = 0u;
        return LP_P3_MOVIE;
    }
    if (lp_attr(0x188cu)) return LP_P3_MOVIE;
    if (LP_PHASE != 9u) return LP_P3_RETRY;
    LP_FW(LP_FN_P3_LEAVE, void, void)();
    if (LP_PROFILE != 2u) return LP_P3_RETRY;
    LP_KEEP_P3 = 0u;
    return lp_left() ? LP_P3_OK : LP_P3_RETRY;
}

void lp_closure(u32 *slot) {
    struct live *s = (struct live *)(uintptr_t)slot[4];
    LP_STORE(s->p3_running, 1u);
    LP_FENCE();
    if (LP_LOAD(s->gen) == slot[3]) {
        s->p3_rc = slot[2] ? lp_leave() : lp_enter();
        LP_STORE(s->p3_done, slot[3]);
    }
    LP_FENCE();
    LP_STORE(s->p3_running, 0u);
}

static u32 lp_profile(struct live *s, u32 out) {
    u32 item[23], gen = s->gen + 1u, rc = LP_P3_TIMEOUT;
    lp_zero(item, sizeof(item));
    item[0] = (u32)(uintptr_t)lp_closure | 1u;
    item[2] = out;
    item[3] = gen;
    item[4] = (u32)(uintptr_t)s;
    LP_STORE(s->gen, gen);
    if (!LP_FW(LP_FN_CAPSVC_PUSH, u32, u32, u32 *, u32)(LP_CAPSVC_QUEUE, item, sizeof(item))) {
        rc = LP_P3_QUEUE;
    } else {
        LP_FW(LP_FN_EVENT_SET, void, u32, u32)(LP_CAPSVC_FLAG, 1u);
        for (u32 i = 0; i < 300u && LP_LOAD(s->p3_done) != gen; i++) lp_sleep(10u);
        if (LP_LOAD(s->p3_done) != gen) {
            LP_STORE(s->gen, gen + 1u);
            LP_FENCE();
            // A callback that already started still owns the transition.
            // The worker revisits it later, without issuing a second request.
            if (LP_LOAD(s->p3_running)) return LP_P3_TIMEOUT;
        }
        if (LP_LOAD(s->p3_done) == gen) rc = s->p3_rc;
    }
    lp_trace(s, LP_T_P3, out, rc, LP_PROFILE | ((u32)LP_PHASE << 8) | ((u32)LP_KEEP_P3 << 16),
             LP_POOL_BASE(0x2eu), LP_POOL_BASE(0x34u));
    return rc;
}

static int lp_settle(void) {
    // Do not block the worker indefinitely during a long exposure.
    u32 quiet = 0u;
    for (u32 i = 0; i < 150u && quiet < 30u && LP_PROFILE == 3u; i++) {
        lp_sleep(10u);
        quiet = (LP_PHASE == 9u) ? quiet + 1u : 0u;
    }
    return quiet == 30u || LP_PROFILE != 3u;
}

static int lp_try_leave(struct live *s) {
    if (LP_LOAD(s->p3_running)) return 0;
    u32 rc = lp_profile(s, 1u);
    if (rc != LP_P3_OK && rc != LP_P3_MOVIE) return 0;
    LP_STORE(s->owned, 0u);
    s->retries = 0u;
    return 1;
}

static void lp_leave_profile(struct live *s) {
    LP_STORE(s->step, LP_LEAVING);
    for (u32 i = 0; i < 10u && lp_settle(); i++) {
        if (lp_try_leave(s)) return;
        if (LP_LOAD(s->p3_running)) break;
        lp_sleep(300u);
    }
    s->retry_at = s->deferred_at = LP_NOW;
    lp_trace(s, LP_T_FAULT, 2u, LP_PROFILE, LP_PHASE, 0u, 0u);
}

// ---- Hardware H.264 encoder ----

static void lp_drain(struct live *s) {
    while (s->ack_tail != LP_LOAD(s->ack_head)) {
        u32 value = s->acks[s->ack_tail & 15u];
        LP_STORE(s->ack_tail, s->ack_tail + 1u);
        if (value) LP_FW(LP_FN_ENC_ACK, void, u32)(value);
    }
}

static void lp_kick(struct live *s, u32 gap) {
    if (LP_NOW - s->kick_at < gap) return;
    s->kick_at = LP_NOW;
    s->kicks += LP_FW(LP_FN_ENC_KICK, u32, void)();
    lp_drain(s);
}

static int lp_feed(struct live *s, u32 from, u32 uv, u32 index, u32 when) {
    u32 to = s->id34 + LP_STAGE + s->stage * LP_STAGE_STRIDE, f[5];
    u32 y = s->frame.pitch * (s->frame.size >> 16);
    /* Padding repeats the last staged frame, or ID1D slot zero. */
    if ((from != s->last || !s->last) &&
        !lp_range(s->id1d, LP_ID1D_BYTES, from, LP_ID1D_STRIDE)) return 0;
    if (s->stage >= LP_STAGES || uv > LP_ID1D_STRIDE - y / 2u) return 0;
    if (lp_dma(to, from, y) || lp_dma(to + LP_STAGE_UV, from + uv, y / 2u)) {
        s->copy_errors++;
        return 0;
    }
    f[0] = s->frame.size;
    f[1] = to;
    f[2] = s->frame.pitch;
    f[3] = to + LP_STAGE_UV;
    f[4] = s->frame.pitch;
    if (!LP_FW(LP_FN_ENC_SUBMIT, u32, u32 *)(f)) return 0;
    s->src[s->fed & (LP_AUS - 1u)].addr = index;
    s->src[s->fed & (LP_AUS - 1u)].bytes = when;
    s->stage = (s->stage == LP_STAGES - 1u) ? 0u : s->stage + 1u;
    s->last = to;
    s->fed++;
    return 1;
}

static int lp_next(struct live *s, u32 *addr, u32 *index, u32 *when) {
    u32 wr = LP_LOAD(s->wr), n = wr - s->rd;
    if (!n) return 0;
    u32 age = LP_NOW - s->pub[(wr - 1u) & 15u];
    if (n < 3u && !(n == 2u && age >= 9u) && age < 42u) return 0;
    if (n > 2u) s->rd = wr - 2u;
    *index = s->rd;
    *addr = s->ring[s->rd & 15u];
    *when = s->pub[s->rd & 15u];
    struct lp_shape *q = &s->shape[s->rd & 15u];
    s->rd++;
    return lp_range(s->id1d, LP_ID1D_BYTES, *addr, LP_ID1D_STRIDE) &&
           q->size == s->frame.size && q->pitch == s->frame.pitch && q->uv == s->frame.uv;
}

static int lp_layout(struct live *s) {
    u32 t = LP_NOW;
    while (!LP_LOAD(s->wr) && LP_NOW - t < 600u && (lp_keys() & (LP_HALF | LP_FULL)) == LP_HALF && LP_PHASE == 9u)
        lp_sleep(5u);
    if (!LP_LOAD(s->wr)) return 0;
    struct lp_shape *f = &s->frame;
    *f = s->shape[(s->wr - 1u) & 15u];
    lp_trace(s, LP_T_SHAPE, f->size, f->pitch, f->uv, LP_NOW - t, 0u);
    u32 y = f->pitch * (f->size >> 16);
    return (f->size == LP_SQUARE || f->size == LP_STOCK) &&
           f->pitch >= (f->size & 0xffffu) && f->pitch <= 1920u && !(f->pitch & 63u) &&
           y <= f->uv && f->uv < LP_ID1D_STRIDE && f->uv + y / 2u <= LP_ID1D_STRIDE &&
           y <= LP_STAGE_UV && LP_STAGE_UV + y / 2u <= LP_STAGE_STRIDE;
}

static int lp_encoder_open(struct live *s) {
    u32 cfg[5], mem[8];
    LP_FW(LP_FN_CLK_ON, void, void)();
    LP_FW(LP_FN_ENC_CB, void, u32, u32)(s->callback, s->callback);
    cfg[0] = 0x00010201u;
    cfg[1] = LP_GOP;
    cfg[2] = s->rate * 1000000u;
    cfg[3] = s->rate * 800000u;
    cfg[4] = 0u;
    mem[0] = s->id2e;            mem[1] = LP_ID2E_BYTES;
    mem[2] = s->id34;            mem[3] = 0x2fd000u;
    mem[4] = s->id34 + 0x2fd000u; mem[5] = 0x5fa000u;
    mem[6] = s->id34 + 0x8f7000u; mem[7] = 0x8000u;
    LP_FW(LP_FN_ENC_OPEN, void, u32 *, u32 *)(cfg, mem);
    lp_sleep(60u);
    return LP_BYTE(LP_ENC) != 0u;
}

static void lp_fault(struct live *s, u32 what) {
    if (s->hold) return;
    LP_STORE(s->hold, 1u);
    lp_trace(s, LP_T_FAULT, what, LP_BYTE(LP_ENC), s->fed, s->returned, s->error);
}

// Never close below state 6 without a stop event. On a stalled codec
// retain both callbacks and the profile lease until a later worker tick.
static int lp_close_poll(struct live *s) {
    if (s->closing == 1u) {
        lp_drain(s);
        if (!LP_LOAD(s->stopped) && LP_BYTE(LP_ENC) < 6u) return 0;
        LP_FW(LP_FN_EVENT_SET, void, u32, u32)(LP_WORD(LP_ENC + 4u), 4u);
        s->closing = 2u;
    }
    if (!LP_FW(LP_FN_EVENT_WAIT, u32, u32, u32, u32 *, u32)(LP_ENC_ACK, 4u, 0u, 100u))
        return 0;
    LP_FW(LP_FN_EVENT_CLEAR, void, u32, u32)(LP_ENC_ACK, 4u);
    LP_FW(LP_FN_ENC_CB, void, u32, u32)(s->old_cb0, s->old_cb1);
    LP_FW(LP_FN_CLK_OFF, void, void)();
    s->closing = 0u;
    LP_STORE(s->stopping, 0u);
    LP_STORE(s->hold, 0u);
    return 1;
}

static int lp_encoder_close(struct live *s, u32 old0, u32 old1) {
    u32 t = LP_NOW;
    lp_trace(s, LP_T_EVENT, 0u, s->au_count, s->fed, LP_LOAD(s->returned), LP_BYTE(LP_ENC));
    s->old_cb0 = old0;
    s->old_cb1 = old1;
    s->closing = 1u;
    LP_STORE(s->stopping, 1u);
    LP_FW(LP_FN_ENC_STOP, void, void)();
    while (!lp_close_poll(s)) {
        u32 elapsed = LP_NOW - t;
        if (elapsed > (s->closing == 1u ? 5000u : 3000u))
            lp_fault(s, s->closing == 1u ? 1u : 3u);
        if (elapsed >= 15000u) {
            s->retry_at = s->deferred_at = LP_NOW;
            return 0;
        }
        if (s->closing == 1u) lp_kick(s, 35u);
        lp_sleep(s->hold ? 50u : 5u);
    }
    lp_trace(s, LP_T_STOP, s->fed, s->real, s->au_count, (s->copy_errors << 16) | s->batches, LP_NOW - t);
    return 1;
}

static u32 lp_pick_rate(void) {
    for (u32 mib = 15u; mib >= 5u; mib--) {
        u32 p = lp_heap(mib << 20);
        if (!p) continue;
        lp_release(p);
        u32 rate = mib * 2u;
        return rate > 28u ? 28u : (rate < 12u ? 12u : rate);
    }
    return 0u;
}

static int lp_gather(struct live *s) {
    u32 end = s->au_count < s->real ? s->au_count : s->real, from = 0u;
    if (s->head.bytes < LP_HEAD || (s->head.addr & 63u) || !lp_range(s->id2e, LP_ID2E_BYTES, s->head.addr, LP_HEAD))
        return 0;
    if (end > LP_CLIP_FRAMES) from = lp_div(end - LP_CLIP_FRAMES, LP_GOP) * LP_GOP;
    for (; from + LP_MIN_FRAMES <= end; from += LP_GOP) {
        struct lp_part *a = &s->au[from & (LP_AUS - 1u)];
        struct lp_part *z = &s->au[(end - 1u) & (LP_AUS - 1u)];
        u32 lo = a->addr & ~63u, at = lo;
        for (u32 i = from; i < end; i++) {
            struct lp_part *p = &s->au[i & (LP_AUS - 1u)];
            if (p->addr < at || !lp_range(s->id2e, LP_ID2E_BYTES, p->addr, p->bytes))
                return 0;
            at = p->addr + p->bytes;
        }
        u32 span = (z->addr + z->bytes - lo + 63u) & ~63u;
        if (span > (24u << 20) || !lp_range(s->id2e, LP_ID2E_BYTES, lo, span)) return 0;
        u32 raw = lp_heap(span + LP_HEAD + 128u);
        if (!raw) continue;
        s->clip_raw = raw;
        s->clip = (raw + 63u) & ~63u;
        lp_invalidate((void *)(uintptr_t)s->clip, span + LP_HEAD);
        if (lp_dma(s->clip + span, s->head.addr, LP_HEAD)) {
            lp_release(raw);
            s->clip_raw = 0u;
            return 0;
        }
        for (u32 o = 0; o < span; o += 0x100000u) {
            u32 n = (span - o > 0x100000u) ? 0x100000u : (span - o);
            if (lp_dma(s->clip + o, lo + o, n)) {
                lp_release(raw);
                s->clip_raw = 0u;
                return 0;
            }
        }
        lp_invalidate((void *)(uintptr_t)s->clip, span + LP_HEAD);
        s->clip_head = s->clip + span;
        s->clip_lo = lo;
        s->clip_first = from;
        s->clip_count = end - from;
        lp_trace(s, LP_T_CLIP, from, end - from, span, s->rate, 0u);
        return 1;
    }
    return 0;
}

// ---- LVP_nnnn.JPG file writer (JPEG + Motion Photo XMP + MP4 + SEFT) ----

struct lp_out { u8 *b; u32 n, fd, ok; };
static void lp_flush(struct lp_out *o) {
    u32 done = 0u;
    if (!o->n || !o->ok) return;
    lp_clean(o->b, o->n);
    if (LP_FW(LP_FN_FILE_WRITE, u32, u32, void *, u32, u32 *)(o->fd, o->b, o->n, &done) || done != o->n)
        o->ok = 0u;
    o->n = 0u;
}
static void lp_put(struct lp_out *o, const void *p, u32 n) {
    const u8 *s = (const u8 *)p;
    while (n && o->ok) {
        u32 k = (LP_IO - o->n < n) ? (LP_IO - o->n) : n;
        lp_copy(o->b + o->n, s, k);
        o->n += k; s += k; n -= k;
        if (o->n == LP_IO) lp_flush(o);
    }
}
static void lp_be(u8 *p, u32 v, u32 n) { while (n--) { p[n] = (u8)v; v >>= 8; } }
static void lp_le(u8 *p, u32 v, u32 n) { for (u32 i = 0; i < n; i++) { p[i] = (u8)v; v >>= 8; } }

struct lp_in { u8 *b; u32 fd, at, n; };
static u8 *lp_view(struct lp_in *f, u32 off, u32 want, u32 *have) {
    if (off < f->at || off + want > f->at + f->n) {
        u32 at = off & ~0x7fffu, got = 0u;
        f->at = at;
        f->n = 0u;
        if (LP_FW(LP_FN_FILE_SEEK, u32, u32, u32, u32, u32 *)(f->fd, at, 0u, &got)) {
            *have = 0u;
            return f->b;
        }
        got = 0u;
        lp_invalidate(f->b, LP_IO);
        u32 err = LP_FW(LP_FN_FILE_READ, u32, u32, void *, u32, u32 *)(f->fd, f->b, LP_IO, &got);
        lp_invalidate(f->b, LP_IO);
        f->n = !err && got <= LP_IO ? got : 0u;
    }
    *have = (off < f->at + f->n) ? (f->at + f->n - off) : 0u;
    return f->b + (off - f->at);
}

static u32 lp_get(const u8 *p, u32 n, u32 big) {
    u32 v = 0u;
    for (u32 i = 0; i < n; i++) v |= (u32)p[i] << (big ? 8u * (n - 1u - i) : 8u * i);
    return v;
}

static u32 lp_exif(u8 *seg, u32 len) {
    u8 *t = seg + 10;
    if (len < 32u) return 1u;
    u32 n = len - 10u, big = (t[0] == 'M'), turn = 1u, ifd = lp_get(t + 4, 4u, big), sub = 0u;
    for (u32 pass = 0; pass < 2u; pass++) {
        if (ifd > n || n - ifd < 2u) break;
        u32 count = lp_get(t + ifd, 2u, big);
        for (u32 i = 0; i < count && i < 96u; i++) {
            u32 e = ifd + 2u + i * 12u;
            if (e + 12u > n) break;
            u32 tag = lp_get(t + e, 2u, big);
            if (!pass && tag == 0x112u) turn = lp_get(t + e + 8u, 2u, big);
            if (!pass && tag == 0x8769u) sub = lp_get(t + e + 8u, 4u, big);
            if (pass && tag == 0x9286u) {
                u32 size = lp_get(t + e + 4u, 4u, big), at = lp_get(t + e + 8u, 4u, big), blank = 1u;
                if (size < 21u || at > n || size > n - at) break;
                for (u32 k = 8u; k < size; k++) blank &= (!t[at + k] || t[at + k] == ' ');
                if (!blank) break;
                if (big) lp_be(t + e + 4u, 21u, 4u);
                else lp_le(t + e + 4u, 21u, 4u);
                lp_be(t + at, 0x41534349u, 4u);      // "ASCI"
                lp_be(t + at + 4u, 0x49000000u, 4u); // "I\0\0\0"
                lp_be(t + at + 8u, 0x6f706c75u, 4u); // "oplu"
                lp_be(t + at + 12u, 0x735f3833u, 4u);// "s_83"
                lp_be(t + at + 16u, 0x38383630u, 4u);// "8860"
                t[at + 20u] = '8';                   // "8"
            }
        }
        if (!sub) break;
        ifd = sub;
    }
    return turn;
}

struct lp_box { u8 *b; u32 n, cap; };
static void lp_w(struct lp_box *o, u32 v, u32 n) { if (o->n + n <= o->cap) lp_be(o->b + o->n, v, n); o->n += n; }
static void lp_w0(struct lp_box *o, u32 n) { while (n--) lp_w(o, 0u, 1u); }
static void lp_bytes(struct lp_box *o, const u8 *p, u32 n) { while (n--) lp_w(o, *p++, 1u); }
static u32 lp_open(struct lp_box *o, u32 tag) { u32 at = o->n; lp_w(o, 0u, 4u); lp_w(o, tag, 4u); return at; }
static void lp_close(struct lp_box *o, u32 at) { if (o->n <= o->cap) lp_be(o->b + at, o->n - at, 4u); }
static void lp_matrix(struct lp_box *o, u32 turn) {
    u32 one = 0x10000u, minus = 0xffff0000u;
    lp_w(o, turn == 3u ? minus : ((turn == 6u || turn == 8u) ? 0u : one), 4u);
    lp_w(o, turn == 6u ? one : (turn == 8u ? minus : 0u), 4u);
    lp_w0(o, 4u);
    lp_w(o, turn == 6u ? minus : (turn == 8u ? one : 0u), 4u);
    lp_w(o, turn == 3u ? minus : ((turn == 6u || turn == 8u) ? 0u : one), 4u);
    lp_w0(o, 4u);
    lp_w0(o, 8u);
    lp_w(o, 0x40000000u, 4u);
}

struct lp_movie { struct lp_nal *nal, sps, pps; struct lp_sample *sample; u32 count, payload; };
static int lp_nal_next(const u8 *b, u32 n, u32 *next_at, struct lp_nal *unit) {
    u32 at = *next_at;
    while (at + 3u <= n && !(b[at] == 0u && b[at + 1u] == 0u && b[at + 2u] == 1u)) at++;
    if (at + 3u >= n) return 0;
    u32 from = at + 3u, to = from;
    while (to + 3u <= n && !(b[to] == 0u && b[to + 1u] == 0u && b[to + 2u] <= 1u)) to++;
    u32 end = (to + 3u <= n) ? to : n;
    *next_at = end;
    while (end > from && !b[end - 1u]) end--;
    unit->at = (u32)(uintptr_t)(b + from);
    unit->len = end - from;
    return 1;
}

static int lp_parse(struct live *s, struct lp_movie *m) {
    u32 used = 0u, at = 0u, skipped = 0u;
    struct lp_nal unit;
    while (lp_nal_next((const u8 *)(uintptr_t)s->clip_head, LP_HEAD, &at, &unit) && at < LP_HEAD) {
        u32 type = unit.len ? (*(const u8 *)(uintptr_t)unit.at & 31u) : 0u;
        if (type == 7u) m->sps = unit;
        else if (type == 8u) m->pps = unit;
    }
    for (u32 i = 0; i < s->clip_count; i++) {
        struct lp_part *p = &s->au[(s->clip_first + i) & (LP_AUS - 1u)];
        const u8 *b = (const u8 *)(uintptr_t)(s->clip + p->addr - s->clip_lo);
        struct lp_sample *q = &m->sample[i - skipped];
        q->first = used; q->count = 0u; q->bytes = 0u; q->idr = 0u;
        at = 0u;
        while (lp_nal_next(b, p->bytes, &at, &unit)) {
            u32 type = unit.len ? (*(const u8 *)(uintptr_t)unit.at & 31u) : 0u;
            if (type != 1u && type != 5u) continue;
            if (used == LP_NALS) return 0;
            m->nal[used++] = unit;
            q->count++;
            q->bytes += 4u + unit.len;
            q->idr |= (type == 5u);
        }
        if (!q->count) return 0;
        if (i == skipped && !q->idr) {
            /* LP_GOP estimates the copy window. Encoder IDRs need not be on
             * that exact cadence. Keep only a complete, decodable suffix of
             * the already validated clip, never a leading predicted frame. */
            if (s->clip_count - i <= LP_MIN_FRAMES) {
                lp_trace(s, LP_T_NO_IDR, s->clip_first, s->clip_count, i + 1u, LP_MIN_FRAMES, 0u);
                return 0;
            }
            used = 0u;
            skipped++;
            continue;
        }
        m->payload += q->bytes;
    }
    if (m->sps.len < 8u || m->sps.len > 64u || !m->pps.len || m->pps.len > 32u) return 0;
    if (skipped) {
        /* Use the same source indices for stts, the still timestamp and mdat. */
        s->clip_first += skipped;
        s->clip_count -= skipped;
        lp_trace(s, LP_T_CLIP, s->clip_first, s->clip_count, s->clip_head - s->clip, s->rate, skipped);
    }
    m->count = s->clip_count;
    return 1;
}

#define LP_TAG(a, b, c, d) (((u32)(a) << 24) | ((u32)(b) << 16) | ((u32)(c) << 8) | (u32)(d))

static u32 lp_length(struct live *s, u32 i, u32 base) {
    if (i + 1u >= s->clip_count) return base;
    u32 at = s->clip_first + i;
    u32 n = s->src[(at + 1u) & (LP_AUS - 1u)].addr - s->src[at & (LP_AUS - 1u)].addr;
    return ((n >= 1u && n <= 15u) ? n : 1u) * base;
}

static void lp_moov(struct live *s, struct lp_movie *m, struct lp_box *o, u32 turn) {
    struct lp_part *a = &s->src[s->clip_first & (LP_AUS - 1u)];
    struct lp_part *z = &s->src[(s->clip_first + m->count - 1u) & (LP_AUS - 1u)];
    u32 base = lp_div((z->bytes - a->bytes) * 30u, z->addr - a->addr), total = 0u;
    if (base < 480u || base > 1300u || (base > 980u && base < 1022u)) base = 1001u;
    for (u32 i = 0; i < m->count; i++) {
        s->key_us = lp_div(total * 100u, 3u);
        total += lp_length(s, i, base);
    }
    const u8 *sps = (const u8 *)(uintptr_t)m->sps.at;
    u32 mv = lp_open(o, LP_TAG('m', 'o', 'o', 'v')), t, tr, md, mi, st, sd, av;
    t = lp_open(o, LP_TAG('m', 'v', 'h', 'd'));
    lp_w0(o, 12u); lp_w(o, 30000u, 4u); lp_w(o, total, 4u); lp_w(o, 0x10000u, 4u); lp_w(o, 0x100u, 2u);
    lp_w0(o, 10u); lp_matrix(o, 1u); lp_w0(o, 24u); lp_w(o, 2u, 4u); lp_close(o, t);

    tr = lp_open(o, LP_TAG('t', 'r', 'a', 'k'));
    t = lp_open(o, LP_TAG('t', 'k', 'h', 'd'));
    lp_w(o, 7u, 4u); lp_w0(o, 8u); lp_w(o, 1u, 4u); lp_w0(o, 4u); lp_w(o, total, 4u); lp_w0(o, 16u);
    u32 wide = s->frame.size & 0xffffu, high = s->frame.size >> 16;
    lp_matrix(o, turn); lp_w(o, wide << 16, 4u); lp_w(o, high << 16, 4u); lp_close(o, t);

    md = lp_open(o, LP_TAG('m', 'd', 'i', 'a'));
    t = lp_open(o, LP_TAG('m', 'd', 'h', 'd'));
    lp_w0(o, 12u); lp_w(o, 30000u, 4u); lp_w(o, total, 4u); lp_w(o, 0x55c4u, 2u); lp_w0(o, 2u); lp_close(o, t);
    t = lp_open(o, LP_TAG('h', 'd', 'l', 'r'));
    lp_w0(o, 8u); lp_w(o, LP_TAG('v', 'i', 'd', 'e'), 4u); lp_w0(o, 13u); lp_close(o, t);

    mi = lp_open(o, LP_TAG('m', 'i', 'n', 'f'));
    t = lp_open(o, LP_TAG('v', 'm', 'h', 'd')); lp_w(o, 1u, 4u); lp_w0(o, 8u); lp_close(o, t);
    t = lp_open(o, LP_TAG('d', 'i', 'n', 'f'));
    av = lp_open(o, LP_TAG('d', 'r', 'e', 'f')); lp_w0(o, 4u); lp_w(o, 1u, 4u);
    sd = lp_open(o, LP_TAG('u', 'r', 'l', ' ')); lp_w(o, 1u, 4u);
    lp_close(o, sd); lp_close(o, av); lp_close(o, t);

    st = lp_open(o, LP_TAG('s', 't', 'b', 'l'));
    sd = lp_open(o, LP_TAG('s', 't', 's', 'd')); lp_w0(o, 4u); lp_w(o, 1u, 4u);
    av = lp_open(o, LP_TAG('a', 'v', 'c', '1'));
    lp_w0(o, 6u); lp_w(o, 1u, 2u); lp_w0(o, 16u); lp_w(o, wide, 2u); lp_w(o, high, 2u);
    lp_w(o, 0x480000u, 4u); lp_w(o, 0x480000u, 4u); lp_w0(o, 4u); lp_w(o, 1u, 2u);
    lp_w0(o, 32u); lp_w(o, 24u, 2u); lp_w(o, 0xffffu, 2u);
    t = lp_open(o, LP_TAG('a', 'v', 'c', 'C'));
    lp_w(o, 1u, 1u); lp_bytes(o, sps + 1, 3u); lp_w(o, 0xffe1u, 2u);
    lp_w(o, m->sps.len, 2u); lp_bytes(o, sps, m->sps.len);
    lp_w(o, 1u, 1u); lp_w(o, m->pps.len, 2u); lp_bytes(o, (const u8 *)(uintptr_t)m->pps.at, m->pps.len);
    if (sps[1] >= 100u) lp_w(o, 0xfdf8f800u, 4u);
    lp_close(o, t); lp_close(o, av); lp_close(o, sd);

    t = lp_open(o, LP_TAG('s', 't', 't', 's')); lp_w0(o, 4u); lp_w(o, m->count, 4u);
    for (u32 i = 0; i < m->count; i++) { lp_w(o, 1u, 4u); lp_w(o, lp_length(s, i, base), 4u); }
    lp_close(o, t);

    u32 idr = 0u;
    for (u32 i = 0; i < m->count; i++) idr += m->sample[i].idr;
    t = lp_open(o, LP_TAG('s', 't', 's', 's')); lp_w0(o, 4u); lp_w(o, idr, 4u);
    for (u32 i = 0; i < m->count; i++) if (m->sample[i].idr) lp_w(o, i + 1u, 4u);
    lp_close(o, t);

    t = lp_open(o, LP_TAG('s', 't', 's', 'c'));
    lp_w0(o, 4u); lp_w(o, 1u, 4u); lp_w(o, 1u, 4u); lp_w(o, m->count, 4u); lp_w(o, 1u, 4u);
    lp_close(o, t);
    t = lp_open(o, LP_TAG('s', 't', 's', 'z')); lp_w0(o, 8u); lp_w(o, m->count, 4u);
    for (u32 i = 0; i < m->count; i++) lp_w(o, m->sample[i].bytes, 4u);
    lp_close(o, t);
    t = lp_open(o, LP_TAG('s', 't', 'c', 'o')); lp_w0(o, 4u); lp_w(o, 1u, 4u); lp_w(o, 40u, 4u);
    lp_close(o, t);

    lp_close(o, st); lp_close(o, mi); lp_close(o, md); lp_close(o, tr); lp_close(o, mv);
}

static u32 lp_decimal(u8 *p, u32 v) {
    u8 d[10];
    u32 n = 0u;
    do { u32 q = lp_div(v, 10u); d[n++] = (u8)('0' + v - q * 10u); v = q; } while (v);
    for (u32 i = 0; i < n; i++) p[i] = d[n - 1u - i];
    return n;
}

static u32 lp_xmp(struct live *s, u8 *b, u32 mp4) {
    u32 n = 4u, value[4] = { s->key_us, s->key_us, mp4, mp4 + 32u };
    lp_be(b, 0xffe10000u, 4u);
    for (u32 i = 0; i < 5u; i++) {
        lp_copy(b + n, (void *)(uintptr_t)s->xmp[i].addr, s->xmp[i].bytes);
        n += s->xmp[i].bytes;
        if (i < 4u) n += lp_decimal(b + n, value[i]);
    }
    lp_be(b + 2, n - 2u, 2u);
    return n;
}

static int lp_photo_path(u32 id, char *path) {
    u32 file = LP_FW(LP_FN_DCF_FROM_ID, u32, u32)(id), at = 0u, name = 0u;
    if (!lp_ram(file)) return 0;
    const char *p = LP_FW(LP_FN_DCF_GET_PATH, const char *, u32)(file);
    if (p) {
        for (; at < 47u && p[at]; at++) {
            path[at] = p[at];
            if (p[at] == '\\') name = at + 1u;
        }
        path[at] = 0;
    }
    LP_FW(LP_FN_DCF_RELEASE, void, u32)(file);
    if (!name || at != name + 12u || path[name + 8u] != '.') return 0;
    for (u32 i = 4u; i < 8u; i++)
        if (path[name + i] < '0' || path[name + i] > '9') return 0;
    return (int)name;
}

u32 lp_merge(struct live *s, u32 id) {
    char path[48], name[48];
    u32 at = (u32)lp_photo_path(id, path), fd = ~0u, rc = LP_R_WRITE;
    if (!at) return LP_R_NO_JPEG;
    u32 raw = lp_heap(2u * LP_IO + 0x10000u + 64u);
    if (!raw) return LP_R_LOW_MEMORY;
    u8 *base = (u8 *)(uintptr_t)((raw + 63u) & ~63u), *work = base + 2u * LP_IO;
    struct lp_in f = { base, 0u, 0u, 0u };
    struct lp_out o = { base + LP_IO, 0u, 0u, 1u };
    struct lp_movie m = {
        (struct lp_nal *)work, {0u, 0u}, {0u, 0u},
        (struct lp_sample *)(work + LP_NALS * 8u), 0u, 0u
    };
    struct lp_box b = { work + LP_NALS * 8u + LP_AUS * 16u, 0u, 0x4000u };
    u8 *text = b.b + 0x4000u, tail[32], h[40];
    if (!lp_parse(s, &m)) { lp_release(raw); return LP_R_CLIP; }
    for (u32 i = 0; i < 50u && (int)fd < 0; i++) {
        fd = lp_file_open(path, 0u);
        if ((int)fd < 0) lp_sleep(100u);
    }
    if ((int)fd < 0) { lp_release(raw); return LP_R_NO_JPEG; }
    f.fd = fd;
    u32 off = 2u, n, turn = 1u, scan = 0u;
    u8 *p = lp_view(&f, 0u, 4u, &n);
    if (n >= 4u && p[0] == 0xffu && p[1] == 0xd8u) {
        for (u32 i = 0; i < 64u; i++) {
            p = lp_view(&f, off, 0x10010u, &n);
            if (n < 16u || p[0] != 0xffu) break;
            if (p[1] == 0xdau) { scan = off; break; }
            u32 len = 2u + lp_get(p + 2, 2u, 1u);
            if (len > n) break;
            if (p[1] == 0xe1u && lp_get(p + 4, 4u, 1u) == LP_TAG('E', 'x', 'i', 'f'))
                turn = lp_exif(p, len);
            off += len;
        }
    }
    lp_moov(s, &m, &b, turn);
    if (!scan || b.n > b.cap) {
        lp_file_close(fd);
        lp_release(raw);
        return scan ? LP_R_CLIP : LP_R_NO_JPEG;
    }
    u32 mp4 = 40u + m.payload + b.n;
    for (u32 i = 0; i <= at + 12u; i++) name[i] = path[i];
    name[at] = 'L'; name[at + 1u] = 'V'; name[at + 2u] = 'P'; name[at + 3u] = '_';
    for (u32 i = 0;; i++) {
        // C 1.81 FS_RAW: create without truncate. Only retry a name collision.
        o.fd = lp_file_open(name, 0x101u);
        if ((int)o.fd >= 0) break;
        if (o.fd != 0x80000002u || i == 20u) {
            lp_file_close(fd);
            lp_release(raw);
            return LP_R_WRITE;
        }
        for (u32 d = at + 7u; d >= at + 4u; d--) {
            if (name[d] != '9') { name[d]++; break; }
            name[d] = '0';
        }
    }
    {
        lp_be(h, 0xffd8u, 2u);
        lp_put(&o, h, 2u);
        lp_put(&o, text, lp_xmp(s, text, mp4));
        f.at = f.n = 0u;
        for (off = 2u; off < scan && o.ok;) {
            p = lp_view(&f, off, 0x10010u, &n);
            u32 len = (n < 16u) ? 0u : (2u + lp_get(p + 2, 2u, 1u));
            u32 tag = (n < 16u) ? 0u : lp_get(p + 4, 4u, 1u);
            if (!len || len > n) { o.ok = 0u; break; }
            if (p[1] == 0xe1u && tag == LP_TAG('E', 'x', 'i', 'f')) lp_exif(p, len);
            if (!(p[1] == 0xe1u && tag == LP_TAG('h', 't', 't', 'p')) &&
                !(p[1] == 0xe2u && tag == LP_TAG('M', 'P', 'F', 0)))
                lp_put(&o, p, len);
            off += len;
        }
        for (u32 last = 0u, end = 0u; o.ok && !end; off += n) {
            p = lp_view(&f, off, 1u, &n);
            if (!n) { o.ok = 0u; break; }
            u32 k = 0u;
            while (k < n && !end) { end = (last == 0xffu && p[k] == 0xd9u); last = p[k++]; }
            lp_put(&o, p, k);
        }
        lp_le(tail, 0x0a300000u, 4u); lp_le(tail + 4, 16u, 4u);
        lp_be(tail + 8, LP_TAG('M', 'o', 't', 'i'), 4u);
        lp_be(tail + 12, LP_TAG('o', 'n', 'P', 'h'), 4u);
        lp_be(tail + 16, LP_TAG('o', 't', 'o', '_'), 4u);
        lp_be(tail + 20, LP_TAG('D', 'a', 't', 'a'), 4u);
        lp_put(&o, tail, 24u);
        lp_be(h, 32u, 4u); lp_be(h + 4, LP_TAG('f', 't', 'y', 'p'), 4u);
        lp_be(h + 8, LP_TAG('i', 's', 'o', 'm'), 4u); lp_be(h + 12, 512u, 4u);
        lp_be(h + 16, LP_TAG('i', 's', 'o', 'm'), 4u); lp_be(h + 20, LP_TAG('i', 's', 'o', '2'), 4u);
        lp_be(h + 24, LP_TAG('a', 'v', 'c', '1'), 4u); lp_be(h + 28, LP_TAG('m', 'p', '4', '1'), 4u);
        lp_be(h + 32, 8u + m.payload, 4u); lp_be(h + 36, LP_TAG('m', 'd', 'a', 't'), 4u);
        lp_put(&o, h, 40u);
        for (u32 i = 0; i < m.count; i++) {
            for (u32 k = 0; k < m.sample[i].count; k++) {
                struct lp_nal *u = &m.nal[m.sample[i].first + k];
                lp_be(h, u->len, 4u);
                lp_put(&o, h, 4u);
                lp_put(&o, (void *)(uintptr_t)u->at, u->len);
            }
        }
        lp_put(&o, b.b, b.n);
        lp_be(tail, LP_TAG('S', 'E', 'F', 'H'), 4u); lp_le(tail + 4, 107u, 4u);
        lp_le(tail + 8, 1u, 4u); lp_le(tail + 12, 0x0a300000u, 4u);
        lp_le(tail + 16, 24u + mp4, 4u); lp_le(tail + 20, 24u + mp4, 4u);
        lp_le(tail + 24, 24u, 4u); lp_be(tail + 28, LP_TAG('S', 'E', 'F', 'T'), 4u);
        lp_put(&o, tail, 32u);
        lp_flush(&o);
        if (lp_file_close(o.fd)) o.ok = 0u;
        if (o.ok) rc = LP_R_SAVED;
        else LP_FW(LP_FN_FILE_DELETE, u32, const char *)(name);
    }
    lp_file_close(fd);
    lp_release(raw);
    lp_trace(s, LP_T_FILE, id, rc, mp4, m.count, turn);
    return rc;
}

// ---- Sessions ----

static u32 lp_blocked(struct live *s) {
    u32 ui = LP_UI_PHASE, vk = LP_VIEW_KIND, m = 0u;
    if (vk != 0u && vk != 0x12u && vk != 0x15u) m |= 1u << 0;
    if (ui != 1u && ui != 2u) m |= 1u << 1;
    if (LP_OVERLAY_BUSY0) m |= 1u << 2;
    if (LP_OVERLAY_BUSY1) m |= 1u << 3;
    if (lp_attr(0x188cu)) m |= 1u << 4;
    if ((LP_FW(LP_FN_CARD_READY, u32, u32)(0x3100u) & 255u) != 1u) m |= 1u << 5;
    if (LP_WORD(LP_FILE_SLOT)) m |= 1u << 6;
    if (LP_WORD(LP_FILE_SLOT + 4u)) m |= 1u << 7;
    if (LP_PENDING) m |= 1u << 8;
    if (LP_PHASE != 9u) m |= 1u << 9;
    if (LP_PROFILE != 2u) m |= 1u << 10;
    if (LP_KEEP_P3) m |= 1u << 11;
    if (LP_BYTE(LP_ENC)) m |= 1u << 12;
    if (lp_pre_active(s)) m |= 1u << 13;
    return m ? (m | (ui << 24)) : 0u;
}

static void lp_measure(struct live *s, u32 t0) {
    u32 ms = LP_NOW - t0;
    s->fps10 = ms ? lp_div((LP_LOAD(s->wr) - s->first) * 10000u, ms) : 0u;
    lp_trace(s, LP_T_PROBE, s->wr - s->first, ms, s->calls, s->fps10, s->id1d);
    for (u32 i = 0; i < 5u && i < s->wr; i++)
        lp_trace(s, LP_T_SLOT, i, s->ring[i], s->pub[i], s->ring[i] - s->id1d, s->shape[i].size);
}

static u32 lp_probe(struct live *s) {
    u32 t0 = LP_NOW, raw = 0u, at = 0u;
    s->first = LP_LOAD(s->wr);
    while (LP_NOW - t0 < 1500u && (lp_keys() & (LP_HALF | LP_FULL)) == LP_HALF && LP_PHASE == 9u)
        lp_sleep(5u);
    lp_measure(s, t0);
    u32 rc = LP_R_NO_FRAMES;
    if (lp_layout(s) && s->wr - s->first >= 3u && LP_PHASE == 9u) {
        u32 from = s->ring[(LP_LOAD(s->wr) - 1u) & 15u];
        if (lp_range(s->id1d, LP_ID1D_BYTES, from, LP_ID1D_STRIDE)) {
            raw = lp_heap(LP_ID1D_STRIDE + 128u);
            rc = raw ? LP_R_WRITE : LP_R_LOW_MEMORY;
            if (raw) {
                u32 dst = (raw + 63u) & ~63u;
                lp_invalidate((void *)(uintptr_t)dst, LP_ID1D_STRIDE);
                if (!lp_dma(dst, from, LP_ID1D_STRIDE)) at = dst;
                else s->copy_errors++;
                lp_invalidate((void *)(uintptr_t)dst, LP_ID1D_STRIDE);
            }
        }
    }
    LP_STORE(s->armed, 0u);
    lp_leave_profile(s);
    if (at) {
        const char *path = (const char *)(uintptr_t)s->probe_path;
        u32 fd = lp_file_open(path, 0x301u), done = 0u;
        if ((int)fd >= 0) {
            u32 err = LP_FW(LP_FN_FILE_WRITE, u32, u32, void *, u32, u32 *)(fd, (void *)(uintptr_t)at, LP_ID1D_STRIDE, &done);
            u32 closed = lp_file_close(fd);
            if (!err && !closed && done == LP_ID1D_STRIDE) rc = LP_R_PROBE_OK;
            else LP_FW(LP_FN_FILE_DELETE, u32, const char *)(path);
        }
        lp_trace(s, LP_T_FILE, 0u, done, LP_ID1D_STRIDE, rc, 0u);
    }
    lp_release(raw);
    return rc;
}

static u32 lp_record(struct live *s) {
    u32 old0 = LP_WORD(LP_ENC + 8u), old1 = LP_WORD(LP_ENC + 12u);
    u32 t0, shot = 0u, rc = LP_R_NONE, addr, index, when;
    if (!lp_layout(s)) {
        u32 k = lp_keys();
        rc = s->wr ? LP_R_NO_FRAMES : (((k & LP_FULL) || LP_PHASE != 9u) ? LP_R_TOO_SHORT : ((k & LP_HALF) ? LP_R_NO_FRAMES : LP_R_NONE));
        LP_STORE(s->armed, 0u);
        lp_leave_profile(s);
        return rc;
    }
    LP_STORE(s->square, s->frame.size == LP_SQUARE);
    int opened = lp_encoder_open(s);
    LP_STORE(s->square, 0u);
    if (!opened) {
        LP_FW(LP_FN_ENC_CB, void, u32, u32)(old0, old1);
        LP_FW(LP_FN_CLK_OFF, void, void)();
        LP_STORE(s->armed, 0u);
        lp_leave_profile(s);
        return LP_R_ENCODER;
    }
    LP_STORE(s->step, LP_RECORDING);
    t0 = LP_NOW;
    s->kick_at = t0;
    s->rd = s->first = LP_LOAD(s->wr);
    for (;;) {
        u32 k = lp_keys();
        if ((k & LP_FULL) || LP_PHASE != 9u) { shot = 1u; break; }
        if (!(k & LP_HALF) || LP_LOAD(s->mode) != LP_LIVE) break;
        if (LP_LOAD(s->error)) { rc = LP_R_ENCODER; break; }
        if (LP_NOW - t0 > LP_MAX_MS) { rc = LP_R_LONG; break; }
        lp_drain(s);
        if (s->fed >= 6u) lp_kick(s, 20u);
        if (s->fed - LP_LOAD(s->returned) >= 8u || !lp_next(s, &addr, &index, &when)) {
            lp_sleep(2u);
            continue;
        }
        if (lp_feed(s, addr, s->frame.uv, index, when)) s->real++;
        if (s->fed >= 6u) lp_kick(s, 20u);
    }
    LP_STORE(s->step, LP_STOPPING);
    lp_measure(s, t0);
    u32 extra = 3u, odd = s->fed - lp_div(s->fed, 3u) * 3u;
    if (odd) extra += 3u - odd;
    while (s->fed + extra < 9u) extra += 3u;
    while (extra-- && !LP_LOAD(s->error)) {
        for (u32 i = 0; i < 50u && s->fed - LP_LOAD(s->returned) >= 8u; i++) {
            lp_drain(s);
            lp_kick(s, 20u);
            lp_sleep(2u);
        }
        if (s->fed - s->returned >= 8u) break;
        if (!(s->last ? lp_feed(s, s->last, LP_STAGE_UV, ~0u, 0u) : lp_feed(s, s->id1d, s->frame.uv, ~0u, 0u)))
            break;
        lp_kick(s, 20u);
    }
    LP_STORE(s->armed, 0u);
    if (!lp_encoder_close(s, old0, old1)) return LP_R_ENCODER;
    if (!rc && LP_LOAD(s->error)) rc = LP_R_ENCODER;
    int clip = shot && !rc && s->real >= LP_MIN_FRAMES && lp_gather(s);
    if (shot && !rc && !clip) rc = (s->real >= LP_MIN_FRAMES) ? LP_R_CLIP : LP_R_TOO_SHORT;
    lp_leave_profile(s);
    if (!clip) return rc;
    LP_STORE(s->step, LP_WAIT_JPEG);
    for (u32 i = 0; i < 300u && !LP_LOAD(s->photo_id); i++) lp_sleep(100u);
    u32 id = LP_LOAD(s->photo_id);
    LP_STORE(s->step, LP_SAVING);
    rc = id ? lp_merge(s, id) : LP_R_NO_JPEG;
    lp_release(s->clip_raw);
    s->clip_raw = 0u;
    if (rc == LP_R_SAVED) s->saved++;
    return rc;
}

static u32 lp_session(struct live *s, u32 mode) {
    lp_zero(&s->wr, offsetof(struct live, trace_head) - offsetof(struct live, wr));
    LP_STORE(s->photo_id, 0u);
    LP_STORE(s->other_id, 0u);
    s->sessions++;
    if (mode == LP_LIVE && !(s->rate = lp_pick_rate())) return LP_R_LOW_MEMORY;
    lp_trace(s, LP_T_SESSION, s->sessions, mode, s->rate, lp_attr(0x1900u), lp_attr(0x181au));
    LP_STORE(s->step, LP_ENTERING);
    LP_STORE(s->watch, mode == LP_LIVE);
    LP_STORE(s->armed, 1u);
    u32 rc = lp_profile(s, 0u);
    if (rc != LP_P3_OK) {
        LP_STORE(s->armed, 0u);
        if ((LP_LOAD(s->p3_running) || LP_PROFILE == 3u) && rc != LP_P3_REFUSED) {
            LP_STORE(s->owned, 1u);
            lp_leave_profile(s);
        }
        return LP_R_ENTER;
    }
    LP_STORE(s->owned, 1u);
    s->id1d = LP_POOL_BASE(0x1du);
    s->id2e = LP_POOL_BASE(0x2eu);
    s->id34 = LP_POOL_BASE(0x34u);
    lp_trace(s, LP_T_POOLS, s->id1d, s->id2e, s->id34, LP_POOL_BASE(0x33u), LP_POOL_BASE(0x31u));
    // Verify dynamic ID34 lies inside Pool 16 and both bases are 256-byte aligned.
    if ((s->id2e & 255u) || !lp_id34_valid(s->id34) ||
        !lp_range(s->id1d, LP_ID1D_BYTES, s->id1d, LP_ID1D_BYTES) ||
        !lp_range(s->id2e, LP_ID2E_BYTES, s->id2e, LP_ID2E_BYTES)) {
        LP_STORE(s->armed, 0u);
        lp_leave_profile(s);
        return LP_R_ENTER;
    }
    return (mode == LP_PROBE) ? lp_probe(s) : lp_record(s);
}

u32 lp_export(struct live *s, u32 log_path);

static void lp_auto_export(struct live *s) {
    if (LP_LOAD(s->owned) || LP_LOAD(s->step) || (lp_keys() & (LP_HALF | LP_FULL)) ||
        LP_PHASE != 9u || LP_WORD(LP_FILE_SLOT) || LP_WORD(LP_FILE_SLOT + 4u) ||
        LP_PENDING || !LP_BYTE(0xc180ffe4u))
        return;
    u32 now = LP_NOW;
    if (s->log_path) {
        u32 seq = LP_LOAD(s->trace_head[1]);
        if (!s->exported_at || (seq != s->exported_seq && (now - s->exported_at) >= 2000u)) {
            s->exported_at = now ? now : 1u;
            if (lp_export(s, s->log_path)) s->exported_seq = seq;
        }
    }
    if (s->view_ptr && s->view_export_fn) {
        u32 evf = LP_WORD(s->view_ptr + 152u);
        if (evf > s->view_evf_seen && (!s->view_exported_at || (now - s->view_exported_at) >= 5000u)) {
            s->view_exported_at = now ? now : 1u;
            if (((u32 (*)(u32))(uintptr_t)(s->view_export_fn | 1u))(s->view_ptr)) s->view_evf_seen = evf;
        }
    }
}

void lp_tick(struct live *s) {
    u32 mode = LP_LOAD(s->mode);
    if (LP_LOAD(s->owned)) {
        if (s->closing) {
            if (LP_NOW - s->retry_at >= 250u) {
                s->retry_at = LP_NOW;
                if (lp_close_poll(s)) {
                    lp_leave_profile(s);
                    LP_STORE(s->step, LP_IDLE);
                }
            }
            return;
        }
        if (LP_LOAD(s->p3_running)) return;
        if (LP_PHASE != 9u) {
            s->retry_at = LP_NOW;
            return;
        }
        if (s->retries < 30u && LP_NOW - s->retry_at > 2000u) {
            s->retries++;
            lp_try_leave(s);
            s->retry_at = LP_NOW;
        }
        return;
    }
    if (!mode) { s->held = 0u; s->latched = 0u; lp_auto_export(s); return; }
    u32 k = lp_keys();
    if (!(k & LP_HALF)) { s->held = 0u; s->latched = 0u; lp_auto_export(s); return; }
    if (s->latched) return;
    if (k & LP_FULL) {
        s->latched = 1u;
        /* An immediate full press remains a stock shot. Do not leave the
         * previous shot's "saved" result on screen or in the diagnostic log. */
        if (mode == LP_LIVE) {
            LP_STORE(s->result, LP_R_TOO_SHORT);
            lp_trace(s, LP_T_RESULT, LP_R_TOO_SHORT, 0u, 0u, 0u, s->saved);
        }
        return;
    }
    if (!s->held) { s->held = 1u; s->held_since = LP_NOW; return; }
    if (LP_NOW - s->held_since < 300u) return;
    s->latched = 1u;
    u32 mask = lp_blocked(s);
    if (mask) {
        lp_trace(s, LP_T_REFUSED, mask, LP_PROFILE, LP_PHASE, LP_BYTE(LP_ENC), LP_PENDING);
        LP_STORE(s->result, LP_R_NOT_READY);
        return;
    }
    u32 rc = lp_session(s, mode);
    LP_STORE(s->watch, 0u);
    lp_trace(s, LP_T_RESULT, rc, s->photo_id, s->other_id, s->real, s->saved);
    if (rc == LP_R_LONG) { s->latched = 0u; s->held_since = LP_NOW; }
    else if (rc != LP_R_NONE) LP_STORE(s->result, rc);
    LP_STORE(s->step, LP_IDLE);
}

static void lp_worker(u32 *task) {
    struct live *s = (struct live *)(uintptr_t)((u8 *)task - offsetof(struct live, task));
    for (;;) { lp_tick(s); lp_sleep(10u); }
}

static u32 lp_select_internal(struct live *s, u32 mode, int save) {
    if (mode > LP_LIVE) return 0u;
    if (mode && lp_pre_active(s)) return 0u;
    u32 old_mode = LP_LOAD(s->mode);
    // M17 keys off mode, so do not advertise OFF while a deferred exit owns P3.
    if (mode != old_mode && LP_LOAD(s->owned)) return 0u;
    if (mode && !LP_LOAD(s->installed)) {
        LP_STORE(s->installed, 1u);
        s->magic = LP_MAGIC;
        s->trace_head[0] = LP_MAGIC;
        s->trace_head[2] = LP_TRACE_ENTRIES;
        s->config[0] = 1u;
        s->config[1] = 0x32u;
        s->config[2] = 16384u;
        s->config[3] = 0u;
        s->config[4] = 0x4c2d4c57u; // "WL-L"
        s->config[5] = 0x5650u;     // "PV\0\0"
        s->config[6] = 0u;
        if (LP_FW(LP_FN_TASK_CREATE, u32, u32 *, u32, u32 *)(s->task, (u32)(uintptr_t)lp_worker | 1u, s->config) ||
            (int)s->task[0] <= 0 ||
            LP_FW(LP_FN_TASK_START, u32, u32 *)(s->task)) {
            LP_STORE(s->installed, 3u);
        } else {
            LP_STORE(s->installed, 2u);
        }
    }
    u32 next_mode = (mode && LP_LOAD(s->installed) != 2u) ? LP_OFF : mode;
    if (mode && next_mode == LP_OFF) {
        LP_STORE(s->result, LP_R_NONE);
        LP_STORE(s->mode, LP_OFF);
        return 0u;
    }
    LP_STORE(s->mode, next_mode);
    if (save && s->cfg_path && !lp_config(s, 1)) {
        // Persist failure: roll back RAM mode and refuse.
        LP_STORE(s->mode, old_mode);
        return 0u;
    }
    LP_STORE(s->result, LP_R_NONE);
    return 1u;
}

u32 lp_select(struct live *s, u32 mode) {
    return lp_select_internal(s, mode, 1);
}

void lp_init(struct live *s, u32 cfg_path, u32 pre_mode_ptr) {
    u32 eff_cfg = cfg_path ? cfg_path : s->cfg_path;
    u32 eff_pre = pre_mode_ptr ? pre_mode_ptr : s->pre_mode_ptr;
    u32 eff_view = s->view_ptr;
    u32 eff_view_fn = s->view_export_fn;
    lp_zero(&s->cfg, sizeof(*s) - offsetof(struct live, cfg));
    s->osd_color = 0u;
    s->cfg_path = eff_cfg;
    s->pre_mode_ptr = eff_pre;
    s->view_ptr = eff_view;
    s->view_export_fn = eff_view_fn;
    s->magic = LP_MAGIC;
    s->trace_head[0] = LP_MAGIC;
    s->trace_head[2] = LP_TRACE_ENTRIES;
    if (eff_cfg && lp_config(s, 0)) {
        u32 saved = LP_LOAD(s->mode);
        LP_STORE(s->mode, LP_OFF);
        if (saved && !lp_pre_active(s)) {
            lp_select_internal(s, saved, 0);
        }
    }
}

// 0 off, 1 armed, 2 busy, 3 restart camera, 4.. last result.
u32 lp_status(struct live *s) {
    if (LP_LOAD(s->hold) || LP_LOAD(s->installed) == 3u || (LP_LOAD(s->owned) && !LP_LOAD(s->step) &&
        (s->retries >= 30u || LP_NOW - s->deferred_at > 90000u)))
        return 3u;
    if (LP_LOAD(s->step) || LP_LOAD(s->owned)) return 2u;
    if (LP_LOAD(s->result)) return 3u + LP_LOAD(s->result);
    return LP_LOAD(s->mode) ? 1u : 0u;
}

u32 lp_busy(struct live *s) {
    return LP_LOAD(s->step) || LP_LOAD(s->owned) || LP_LOAD(s->armed);
}

u32 lp_icon(struct live *s) {
    return LP_LOAD(s->mode) && lp_status(s) != 3u;
}

static int lp_osd_fb_ok(u32 fb) {
    u32 sz = 720u * 480u * 4u;
    return (fb >= 0x34000000u && fb <= 0x3a400000u - sz) ||
           (fb >= 0xc0000000u && fb <= 0xf0000000u - sz);
}

// Read-only diagnostic export (A:\ZFC\LPLOG.BIN, 2,176 B) invoked from Status/Export.
u32 lp_export(struct live *s, u32 log_path) {
    if (!s || !log_path || !LP_BYTE(0xc180ffe4u)) return 0u;
    u32 raw = lp_heap(LP_LOG_BYTES + 64u);
    if (!raw) return 0u;
    u32 *w = (u32 *)(uintptr_t)((raw + 63u) & ~63u);
    lp_zero(w, LP_LOG_BYTES);

    u32 head_seq = LP_LOAD(s->trace_head[1]);
    u32 count = head_seq > LP_LOG_TRACE_MAX ? LP_LOG_TRACE_MAX : head_seq;
    u32 start = head_seq - count;

    w[0] = LP_LOG_MAGIC;
    w[1] = 1u;
    w[2] = LP_LOG_BYTES;
    w[3] = LP_LOAD(s->mode);
    w[4] = LP_LOAD(s->installed);
    w[5] = LP_LOAD(s->step);
    w[6] = LP_LOAD(s->result);
    w[7] = LP_LOAD(s->hold);
    w[8] = LP_LOAD(s->owned);
    w[9] = s->sessions;
    w[10] = s->saved;
    w[11] = s->fps10;
    w[12] = s->id1d;
    w[13] = s->id2e;
    w[14] = s->id34;
    w[15] = s->fed;
    w[16] = s->real;
    w[17] = LP_LOAD(s->au_count);
    w[18] = s->copy_errors;
    w[19] = LP_LOAD(s->error);
    w[20] = lp_status(s);
    w[21] = (u32)lp_pre_active(s);
    w[22] = head_seq;
    w[23] = count;
    w[24] = LP_PROFILE | ((u32)LP_PHASE << 8) | ((u32)LP_KEEP_P3 << 16) | ((u32)LP_BYTE(LP_ENC) << 24);
    w[25] = s->osd_fb[0];
    w[26] = s->osd_draws;
    w[27] = lp_blocked(s);
    w[28] = LP_NOW;
    w[29] = lp_keys() | ((u32)LP_VIEW_KIND << 8) | ((u32)LP_UI_PHASE << 16) |
            ((LP_OVERLAY_BUSY0 ? 1u : 0u) << 24) | ((LP_OVERLAY_BUSY1 ? 1u : 0u) << 25);
    w[30] = s->exported_seq;

    for (u32 i = 0u; i < count; i++) {
        u32 idx = (start + i) & (LP_TRACE_ENTRIES - 1u);
        u32 *src = s->trace + idx * 8u;
        u32 *dst = w + 32u + i * 8u;
        /* The writer reserves the slot before publishing its sequence.
         * Do not truncate the last good log while an event is incomplete. */
        dst[0] = LP_LOAD(src[0]);
        for (u32 k = 1u; k < 8u; k++) dst[k] = src[k];
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if (dst[0] != start + i + 1u || LP_LOAD(src[0]) != dst[0]) {
            lp_release(raw);
            return 0u;
        }
    }

    u32 h = 0u;
    for (u32 i = 0u; i < LP_LOG_BYTES / 4u; i++) {
        if (i != 31u) h = h * 33u ^ w[i];
    }
    w[31] = h;

    u32 fd = lp_file_open((const char *)(uintptr_t)log_path, 0x301u);
    if ((int)fd < 0) {
        lp_release(raw);
        return 0u;
    }
    u32 done = 0u;
    lp_clean(w, LP_LOG_BYTES);
    __asm__ volatile("dsb sy" ::: "memory");
    u32 rc = LP_FW(LP_FN_FILE_WRITE, u32, u32, void *, u32, u32 *)(fd, w, LP_LOG_BYTES, &done);
    u32 crc = lp_file_close(fd);
    lp_release(raw);
    return (!crc && !rc && done == LP_LOG_BYTES) ? 1u : 0u;
}

// LCD-only Live Photo badge at (70, 41), 14x14 concentric ring + center dot.
// Skip unchanged draws and clean only the 14-row badge band (< 40 KiB).
void lp_osd(struct live *s) {
    u32 on = lp_icon(s);
    int has_any = (s->osd_color || s->osd_fb[0] || s->osd_fb[1]);
    if ((!on && !has_any) || LP_BYTE(0xc1825b01u)) return;
    u32 live = LP_WORD(0x20145200u) & 1u;
    if (!live && !has_any) return;
    u32 dim = LP_FW(0x1044b652u, u32, u32)(0u), handle = LP_WORD(0xc1823da0u);
    if (!dim || LP_WORD(dim) != (720u | (480u << 16)) || !handle) return;
    u32 fb = LP_FW(0x1021553eu, u32, u32)(handle);
    if (!lp_osd_fb_ok(fb) ||
        handle != LP_WORD(0xc1823da0u) || LP_BYTE(0xc1825b01u))
        return;
    u32 color = (!live || !on) ? 0u :
                (lp_status(s) == 2u ? 0xffffc820u :
                (LP_LOAD(s->mode) == LP_LIVE ? 0xff48ff80u : 0xff48e0ffu));
    int m0 = (s->osd_fb[0] == fb), m1 = (s->osd_fb[1] == fb);
    if (!color && !m0 && !m1) return;
    u32 slot = m0 ? 0u : m1 ? 1u : (!s->osd_fb[0] ? 0u : !s->osd_fb[1] ? 1u : (s->osd_next & 1u));
    u32 old_col = (m0 || m1) ? s->osd_col[slot] : 0u;
    if ((m0 || m1) && old_col == color) {
        if (!color) return;
        volatile u32 *base = (volatile u32 *)(uintptr_t)fb;
        if (base[47u * 720u + 76u] == color && base[41u * 720u + 76u] == color) return;
    }
    int dirty = 0;
    for (u32 y = 0u; y < 14u; y++) {
        int dy = (int)y - 6;
        for (u32 x = 0u; x < 14u; x++) {
            int dx = (int)x - 6;
            int d2 = dx * dx + dy * dy;
            int draw = (d2 >= 25 && d2 <= 36) || (d2 <= 4);
            volatile u32 *p = (volatile u32 *)(uintptr_t)fb + (41u + y) * 720u + 70u + x;
            u32 cur = *p;
            if (draw && color) {
                if ((cur == old_col || !cur || cur == 0xb8000000u) && cur != color) { *p = color; dirty = 1; }
            } else if (old_col && cur == old_col) {
                *p = 0u;
                dirty = 1;
            }
        }
    }
    s->osd_fb[slot] = color ? fb : 0u;
    s->osd_col[slot] = color;
    s->osd_next = color ? (slot ^ 1u) : slot;
    s->osd_color = (s->osd_col[0] || s->osd_col[1]) ?
                   (color ? color : (s->osd_col[0] ? s->osd_col[0] : s->osd_col[1])) : 0u;
    if (dirty) {
        lp_clean((const void *)(uintptr_t)(fb + (41u * 720u + 64u) * 4u), 13u * 720u * 4u + 128u);
        __asm__ volatile("dsb sy" ::: "memory");
        s->osd_draws++;
    }
}
