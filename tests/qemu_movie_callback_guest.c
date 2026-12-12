/* Offline timing fixture. Only the MP4 sample table helper runs from the stock ROM. */
#include <stdint.h>
#include "profile.h"

extern void window_open(uint32_t frame, uint32_t low, uint32_t high);
extern void window_done(uint32_t frame, uint32_t low, uint32_t high);
extern void clip_stop(uint32_t frame, uint32_t low, uint32_t high);
static uint32_t context[512], sizes[FRAME_COUNT], times[2 * FRAME_COUNT];
static uint32_t offsets[2 * FRAME_COUNT], sync_entries[FRAME_COUNT];

/* This function is called by both stock submission paths in the Unicorn test. */
typedef int (*sample_fn)(void *, unsigned, unsigned, unsigned, unsigned, unsigned *);
static const sample_fn add_sample = (sample_fn)0x10449d07;

static uint64_t counter(void)
{
    uint32_t lo, hi;
    __asm__ volatile("mrrc p15, 0, %0, %1, c14" : "=r"(lo), "=r"(hi));
    return ((uint64_t)hi << 32) | lo;
}

static void mark(void (*event)(uint32_t, uint32_t, uint32_t), unsigned frame)
{
    uint64_t t = counter();
    event(frame, (uint32_t)t, (uint32_t)(t >> 32));
}

static __attribute__((noreturn)) void finish(unsigned code)
{
    unsigned args[] = {0x20026, code};
    register unsigned r0 __asm__("r0") = 0x20;
    register void *r1 __asm__("r1") = args;
    __asm__ volatile("svc 0x123456" : "+r"(r0) : "r"(r1) : "cc", "memory");
    for (;;) {}
}

static void submit(unsigned i)
{
    unsigned extra = 0;
    if (add_sample(context, profile[i].size, profile[i].duration, 0, profile[i].key, &extra))
        finish(2);
}

void guest_main(void)
{
    context[0x204/4] = (uintptr_t)times;
    context[0x230/4] = (uintptr_t)sizes;
    context[0x26c/4] = (uintptr_t)offsets;
    context[0x280/4] = (uintptr_t)sync_entries;
    context[0x444/4] = FRAME_COUNT + 1;
    uint64_t origin = counter();
    for (unsigned i = 0; i < FRAME_COUNT; ++i) {
        while (counter() - origin < profile[i].ticks) {}
        mark(window_open, i + 1);
        if (DELAY_ONE && i == FRAME_COUNT/2 + 1)
            submit(i - 1);
        if (!DELAY_ONE || i != FRAME_COUNT/2)
            submit(i);
        mark(window_done, i + 1);
    }
    while (counter() - origin < STOP_TICKS) {}
    mark(clip_stop, FRAME_COUNT);
    finish(context[0x464/4] == FRAME_COUNT ? 0 : 3);
}
