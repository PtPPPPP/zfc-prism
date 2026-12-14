/* One 640x424 task. Private tail storage, no dynamic memory, no capture I/O. */
#include "nv65.h"
#include <stddef.h>
typedef uint32_t u32;
typedef uint64_t u64;
enum { W=640,H=424,N=W*H,P=W*16,LIMIT=80000,SUB=20000,ITER=200000,
       SOURCE=0xcea00000, ARENA=128+4*P+2*N+63 };
enum { PUBLISHED=1, NO_SLOT, TIMEOUT, BAD_TIME, INVALID, OTHER_SOURCE };
struct params {
    uint8_t pad[24],mode,unused;
    uint16_t width,height;
    uint8_t more[82];
    u32 y,uv,sy,sc;
};
_Static_assert(offsetof(struct params,y)==0x70,"encoder layout");
struct report {
    u32 magic,version,size,status,src_y,src_uv,dst_y,dst_uv;
    u32 lut_buf,photo,tmp,fill_us,reg_cal_us,read_src_us,read_dst_us,lut16_us;
    u32 probe_us,clean_us,total_us,rows,completed,flags,src_sum,dst_sum;
    u32 signature,iterations,pixels,limit,sub_limit,tag,pattern,check;
};
_Static_assert(sizeof(struct report)==128,"wire size");
struct slot { u32 claimed,capacity,ready,exporting; struct report r; u32 logged; };
extern u64 lb2_now(u32);
extern void lb2_count(u32);
extern void dma_clean(void *,u32);
extern void bars8(void *,void *,const void *,u32);
extern u32 read16(const void *,const void *);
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

static int probes(struct report *r,u64 start) {
    for (u32 i=0;i<4;i++) {
        u32 prev=r->total_us;
        u32 *field;
        if (i==0) {
            field=&r->reg_cal_us;
            lb2_count(ITER);
        } else if (i==1) {
            field=&r->read_src_us;
            r->src_sum=read16((void *)r->src_y,(void *)r->src_uv);
        } else if (i==2) {
            field=&r->read_dst_us;
            r->dst_sum=read16((void *)r->dst_y,(void *)r->dst_uv);
        } else {
            field=&r->lut16_us;
            struct request q={(void *)r->photo,(void *)(r->photo+P),
                              (void *)r->tmp,(void *)(r->tmp+P),P,P,P,0};
            if (!nv65_run((void *)r->lut_buf,TABLE_BYTES,&q) || q.state!=2)
                r->flags|=2;
            else
                r->signature=*(u32 *)q.dy ^ *(u32 *)(q.duv+P-4);
        }
        int rc=tick(r,start,2+i,field,prev);
        r->probe_us=r->total_us-r->fill_us;
        if (rc) return rc;
        if (!(r->flags&2)) r->completed|=1u<<i;
        if (r->probe_us>=SUB) r->flags|=1;
        if (r->flags) break;
    }
    return 0;
}

static int render(struct params *p,struct slot *s,u32 lut,u32 base) {
    struct report *r=&s->r;
    if (p->y!=SOURCE || p->uv!=SOURCE+N) return OTHER_SOURCE;
    if (!base || !lut || (base&63) || (lut&63) || lut>UINT32_MAX-TABLE_BYTES ||
        base<lut+TABLE_BYTES || base>UINT32_MAX-ARENA || s->capacity!=ARENA ||
        (base<SOURCE+2*N && base+ARENA>SOURCE)) return NO_SLOT;
    r->photo=base+128;
    r->tmp=r->photo+2*P;
    u32 y=(r->tmp+2*P+63)&~63u, uv=y+N;
    if (uv+N>base+s->capacity) return NO_SLOT;
    r->dst_y=y;
    r->dst_uv=uv;
    u64 start=lb2_now(0);
    for (u32 line=0;line<H;line+=8) {
        bars8((void *)(y+W*line),(void *)(uv+W*line),(void *)base,line);
        r->rows=line+8;
        int rc=tick(r,start,1,&r->fill_us,0);
        if (rc) return rc;
    }
    int rc=probes(r,start);
    if (rc) return rc;
    u32 prev=r->total_us;
    dma_clean((void *)y,N);
    dma_clean((void *)uv,N);
    rc=tick(r,start,6,&r->clean_us,prev);
    if (rc) return rc;
    if (p->y!=SOURCE || p->uv!=SOURCE+N || r->rows!=H) return INVALID;
    barrier();
    p->y=y;
    p->uv=uv;
    barrier();
    return PUBLISHED;
}
int dma_bars(struct params *p,struct slot *s,u32 lut,u32 base) {
    if (!p || p->mode!=1 || p->width!=W || p->height!=H ||
        p->sy!=W || p->sc!=W || !__sync_bool_compare_and_swap(&s->claimed,0,1)) return 0;
    struct report *r=&s->r;
    r->magic=0x34364d44; r->version=2; r->size=sizeof *r;
    r->src_y=p->y; r->src_uv=p->uv; r->lut_buf=lut;
    r->limit=LIMIT; r->sub_limit=SUB; r->pixels=P; r->iterations=ITER; r->pattern=1;
    r->status=render(p,s,lut,base);
    u32 h=0;
    for (u32 i=0;i<31;i++) h=h*33^((u32 *)r)[i];
    r->check=h;
    barrier();
    s->ready=1;
    return r->status;
}

/* Called only by the version-page exporter. Fixed-length redundant DM64. */
void bars_line(const u32 *r,char *s) {
    *s++='D'; *s++='2';
    for (u32 i=0;i<32;i++) {
        *s++=' ';
        for (int j=28;j>=0;j-=4) {
            u32 x=(r[i]>>j)&15;
            *s++=x+(x<10?'0':'A'-10);
        }
    }
    *s++='\r'; *s='\n';
}
