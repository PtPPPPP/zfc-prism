// SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
// Copyright (c) 2026 Wonder Lantern Z30 contributors, https://github.com/WonderLantern/wonder-lantern-z30.
// See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
#pragma once
// A controller supplies proven exposure identities. Never infer ownership from
// the shutter level, a return code, or merely seeing an arbitrary JPEG.
#include <stdint.h>
#include <stddef.h>

typedef uint32_t u32;
typedef uint8_t u8;
#define WORD(p) (*(volatile u32 *)(uintptr_t)(p))
#define BYTE(p) (*(volatile u8 *)(uintptr_t)(p))
#define FW(a,ret,...) ((ret (*)(__VA_ARGS__))(uintptr_t)((a)|1u))
#define LOAD(p) __atomic_load_n(&(p), __ATOMIC_ACQUIRE)
#define STORE(p,v) __atomic_store_n(&(p), (v), __ATOMIC_RELEASE)
#define SDK_OK 0x04370080u
#define FILE_SLOT 0xc18895c0u
#define FILLER 0xc2890588u
#define MAX_JOBS 64u
#define SLOTS 5u
#define MAGIC 0x314a5150u
#define CANCEL 0xffffffffu
#define JPEG_POOL 16u
#define POOL (0xc1d8cde0u + JPEG_POOL*0x2f70u)
#define POOL_UNIT 0x34c800u
#define FRAME_BYTES (4u*POOL_UNIT)       // 13.8 MB: a Fine L JPEG at high ISO is about 10 MB
#define WINDOW 500u                      // about five frames at the measured 90 ms
#define STOCK_WORK 0x7c00000u
#define COPY(dst,src,n) ((void (*)(void *, const void *, u32))0x101989bcu)((void *)(dst),(const void *)(src),(n))

enum phase { IDLE, LIVE, SEALED, FINISHED, FAULT };
enum state { TRACKED, QUEUED, COPYING, CAPTURED, FORWARDED, RETIRED, NATIVE_DONE, WRITING, SAVED, CANCELLED };
enum outcome { OK, BUSY, INVALID, STOP, IO_ERROR, TIMEOUT, DONE, NO_MEMORY, REFUSED, STARTED };
struct block { u32 lease, node, address, capacity; };
struct stamp {
    u32 epoch, request, owner, info, id, lease, tick;
};
struct job {
    struct stamp tag;
    u32 state, slot, bytes;
    u8 date[12], dimensions[4], detail[2], scene, flag;
};
// Supplied by the exposure producer, never inferred from a file-task arrival.
// The offline driver publishes owner/id before sequence and keeps this cell
// alive through drain. No production address has yet been proven for it.
struct capture_source {
    u32 media, admitted, sequence, owner, id;
};
#define CAP 0xc18aa5d8u
#define HALF 0x80000000u
#define FULL 0x40000000u
#define BURST (MAX_JOBS-8u)

struct queue {
    // Controller configuration and passive counters survive batch reset.
    u32 mode, path, measured, events, sw0, icon, limit, guard;
    u32 sdk, callback, pending, icon_fb[2], icon_col[2], icon_meta, cfg[16];
    u32 magic, phase, epoch, origin, window, arena, stride, edge;
    u32 count, retired, cached, dropped, saved, cancelled, post, fault;
    u32 active, lock, worker, expected, sealed_at, cursor, active_limit, media;
    struct block blocks[SLOTS];
    struct job jobs[MAX_JOBS];
    u8 info[0x265c];
    struct capture_source *source;
    u32 complete, stopping, terminal;
};
_Static_assert(offsetof(struct queue,cfg)==64, "DMA line");
_Static_assert(sizeof(struct queue)<=16384, "queue arena");
struct part { u32 addr, logical, pad; };
