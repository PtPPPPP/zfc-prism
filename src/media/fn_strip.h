/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community */
/* Copyright (c) 2026 Wonder Lantern Z30 contributors */
/* Adapted from WonderLantern/wonder-lantern-z30 (697a78a)
 * src/z30_extensions/features/photo/{fn_zebra,fn_lut_strip}.py
 * for Nikon Z fc C 1.81 (single Fn button, Photo LUT quick-adjust strip).
 */
#ifndef ZFC_FN_STRIP_H
#define ZFC_FN_STRIP_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Z fc C 1.81 verified firmware coordinates (single Fn button). */
#define FN_STRIP_KEY_FN          0x1045u
#define FN_STRIP_KEY_LANG        0x1400u
#define FN_STRIP_LANG_ZH_HANS    26u

#define FN_STRIP_MODE_ADDR       0xC2016C84u /* +0x40 byte: 0=photo, non-zero=movie */
#define FN_STRIP_MODE_OFF        0x40u
#define FN_STRIP_HOLD_ADDR       0xC200A9D4u /* u16 bit 0x4000 = Fn physically held */
#define FN_STRIP_HOLD_MASK       0x4000u

#define FN_STRIP_BIND_MODE       0x19u
#define FN_STRIP_UI_MODE         0x18u
#define FN_STRIP_1A0B            0x17u
#define FN_STRIP_TYPE            0x19u

#define FN_STRIP_PROP_GET        0x1045D964u
#define FN_STRIP_PROP_SET        0x1045D970u

#define FN_STRIP_DESC_ADDR       0xC2019580u
#define FN_STRIP_ROW0_GEO        0xC2019510u
#define FN_STRIP_ROW1_GEO        0xC2019538u
#define FN_STRIP_STATE_ADDR      0xC182C858u
#define FN_STRIP_DIAL_ICON_REAR  0x1082u
#define FN_STRIP_DIAL_ICON_FRONT 0x1081u

/* Agreed dial / shutter action codes (State 9 strip). */
#define FN_STRIP_ACT_MAIN_CW     0x13u
#define FN_STRIP_ACT_MAIN_CCW    0x14u
#define FN_STRIP_ACT_SUB_CW      0x53u
#define FN_STRIP_ACT_SUB_CCW     0x54u
#define FN_STRIP_ACT_HALF_PRESS  0xA0u /* S1 half-press sentinel passed by hook */
#define FN_STRIP_ACT_S1_STOCK    0x53u /* Raw S1 compare in 0x102F4C4A */

/* Filter return codes. */
#define FN_STRIP_FILT_PASS       0u
#define FN_STRIP_FILT_CONSUME    1u
#define FN_STRIP_FILT_CANCEL     2u

/* Cancel reasons. */
#define FN_STRIP_CANCEL_HALF     1u
#define FN_STRIP_CANCEL_MODE     2u
#define FN_STRIP_CANCEL_ABORT    3u

/* Snapshot status values. */
#define FN_STRIP_ST_READY        0u
#define FN_STRIP_ST_PENDING      1u
#define FN_STRIP_ST_LOAD_FAIL    2u
#define FN_STRIP_ST_UNSAVED      3u

/* Submit return codes. */
#define FN_STRIP_RC_NO_CHANGE    0u
#define FN_STRIP_RC_ACCEPTED     1u
#define FN_STRIP_RC_BUSY         2u
#define FN_STRIP_RC_STALE        3u
#define FN_STRIP_RC_INVALID      4u
#define FN_STRIP_RC_NONE         0xFFu

/* Label encodings. */
#define FN_STRIP_LBL_ASCII       0u
#define FN_STRIP_LBL_UTF16       1u

/* Independent 8.3 config file: A:\ZFC\FNCFG.BIN (32 bytes, separate from LUTCFG/FXCFG/CAPCFG). */
#define FN_STRIP_CFG_MAGIC       0x31534E46u /* "FNS1" */
#define FN_STRIP_CFG_VERSION     1u
#define FN_STRIP_CFG_BYTES       32u

#define FN_STRIP_MAX_SLOTS       17u /* 00 (OFF) + 01..16 */
#define FN_STRIP_STR_COUNT       4u  /* 0=100%, 1=75%, 2=50%, 3=25% */

/* State struct shared between C runtime, fn_strip.py loader, and tests.
 * All callback addresses are even Thumb entry points; caller sets bit 0.
 */
struct fn_strip_state {
    /* +0x00: Agreed backend callback contract (u32 ctx, even Thumb entries). */
    uint32_t ctx;
    uint32_t fn_snapshot;   /* uint32_t (ctx, uint32_t out[6]) -> 0/1 */
    uint32_t fn_submit;     /* uint32_t (ctx, gen, slot, str_idx) -> 0..4 */
    uint32_t fn_label;      /* uint32_t (ctx, slot, void *out64, zh) -> 0/1 */

    /* +0x10: Platform hooks/addresses (default to verified C 1.81 addresses). */
    uint32_t fn_prop_get;
    uint32_t fn_prop_set;
    uint32_t mode_addr;
    uint32_t hold_addr;
    uint32_t desc_addr;
    uint32_t row0_geo_addr;
    uint32_t row1_geo_addr;
    uint32_t strip_state_addr;

    /* +0x30: Shadow assignment & config persistence flags. */
    uint8_t  shadow_assigned;
    uint8_t  cfg_loaded;
    uint8_t  cfg_dirty;
    uint8_t  active;

    /* +0x34: Session & overlay guard flags. */
    uint8_t  submitted;
    uint8_t  cancelled;
    uint8_t  evf_suspend;
    uint8_t  awaiting_poll;

    /* +0x38: Feedback & candidate scalars. */
    uint8_t  submit_rc;
    uint8_t  poll_status;
    uint8_t  overlay_visible;
    uint8_t  cancel_reason;

    /* +0x3C: Baseline snapshot captured on open. */
    uint32_t orig_gen;
    uint32_t orig_mask;
    uint32_t orig_slot;
    uint32_t orig_str;
    uint32_t orig_np3;
    uint32_t last_status;

    /* +0x54: Candidate selection (edits only while holding Fn). */
    uint32_t cand_slot;
    uint32_t cand_str;
    uint32_t saved_str;
    uint32_t valid_count;
    uint32_t main_idx;
    int32_t  pending_main_dir;
    int32_t  pending_sub_dir;

    /* +0x70: Stats for diagnostics/tests. */
    uint32_t submit_count;
    uint32_t snapshot_count;
    uint32_t last_submit_gen;
    uint32_t last_submit_slot;
    uint32_t last_submit_str;
    uint32_t reserved;

    /* +0x88: Valid slot table: valid_slots[0]=0, followed by set bits 1..16. */
    uint8_t  valid_slots[FN_STRIP_MAX_SLOTS];
    uint8_t  last_caption_row; /* +0x99: 0=main/LUT name, 1=sub/strength */
    uint8_t  caption_dirty;    /* +0x9A: 1=widget refresh needed */
    uint8_t  pad0;             /* +0x9B */

    /* +0x9C: Native mode-3 ASCII tile descriptors (zero unlicensed PNGs). */
    uint32_t row0_ptrs[FN_STRIP_MAX_SLOTS];
    uint32_t row1_ptrs[FN_STRIP_STR_COUNT];
    uint32_t sub_descs[FN_STRIP_MAX_SLOTS][5];

    /* String buffers (writable RAM, zero .rodata dependency). */
    char     tile_text[FN_STRIP_MAX_SLOTS][4];
    char     str_text[FN_STRIP_STR_COUNT][8];
    char     cap_buf[64];
    uint16_t utf16_buf[32];
};

_Static_assert(sizeof(struct fn_strip_state) <= 832, "installer allocation");
_Static_assert(offsetof(struct fn_strip_state, ctx) == 0x00, "ctx offset");
_Static_assert(offsetof(struct fn_strip_state, fn_snapshot) == 0x04, "fn_snapshot offset");
_Static_assert(offsetof(struct fn_strip_state, fn_submit) == 0x08, "fn_submit offset");
_Static_assert(offsetof(struct fn_strip_state, fn_label) == 0x0C, "fn_label offset");
_Static_assert(offsetof(struct fn_strip_state, fn_prop_get) == 0x10, "fn_prop_get offset");
_Static_assert(offsetof(struct fn_strip_state, shadow_assigned) == 0x30, "shadow_assigned offset");
_Static_assert(offsetof(struct fn_strip_state, active) == 0x33, "active offset");
_Static_assert(offsetof(struct fn_strip_state, submitted) == 0x34, "submitted offset");
_Static_assert(offsetof(struct fn_strip_state, cancelled) == 0x35, "cancelled offset");
_Static_assert(offsetof(struct fn_strip_state, evf_suspend) == 0x36, "evf_suspend offset");
_Static_assert(offsetof(struct fn_strip_state, awaiting_poll) == 0x37, "awaiting_poll offset");
_Static_assert(offsetof(struct fn_strip_state, orig_gen) == 0x3C, "orig_gen offset");
_Static_assert(offsetof(struct fn_strip_state, cand_slot) == 0x54, "cand_slot offset");
_Static_assert(offsetof(struct fn_strip_state, valid_slots) == 0x88, "valid_slots offset");
_Static_assert(offsetof(struct fn_strip_state, last_caption_row) == 0x99, "last_caption_row offset");
_Static_assert(offsetof(struct fn_strip_state, caption_dirty) == 0x9A, "caption_dirty offset");
_Static_assert(offsetof(struct fn_strip_state, row0_ptrs) == 0x9C, "row0_ptrs offset");
_Static_assert(offsetof(struct fn_strip_state, sub_descs) == 0xF0, "sub_descs offset");

/* Exported freestanding Thumb-2 API. */
void     fn_strip_init_state(struct fn_strip_state *s,
                             uint32_t ctx, uint32_t snapshot,
                             uint32_t submit, uint32_t label);
uint32_t fn_strip_is_assigned(struct fn_strip_state *s);
void     fn_strip_menu_select(struct fn_strip_state *s);
void     fn_strip_menu_clear(struct fn_strip_state *s);
uint32_t fn_strip_bind_mode(struct fn_strip_state *s, uint32_t key);
void     fn_strip_cfg_encode(const struct fn_strip_state *s, uint8_t out32[32]);
uint32_t fn_strip_cfg_decode(struct fn_strip_state *s, const uint8_t in32[32]);
uint32_t fn_strip_open(struct fn_strip_state *s);
uint32_t fn_strip_dial_filter(struct fn_strip_state *s, uint32_t action, uint32_t ui_state);
uint32_t fn_strip_tick(struct fn_strip_state *s, uint32_t *info_buf);
uint32_t fn_strip_format_caption(struct fn_strip_state *s, uint32_t row,
                                 void *out_buf, uint32_t *is_utf16_out);
void     fn_strip_cancel(struct fn_strip_state *s, uint32_t reason);
uint32_t fn_strip_exit(struct fn_strip_state *s);

#ifdef __cplusplus
}
#endif

#endif /* ZFC_FN_STRIP_H */
