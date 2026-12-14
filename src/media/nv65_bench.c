/* CPU-only private benchmark. Never called from a JPEG task. */
#include <stdint.h>
#include "nv65.h"

#define N (640u*424u)
#define STEP (640u*8u)
#define DEADLINE 100000u

typedef void (*timer_fn)(uint64_t *);
typedef void (*clean_fn)(void *, unsigned);
static inline uint64_t now(void) {
    uint64_t value;
    ((timer_fn)(uintptr_t)0x101d6709)(&value);
    return value;
}

/* Caller supplies an exclusive, 64-aligned 4*N byte workspace and a
 * zeroed 64-byte result. The last word checks the preceding 15 on export. */
unsigned cpu_bench(const uint8_t *table, uint8_t *p, uint32_t *out) {
    out[0]=0x31424c5a;
    out[1]=640;
    out[2]=424;
    out[3]=N;
    out[4]=DEADLINE;
    if (!p || ((uintptr_t)p&63) || (uintptr_t)p > UINTPTR_MAX-4*N) return 1;
    unsigned seed=181;
    uint64_t begin=now();
    for (unsigned start=0; start<2*N; start+=STEP) {
        for (unsigned i=start;i<start+STEP;i++) {
            seed=1664525u*seed+1013904223u;
            p[i]=seed>>24;
        }
        if (now()-begin>=DEADLINE) return 2;
    }
    uint64_t a=now();
    out[5]=(uint32_t)(a-begin);
    uint64_t b=a;
    for (unsigned start=0;start<N;start+=STEP) {
        struct request request={p+start,p+N+start,p+2*N+start,p+3*N+start,
                                STEP,STEP,STEP,0};
        if (!nv65_run(table,TABLE_BYTES,&request)) return 3;
        b=now();
        out[6]=start+STEP;
        if (b-a>=DEADLINE || b-begin>=DEADLINE) return 4;
    }
    out[7]=(uint32_t)(b-a);
    if (b<=a) return 5;
    /* Original ARM clean-by-MVA helper, aligned exclusive output only.
     * No invalidate, peripheral start, or JPEG parameter redirection. */
    uint64_t c=now();
    ((clean_fn)(uintptr_t)0x1002c1e4)(p+2*N,2*N);
    uint64_t d=now();
    if (d<c || d-begin>=DEADLINE) return 6;
    out[8]=(uint32_t)(d-c);
    out[9]=(uint32_t)(d-begin);
    out[10]=(uint32_t)a;
    out[11]=(uint32_t)(a>>32);
    out[12]=(uint32_t)b;
    out[13]=(uint32_t)(b>>32);
    /* A sparse checksum consumes the private output outside the timed span. */
    unsigned sum=0;
    for (unsigned i=2*N;i<4*N;i+=64) sum=sum*33u+p[i];
    out[14]=sum;
    for (unsigned i=0;i<15;i++) out[15]=out[15]*33u+out[i];
    return 0;
}
