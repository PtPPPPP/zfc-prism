/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * https://github.com/WonderLantern/wonder-lantern-z30 */
#pragma once
#include <stdint.h>

/* Z fc C 1.81. Function pointers include the Thumb bit except ARM cache ops. */
typedef int32_t (*bus_fn)(uint32_t);
typedef int32_t (*bus_xfer_fn)(uint32_t, void *);
#define BUS_OPEN  ((bus_fn)0x101DCF31u)
#define BUS_CLOSE ((bus_fn)0x101DCF73u)
#define BUS_XFER  ((bus_xfer_fn)0x101DCFADu)
#define IMU_ROOT ((volatile uint8_t *)0xC1807DDCu)
#define MOVFS_HOLDER ((volatile uint32_t *)0xC1810F14u)
#define FF_COPY 0xC29015B8u
#define FF_TS (FF_COPY + META_TS)
#define REC_COUNT ((volatile uint32_t *)0xC18CA7F0u)
#define META_TS 0x1758u
#define LIVE_FOCAL ((volatile uint32_t *)0xC2016FF4u)
#define ZF_OPEN   ((zf_open_fn)0x102C63D5u)
#define ZF_READ   ((zf_rw_fn)0x102C644Bu)
#define ZF_WRITE  ((zf_rw_fn)0x102C647Bu)
#define ZF_SEEK   ((zf_seek_fn)0x102C64D7u)
#define ZF_CLOSE  ((zf_fd_fn)0x102C63FFu)
#define ZF_REMOVE ((zf_path_fn)0x102C655Bu)
#define barrier() __asm__ volatile("dmb sy" ::: "memory")

static inline uint64_t time_us(void)
{
    uint64_t t;
    ((void (*)(uint64_t *))0x101D6709u)(&t);
    return t;
}

/* Inline strings are PC relative. GAS emits $d / $t mapping symbols. */
#define STR(s) ({ const char *str_; __asm__ ("adr.w %0, 1f\n b 2f\n .balign 4\n" \
    "1: .asciz " #s "\n .balign 2\n 2:" : "=r"(str_)); str_; })
