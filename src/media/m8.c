/* M8 v1, C 1.81 only. Reuse the bounded read-only probe helpers.
 * Link --gc-sections drops the two legacy entry points. */
#include "probe_ml.c"
#include <stddef.h>
#define FN2(address) ((U(*)(U,U))(uintptr_t)((address)|1u))
#define FN3(address) ((U(*)(U,U,U))(uintptr_t)((address)|1u))
#define FN4(address) ((U(*)(U,U,U,U))(uintptr_t)((address)|1u))
#define PTR(p) ((U)(uintptr_t)(p))
#define POOL 0xc1da4960u
#define MUTEX 0xc1eb5600u
#define NATIVE_Y 0xf6bae800u
#define GAP 20668416u
#define W 4176u
#define H 2784u
#define S 4224u
#define B (4*W)
#define BLOCK 0x276c000u
#define LIMIT_US 3500000u
#define CUT_US (LIMIT_US-20000u)
#define OP 0x42181801u
enum { UNSEEN, PUBLISHED, POOL_LOW, UNSAFE, CLOCK_ERROR, BENCH_TIMEOUT,
       TIMEOUT, PARAM_CHANGED, ENCODE_ERROR, NO_COMPLETION, NOT_SYNC, BAD_LAYOUT };
enum { NONE, OWNED, RETURNED, PENDING, QUARANTINE };
extern void m8_row(U,U);
extern void nv65_pairs(U,U,U,U,U,U);
extern void dma_clean(U,U);
static inline void dsb(void) { __asm__ volatile("dsb sy":::"memory"); }

struct audit {
    U status,index,ownership,before,after,pre_return,returned,base;
    U bench,copy,lut,write,rows,elapsed,age,orig;
    U submits,completions,rc,bench_bytes,borrow_us,return_us,commit_us,codec_status;
    U error,attempts,callback,desc,codec_valid,codec_bytes,timeout,flags;
};
/* Wire v2: one observation per dispatch. No firmware descriptor pointers
 * survive as live references after the matching call. */
enum { OTHER, FIRST_M, ALREADY_USED, EARLY_M, L_READONLY, WRONG_OP };
struct detail {
    U reason,configs,y,uv,redirected;
    U setup,p8,p9,heap,tail;
    U queued_lo,queued_hi,hook_lo,hook_hi,bind_lo,bind_hi;
    U msg,desc,done,valid,status,length,bits,failed,first_failure,nodes,paired,check;
};
struct stripe { U copy,lut,write,sample; };
struct wire {
    U magic,version,bytes,n,dropped,flags,peak,hash;
    struct audit j;
    U extra[24];
    struct row rows[16];
    U pairs[H][8];
    struct detail detail[LIMIT];
    U reserved[64];
    struct stripe bands[H/4];
    U padding[32];
};
struct box {
    struct slot s;
    struct audit j;
    U armed,owner,handle,mutex,ready,frozen,locked,logged;
    volatile U queued;
    volatile T queued_at;
    T start;
    struct detail *active;
    _Alignas(64) unsigned char in[B*2],out[B*2];
    _Alignas(512) struct wire wire,readback;
    _Alignas(512) char text[1024];
};
_Static_assert(sizeof(struct wire)==104448 && offsetof(struct wire,rows)==256,"wire offsets");
_Static_assert(offsetof(struct box,wire)==69120 && sizeof(struct box)==279040,"arena");
_Static_assert(sizeof(struct detail)==112 && offsetof(struct wire,detail)==91136 &&
               offsetof(struct wire,bands)==93184,"trace layout");
_Static_assert(6+6+6*(37+2*56)<=sizeof(((struct box*)0)->text),"text capacity");
static int pool_lock(U t) {
    return !RD(0xc18102cc) && RD(MUTEX) && FN2(0x101988fa)(MUTEX,t)==1;
}
static void unlock(void) { barrier(); CALL(0x101988de,MUTEX); }
static int meta(U p) {
    U m=RD(POOL+48);
    return m>=0xc2800000 && m<=0xc6000000 && !(m&3) &&
        (p==m || p==m+28 || p==m+56) && RD(p+4)==BLOCK && RD(p+24)==p &&
        (RD(p)==0xef56a800u || RD(p)==0xf1cd6800u || RD(p)==0xf4442800u);
}
/* Under the same mutex as 100cc1ee/264. Borrow a RAW fixed slot only:
 * no 0x68-byte object is exposed, no reclaim queue or ownership callback. */
static U take(struct box *x) {
    struct audit *j=&x->j;
    struct fixed f;
    if(!pool_lock(0)) return UNSAFE;
    U status=UNSAFE;
    if(BYTE(0xc265d2e4)==2 && fixed(8,&f)) {
        j->before=f.free;
        U p=RD(POOL+24)-16;
        if(f.free<2) status=POOL_LOW;
        else if(meta(p) && RD(p+16)==POOL+20 && RD(p+20)>=16 &&
                meta(RD(p+20)-16) && RD(RD(p+20))==p+16) {
            U h=FN2(0x10126776)(POOL,0);
            j->after=RD(POOL+28);
            if(h) {
                x->mutex=RD(MUTEX); x->handle=h; j->ownership=OWNED;
                if(h==p && meta(h) && j->after==f.free-1 && j->after>=1) {
                    j->base=RD(h); status=0;
                }
            }
        }
    }
    unlock();
    return status;
}
static int active(U p) {
    U root=POOL+32,cur=RD(root),prev=root;
    for(U i=0;i<3 && cur!=root;i++) {
        if(!meta(cur-16) || RD(cur+4)!=prev) return 0;
        U next=RD(cur);
        if(cur==p+16) return (next==root || meta(next-16)) && RD(next+4)==cur;
        prev=cur; cur=next;
    }
    return 0;
}
static void give(struct box *x) {
    struct audit *j=&x->j;
    if(j->ownership!=OWNED && j->ownership!=PENDING) return;
    dsb();
    j->ownership=PENDING;
    j->attempts++;
    if(x->mutex!=RD(MUTEX) || !pool_lock(1)) return;
    U p=x->handle;
    struct fixed f;
    if(fixed(8,&f) && f.free<3 && meta(p) && x->mutex==RD(MUTEX) &&
       active(p)) {
        j->pre_return=f.free;
        FN2(0x10126782)(POOL,p);
        j->returned=RD(POOL+28);
        j->ownership=RETURNED;
        if(j->returned!=f.free+1 || RD(POOL+20)!=p+16) j->error|=1;
        if(j->returned!=j->before) j->error|=2;
        x->handle=0;
    } else j->error|=4;
    unlock();
}
/* Capture enqueue time while the native synchronous sender owns its lock. */
void m8_start(struct box *x,U msg) {
    if(RD(msg+16)==OP && RD(msg+12)==0x1021640b) {
        x->queued=0;
        x->queued_at=lb2_now(5);
        barrier(); x->queued=msg;
    }
}
static U expired(struct box *x,T t) {
    return t<x->start || t-x->start>=CUT_US;
}
static void refs(struct box *x,U row) {
    for(U k=0;k<4;k++) {
        U *dst=x->wire.pairs[row+k];
        for(U q=0;q<4;q++) {
            U off=W*k+q*1044+(((row+k)*37+q*113)&511)*2;
            dst[q*2]=HALF(x->in+off)|(HALF(x->in+B+off)<<16);
            dst[q*2+1]=HALF(x->out+off)|(HALF(x->out+B+off)<<16);
        }
    }
}
static U process(struct box *x,struct row *r,U table,T a) {
    struct audit *j=&x->j;
    T t=lb2_now(6);
    j->age=(U)(a-x->start);
    if(expired(x,t) || a<x->start || t<a) return CLOCK_ERROR;
    U status=take(x);
    T b=lb2_now(7);
    j->borrow_us=(U)(b-t);
    if(status) return status;
    if(expired(x,b) || b<t) return TIMEOUT;
    /* Two active Y rows from known zero-initialized cacheable RAM. */
    for(U k=0;k<2;k++) {
        m8_row(j->base+k*S,PTR(x->in));
        dsb();
        j->bench_bytes+=W;
        t=lb2_now(8);
        j->bench=(U)(t-b);
        if(t<b || expired(x,t) || t-b>=2000) return BENCH_TIMEOUT;
    }
    if(!j->bench) return CLOCK_ERROR;
    for(U y=0;y<H;y+=4) {
        if(expired(x,t)) return TIMEOUT;
        for(U k=0;k<4;k++) {
            m8_row(PTR(x->in)+W*k,r->y+(y+k)*S);
            m8_row(PTR(x->in)+B+W*k,r->uv+(y+k)*S);
        }
        T u=lb2_now(9);
        struct stripe *band=x->wire.bands+y/4;
        band->copy=(U)(u-t);
        j->copy+=(U)(u-t);
        if(u<t || expired(x,u)) return TIMEOUT;
        nv65_pairs(table,PTR(x->in),PTR(x->in)+B,PTR(x->out),PTR(x->out)+B,B/2);
        T v=lb2_now(10);
        band->lut=(U)(v-u);
        j->lut+=(U)(v-u);
        if(v<u || expired(x,v)) return TIMEOUT;
        for(U k=0;k<4;k++) {
            m8_row(j->base+(y+k)*S,PTR(x->out)+W*k);
            m8_row(j->base+GAP+(y+k)*S,PTR(x->out)+B+W*k);
        }
        dsb();
        t=lb2_now(11);
        band->write=(U)(t-v);
        j->write+=(U)(t-v);
        j->rows=y+4;
        if(t<v || expired(x,t)) return TIMEOUT;
        refs(x,y);
        T z=lb2_now(12);
        band->sample=(U)(z-t);
        if(z<t || expired(x,z)) return TIMEOUT;
        t=z;
    }
    dsb();
    return PUBLISHED;
}
/* Only the private SP+0x40 hardware parameter block changes. Check the
 * original pair again immediately before the first native configuration. */
static void release(struct box *x);
static void configure(struct box *x,U msg,U p) {
    if(!x->armed || x->owner!=msg) return;
    struct audit *j=&x->j;
    if(!j->submits) {
        if(RD(msg+20)!=j->desc || BYTE(p+24)!=1 || HALF(p+26)!=W || HALF(p+28)!=H ||
           RD(p+112)!=NATIVE_Y || RD(p+116)!=NATIVE_Y+GAP || RD(p+120)!=S || RD(p+124)!=S) {
            x->armed=0; j->status=PARAM_CHANGED; release(x); return;
        }
        T t=lb2_now(13);
        j->commit_us=(U)(t-x->start);
        if(expired(x,t)) {x->armed=0; j->status=TIMEOUT; j->timeout=1; release(x); return;}
        dsb();
        *(U *)(uintptr_t)(p+112)=j->base;
        *(U *)(uintptr_t)(p+116)=j->base+GAP;
    }
    j->codec_valid=0; j->codec_bytes=0; j->codec_status=UNKNOWN;
    j->submits++;
}
void m8_bind(struct box *x,U msg,U p) {
    struct detail *d=x->active;
    if(!d || d->msg!=msg) return;
    configure(x,msg,p);
    /* Observe the final private parameters, even on bypass or retry. */
    T t=lb2_now(22);
    d->bind_lo=(U)t; d->bind_hi=(U)(t>>32);
    d->configs++; d->valid=0;
    d->y=RD(p+112); d->uv=RD(p+116);
    d->redirected=x->armed && x->owner==msg;
}
void m8_done(struct box *x,U msg,U flags) {
    struct detail *d=x->active;
    if(!d || msg!=d->msg || !d->configs) return;
    d->bits|=flags;
    if(x->armed && msg==x->owner) x->j.flags|=flags;
    if(!(flags&1) || d->done+1!=d->configs || RD(msg+20)!=d->desc) return;
    d->done++;
    d->status=BYTE(d->desc+0x40);
    d->length=RD(d->desc+0x48);
    d->valid=1;
    if(d->status || !d->length) {
        if(!d->failed) d->first_failure=d->done;
        d->failed++;
    }
    if(x->armed && msg==x->owner && d->desc==x->j.desc && x->j.completions+1==x->j.submits) {
        x->j.completions++;
        x->j.codec_status=d->status;
        x->j.codec_valid=1;
        x->j.codec_bytes=d->length;
    }
}
static void release(struct box *x) {
    T t=lb2_now(14);
    give(x);
    x->j.return_us+=(U)(lb2_now(15)-t);
}
static void observe(struct row *r,U msg,T a,struct detail *trace) {
    U d=RD(msg+20);
    r->msg=RD(msg+16);
    r->mode=BYTE(d); r->w=HALF(d+2); r->h=HALF(d+4);
    r->sy=RD(d+12); r->sc=RD(d+16); r->y=RD(d+20); r->uv=RD(d+24);
    if(r->mode!=1 || !r->w || !r->h || r->w>r->sy || r->w>r->sc ||
       r->sy>16384 || r->sc>16384 || r->h>8192 || !r->y || r->uv<=r->y ||
       r->uv-r->y<r->sy*r->h || r->uv>UNKNOWN-r->sc*r->h) r->flags|=BAD_GEOM;
    else {
        r->gap=r->uv-r->y; r->span=r->gap+r->sc*r->h; r->packed=(r->sy+r->sc)*r->h;
    }
    /* Same bounded double walk as PROBE-ML. Use the original start time
     * for its budget. Timings include any time preempted. */
    struct stats f,g;
    r->config=BYTE(0xc265d2e4);
    T b=lb2_now(18);
    if(!fixed(8,r->pools)) r->flags|=P8;
    T c=lb2_now(19);
    if(!fixed(9,r->pools+1)) r->flags|=P9;
    T e=lb2_now(20);
    if(BYTE(0xc265d2e4)!=r->config) r->flags|=P8|P9;
    r->free1=r->max1=UNKNOWN;
    U err=walk(&f,a);
    barrier();
    if(!err) err=walk(&g,a);
    if(err) r->flags|=err;
    else if(f.total!=g.total || f.largest!=g.largest || f.count!=g.count || f.hash!=g.hash)
        r->flags|=HEAP;
    else { r->free1=f.total; r->max1=f.largest; trace->nodes=f.count; }
    T z=lb2_now(21);
    if(b<a || c<b || e<c || z<e || z-a>UNKNOWN) r->flags|=BAD_CLOCK;
    trace->setup=(U)(b-a);
    trace->p8=(U)(c-b); trace->p9=(U)(e-c); trace->heap=(U)(z-e);
}
U m8_call(struct box *x,U msg,U early,U table) {
    struct slot *s=&x->s;
    if(!enter(&s->writer)) return original(msg,early);
    struct audit *j=&x->j;
    if(j->ownership==PENDING) release(x);
    U i=s->n;
    if(i>=LIMIT || x->frozen) {
        if(s->dropped!=UNKNOWN) s->dropped++;
        barrier(); s->writer=0;
        return original(msg,early);
    }
    T a=lb2_now(0);
    struct row *r=s->rows+i;
    r->seq=i+1;
    struct detail *trace=x->wire.detail+i;
    trace->msg=msg; trace->desc=RD(msg+20);
    trace->hook_lo=(U)a; trace->hook_hi=(U)(a>>32);
    /* The native synchronous sender serializes enqueue. Consume its
     * timestamp once, before later messages can reuse this address. */
    if(x->queued==msg && RD(msg+12)==0x1021640b && RD(msg+16)==OP) {
        barrier();
        T q=x->queued_at;
        x->queued=0;
        trace->paired=1;
        trace->queued_lo=(U)q; trace->queued_hi=(U)(q>>32);
    }
    observe(r,msg,a,trace);
    T end_obs=lb2_now(1);
    int event=!j->index && r->w==W && r->h==H && r->msg==OP && !early;
    if(r->w==W && r->h==H)
        trace->reason=event?FIRST_M:(j->index?ALREADY_USED:(early?EARLY_M:WRONG_OP));
    else if(r->w==5568 && r->h==3712) trace->reason=L_READONLY;
    if(event) {
        j->index=r->seq; j->callback=RD(msg+12); j->desc=RD(msg+20);
        j->before=r->pools[0].free;
        if((r->flags&(P8|P9|BAD_GEOM)) || r->config!=2 || r->sy!=S || r->sc!=S ||
           r->gap!=GAP || r->y!=NATIVE_Y || r->pools[1].free>=3) j->status=BAD_LAYOUT;
        else if(j->before<2) j->status=POOL_LOW;
        else if(!trace->paired || j->callback!=0x1021640b) j->status=NOT_SYNC;
        else {
            x->start=((T)trace->queued_hi<<32)|trace->queued_lo;
            x->owner=msg;
            j->status=process(x,r,table,a);
            T stop=lb2_now(16);
            j->elapsed=(U)(stop-x->start);
            if(j->status==PUBLISHED && expired(x,stop)) j->status=TIMEOUT;
            if(j->status==TIMEOUT || j->status==BENCH_TIMEOUT) j->timeout=1;
            if(j->status==PUBLISHED) x->armed=1;
            else if(j->ownership==OWNED) release(x);
        }
    }
    T b=event?lb2_now(17):end_obs;
    x->active=trace; barrier();
    U result=original(msg,early);
    T c=lb2_now(2);
    x->active=0;
    r->result=result; r->start_lo=(U)b; r->start_hi=(U)(b>>32); r->orig_us=(U)(c-b);
    if(event) {
        x->armed=0;
        j->orig=r->orig_us; j->rc=result;
        if(j->ownership==OWNED) {
            if(j->submits!=j->completions) {
                j->ownership=QUARANTINE; j->status=NO_COMPLETION;
            } else {
                if(j->status==PUBLISHED && !j->submits) j->status=PARAM_CHANGED;
                else if(j->status==PUBLISHED && (result!=1 || !j->codec_valid || j->codec_status!=0 || !j->codec_bytes || j->flags!=1)) j->status=ENCODE_ERROR;
                release(x);
            }
        }
    }
    T e=lb2_now(3);
    trace->tail=(U)(e-c);
    if(end_obs<a || end_obs-a>UNKNOWN || e-c>UNKNOWN-(U)(end_obs-a) || c<=b || e<c || c-b>UNKNOWN || b<end_obs) r->flags|=BAD_CLOCK;
    r->probe_us=(U)(end_obs-a+e-c);
    if(r->probe_us>=1000) r->flags|=SLOW;
    trace->check=checksum((const U *)trace,27);
    r->check=checksum((const U *)r,27);
    barrier(); s->n=i+1;
    barrier(); s->writer=0;
    return result;
}
#define OK 0x04370080u
static U open_file(U path,U mode,U *fd) {
    FN2(0x1019890c)(PTR(fd),64);
    FN2(0x103370ae)(PTR(fd),path);
    return FN3(0x103370b2)(PTR(fd),mode,0)==OK?fd[2]:UNKNOWN;
}
static int close_file(U fd) { return CALL(0x102c63fe,fd)==0; }
static U write_file(U fd,U data,U n,U clean_n) {
    U done=0;
    dma_clean(data,clean_n);
    U rc=FN4(0x102c647a)(fd,data,n,PTR(&done));
    return !rc && done==n;
}
static U read_file(U fd,U data,U n,U expected) {
    U got=0;
    return FN4(0x10337224)(fd,data,n,PTR(&got))==OK && got==expected;
}
static int binary(struct box *x,U path) {
    U obj[16],fd=open_file(path,0x301,obj);
    if(fd==UNKNOWN) return 0;
    int ok=write_file(fd,PTR(&x->wire),sizeof x->wire,sizeof x->wire);
    if(!close_file(fd) || !ok) return 0;
    fd=open_file(path,0,obj);
    if(fd==UNKNOWN) return 0;
    /* Private full lines exclusively for readback. No unrelated dirty bytes. */
    U dst=PTR(&x->readback);
    ((void(*)(U,U))0x1002c20c)(dst,sizeof x->wire);
    ok=read_file(PTR(obj),dst,sizeof x->wire,sizeof x->wire);
    if(!close_file(fd) || !ok) return 0;
    for(U i=0;i<sizeof x->wire;i+=4)
        if(RD(dst+i)!=RD(PTR(&x->wire)+i)) return 0;
    return 1;
}
/* Big-endian 6-digit base64url integer, with a 2-bit first digit.
 * Including the 6-byte resident prefix the longest log is 906 bytes.
 * No complete intermediate sector on an unaligned append. */
static char *textword(char *p,U v) {
    for(int i=30;i>=0;i-=6) {
        U c=(v>>i)&63;
        *p++=c<26?'A'+c:c<52?'a'+c-26:c<62?'0'+c-52:c==62?'-':'_';
    }
    return p;
}
static U format(struct box *x) {
    struct wire *w=&x->wire;
    char *p=x->text;
    *p++='M'; *p++='8'; *p++='2'; *p++=' ';
    for(U i=3;i<40;i++) p=textword(p,((U*)w)[i]);
    U mains=0;
    for(U i=0;i<w->n && mains<2;i++) {
        struct row *r=w->rows+i;
        if((r->w==W && r->h==H) || (r->w==5568 && r->h==3712)) {
            mains++;
            for(U k=0;k<28;k++) p=textword(p,((U*)r)[k]);
            for(U k=0;k<28;k++) p=textword(p,((U*)&w->detail[i])[k]);
        }
    }
    *p++='\r'; *p++='\n';
    return PTR(p)-PTR(x->text);
}
static int summary(struct box *x,U path) {
    U obj[16],fd=open_file(path,2,obj);
    if(fd==UNKNOWN) return 0;
    U buf=PTR(&x->readback);
    int ok=read_file(PTR(obj),buf,7,6) && RD(buf)==0x31303d53 && HALF(buf+4)==0x0a0d;
    if(ok) ok=write_file(fd,PTR(x->text),format(x),sizeof x->text);
    return close_file(fd) && ok;
}
U m8_export(struct box *x,U path,U log) {
    U er=0x4d380000;
    if(!enter(&x->locked)) return er|0x400;
    struct wire *w=&x->wire;
    if(!x->frozen) {
        if(!enter(&x->s.writer)) {er|=0x400; goto done;}
        U n=x->s.n;
        if(!n || n>16) {barrier(); x->s.writer=0;goto done;}
        if(x->j.ownership==PENDING) release(x);
        w->magic=0x3256384d; w->version=2; w->bytes=sizeof *w; w->n=n;
        w->dropped=x->s.dropped;
        for(U k=0;k<32;k++) ((U*)&w->j)[k]=((U*)&x->j)[k];
        for(U i=0;i<n;i++) {
            struct row *r=x->s.rows+i;
            for(U k=0;k<28;k++) ((U*)&w->rows[i])[k]=((U*)r)[k];
            w->flags|=r->flags;
            if(r->probe_us>w->peak) w->peak=r->probe_us;
        }
        x->frozen=1;
        barrier(); x->s.writer=0;
        w->hash=checksum((U*)w,7)^checksum((U*)w+8,sizeof *w/4-8);
    }
    er|=(w->j.status<<12)|w->n;
    if(w->j.ownership>=PENDING || w->j.error) er|=0x800;
    if(!BYTE(0xc180ffe4)) {er|=0x300;goto done;}
    if(!binary(x,path)) er|=0x100;
    if(!x->logged) {
        if(summary(x,log)) x->logged=1;
        else er|=0x200;
    }
done:
    barrier(); x->locked=0;
    return er;
}
