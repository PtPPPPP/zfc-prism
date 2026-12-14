/* Private CPU-only diagnostic. All timings use the same stock counter. */
#include "nv65.h"
#include <stddef.h>

typedef uint32_t u32;
typedef uint64_t u64;
enum { N=640*424, TOTAL=100000, CAL=1<<12, GLOBAL=1<<13, PROBE=1<<14,
       CLOCK_ERR=1<<15, INVALID=1<<16, BIN_ERR=1<<17, LOG_ERR=1<<18 };
struct group {
    u32 w,h,prep_limit,lut_limit,prep,prepared,lut,rows,clean,status;
};
struct record {
    u32 magic,version,bytes,mask,table,src,dst,cal,iterations,prep,total,limit;
    u32 scan[4];
    struct group g[4];
    u32 cal_limit,clean_limit,probe_limit,scan_count,block,seed,reserved,check;
};
_Static_assert(sizeof(struct record)==256,"wire layout");
extern u64 lb2_now(u32);
extern void lb2_count(u32);
extern void lb2_scan(const void *,u32);
struct timer { u64 first,last; struct record *r; };

static u32 tick(struct timer *t,u32 tag) {
    u64 b=lb2_now(tag);
    if (b<t->last || b-t->first>UINT32_MAX) {
        t->r->mask|=CLOCK_ERR;
        return t->r->total;
    }
    t->last=b;
    t->r->total=(u32)(b-t->first);
    if (t->r->total>=TOTAL) t->r->mask|=GLOBAL;
    return t->r->total;
}
static int stop(const struct record *r) {
    return r->mask & (GLOBAL|CLOCK_ERR|INVALID);
}

/* The two LCG streams reproduce the high bytes of seed 181 exactly:
 * UV starts after w*h advances. A completed block always has both planes. */
static void measure(struct timer *t,const uint8_t *lut,uint8_t *p,u32 i) {
    struct record *r=t->r;
    struct group *g=&r->g[i];
    u32 tag=16+i*8, n=g->w*g->h;
    uint8_t *dst=p+2*N;
    u32 y=181,uv=i<2?0xc8acb3b5u:0x170404b5u;
    u32 a=tick(t,tag);
    if (stop(r)) return;
    g->status=1;
    for (u32 row=0;row<g->h;) {
        u32 end=row+16<g->h?row+16:g->h;
        for (u32 j=row*g->w;j<end*g->w;j++) {
            if (i&1) {
                y=1664525u*y+1013904223u;
                uv=1664525u*uv+1013904223u;
                p[j]=y>>24;
                p[n+j]=uv>>24;
            } else {
                p[j]=128;
                p[n+j]=128;
            }
        }
        g->prepared=row=end;
        g->prep=tick(t,tag+1)-a;
        if (g->prep>=g->prep_limit) r->mask|=16u<<i;
        if (stop(r) || g->prep>=g->prep_limit) break;
    }
    r->prep+=g->prep;
    if (stop(r)) return;
    a=tick(t,tag+2);
    if (stop(r)) return;
    g->status=2;
    for (u32 row=0;row<g->prepared;row+=8) {
        u32 j=row*g->w, size=g->w*8;
        struct request req={p+j,p+n+j,dst+j,dst+n+j,size,size,size,0};
        if (!nv65_run(lut,TABLE_BYTES,&req)) {
            r->mask|=INVALID;
            return;
        }
        g->rows=row+8;
        g->lut=tick(t,tag+3)-a;
        if (g->lut>=g->lut_limit) r->mask|=1u<<i;
        if (stop(r) || g->lut>=g->lut_limit) return;
    }
    if (g->rows!=g->h) return;
    a=tick(t,tag+4);
    if (stop(r)) return;
    ((void (*)(void *,u32))0x1002c1e4u)(dst,2*n);
    g->clean=tick(t,tag+5)-a;
    g->status=3;
    if (g->clean>=r->clean_limit) r->mask|=256u<<i;
}

static void run(const uint8_t *lut,uint8_t *p,struct record *r) {
    r->magic=0x32424c5a; r->version=2; r->bytes=sizeof *r;
    r->table=(u32)lut; r->src=(u32)p; r->dst=(u32)p+2*N;
    r->limit=TOTAL; r->cal_limit=8000; r->clean_limit=2000;
    r->probe_limit=4000; r->block=8; r->seed=181;
    for (u32 i=0;i<4;i++) {
        struct group *g=&r->g[i];
        g->w=i<2?160:640;
        g->h=i<2?120:424;
        g->prep_limit=i<2?2000:(i==2?5000:12000);
        g->lut_limit=i<2?5000:23000;
    }
    if (!p || (u32)p%64 || (u32)p>UINT32_MAX-4*N) {
        r->mask=INVALID;
        return;
    }
    u64 start=lb2_now(0);
    struct timer t={start,start,r};
    for (u32 k=0;k<8;k++) {
        lb2_count(125000);
        r->iterations+=125000;
        r->cal=tick(&t,1);
        if (stop(r)) return;
        if (r->cal>=r->cal_limit) { r->mask|=CAL; break; }
    }
    if (!r->cal) { r->mask|=CLOCK_ERR; return; }
    for (u32 i=0;i<4 && !stop(r);i++) measure(&t,lut,p,i);
    /* 4096 aligned loads per scan. Only touch initialized private bytes. */
    if (!stop(r)) {
        u32 a=tick(&t,2),prev=a;
        for (u32 i=0;i<4 && !stop(r);i++) {
            if (i>=2 && r->g[3].prepared*640<4096*64) break;
            lb2_scan(i<2?lut:p,(i&1)*64);
            u32 b=tick(&t,3+i);
            r->scan[i]=b-prev;
            r->scan_count++;
            prev=b;
            if (b-a>=r->probe_limit) { r->mask|=PROBE; break; }
        }
    }
}

/* Log template is initialized by the card builder, outside all timed loops. */
static void hex8(char *s,u32 v) {
    for (int i=7;i>=0;i--,v>>=4) {
        u32 d=v&15;
        s[i]=(char)(d<10?48+d:55+d);
    }
}
static void summary(char *s,const struct record *r) {
    hex8(s+5,r->mask);
    hex8(s+16,r->cal);
    hex8(s+27,r->prep);
    hex8(s+38,r->iterations);
    for (u32 i=0;i<4;i++) {
        char *v=s+49+i*36;
        const struct group *g=&r->g[i];
        hex8(v,g->prep); hex8(v+9,g->lut);
        hex8(v+18,g->clean); hex8(v+27,g->rows);
    }
}

u32 lb2_main(const uint8_t *lut,uint8_t *p,struct record *r,char *s) {
    run(lut,p,r);
    for (u32 i=0;i<63;i++) r->check=33*r->check+((const u32 *)r)[i];
    summary(s,r);
    return r->mask;
}
