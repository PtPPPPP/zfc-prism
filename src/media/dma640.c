/* C 1.81 only. Task-private encoder parameters. No heap, files or device
 * register writes in the capture task. The slot belongs to the resident tail. */
#include "nv65.h"
#include <stddef.h>
typedef uint32_t u32;
typedef uint64_t u64;
enum { W=640,H=424,N=W*H,BLOCK=8,LIMIT=80000, SOURCE=0xcea00000 };
enum { PUBLISHED=1, NO_SLOT, TIMEOUT, BAD_TIME, INVALID, OTHER_SOURCE };
struct params {
    uint8_t pad[24], mode, unused;
    uint16_t width,height;
    uint8_t more[82];
    u32 y,uv,sy,sc;
};
_Static_assert(offsetof(struct params,y)==0x70,"encoder layout");
struct report {
    u32 magic,version,size,status,src,uv,dst,chroma;
    u32 prep_us,lut_us,clean_us,total_us,rows,limit,table,check;
};
struct slot {
    u32 claimed, capacity, ready, exporting;
    struct report r;
};
_Static_assert(sizeof(struct report)==64,"wire layout");
extern u64 lb2_now(u32);
extern void dma_clean(void *,u32);
static inline int claim(u32 *p) {
    return __sync_bool_compare_and_swap(p,0,1);
}
static inline void barrier(void) { __asm__ volatile("dmb sy":::"memory"); }

static int checkpoint(struct report *r,u64 start,u32 tag,u32 *duration,u32 offset) {
    u64 t=lb2_now(tag);
    if (t<=start+r->total_us || t-start>UINT32_MAX) return BAD_TIME;
    r->total_us=t-start;
    *duration=r->total_us-offset;
    return r->total_us>=LIMIT ? TIMEOUT : 0;
}
static int render(struct params *p, struct slot *s, const void *lut, u32 raw) {
    struct report *r=&s->r;
    if (p->y!=SOURCE || p->uv!=SOURCE+N) return OTHER_SOURCE;
    if (!raw || raw>UINT32_MAX-63-2*N || (raw<SOURCE+2*N && raw+63+2*N>SOURCE) ||
        s->capacity!=2*N+63) return NO_SLOT;
    u32 y=(raw+63)&~63u, c=y+N;
    if (y<(u32)lut+TABLE_BYTES || y+2*N>raw+s->capacity) return NO_SLOT;
    r->dst=y;
    r->chroma=c;
    u64 start=lb2_now(0);
    /* Prime the private backing store with a complementary diagnostic colour.
     * A missing last writeback can now leave a high-contrast stripe. */
    for (u32 i=0;i<N/4;i++) {
        ((u32 *)y)[i]=0x3a3a3a3a;
        ((u32 *)c)[i]=0xbfd7bfd7;
    }
    dma_clean((void *)y,N);
    dma_clean((void *)c,N);
    int rc=checkpoint(r,start,1,&r->prep_us,0);
    if (rc) return rc;
    for (u32 i=0;i<N;i+=W*BLOCK) {
        struct request q={(void *)(p->y+i),(void *)(p->uv+i),
                          (void *)(y+i),(void *)(c+i),W*BLOCK,W*BLOCK,W*BLOCK,0};
        if (!nv65_run(lut,TABLE_BYTES,&q) || q.state!=2) return INVALID;
        r->rows+=BLOCK;
        rc=checkpoint(r,start,2,&r->lut_us,r->prep_us);
        if (rc) return rc;
    }
    dma_clean((void *)y,N);
    dma_clean((void *)c,N);
    rc=checkpoint(r,start,3,&r->clean_us,r->prep_us+r->lut_us);
    if (rc) return rc;
    if (p->y!=SOURCE || p->uv!=SOURCE+N || r->rows!=H) return INVALID;
    /* Only this task can see the stack frame. Configuration follows return. */
    barrier();
    p->y=y;
    p->uv=c;
    barrier();
    return PUBLISHED;
}
int dma640(struct params *p, struct slot *s, const void *lut, u32 raw) {
    if (!p || p->mode!=1 || p->width!=W || p->height!=H ||
        p->sy!=W || p->sc!=W || !claim(&s->claimed)) return 0;
    struct report *r=&s->r;
    r->magic=0x34364d44; /* DM64 */
    r->version=1; r->size=sizeof *r;
    r->src=p->y; r->uv=p->uv; r->limit=LIMIT; r->table=(u32)lut;
    r->status=render(p,s,lut,raw);
    u32 h=0;
    for (u32 i=0;i<15;i++) h=(h*33)^((u32 *)r)[i];
    r->check=h;
    barrier();
    s->ready=1;
    return r->status;
}
