/* Private NV16 microbenchmarks only. The only mutable picture planes are
 * synthetic workspace; the embedded photograph and the LUTs stay read-only. */
#include "nv65.h"
#include <stdint.h>
typedef uint32_t u32;
typedef uint64_t u64;
enum {
    W=160, H=120, N=W*H, BLOCK=8, PREP=2000, CLEAN=400, LIMIT=100000,
    NV33_BYTES=4096+33*33*33*4, CAL=1u<<21, TOTAL=1u<<22,
    CLOCK_BAD=1u<<23, INVALID=1u<<24
};
struct group {
    u32 prep,elapsed,rows,deadline,clean,stage,signature;
};
struct result {
    u32 magic,version,bytes,mask,total,iterations,cal,prep;
    u32 table65,table33,photo,src,dst,limit;
    struct group group[7];
    u32 checksum;
};
_Static_assert(sizeof(struct result)==256,"record");
extern u64 lb2_now(u32);
extern void lb2_count(u32);
extern int nv33_run(const void *,unsigned,struct request *);
extern void lb3_copy(const void *,void *,unsigned);
struct timing { u64 start,last; struct result *r; };

static u32 tick(struct timing *t,u32 tag) {
    u64 b=lb2_now(tag);
    if (b<t->last || b-t->start>UINT32_MAX) {
        t->r->mask|=CLOCK_BAD;
        return t->r->total;
    }
    t->last=b;
    t->r->total=(u32)(b-t->start);
    if (t->r->total>=LIMIT) t->r->mask|=TOTAL;
    return t->r->total;
}
static int stop(const struct result *r) {
    return r->mask & (TOTAL|CLOCK_BAD|INVALID);
}

/* Sequence 0 copy/photo, 1..3 NV65, 4..6 NV33. Recreate exactly the
 * same source at the same address before every case. UV follows Y. */
static void group(struct timing *t,u32 index) {
    struct result *r=t->r;
    struct group *g=&r->group[index];
    uint8_t *src=(uint8_t *)r->src, *dst=(uint8_t *)r->dst;
    const uint8_t *photo=(const uint8_t *)r->photo;
    u32 kind=index==0?2:(index>3?index-3:index);
    u32 y=181, uv=0xc8acb3b5u; /* advance 181 by 19200 steps */
    u32 tag=16+8*index;
    u32 a=tick(t,tag);
    if (stop(r)) return;
    g->stage=1;
    for (u32 j=0;j<N;j+=24*W) {
        if (kind==2) {
            lb3_copy(photo+j,src+j,24*W);
            lb3_copy(photo+N+j,src+N+j,24*W);
        } else if (kind==1) {
            for (u32 i=j;i<j+24*W;i+=W)
                for (u32 x=0;x<W;x++) {
                    src[i+x]=48+x;
                    src[N+i+x]=128;
                }
        } else {
            for (u32 i=j;i<j+24*W;i++) {
                y=y*1664525u+1013904223u;
                uv=uv*1664525u+1013904223u;
                src[i]=y>>24;
                src[N+i]=uv>>24;
            }
        }
        g->prep=tick(t,tag+1)-a;
        if (g->prep>=PREP) r->mask|=1u<<(7+index);
        if (stop(r) || g->prep>=PREP) break;
    }
    r->prep+=g->prep;
    if (stop(r) || g->prep>=PREP) return;
    a=tick(t,tag+2);
    if (stop(r)) return;
    g->stage=2;
    for (u32 j=0;j<N;j+=W*BLOCK) {
        const u32 bytes=W*BLOCK;
        if (!index) {
            lb3_copy(src+j,dst+j,bytes);
            lb3_copy(src+N+j,dst+N+j,bytes);
        } else {
            struct request req={src+j,src+N+j,dst+j,dst+N+j,bytes,bytes,bytes,0};
            int ok=index<=3 ? nv65_run((void *)r->table65,TABLE_BYTES,&req)
                            : nv33_run((void *)r->table33,NV33_BYTES,&req);
            if (!ok) { r->mask|=INVALID; return; }
        }
        g->rows+=BLOCK;
        g->elapsed=tick(t,tag+3)-a;
        if (g->elapsed>=g->deadline) r->mask|=1u<<index;
        if (stop(r) || g->elapsed>=g->deadline) return;
    }
    a=tick(t,tag+4);
    if (stop(r)) return;
    ((void (*)(void *,u32))0x1002c1e4u)(dst,2*N);
    g->clean=tick(t,tag+5)-a;
    g->stage=3;
    if (g->clean>=CLEAN) r->mask|=1u<<(14+index);
    if (stop(r)) return;
    /* Outside LUT and Clean intervals, one byte per line. */
    for (u32 j=0;j<2*N;j+=64) g->signature=33*g->signature+dst[j];
    g->stage=4;
    tick(t,tag+6);
}

static void run(const uint8_t *lut,uint8_t *p,struct result *r) {
    r->magic=0x33424c5a; r->version=3; r->bytes=sizeof *r;
    r->limit=LIMIT;
    r->table65=(u32)lut;
    r->table33=r->table65+((TABLE_BYTES+63)&~63u);
    r->photo=r->table33+((NV33_BYTES+63)&~63u);
    r->src=(u32)p; r->dst=(u32)p+2*N;
    if (!p || (u32)p%64 || (u32)p>UINT32_MAX-4*N ||
        (u32)lut%64 || r->photo<(u32)lut || r->photo>UINT32_MAX-2*N ||
        ((u32)p<r->photo+2*N && (u32)p+4*N>(u32)lut)) {
        r->mask=INVALID;
        return;
    }
    r->group[0].deadline=2500;
    r->group[1].deadline=6000;
    r->group[2].deadline=11000;
    r->group[3].deadline=18500;
    r->group[4].deadline=7000;
    r->group[5].deadline=11500;
    r->group[6].deadline=18000;
    u64 start=lb2_now(0);
    struct timing t={start,start,r};
    for (u32 k=0;k<8;k++) {
        lb2_count(125000);
        r->iterations+=125000;
        r->cal=tick(&t,1);
        if (stop(r)) return;
        if (r->cal>=8000) { r->mask|=CAL; break; }
    }
    if (!r->cal) { r->mask|=CLOCK_BAD; return; }
    for (u32 i=0;i<7 && !stop(r);i++) group(&t,i);
}

static void hex8(char *s,u32 v) {
    for (int i=7;i>=0;i--,v>>=4) {
        u32 d=v&15;
        s[i]=(char)(d<10?48+d:55+d);
    }
}
u32 lb3_main(const uint8_t *lut,uint8_t *p,struct result *r,char *s) {
    run(lut,p,r);
    for (u32 i=0;i<63;i++) r->checksum=33*r->checksum+((const u32 *)r)[i];
    hex8(s+5,r->mask);
    hex8(s+16,r->cal);
    hex8(s+27,r->prep);
    hex8(s+38,r->iterations);
    for (u32 i=0;i<7;i++) {
        char *v=s+49+i*36;
        const struct group *g=&r->group[i];
        hex8(v,g->prep); hex8(v+9,g->elapsed);
        hex8(v+18,g->clean); hex8(v+27,g->rows);
    }
    return r->mask;
}
