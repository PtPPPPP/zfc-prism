// SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
// Copyright (c) 2026 Wonder Lantern Z30 contributors
// https://github.com/WonderLantern/wonder-lantern-z30
// See THIRD_PARTY_NOTICES.md for the F5 and MIT focus components.
#include <stddef.h>
#include "b3_skin.h"
#include "b3_focus.h"

#define FW(a,ret,...) ((ret (*)(__VA_ARGS__))((a)|1u))
#define WORD(p) (*(volatile u32 *)(p))
#define HALF(p) (*(volatile u16 *)(p))
#define BYTE(p) (*(volatile u8 *)(p))
#define SUBJECT 0xc2597990u
#define B3_PIXELS_BYTES (544u * 1024u)

struct roi { u32 left,top,width,height; u8 *data; };
struct batch {
    u32 skin, tracking, focus, star;
    u32 count, guard, timestamp, gw, gh, boxes[8];
    struct focus lens;
    u32 path[2], nroi;
    struct roi roi[4];
    _Alignas(64) u32 wire[80];
    u8 scratch[F5_SCRATCH];
    u8 *pixels;
    u32 pixels_cap;
    u32 last_sig[2];
};
_Static_assert(offsetof(struct batch,count)==16 && offsetof(struct batch,lens)==68,"strip and menu ABI");
_Static_assert(offsetof(struct batch,nroi)==1344,"batch nroi");
_Static_assert(sizeof(struct batch)<=0x6000,"WLCP state");

static u32 now(void) {
    unsigned long long t;
    FW(0x101d6708,void,unsigned long long *)(&t);
    return (u32)t;
}

static void cache(u32 p,u32 n,int write) {
    ((void (*)(u32,u32))(write?0x1002c1e4u:0x1002c20cu))(p,(n+63)&~63u);
    __asm__ volatile("dsb sy" ::: "memory");
}

static int transfer(struct batch *q,u32 lens,int write) {
    u32 *p=q->wire, n=lens?67:8, actual=0;
    u32 magic=lens?0x4b434c46:0x46433342;
    u32 *values=lens?(u32 *)q->lens.slots:&q->skin, words=lens?64:4;
    if (write) {
        p[0]=magic;
        p[1]=1;
        for (u32 i=2;i<n-1;i++) p[i]=i-2<words?values[i-2]:0;
    }
    int fd=FW(0x102c63d4,int,u32,u32,u32)(q->path[lens],write?0x301:0,0x20);
    if (fd<0) return 0;
    u32 len=n*4, rc=0;
    if (!write) {
        cache((u32)p,len+4,0);
        rc=FW(0x102c644a,u32,int,u32 *,u32,u32 *)(fd,p,len+4,&actual);
        cache((u32)p,len+4,0);
    }
    u32 sum=0;
    for (u32 i=0;i<n-1;i++) sum=sum*33+p[i];
    if (write) {
        p[n-1]=~sum;
        cache((u32)p,len,1);
        rc=FW(0x102c647a,u32,int,u32 *,u32,u32 *)(fd,p,len,&actual);
    }
    if (FW(0x102c63fe,u32,int)(fd) || rc || actual!=len) return 0;
    if (p[0]!=magic || p[1]!=1 || p[n-1]!=~sum) return 0;
    if (!lens && (p[2]>3 || p[3]>1 || p[4]>1 || p[5]>1 || p[6])) return 0;
    if (lens) for (u32 i=2;i<n-1;i+=4) {
        if ((!p[i] && (p[i+1]|p[i+2]|p[i+3])) || (p[i] && !p[i+1]) ||
            p[i+2]>0x1000000 || p[i+3]>0x1000000 || (p[i+3] && p[i+2]>=p[i+3])) return 0;
    }
    if (!write) for (u32 i=0;i<words;i++) values[i]=p[2+i];
    return 1;
}

void b3_init(struct batch *q,u32 cfg,u32 limits) {
    // WLCP initial state is zero. No file I/O in AF, JPEG or LCD callbacks.
    q->path[0]=cfg;
    q->path[1]=limits;
    u32 raw=FW(0x1020da74,u32,u32,u32)(B3_PIXELS_BYTES+64u,0u);
    if (raw>=0xc0000000u && raw<0xf0000000u-(B3_PIXELS_BYTES+64u)) {
        q->pixels=(u8 *)((raw+63u)&~63u);
        q->pixels_cap=B3_PIXELS_BYTES;
    }
    transfer(q,0,0);
    transfer(q,1,0);
}

u32 b3_action(struct batch *q,u32 row) {
    if (row<=2 || row==6) {
        u32 *slot = !row ? &q->skin : row==1 ? &q->tracking : row==2 ? &q->focus : &q->star;
        u32 old=*slot;
        *slot = !row ? (old+1)&3 : old^1;
        if (!transfer(q,0,1)) { *slot=old; return 0; }
        if (!row) q->count=0;
        return 1;
    }
    struct limit *p=lookup(&q->lens,row!=5);
    if (!p) return 0;
    struct limit old=*p;
    if (!set_limit(&q->lens,row)) return 0;
    if (!transfer(q,1,1)) { *p=old; return 0; }
    return 1;
}

static u32 people(void) {
    return FW(0x1045d964,u32,u32)(0xc19)==6 ? (u8)FW(0x1045d964,u32,u32)(0xc1b):0;
}

u32 b3_search(struct batch *q,u32 af,u32 flag) {
    if (!q->tracking || af!=0xc2598984 || flag!=0xc18c7ca0 || WORD(flag+24) ||
        BYTE(af+16)!=4 || !WORD(SUBJECT+0x38) || WORD(SUBJECT+0x28)>=400) return 0;
    u32 mode=people();
    return mode==1 || mode==2;
}

static int lock(struct batch *q) {
    return !__atomic_exchange_n(&q->guard,1,__ATOMIC_ACQUIRE);
}

void b3_latch(struct batch *q) {
    if (!q->skin || !lock(q)) return;
    u32 n=WORD(SUBJECT+0x38), w=HALF(SUBJECT+10), h=HALF(SUBJECT+12);
    q->count=0;
    if (n && n<=32 && w && h && w<=8192 && h<=8192 && WORD(SUBJECT+0x28)<400 && people()==1) {
        q->gw=w; q->gh=h;
        for (u32 i=0;i<n && q->count<F5_MAX_FACES;i++) {
            u32 a=SUBJECT+0x3c+64*i;
            if (WORD(a)==~0u || BYTE(a+4)!=1) continue;
            u32 j=q->count++*2;
            q->boxes[j]=HALF(a+6)|((u32)HALF(a+8)<<16);
            q->boxes[j+1]=HALF(a+10)|((u32)HALF(a+12)<<16);
        }
        q->timestamp=now();
    }
    __atomic_store_n(&q->guard,0,__ATOMIC_RELEASE);
}

// Called once by M16 before waking the second core. The source stays read-only.
void b3_prepare(struct batch *q,const u8 *y,u32 stride,u32 wh) {
    u32 w=wh&65535,h=wh>>16,level=q->skin;
    q->nroi=0;
    if (!level || !q->count || !q->pixels || !q->pixels_cap || !lock(q)) return;
    s32 box[4][4];
    u32 n=0;
    if (stride>=w && w<=8192 && h<=8192 && now()-q->timestamp<3000000u &&
        f5_same_ratio(w,h,q->gw,q->gh))
        n=map_boxes(q->gw,q->gh,q->boxes,q->count,w,h,box);
    q->count=0;
    __atomic_store_n(&q->guard,0,__ATOMIC_RELEASE);
    u32 left=q->pixels_cap, passes=level==3?3:2;
    for (u32 i=0;i<n;i++) {
        f5_pick_t p;
        s32 *b=box[i];
        if (!f5_pick(w,h,b[0],b[1],b[2],b[3],left*F5_MS_PER_MPX,&p) ||
            f5_scratch_bytes(p.w,passes)>F5_SCRATCH) continue;
        left-=p.w*p.h;
        u8 *out=q->pixels+left;
        const u8 *src=y+p.top*stride+p.left;
        f5_ctx *c=f5_setup(q->scratch,src,stride,1,out,p.w,0,&p,passes,
                           level==1?18:level==2?23:27,level==1?160:level==2?216:256);
        for (u32 r=0;r<p.h;r++) {
            f5_copy(out+r*p.w,src+r*stride,p.w/4);
            f5_row(c,r);
        }
        struct roi *a=q->roi+q->nroi++;
        a->left=p.left; a->top=p.top; a->width=p.w; a->height=p.h; a->data=out;
    }
}

void b3_row(struct batch *q,u8 *in,u32 y,u32 width) {
    for (u32 i=0;i<q->nroi;i++) {
        struct roi *r=q->roi+i;
        u32 j=y-r->top;
        if (j<r->height && r->left+r->width<=width)
            f5_copy(in+r->left,r->data+j*r->width,r->width/4);
    }
}

u32 b3_star(struct batch *q,const u32 *msg,u32 caller,u32 *copy) {
    if (!q->star || caller!=0x100efd33 || (u32)msg!=0xc239c2c0 ||
        BYTE(0xc18e5a44)!=9 || (WORD(0xc1f8880c)&0xc0000000)) return 0;
    u32 scr=BYTE(0xc1825b01);
    u32 pipe=scr==0u ? 0x20144000u : scr==1u ? 0x20140000u : 0u;
    if (!pipe || !(WORD(pipe+0x1200u)&WORD(pipe+0x110u)&1u)) return 0;
    u32 mov=WORD(0xc1810f14);
    if (mov && (mov<0xc0000000 || mov>=0xd0000000 || (mov&3) || WORD(mov))) return 0;
    for (u32 i=0;i<15;i++) copy[i]=msg[i];
    if ((u8)copy[9]!=4 || (u8)copy[14] || copy[2]!=192 || copy[3]<=750 || copy[3]>2496) return 0;
    copy[3]=750;
    return 1;
}

u32 b3_drive(struct batch *q,const u32 *cmd) {
    struct focus *f=&q->lens;
    if (!q->focus || !f->in.serial || !outside(f,cmd[0],(u16)cmd[1])) return 0;
    f->alert=f->visible=1;
    f->last=now();
    return 1;
}

// LCD ruler. Touch only transparent pixels, skip unchanged draws, and clean only
// the 12-row ruler band (34,560 B) instead of flushing the full 3 MiB D-cache.
void b3_overlay(struct batch *q) {
    struct focus *f=&q->lens;
    if ((!f->drawn[0] && !f->drawn[1] && (!q->focus || !f->in.serial)) || BYTE(0xc1825b01)) return;
    u32 live=WORD(0x20145200)&1,t=now();
    struct lens *l=&f->in;
    if (!live || !q->focus || !l->serial || !l->scale || l->scale>0xffffff || l->position>l->scale)
        f->visible=0;
    else if (l->position!=f->previous) {
        u32 d=l->position>f->previous?l->position-f->previous:f->previous-l->position;
        if (l->manual && d>=32 && (f->visible || t-f->moved>=400000)) {
            f->visible=1; f->last=t; f->alert=0;
        }
        f->previous=l->position; f->moved=t;
    }
    if (t-f->last>2500000) f->visible=0;
    u32 dim=FW(0x1044b652,u32,u32)(0),handle=WORD(0xc1823da0);
    if (!dim || WORD(dim)!=(720u|(480u<<16)) || !handle) return;
    u32 fb=FW(0x1021553e,u32,u32)(handle);
    u32 sz=720u*480u*4u;
    int ok_fb=(fb>=0x34000000u && fb<=0x3a400000u-sz) || (fb>=0xc0000000u && fb<=0xf0000000u-sz);
    if (!ok_fb || handle!=WORD(0xc1823da0) || BYTE(0xc1825b01)) return;
    u32 slot=(f->drawn[0]==fb) ? 0u : (f->drawn[1]==fb) ? 1u : (f->drawn[0] ? 1u : 0u);
    u32 old=f->drawn[slot]==fb;
    if (!old && !f->visible) return;
    struct limit *p=lookup(f,0);
    u32 pos=f->visible?l->position*240/l->scale:0;
    u32 near=p && p->near?(p->near-1)*240/l->scale:0;
    u32 far=p && p->far?(p->far-1)*240/l->scale:240;
    u32 sig=0u;
    if (f->visible) {
        sig=0x80000000u ^ (f->alert<<24) ^ (pos<<16) ^ (near<<8) ^ far ^ (l->distance_mm*2654435761u);
        if (!sig) sig=1u;
        if (old && q->last_sig[slot]==sig) {
            u32 expected=f->alert?0xffff4040u:0xff60ff80u;
            if (((volatile u32 *)fb)[(430u+8u)*720u+240u+pos]==expected) return;
        }
    }
    int dirty=0;
    for (u32 y=0;y<12;y++) for (u32 x=0;x<320;x++) {
        volatile u32 *a=(u32 *)fb+(430+y)*720+240+x;
        u32 bit=1u<<(x&31), *mask=f->painted[slot]+y*10+x/32;
        u32 cur=*a;
        if (old && (*mask&bit) && (cur==0xffe8e8e8 || cur==0xffff4040 || cur==0xff60ff80)) {
            *a=0; cur=0; dirty=1;
        }
        *mask&=~bit;
        if (cur || !f->visible) continue;
        int mark=x<=240 ? (y==8 || (y>=5 && x%24==0) || x==pos || x==near || x==far) :
                          (x>=248 && distance_pixel(x-248,y,l->distance_mm));
        if (mark) {
            *a=f->alert?0xffff4040:(x==pos?0xff60ff80:0xffe8e8e8);
            *mask|=bit;
            dirty=1;
        }
    }
    f->drawn[slot]=f->visible?fb:0;
    q->last_sig[slot]=f->visible?sig:0;
    if (dirty) cache(fb+430u*720u*4u,12u*720u*4u,1);
}
