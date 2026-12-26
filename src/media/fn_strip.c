/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community */
/* Copyright (c) 2026 Wonder Lantern Z30 contributors
 * Adapted from WonderLantern/wonder-lantern-z30 (697a78a)
 * src/z30_extensions/features/photo/{fn_zebra,fn_lut_strip}.py
 * for Nikon Z fc C 1.81 (single Fn button, Photo LUT quick-adjust strip).
 *
 * Freestanding PIC Thumb-2: zero .rodata, .data, .bss, VFP, udiv, or __aeabi.
 */
#include "fn_strip.h"

#define CALL_SNAP(fn, ctx, out) \
    (((uint32_t (*)(uint32_t, uint32_t *))(uintptr_t)((fn) | 1u))((ctx), (out)))
#define CALL_SUBMIT(fn, ctx, gen, slot, str) \
    (((uint32_t (*)(uint32_t, uint32_t, uint32_t, uint32_t))(uintptr_t)((fn) | 1u))((ctx), (gen), (slot), (str)))
#define CALL_LABEL(fn, ctx, slot, out64, zh) \
    (((uint32_t (*)(uint32_t, uint32_t, void *, uint32_t))(uintptr_t)((fn) | 1u))((ctx), (slot), (out64), (zh)))
#define CALL_GET(fn, key) \
    (((uint32_t (*)(uint32_t))(uintptr_t)((fn) | 1u))(key))
#define CALL_SET(fn, key, val) \
    (((void (*)(uint32_t, uint32_t))(uintptr_t)((fn) | 1u))((key), (val)))

static inline uint32_t rd32(uint32_t addr) { return *(volatile const uint32_t *)(uintptr_t)addr; }
static inline void     wr32(uint32_t addr, uint32_t v) { *(volatile uint32_t *)(uintptr_t)addr = v; }
static inline uint16_t rd16(uint32_t addr) { return *(volatile const uint16_t *)(uintptr_t)addr; }
static inline void     wr16(uint32_t addr, uint16_t v) { *(volatile uint16_t *)(uintptr_t)addr = v; }
static inline uint8_t  rd8(uint32_t addr)  { return *(volatile const uint8_t *)(uintptr_t)addr; }
static inline void     wr8(uint32_t addr, uint8_t v) { *(volatile uint8_t *)(uintptr_t)addr = v; }

static inline uint32_t is_photo_mode(const struct fn_strip_state *s) {
    return rd8(s->mode_addr + FN_STRIP_MODE_OFF) == 0u;
}

static inline uint32_t is_fn_held(const struct fn_strip_state *s) {
    return (rd16(s->hold_addr) & FN_STRIP_HOLD_MASK) != 0u;
}

static inline uint32_t is_zh_hans(const struct fn_strip_state *s) {
    return CALL_GET(s->fn_prop_get, FN_STRIP_KEY_LANG) == FN_STRIP_LANG_ZH_HANS;
}

/* Write two decimal digits for 0..99 without division/modulo helpers. */
static inline void put_two_digits(char *dst, uint32_t v) {
    uint32_t tens = (v >= 10u) ? 1u : 0u;
    uint32_t ones = tens ? (v - 10u) : v;
    if (v >= 20u) {
        tens = 0u;
        while (v >= 10u) { v -= 10u; tens++; }
        ones = v;
    }
    dst[0] = (char)('0' + tens);
    dst[1] = (char)('0' + ones);
}

static inline uint32_t cfg_checksum(const uint8_t *buf, uint32_t n) {
    uint32_t h = 0x5A464331u;
    for (uint32_t i = 0; i < n; i++) {
        h ^= buf[i];
        h = (h << 5) | (h >> 27);
    }
    return h;
}

static inline uint32_t load_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static inline void store_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static inline void init_tile_strings(struct fn_strip_state *s) {
    /* "OFF\0" for slot 00, "01\0".."16\0" for slots 1..16 (mode-3 ASCII tiles). */
    s->tile_text[0][0] = 'O';
    s->tile_text[0][1] = 'F';
    s->tile_text[0][2] = 'F';
    s->tile_text[0][3] = '\0';
    for (uint32_t i = 1; i < FN_STRIP_MAX_SLOTS; i++) {
        put_two_digits(s->tile_text[i], i);
        s->tile_text[i][2] = '\0';
        s->tile_text[i][3] = '\0';
    }
    /* Strength labels: "100%", "75%", "50%", "25%". */
    s->str_text[0][0] = '1'; s->str_text[0][1] = '0'; s->str_text[0][2] = '0'; s->str_text[0][3] = '%'; s->str_text[0][4] = '\0';
    s->str_text[1][0] = '7'; s->str_text[1][1] = '5'; s->str_text[1][2] = '%'; s->str_text[1][3] = '\0';
    s->str_text[2][0] = '5'; s->str_text[2][1] = '0'; s->str_text[2][2] = '%'; s->str_text[2][3] = '\0';
    s->str_text[3][0] = '2'; s->str_text[3][1] = '5'; s->str_text[3][2] = '%'; s->str_text[3][3] = '\0';
    for (uint32_t i = 0; i < FN_STRIP_STR_COUNT; i++) {
        s->row1_ptrs[i] = (uint32_t)(uintptr_t)s->str_text[i];
    }
}

static inline void rebuild_strip_desc(struct fn_strip_state *s) {
    uint32_t count = s->valid_count;
    if (count == 0u) {
        count = 1u;
        s->valid_slots[0] = 0u;
    }
    for (uint32_t i = 0; i < count; i++) {
        uint32_t slot = s->valid_slots[i];
        s->row0_ptrs[i] = (uint32_t)(uintptr_t)s->tile_text[slot];
        if (slot == 0u) {
            /* Slot 00: hide strength sub-row (count = 0). */
            s->sub_descs[i][0] = 0u;
            s->sub_descs[i][1] = 3u;
            s->sub_descs[i][2] = 0u;
            s->sub_descs[i][3] = 0u;
            s->sub_descs[i][4] = 0u;
        } else {
            /* Slots 01..16: mode-3 ASCII strength sub-row (4 items: 100/75/50/25%). */
            s->sub_descs[i][0] = FN_STRIP_STR_COUNT;
            s->sub_descs[i][1] = 3u;
            s->sub_descs[i][2] = s->cand_str;
            s->sub_descs[i][3] = 0u;
            s->sub_descs[i][4] = (uint32_t)(uintptr_t)s->row1_ptrs;
        }
    }
    wr16(s->row0_geo_addr + 0x0Cu, (uint16_t)FN_STRIP_DIAL_ICON_REAR);
    wr16(s->row1_geo_addr + 0x0Cu, (uint16_t)FN_STRIP_DIAL_ICON_FRONT);

    uint32_t d = s->desc_addr;
    wr32(d + 0x00u, count);
    wr8(d + 0x04u, 3u); /* Mode 3: native ASCII tile strings (no unlicensed PNGs). */
    wr32(d + 0x08u, s->main_idx);
    wr32(d + 0x0Cu, 0u);
    wr32(d + 0x10u, 0u);
    wr32(d + 0x14u, (uint32_t)(uintptr_t)s->row0_ptrs);
    wr32(d + 0x18u, (uint32_t)(uintptr_t)s->sub_descs);
    s->overlay_visible = 1u;
}

static inline void build_valid_slots(struct fn_strip_state *s, uint32_t mask, uint32_t current_slot) {
    uint32_t count = 0u;
    uint32_t found = 0u;
    s->valid_slots[count++] = 0u; /* Slot 00 (OFF) is always available. */
    for (uint32_t slot = 1u; slot <= 16u; slot++) {
        if ((mask & (1u << slot)) != 0u) {
            if (slot == current_slot) found = count;
            s->valid_slots[count++] = (uint8_t)slot;
        }
    }
    s->valid_count = count;
    s->main_idx = found;
}

static inline void clear_overlay(struct fn_strip_state *s) {
    uint32_t d = s->desc_addr;
    wr32(d + 0x00u, 0u);
    wr32(d + 0x14u, 0u);
    wr32(d + 0x18u, 0u);
    wr8(s->strip_state_addr, 0u);
    s->overlay_visible = 0u;
}

static inline uint32_t read_snapshot(struct fn_strip_state *s, uint32_t snap[6]) {
    s->snapshot_count++;
    uint32_t ok = CALL_SNAP(s->fn_snapshot, s->ctx, snap);
    if (!ok) {
        s->last_status = FN_STRIP_ST_PENDING;
        return 0u;
    }
    s->orig_gen = snap[0];
    s->orig_mask = snap[1];
    s->orig_slot = (snap[2] <= 16u) ? snap[2] : 0u;
    s->orig_str = (snap[3] < FN_STRIP_STR_COUNT) ? snap[3] : 0u;
    s->orig_np3 = snap[4];
    s->last_status = snap[5];
    s->poll_status = (uint8_t)(snap[5] & 0xFFu);
    return 1u;
}

void fn_strip_init_state(struct fn_strip_state *s,
                         uint32_t ctx, uint32_t snapshot,
                         uint32_t submit, uint32_t label) {
    uint8_t *raw = (uint8_t *)s;
    for (uint32_t i = 0; i < sizeof(*s); i++) raw[i] = 0u;

    s->ctx = ctx;
    s->fn_snapshot = snapshot;
    s->fn_submit = submit;
    s->fn_label = label;

    s->fn_prop_get = FN_STRIP_PROP_GET;
    s->fn_prop_set = FN_STRIP_PROP_SET;
    s->mode_addr = FN_STRIP_MODE_ADDR;
    s->hold_addr = FN_STRIP_HOLD_ADDR;
    s->desc_addr = FN_STRIP_DESC_ADDR;
    s->row0_geo_addr = FN_STRIP_ROW0_GEO;
    s->row1_geo_addr = FN_STRIP_ROW1_GEO;
    s->strip_state_addr = FN_STRIP_STATE_ADDR;

    s->submit_rc = FN_STRIP_RC_NONE;
    init_tile_strings(s);
}

uint32_t fn_strip_is_assigned(struct fn_strip_state *s) {
    if (!s->shadow_assigned) return 0u;
    if (CALL_GET(s->fn_prop_get, FN_STRIP_KEY_FN) != 0u) {
        /* User reassigned Fn in stock menu -> drop stale shadow flag. */
        s->shadow_assigned = 0u;
        s->cfg_dirty = 1u;
        return 0u;
    }
    return is_photo_mode(s);
}

void fn_strip_menu_select(struct fn_strip_state *s) {
    CALL_SET(s->fn_prop_set, FN_STRIP_KEY_FN, 0u);
    s->shadow_assigned = 1u;
    s->cfg_loaded = 1u;
    s->cfg_dirty = 1u;
}

void fn_strip_menu_clear(struct fn_strip_state *s) {
    s->shadow_assigned = 0u;
    s->cfg_loaded = 1u;
    s->cfg_dirty = 1u;
    if (s->active) fn_strip_cancel(s, FN_STRIP_CANCEL_ABORT);
}

uint32_t fn_strip_bind_mode(struct fn_strip_state *s, uint32_t key) {
    if (key != FN_STRIP_KEY_FN) return 0u;
    return fn_strip_is_assigned(s) ? FN_STRIP_BIND_MODE : 0u;
}

void fn_strip_cfg_encode(const struct fn_strip_state *s, uint8_t out32[32]) {
    for (uint32_t i = 0; i < 32u; i++) out32[i] = 0u;
    store_le32(out32 + 0u, FN_STRIP_CFG_MAGIC);
    store_le32(out32 + 4u, FN_STRIP_CFG_VERSION);
    out32[8] = s->shadow_assigned ? 1u : 0u;
    out32[9] = (uint8_t)(s->saved_str & 3u);
    store_le32(out32 + 28u, cfg_checksum(out32, 28u));
}

uint32_t fn_strip_cfg_decode(struct fn_strip_state *s, const uint8_t in32[32]) {
    s->cfg_loaded = 1u;
    if (load_le32(in32 + 0u) != FN_STRIP_CFG_MAGIC ||
        load_le32(in32 + 4u) != FN_STRIP_CFG_VERSION ||
        load_le32(in32 + 28u) != cfg_checksum(in32, 28u) ||
        in32[8] > 1u || in32[9] >= FN_STRIP_STR_COUNT) {
        s->shadow_assigned = 0u;
        return 0u;
    }
    if (in32[8] && CALL_GET(s->fn_prop_get, FN_STRIP_KEY_FN) == 0u) {
        s->shadow_assigned = 1u;
    } else {
        s->shadow_assigned = 0u;
    }
    s->saved_str = in32[9];
    return 1u;
}

uint32_t fn_strip_open(struct fn_strip_state *s) {
    if (!fn_strip_is_assigned(s)) return 0u;
    init_tile_strings(s);

    /* Returning from LCD<->EVF teardown while Fn remained held: keep candidate. */
    if (s->evf_suspend && s->active && !s->cancelled) {
        s->evf_suspend = 0u;
        s->reserved = s->main_idx | (s->cand_str << 8);
        s->last_caption_row = 0u;
        s->caption_dirty = 1u;
        rebuild_strip_desc(s);
        return 1u;
    }

    s->submitted = 0u;
    s->cancelled = 0u;
    s->evf_suspend = 0u;
    s->cancel_reason = 0u;
    s->awaiting_poll = 0u;
    s->submit_rc = FN_STRIP_RC_NONE;
    s->pending_main_dir = 0;
    s->pending_sub_dir = 0;

    uint32_t snap[6];
    if (!read_snapshot(s, snap)) {
        /* Safe fallback when backend is busy/unready: show OFF, block submit. */
        s->active = 0u;
        s->valid_slots[0] = 0u;
        s->valid_count = 1u;
        s->main_idx = 0u;
        s->cand_slot = 0u;
        rebuild_strip_desc(s);
        return 0u;
    }

    build_valid_slots(s, s->orig_mask, s->orig_slot);
    s->cand_slot = s->valid_slots[s->main_idx];
    s->cand_str = s->orig_str;
    s->saved_str = s->orig_str;
    s->reserved = s->main_idx | (s->cand_str << 8);
    s->last_caption_row = 0u;
    s->caption_dirty = 1u;
    s->active = 1u;
    rebuild_strip_desc(s);
    return 1u;
}

uint32_t fn_strip_dial_filter(struct fn_strip_state *s, uint32_t action, uint32_t ui_state) {
    if (ui_state != 9u || !s->active || !is_photo_mode(s)) return FN_STRIP_FILT_PASS;

    if (action == FN_STRIP_ACT_HALF_PRESS) {
        fn_strip_cancel(s, FN_STRIP_CANCEL_HALF);
        return FN_STRIP_FILT_CANCEL;
    }
    if (action == FN_STRIP_ACT_MAIN_CW || action == FN_STRIP_ACT_MAIN_CCW) {
        uint32_t count = s->valid_count;
        if (count == 0u) return FN_STRIP_FILT_CONSUME;
        if (action == FN_STRIP_ACT_MAIN_CW) {
            s->main_idx = (s->main_idx + 1u < count) ? (s->main_idx + 1u) : 0u;
            s->pending_main_dir = 1;
        } else {
            s->main_idx = (s->main_idx > 0u) ? (s->main_idx - 1u) : (count - 1u);
            s->pending_main_dir = -1;
        }
        uint32_t prev_slot = s->cand_slot;
        s->cand_slot = s->valid_slots[s->main_idx];
        if (prev_slot == 0u && s->cand_slot != 0u) {
            s->cand_str = s->saved_str;
        }
        s->last_caption_row = 0u;
        s->caption_dirty = 1u;
        rebuild_strip_desc(s);
        return FN_STRIP_FILT_CONSUME;
    }
    if (action == FN_STRIP_ACT_SUB_CW || action == FN_STRIP_ACT_SUB_CCW) {
        /* Strength hidden and immutable on slot 00; preserve saved_str. */
        if (s->cand_slot == 0u) return FN_STRIP_FILT_CONSUME;
        if (action == FN_STRIP_ACT_SUB_CW) {
            s->cand_str = (s->cand_str + 1u < FN_STRIP_STR_COUNT) ? (s->cand_str + 1u) : 0u;
            s->pending_sub_dir = 1;
        } else {
            s->cand_str = (s->cand_str > 0u) ? (s->cand_str - 1u) : (FN_STRIP_STR_COUNT - 1u);
            s->pending_sub_dir = -1;
        }
        s->saved_str = s->cand_str;
        s->last_caption_row = 1u;
        s->caption_dirty = 1u;
        rebuild_strip_desc(s);
        return FN_STRIP_FILT_CONSUME;
    }
    return FN_STRIP_FILT_PASS;
}

uint32_t fn_strip_tick(struct fn_strip_state *s, uint32_t *info_buf) {
    if (s->awaiting_poll) {
        uint32_t snap[6];
        if (read_snapshot(s, snap) && snap[5] != FN_STRIP_ST_PENDING) {
            s->awaiting_poll = 0u;
            s->last_caption_row = 0u;
            s->caption_dirty = 1u;
        }
    }
    if (!s->active) return 0u;
    if (info_buf) {
        /* Z fc State 9 tick buffer: +0x08[0]=row0 valid, +0x08[1]=row1 valid,
         * +0x0C[0]=row0 idx, +0x0C[1]=row1 idx. */
        uint8_t *b = (uint8_t *)info_buf;
        b[8] = 1u;
        b[9] = (s->cand_slot != 0u) ? 1u : 0u;
        info_buf[3] = s->main_idx;
        info_buf[4] = s->cand_str;
    }
    return 1u;
}

static inline uint32_t append_ascii(char *dst, uint32_t pos, uint32_t cap, const char *src) {
    for (uint32_t i = 0; src[i] != '\0' && pos + 1u < cap; i++) {
        dst[pos++] = src[i];
    }
    dst[pos] = '\0';
    return pos;
}

static inline uint32_t append_u16(uint16_t *dst, uint32_t pos, uint32_t cap, uint16_t ch) {
    if (pos + 1u < cap) {
        dst[pos++] = ch;
        dst[pos] = 0u;
    }
    return pos;
}

static inline uint32_t append_ascii_to_u16(uint16_t *dst, uint32_t pos, uint32_t cap, const char *src) {
    for (uint32_t i = 0; src[i] != '\0' && pos + 1u < cap; i++) {
        dst[pos++] = (uint16_t)(uint8_t)src[i];
    }
    dst[pos] = 0u;
    return pos;
}

/* Append localized status tag using only HANS_FONT=2 verified glyphs:
 * 处理中 / 加载失败 / 未保存 / 无效 / 过期 / 无变化 / 已取消
 */
static inline uint32_t append_status_ascii(char *dst, uint32_t pos, uint32_t code, uint32_t is_fail_rc) {
    /* Inline byte writes avoid .rodata so linked .text is strictly PIC. */
    if (pos + 11u >= 64u) return pos;
    if (is_fail_rc) {
        if (code == FN_STRIP_RC_BUSY) {
            dst[pos++]=' '; dst[pos++]='['; dst[pos++]='B'; dst[pos++]='U';
            dst[pos++]='S'; dst[pos++]='Y'; dst[pos++]=']';
        } else if (code == FN_STRIP_RC_STALE) {
            dst[pos++]=' '; dst[pos++]='['; dst[pos++]='S'; dst[pos++]='T';
            dst[pos++]='A'; dst[pos++]='L'; dst[pos++]='E'; dst[pos++]=']';
        } else if (code == FN_STRIP_RC_INVALID) {
            dst[pos++]=' '; dst[pos++]='['; dst[pos++]='I'; dst[pos++]='N';
            dst[pos++]='V'; dst[pos++]='A'; dst[pos++]='L'; dst[pos++]='I';
            dst[pos++]='D'; dst[pos++]=']';
        } else if (code == FN_STRIP_RC_ACCEPTED) {
            dst[pos++]=' '; dst[pos++]='['; dst[pos++]='P'; dst[pos++]='E';
            dst[pos++]='N'; dst[pos++]='D'; dst[pos++]='I'; dst[pos++]='N';
            dst[pos++]='G'; dst[pos++]=']';
        }
        dst[pos] = '\0';
        return pos;
    }
    if (code == FN_STRIP_ST_PENDING) {
        dst[pos++]=' '; dst[pos++]='['; dst[pos++]='B'; dst[pos++]='U';
        dst[pos++]='S'; dst[pos++]='Y'; dst[pos++]=']';
    } else if (code == FN_STRIP_ST_LOAD_FAIL) {
        dst[pos++]=' '; dst[pos++]='['; dst[pos++]='F'; dst[pos++]='A';
        dst[pos++]='I'; dst[pos++]='L'; dst[pos++]=']';
    } else if (code == FN_STRIP_ST_UNSAVED) {
        dst[pos++]=' '; dst[pos++]='['; dst[pos++]='U'; dst[pos++]='N';
        dst[pos++]='S'; dst[pos++]='A'; dst[pos++]='V'; dst[pos++]='E';
        dst[pos++]='D'; dst[pos++]=']';
    }
    dst[pos] = '\0';
    return pos;
}

static inline void append_status_zh(uint16_t *dst, uint32_t pos, uint32_t code, uint32_t is_fail_rc) {
    dst[pos] = 0u;
    if (is_fail_rc) {
        if (code == FN_STRIP_RC_BUSY || code == FN_STRIP_RC_ACCEPTED) {
            pos = append_u16(dst, pos, 32u, ' ');
            pos = append_u16(dst, pos, 32u, 0x5904u); /* 处 */
            pos = append_u16(dst, pos, 32u, 0x7406u); /* 理 */
            pos = append_u16(dst, pos, 32u, 0x4E2Du); /* 中 */
        } else if (code == FN_STRIP_RC_STALE) {
            pos = append_u16(dst, pos, 32u, ' ');
            pos = append_u16(dst, pos, 32u, 0x8FC7u); /* 过 */
            pos = append_u16(dst, pos, 32u, 0x671Fu); /* 期 */
        } else if (code == FN_STRIP_RC_INVALID) {
            pos = append_u16(dst, pos, 32u, ' ');
            pos = append_u16(dst, pos, 32u, 0x65E0u); /* 无 */
            pos = append_u16(dst, pos, 32u, 0x6548u); /* 效 */
        }
        return;
    }
    if (code == FN_STRIP_ST_PENDING) {
        pos = append_u16(dst, pos, 32u, ' ');
        pos = append_u16(dst, pos, 32u, 0x5904u); /* 处 */
        pos = append_u16(dst, pos, 32u, 0x7406u); /* 理 */
        pos = append_u16(dst, pos, 32u, 0x4E2Du); /* 中 */
    } else if (code == FN_STRIP_ST_LOAD_FAIL) {
        pos = append_u16(dst, pos, 32u, ' ');
        pos = append_u16(dst, pos, 32u, 0x52A0u); /* 加 */
        pos = append_u16(dst, pos, 32u, 0x8F7Du); /* 载 */
        pos = append_u16(dst, pos, 32u, 0x5931u); /* 失 */
        pos = append_u16(dst, pos, 32u, 0x8D25u); /* 败 */
    } else if (code == FN_STRIP_ST_UNSAVED) {
        pos = append_u16(dst, pos, 32u, ' ');
        pos = append_u16(dst, pos, 32u, 0x672Au); /* 未 */
        pos = append_u16(dst, pos, 32u, 0x4FDDu); /* 保 */
        pos = append_u16(dst, pos, 32u, 0x5B58u); /* 存 */
    }
}

uint32_t fn_strip_format_caption(struct fn_strip_state *s, uint32_t row,
                                 void *out_buf, uint32_t *is_utf16_out) {
    uint32_t zh = is_zh_hans(s);
    if (row == 1u) {
        if (s->cand_slot == 0u) {
            ((char *)out_buf)[0] = '\0';
            if (is_utf16_out) *is_utf16_out = FN_STRIP_LBL_ASCII;
            return 0u;
        }
        const char *st = s->str_text[s->cand_str & 3u];
        if (zh) {
            uint16_t *u = (uint16_t *)out_buf;
            uint32_t p = 0u;
            p = append_u16(u, p, 32u, 0x5F3Au); /* 强 */
            p = append_u16(u, p, 32u, 0x5EA6u); /* 度 */
            p = append_u16(u, p, 32u, ':');
            p = append_u16(u, p, 32u, ' ');
            p = append_ascii_to_u16(u, p, 32u, st);
            if (is_utf16_out) *is_utf16_out = FN_STRIP_LBL_UTF16;
            return FN_STRIP_LBL_UTF16;
        }
        char *c = (char *)out_buf;
        uint32_t p = 0u;
        c[p++] = 'S'; c[p++] = 't'; c[p++] = 'r'; c[p++] = 'e';
        c[p++] = 'n'; c[p++] = 'g'; c[p++] = 't'; c[p++] = 'h';
        c[p++] = ':'; c[p++] = ' ';
        append_ascii(c, p, 64u, st);
        if (is_utf16_out) *is_utf16_out = FN_STRIP_LBL_ASCII;
        return FN_STRIP_LBL_ASCII;
    }

    uint32_t tmp[16];
    for (uint32_t i = 0; i < 16u; i++) tmp[i] = 0u;

    uint32_t enc = CALL_LABEL(s->fn_label, s->ctx, s->cand_slot, tmp, zh);
    uint32_t use_rc = (s->submit_rc == FN_STRIP_RC_BUSY ||
                       s->submit_rc == FN_STRIP_RC_STALE ||
                       s->submit_rc == FN_STRIP_RC_INVALID ||
                       s->awaiting_poll);
    uint32_t code = use_rc ? (s->awaiting_poll ? FN_STRIP_RC_ACCEPTED : s->submit_rc)
                           : s->poll_status;

    if (enc == FN_STRIP_LBL_UTF16) {
        uint16_t *src = (uint16_t *)tmp;
        uint16_t *dst = (uint16_t *)out_buf;
        uint32_t p = 0u;
        while (p < 31u && src[p] != 0u) { dst[p] = src[p]; p++; }
        if (p == 0u) {
            if (s->cand_slot == 0u && zh) {
                p = append_u16(dst, p, 32u, 0x5173u); /* 关 */
                p = append_u16(dst, p, 32u, 0x95EDu); /* 闭 */
            } else {
                char num[3];
                put_two_digits(num, s->cand_slot);
                num[2] = '\0';
                p = append_ascii_to_u16(dst, p, 32u, num);
            }
        }
        append_status_zh(dst, p, code, use_rc);
        if (is_utf16_out) *is_utf16_out = FN_STRIP_LBL_UTF16;
        return FN_STRIP_LBL_UTF16;
    }

    char *src = (char *)tmp;
    if (zh) {
        uint16_t *dst = (uint16_t *)out_buf;
        uint32_t p = 0u;
        if (src[0] == '\0') {
            if (s->cand_slot == 0u) {
                p = append_u16(dst, p, 32u, 0x5173u); /* 关 */
                p = append_u16(dst, p, 32u, 0x95EDu); /* 闭 */
            } else {
                char num[3];
                put_two_digits(num, s->cand_slot);
                num[2] = '\0';
                p = append_ascii_to_u16(dst, p, 32u, num);
            }
        } else {
            p = append_ascii_to_u16(dst, p, 32u, src);
        }
        append_status_zh(dst, p, code, use_rc);
        if (is_utf16_out) *is_utf16_out = FN_STRIP_LBL_UTF16;
        return FN_STRIP_LBL_UTF16;
    }

    char *dst = (char *)out_buf;
    uint32_t p = 0u;
    if (src[0] == '\0') {
        if (s->cand_slot == 0u) {
            p = append_ascii(dst, p, 64u, s->tile_text[0]);
        } else {
            char num[3];
            put_two_digits(num, s->cand_slot);
            num[2] = '\0';
            p = append_ascii(dst, p, 64u, num);
        }
    } else {
        p = append_ascii(dst, p, 64u, src);
    }
    append_status_ascii(dst, p, code, use_rc);
    if (is_utf16_out) *is_utf16_out = FN_STRIP_LBL_ASCII;
    return FN_STRIP_LBL_ASCII;
}

void fn_strip_cancel(struct fn_strip_state *s, uint32_t reason) {
    s->cancelled = 1u;
    s->cancel_reason = (uint8_t)reason;
    s->active = 0u;
    s->evf_suspend = 0u;
    s->pending_main_dir = 0;
    s->pending_sub_dir = 0;
    clear_overlay(s);
}

uint32_t fn_strip_exit(struct fn_strip_state *s) {
    if(!s->active && !s->overlay_visible) return 0;
    /* LCD<->EVF teardown while Fn stays physically held: keep candidate, no submit. */
    if (s->active && !s->cancelled && !s->submitted &&
        is_photo_mode(s) && is_fn_held(s)) {
        s->evf_suspend = 1u;
        clear_overlay(s);
        return 0u;
    }

    uint32_t did_submit = 0u;
    if (s->active && !s->cancelled && !s->submitted && is_photo_mode(s)) {
        uint32_t changed = (s->cand_slot != s->orig_slot) ||
                           (s->cand_slot != 0u && s->cand_str != s->orig_str);
        if (changed) {
            s->submitted = 1u;
            s->submit_count++;
            s->last_submit_gen = s->orig_gen;
            s->last_submit_slot = s->cand_slot;
            s->last_submit_str = s->cand_str;
            uint32_t rc = CALL_SUBMIT(s->fn_submit, s->ctx,
                                      s->orig_gen, s->cand_slot, s->cand_str);
            s->submit_rc = (uint8_t)rc;
            did_submit = 1u;
            if (rc == FN_STRIP_RC_ACCEPTED) {
                s->awaiting_poll = 1u;
            } else if (rc == FN_STRIP_RC_STALE) {
                uint32_t snap[6];
                read_snapshot(s, snap);
            }
        }
    }

    s->active = 0u;
    s->evf_suspend = 0u;
    s->pending_main_dir = 0;
    s->pending_sub_dir = 0;
    clear_overlay(s);
    return did_submit;
}

/* Native events are distinct from the internal filter enums. The C 1.81
 * 0x1030d758 predicate separates the two rear directions in each group.
 * S1 always passes through to stock after cancelling the candidate. */
uint32_t fn_native_action(struct fn_strip_state *s,uint32_t raw,uint32_t state) {
    if(!s->active) return 0;
    if(!is_photo_mode(s) || raw==FN_STRIP_ACT_S1_STOCK) {
        fn_strip_cancel(s,raw==FN_STRIP_ACT_S1_STOCK ? FN_STRIP_CANCEL_HALF : FN_STRIP_CANCEL_ABORT);
        return 0;
    }
    if(state!=9 || rd8(s->strip_state_addr+1)!=FN_STRIP_TYPE) return 0;
    uint32_t d=raw-0x46u;
    if(d>3) d=raw-0x82u;
    if(d>3) d=raw-0x89u;
    if(d>3) d=raw-0x98u;
    if(d>3) d=raw-0x9cu;
    if(d>3) return 0;
    uint32_t action=d<2 ? FN_STRIP_ACT_MAIN_CCW - d :
                    FN_STRIP_ACT_SUB_CW + (d-2);
    return fn_strip_dial_filter(s,action,state);
}

/* Native tick ABI (0x10309cc0), distinct from the simple test/UI poll.
 * At most one row transition per frame. Never pass an index as a pointer. */
uint32_t fn_native_tick(struct fn_strip_state *s, uint32_t *info) {
    if(!fn_strip_tick(s,0) || !info) return 0;
    uint32_t sub=!s->pending_main_dir;
    if(sub && !s->pending_sub_dir) return 0;
    uint8_t *b=(uint8_t *)info;
    uint32_t index=sub?s->cand_str:s->main_idx;
    info[0]=sub?0:(uint32_t)s->pending_main_dir;
    info[1]=sub?(uint32_t)s->pending_sub_dir:0;
    b[8]=sub+1;
    b[0x1c]=(s->reserved>>(sub*8))&255;
    b[0x1e]=index;
    b[0x20]=sub?4:s->valid_count;
    if(sub) s->pending_sub_dir=0;
    else s->pending_main_dir=0;
    s->reserved=(s->reserved&~(255u<<(sub*8)))|(index<<(sub*8));
    return index!=b[0x1c];
}

void fn_caption_widget(struct fn_strip_state *s) {
    uint32_t enc = 0u;
    uint32_t row = (s->last_caption_row && s->cand_slot != 0u) ? 1u : 0u;
    fn_strip_format_caption(s, row, s->utf16_buf, &enc);
    uint32_t slot = row ? 281u : 279u;
    uint32_t style = enc ? 59u : 101u;
    uint32_t write = enc ? 0x1044cf1fu : 0x1044cec3u;
    ((void (*)(void *, uint32_t, uint32_t))(uintptr_t)write)(s->utf16_buf, slot, style);
    if (enc && rd32(0xc20143a8u + 59u * 16u) == 0x02642413u) wr8(0xc20143a8u + 59u * 16u, 2u);
    uint32_t w = ((uint32_t (*)(uint32_t, uint32_t))0x1044c1d5u)(0x100u, 0xc2019650u);
    if (w) {
        typedef void (*widget_set)(uint32_t, uint32_t, uint32_t);
        ((widget_set)0x1044c687u)(w, 0u, 0u);
        ((widget_set)0x1044c687u)(w, slot, 2u);
    }
    s->caption_dirty = 0u;
}
