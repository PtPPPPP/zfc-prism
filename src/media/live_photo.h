// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Wonder Lantern Z30 contributors
// https://github.com/WonderLantern/wonder-lantern-z30
// Nikon Z fc C 1.81 port of Live Photo (derived from wonder-lantern-z30
// research/live_photo/live_photo.c and wonder-lantern-z5 C140, MIT).
#pragma once

#include <stddef.h>
#include <stdint.h>

typedef uint32_t u32;
typedef uint8_t u8;

#define LP_WORD(p)  (*(volatile u32 *)(uintptr_t)(p))
#define LP_BYTE(p)  (*(volatile u8 *)(uintptr_t)(p))
#define LP_SHORT(p) (*(volatile uint16_t *)(uintptr_t)(p))
#define LP_FW(a, ret, ...)  ((ret (*)(__VA_ARGS__))(uintptr_t)((a) | 1u))
#define LP_ARM(a, ret, ...) ((ret (*)(__VA_ARGS__))(uintptr_t)(a))
#define LP_LOAD(p)  __atomic_load_n(&(p), __ATOMIC_ACQUIRE)
#define LP_STORE(p, v) __atomic_store_n(&(p), (v), __ATOMIC_RELEASE)
#define LP_FENCE()  __atomic_thread_fence(__ATOMIC_SEQ_CST)

// Verified Nikon Z fc C 1.81 RAM coordinates.
#define LP_NOW           LP_WORD(0xc18ebb60u)      // tk_get_otm operating ms (low 32 bits)
#define LP_PROFILE       LP_BYTE(0xc265d2e4u)
#define LP_POOL_BASE(id) LP_WORD(0xc265d1a4u + (id) * 4u)
#define LP_P3_HANDLE     LP_WORD(0xc18c7fd0u)      // 0xc18c7fc8 + 8: dynamic P3 Pool 16 lease
#define LP_PHASE         LP_BYTE(0xc18a9e01u)      // CaptureService: 9 = live view idle (+0x01)
#define LP_KEEP_P3       LP_BYTE(0xc18a9e2eu)      // CaptureService: non-zero locks P3 (+0x2e)
#define LP_PENDING       LP_WORD(0xc18aa618u)      // CAP (0xc18aa5d8) + 0x40
#define LP_FILE_SLOT     0xc18895c0u
#define LP_CAPSVC_QUEUE  0xc239ca24u
#define LP_CAPSVC_FLAG   0xc239c9f0u
#define LP_ENC           0xc180888cu               // +0 state, +4 event obj, +8/+c callbacks
#define LP_ENC_ACK       0xc1d6f6e8u               // raw event flag handle at +0
#define LP_UI_PHASE      LP_BYTE(0xc1823d37u)      // 1 or 2 = UI service active
#define LP_VIEW_KIND     LP_BYTE(0xc182cf20u)      // 0, 0x12, 0x15 = photo live view
#define LP_OVERLAY_BUSY0 LP_WORD(0xc2016b20u)      // 0xc2016a78 + 0xa8 (widget 0x2d)
#define LP_OVERLAY_BUSY1 LP_WORD(0xc2016b14u)      // 0xc2016a78 + 0x9c (widget 0x2a)

// Pool 16 (variable-block 0x10) physical range in C 1.81; dynamic ID34 (36 MiB)
// and ID30 (88 MiB) are carved together (0x7c00000 B) by 0x1013f740 on P3 entry.
#define LP_POOL16_LO     0xd4e00000u
#define LP_POOL16_HI     0xe55e8000u
#define LP_ID34_BYTES    0x02400000u

// Verified Nikon Z fc C 1.81 firmware entrypoints.
#define LP_FN_SLEEP        0x10217026u
#define LP_FN_ATTR         0x101875d2u
#define LP_FN_KEYS_PTR     0x101f2cecu
#define LP_FN_ZERO         0x1019890cu
#define LP_FN_COPY_ARM     0x101989bcu             // ARM mode
#define LP_FN_CLEAN_ARM    0x1002c1e4u             // ARM mode
#define LP_FN_INVAL_ARM    0x1002c20cu             // ARM mode
#define LP_FN_HEAP         0x1020da74u
#define LP_FN_RELEASE      0x1020da86u
#define LP_FN_DMA          0x101e072eu
#define LP_FN_CARD_READY   0x10198112u
#define LP_FN_TASK_CREATE  0x10216f52u
#define LP_FN_TASK_START   0x101989a2u
#define LP_FN_EVENT_SET    0x101989a8u             // +0x20 wrapper (CAPSVC_FLAG, WORD(ENC+4))
#define LP_FN_EVENT_WAIT   0x10198b82u             // raw handle at +0 (ENC_ACK)
#define LP_FN_EVENT_CLEAR  0x10198b3eu             // raw handle at +0 (ENC_ACK)
#define LP_FN_P3_INIT_REQ  0x10150edau
#define LP_FN_P3_CHECK     0x10140356u
#define LP_FN_P3_COMMIT    0x101403c2u
#define LP_FN_P3_LEAVE     0x10162fc8u
#define LP_FN_CAPSVC_PUSH  0x1006e334u
#define LP_FN_CLK_ON       0x10514e58u
#define LP_FN_CLK_OFF      0x10514ed6u
#define LP_FN_ENC_CB       0x102ba478u
#define LP_FN_ENC_OPEN     0x102ba47cu
#define LP_FN_ENC_STOP     0x102ba480u
#define LP_FN_ENC_KICK     0x102ba48cu
#define LP_FN_ENC_SUBMIT   0x102ba490u
#define LP_FN_ENC_ACK      0x102ba494u
#define LP_FN_FILE_OPEN    0x102c63d4u
#define LP_FN_FILE_CLOSE   0x102c63feu
#define LP_FN_FILE_READ    0x102c644au
#define LP_FN_FILE_WRITE   0x102c647au
#define LP_FN_FILE_SEEK    0x102c64a8u
#define LP_FN_FILE_DELETE  0x10337270u
#define LP_FN_DCF_FROM_ID  0x10459e20u
#define LP_FN_DCF_GET_PATH 0x1045a182u
#define LP_FN_DCF_RELEASE  0x10459b00u

#define LP_HALF            0x80000000u
#define LP_FULL            0x40000000u

#define LP_ID1D_STRIDE     0x339800u
#define LP_ID1D_BYTES      (5u * LP_ID1D_STRIDE)
#define LP_ID2E_BYTES      (192u << 20)
#define LP_STAGE           0x900000u
#define LP_STAGE_STRIDE    0x2fe000u
#define LP_STAGE_UV        0x200000u
#define LP_STAGES          9u
#define LP_SQUARE          ((1088u << 16) | 1632u)
#define LP_STOCK           ((1080u << 16) | 1920u)
#define LP_GOP             15u
#define LP_CLIP_FRAMES     72u
#define LP_MAX_MS          20000u
#define LP_MIN_FRAMES      10u
#define LP_AUS             256u
#define LP_IO              0x40000u
#define LP_NALS            1024u
#define LP_HEAD            1024u
#define LP_TRACE_ENTRIES   512u
#define LP_MAGIC           0x3150564cu             // "LVP1"
#define LP_LOG_MAGIC       0x314c504cu             // "LPL1"
#define LP_LOG_TRACE_MAX   64u
#define LP_LOG_BYTES       (128u + LP_LOG_TRACE_MAX * 32u)
#define LP_CFG_BYTES       32u
#define LP_STATE_SIZE      24576u

enum lp_mode { LP_OFF = 0, LP_PROBE = 1, LP_LIVE = 2 };
enum lp_step { LP_IDLE, LP_ENTERING, LP_RECORDING, LP_STOPPING, LP_LEAVING, LP_WAIT_JPEG, LP_SAVING };
enum lp_result {
    LP_R_NONE, LP_R_SAVED, LP_R_PROBE_OK, LP_R_NO_FRAMES, LP_R_NOT_READY, LP_R_LOW_MEMORY,
    LP_R_ENTER, LP_R_ENCODER, LP_R_TOO_SHORT, LP_R_NO_JPEG, LP_R_CLIP, LP_R_WRITE, LP_R_LONG
};
enum lp_p3 { LP_P3_OK = 1, LP_P3_REFUSED, LP_P3_PARTIAL, LP_P3_RETRY, LP_P3_MOVIE, LP_P3_QUEUE, LP_P3_TIMEOUT };
enum lp_trace_type {
    LP_T_SESSION = 1, LP_T_REFUSED, LP_T_P3, LP_T_POOLS, LP_T_PROBE, LP_T_SLOT, LP_T_STOP,
    LP_T_CLIP, LP_T_SAVED, LP_T_RESULT, LP_T_FAULT, LP_T_FEED, LP_T_FILE, LP_T_EVENT, LP_T_SHAPE,
    LP_T_NO_IDR
};

struct lp_part { u32 addr, bytes; };
struct lp_nal { u32 at, len; };
struct lp_sample { u32 first, count, bytes, idr; };
struct lp_shape { u32 size, pitch, uv; };

struct live {
    // 64-byte header populated by src/zfc_prism/loader/live_photo.py.
    u32 callback, probe_path, cfg_path, pre_mode_ptr;
    struct lp_part xmp[5];
    u32 osd_color, log_path;
    // DMA cache-line-aligned config buffer (A:\ZFC\LPV.BIN).
    u32 cfg[16];
    // Persistent across sessions (cleared only by lp_init).
    u32 magic, mode, installed, step, result, hold, owned, sessions, saved, fps10;
    u32 task[8], config[7];
    u32 held, held_since, latched, retry_at, retries;
    u32 osd_fb[2], osd_col[2], osd_next, osd_draws;
    // CaptureService profile switch synchronization.
    u32 gen, p3_done, p3_running, p3_rc;
    // Hook switches and observations.
    u32 armed, watch, photo_id, other_id;
    u32 square, stopping;
    // Per-session state (cleared at session start up to trace_head).
    u32 wr, prev[4], ring[16], pub[16], calls;
    struct lp_shape was[4], shape[16], frame;
    u32 id1d, id2e, id34, rd, first;
    u32 returned, stopped, error, batches, au_count, ack_head, ack_tail, acks[16];
    struct lp_part head;
    struct lp_part au[LP_AUS], src[LP_AUS];
    u32 fed, real, stage, last, kick_at, kicks, copy_errors, rate;
    u32 clip_raw, clip, clip_lo, clip_first, clip_count, clip_head;
    u32 key_us;
    u32 trace_head[4], trace[LP_TRACE_ENTRIES * 8];
    u32 deferred_at, old_cb0, old_cb1, closing;
    u32 exported_seq, exported_at;
    u32 view_ptr, view_export_fn, view_evf_seen, view_exported_at;
};

_Static_assert(offsetof(struct live, log_path) == 60u, "lp log_path offset");
_Static_assert(offsetof(struct live, cfg) == 64, "DMA line");
_Static_assert(offsetof(struct live, mode) == 132u, "lp mode offset");
_Static_assert(sizeof(struct live) <= LP_STATE_SIZE, "live photo state allocation");
