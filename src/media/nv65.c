#include <stdint.h>
#include <stddef.h>

/* This independent path generates a finished private copy directly. No DMA. */
#include "nv65.h"
extern void nv65_pairs(const void *,const void *,const void *,void *,void *,unsigned);

int nv65_run(const void *table, unsigned bytes, struct request *r) {
    if (!r || ((uintptr_t)r & 3) || r->state || bytes != TABLE_BYTES ||
        !table || ((uintptr_t)table & 3) || !r->pixels || (r->pixels & 1) ||
        r->pixels > r->in_size || r->pixels > r->out_size)
        return 0;
    const void *b[] = {r,table,r->y,r->uv,r->dy,r->duv};
    unsigned len[] = {sizeof *r, bytes,r->in_size,r->in_size,r->out_size,r->out_size};
    for (unsigned i=0; i<6; ++i) {
        uintptr_t a=(uintptr_t)b[i];
        if (!a || (i>=4 && (a&63)) || len[i] > UINTPTR_MAX-a) return 0;
        for (unsigned j=0; j<i; ++j) {
            uintptr_t p=(uintptr_t)b[j];
            if (a < p+len[j] && p < a+len[i]) return 0;
        }
    }
    /* One owner and one request, including all its submission retries. */
    r->state=1;
    nv65_pairs(table,r->y,r->uv,r->dy,r->duv,r->pixels/2);
    r->state=2;
    return 1;
}
