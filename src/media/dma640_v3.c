/* One 640x424 task. Private tail storage, no dynamic memory, no capture I/O. */
#include "nv65.h"
#include <stddef.h>
typedef uint32_t u32;
typedef uint64_t u64;
enum { W=640,H=424,N=W*H,STRIPE=4,P=W*STRIPE,B=W*2,LIMIT=80000,SUB=6000,
       SOURCE=0xcea00000, ARENA=2*P+2*N };
enum { PUBLISHED=1, NO_SLOT, TIMEOUT, BAD_TIME, INVALID, OTHER_SOURCE };
struct params {
    uint8_t pad[24],mode,unused;
    uint16_t width,height;
    uint8_t more[82];
    volatile u32 y,uv;
    u32 sy,sc;
};
_Static_assert(offsetof(struct params,y)==0x70,"encoder layout");
struct report {
    u32 magic,version,size,status,src_y,src_uv,dst_y,dst_uv;
    u32 lut_buf,tmp,bench_us[4],probe_us,copy_total_us;
    u32 lut_total_us,clean_us,total_us,rows,completed,flags,copied,stripe;
    u32 bench_rows,limit,sub_limit,tag,step,width,height,check;
};
_Static_assert(sizeof(struct report)==128,"wire size");
struct slot { u32 claimed,capacity,ready,exporting; struct report r; u32 logged; };
extern u64 lb2_now(u32);
extern void dma_clean(void *,u32);
extern void copy_byte(void *,const void *,u32);
extern void copy_word(void *,const void *,u32);
extern void copy_double(void *,const void *,u32);
extern void copy_multi(void *,const void *,u32);
_Static_assert(H%STRIPE==0 && P%64==0 && B<=P,"aligned full stripes");
static inline void barrier(void) { __asm__ volatile("dmb sy":::"memory"); }

/* Never reset the global origin. A stalled or reversed timebase fails closed
 * for the candidate and leaves the camera's original submission intact. */
static int tick(struct report *r,u64 start,u32 tag,u32 *interval,u32 offset) {
    u64 t=lb2_now(tag);
    r->tag=tag;
    if (t<=start || t-start<=r->total_us || t-start>UINT32_MAX) return BAD_TIME;
    r->total_us=(u32)(t-start);
    *interval=r->total_us-offset;
    return r->total_us>=LIMIT ? TIMEOUT : 0;
}

static int render(struct params *p,struct slot *s,u32 lut,u32 base) {
    struct report *r=&s->r;
    if (p->y!=SOURCE || p->uv!=SOURCE+N) return OTHER_SOURCE;
    if (!base || !lut || (base&63) || (lut&63) || lut>UINT32_MAX-TABLE_BYTES ||
        base<lut+TABLE_BYTES || base>UINT32_MAX-ARENA || s->capacity!=ARENA ||
        (base<SOURCE+2*N && base+ARENA>SOURCE)) return NO_SLOT;
    r->tmp=base;
    u32 y=base+2*P, uv=y+N;
    r->dst_y=y;
    r->dst_uv=uv;
    u64 start=lb2_now(0);
    for (u32 i=0;i<4;i++) {
        u32 prev=r->total_us;
        for (u32 plane=0;plane<2;plane++) {
            void *dst=(void *)(base+plane*P);
            const void *src=(void *)(SOURCE+plane*N);
            if (i==0) copy_byte(dst,src,B);
            else if (i==1) copy_word(dst,src,B);
            else if (i==2) copy_double(dst,src,B);
            else copy_multi(dst,src,B);
        }
        int rc=tick(r,start,i+1,&r->bench_us[i],prev);
        r->probe_us=r->total_us;
        if (rc==BAD_TIME) return rc;
        r->completed|=1u<<i;
        if (r->probe_us>=SUB) r->flags|=1;
        if (rc) return rc;
        if (r->flags) break;
    }
    for (u32 line=0;line<H;line+=STRIPE) {
        u32 off=W*line, prev=r->total_us, delta=0;
        copy_multi((void *)base,(const void *)(SOURCE+off),P);
        copy_multi((void *)(base+P),(const void *)(SOURCE+N+off),P);
        r->copied=line+STRIPE;
        int rc=tick(r,start,5,&delta,prev);
        r->copy_total_us+=delta;
        if (rc) return rc;
        struct request q={(void *)base,(void *)(base+P),(void *)(y+off),
                          (void *)(uv+off),P,P,P,0};
        prev=r->total_us;
        int ok=nv65_run((void *)lut,TABLE_BYTES,&q) && q.state==2;
        if (ok) r->rows=line+STRIPE;
        delta=0;
        rc=tick(r,start,6,&delta,prev);
        r->lut_total_us+=delta;
        if (rc) return rc;
        if (!ok) return INVALID;
    }
    u32 prev=r->total_us;
    dma_clean((void *)y,N);
    dma_clean((void *)uv,N);
    int rc=tick(r,start,7,&r->clean_us,prev);
    if (rc) return rc;
    if (p->y!=SOURCE || p->uv!=SOURCE+N || r->rows!=H) return INVALID;
    barrier();
    p->y=y;
    p->uv=uv;
    barrier();
    return PUBLISHED;
}
int dma_stripes(struct params *p,struct slot *s,u32 lut,u32 base) {
    if (!p || p->mode!=1 || p->width!=W || p->height!=H ||
        p->sy!=W || p->sc!=W || !__sync_bool_compare_and_swap(&s->claimed,0,1)) return 0;
    struct report *r=&s->r;
    r->magic=0x34364d44; r->version=3; r->size=sizeof *r;
    r->src_y=p->y; r->src_uv=p->uv; r->lut_buf=lut;
    r->limit=LIMIT; r->sub_limit=SUB; r->stripe=STRIPE; r->bench_rows=B/W;
    r->step=32; r->width=W; r->height=H;
    r->status=render(p,s,lut,base);
    u32 h=0;
    for (u32 i=0;i<31;i++) h=h*33^((u32 *)r)[i];
    r->check=h;
    barrier();
    s->ready=1;
    return r->status;
}

/* Called only by the version-page exporter. Fixed-length redundant DM64. */
void stripe_line(const u32 *r,char *s) {
    *s++='D'; *s++='3';
    for (u32 i=0;i<32;i++) {
        *s++=' ';
        for (int j=28;j>=0;j-=4) {
            u32 x=(r[i]>>j)&15;
            *s++=x+(x<10?'0':'A'-10);
        }
    }
    *s++='\r'; *s='\n';
}
