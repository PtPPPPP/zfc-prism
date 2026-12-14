/* Offline, explicit-call experiment. A single caller owns all private storage
 * until the test finishes. This does not allocate or claim any camera plane. */
#include "photo_frame.h"
#include <stddef.h>

struct co_params {
    uint8_t prefix[0x18], mode, reserved;
    uint16_t width, height;
    uint8_t internal[0x70 - 0x1e];
    uint8_t *y, *c;
    uint32_t ys, cs;
    uint8_t tail[0x38];
};
_Static_assert(sizeof(struct co_params) == 0xb8, "C 1.81 parameter size");
_Static_assert(offsetof(struct co_params, y) == 0x70, "C 1.81 plane offset");

/* Supplied by the isolated fixture. A new job starts with published == 0.
 * The caller must never recycle the copy while a submission is outstanding. */
struct stage_job {
    struct co_params *params;
    uint8_t *copy;
    unsigned capacity, y_length, c_length, published;
};

static int span(const void *p, unsigned n)
{
    return p && n && n <= UINTPTR_MAX - (uintptr_t)p;
}

static int separate(const void *a, unsigned an, const void *b, unsigned bn)
{
    return (uintptr_t)a + an <= (uintptr_t)b || (uintptr_t)b + bn <= (uintptr_t)a;
}

int stage_nv16_copy(const uint8_t *cube, unsigned length, struct stage_job *job)
{
    if (length != 14739 || !span(cube, length) ||
        !span(job, sizeof *job) || ((uintptr_t)job & 3) || job->published)
        return 0;
    struct co_params *p = job->params;
    uint8_t *out = job->copy;
    if (!span(p, sizeof *p) || ((uintptr_t)p & 3) || !span(out, job->capacity) ||
        ((uintptr_t)out & 63) || p->mode != 1 || !p->height || !p->width ||
        (p->width & 1) || p->ys != p->width || p->cs != p->width)
        return 0;
    unsigned n = (unsigned)p->width * p->height;
    if (n > job->capacity / 2 || n > job->y_length || n > job->c_length ||
        !span(p->y, job->y_length) || !span(p->c, job->c_length))
        return 0;

    const void *base[] = {job, p, cube, out, p->y, p->c};
    unsigned size[] = {sizeof *job, sizeof *p, length, job->capacity, job->y_length, job->c_length};
    for (unsigned i = 1; i < 6; ++i)
        for (unsigned j = 0; j < i; ++j)
            if (!separate(base[i], size[i], base[j], size[j]))
                return 0;

    for (unsigned i = 0; i < n; ++i) {
        out[i] = p->y[i];
        out[n+i] = p->c[i];
    }
    struct nv16_frame frame = {out, out+n, n, n, p->width, p->height, p->ys, p->cs};
    if (!apply_lut17_nv16_full601(cube, length, &frame))
        return 0;
    /* Only redirect the test's private parameters after both planes are ready.
     * No DMA handoff or camera cache maintenance is implied. */
    p->y = out;
    p->c = out+n;
    job->published = 1;
    return 1;
}
