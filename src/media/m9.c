/* M9: multi-shot M-size 65^3 3D LUT loaded dynamically from A:\ZFC\LUT65.BIN.
 * Built for C 1.81; reuses bounded fixed-pool checks from probe_ml.c. */
#include "probe_ml.c"
#include <stddef.h>

#define FN2(address) ((U(*)(U,U))(uintptr_t)((address)|1u))
#define FN3(address) ((U(*)(U,U,U))(uintptr_t)((address)|1u))
#define FN4(address) ((U(*)(U,U,U,U))(uintptr_t)((address)|1u))
#define PTR(p) ((U)(uintptr_t)(p))

#define POOL 0xc1da4960u
#define MUTEX 0xc1eb5600u
#define SLOT0_Y 0xf6bae800u
#define SLOT1_Y 0xf931a800u
#define SLOT2_Y 0xfba86800u
#define GAP 20668416u
#define W 4176u
#define H 2784u
#define S 4224u
#define B (4u*W)
#define BLOCK 0x276c000u
#define LIMIT_US 3500000u
#define CUT_US (LIMIT_US-20000u)
#define OP 0x42181801u
#define LUT65_BYTES (512u+65u*65u*65u*4u)
#define OK 0x04370080u

enum { UNSEEN, PUBLISHED, POOL_LOW, UNSAFE, CLOCK_ERROR, BENCH_TIMEOUT,
       TIMEOUT, PARAM_CHANGED, ENCODE_ERROR, NO_COMPLETION, NOT_SYNC, BAD_LAYOUT,
       LUT_CHANGED, PREVIEW_EXPIRED, REQUEUED, BANK_CHANGED };
enum { NONE, OWNED, RETURNED, PENDING, QUARANTINE };
enum { LUT_UNINIT, LUT_READY, LUT_MISSING, LUT_BAD_SIZE, LUT_IO_ERR, LUT_BAD_HEADER };

extern void m8_row(U,U);
extern void ml_row(U,U,U);
extern void nv65_pairs(U,U,U,U,U,U);
extern void dma_clean(U,U);
static inline void dsb(void) { __asm__ volatile("dsb sy":::"memory"); }

struct audit {
    U status,index,ownership,before,after,pre_return,returned,base;
    U bench,copy,lut,write,rows,elapsed,age,orig;
    U submits,completions,rc,bench_bytes,borrow_us,return_us,commit_us,codec_status;
    U error,attempts,callback,desc,codec_valid,codec_bytes,timeout,flags;
};

struct m9_shot {
    U seq,src_y,dst_base,status;
    U ownership,before,after,returned;
    U copy_us,lut_us,write_us,elapsed_us;
    U orig_us,codec_bytes,flags_and_status,error;
};

struct m9_wire {
    U magic,version,bytes,lut_status;
    U lut_hash,total_m,published_m,skipped_no_lut;
    U skipped_pool_low,skipped_timeout,skipped_error,quarantined;
    U last_status,n_records,dropped,hash;
    struct m9_shot shots[16];
    U sample_pairs[256][2];
    U reserved[240];
};

struct m9_box {
    struct audit j;
    U armed,owner,handle,mutex,locked,logged_len;
    volatile U queued;
    volatile T queued_at;
    T start;
    U lut_status,lut_hash;
    U total_m,published_m,skipped_no_lut,skipped_pool_low;
    U skipped_timeout,skipped_error,quarantined,last_status;
    U n_records,dropped,writer;
    U src_y,cur_seq;
    struct m9_shot shots[16];
    U staging_pairs[256][2];
    U live_pairs[256][2];
    _Alignas(64) unsigned char in[B*2],out[B*2];
    _Alignas(512) struct m9_wire wire,readback;
    _Alignas(512) char text[1024];
};

_Static_assert(sizeof(struct m9_shot)==64,"shot");
_Static_assert(sizeof(struct m9_wire)==4096 &&
               offsetof(struct m9_wire,shots)==64 &&
               offsetof(struct m9_wire,sample_pairs)==1088,"wire");
_Static_assert(offsetof(struct m9_box,wire)==72192 &&
               offsetof(struct m9_box,readback)==76288 &&
               offsetof(struct m9_box,text)==80384 &&
               sizeof(struct m9_box)==81408,"box layout");

static int is_m_source(U y) {
    return y==SLOT0_Y || y==SLOT1_Y || y==SLOT2_Y;
}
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

#ifdef M9_ADAPTIVE
#include "m9_adaptive.h"
#endif
#ifdef M16
#include "photo_fx.h"
#endif

#ifndef FN_RECIPE
static inline
#endif
U fn_load_table(U lut_buf,U lut_path,U *hash) {
    *hash=0;
    if(!lut_buf || !lut_path) return LUT_MISSING;
    U obj[16],fd=open_file(lut_path,0,obj);
    if(fd==UNKNOWN) return LUT_MISSING;
    ((void(*)(U,U))0x1002c20c)(lut_buf,LUT65_BYTES+512);
    U cur=lut_buf,rem=LUT65_BYTES+1,status=LUT_READY;
    while(rem) {
        U got=0;
        U rc=FN4(0x10337224)(PTR(obj),cur,rem,PTR(&got));
        if(rc!=OK || got>rem) { status=LUT_IO_ERR; break; }
        if(got==0) {
            if(rem!=1) status=LUT_BAD_SIZE;
            break;
        }
        cur+=got;
        rem-=got;
        if(rem==0) { status=LUT_BAD_SIZE; break; }
    }
    if(!close_file(fd)) status=LUT_IO_ERR;
    if(status==LUT_READY) {
        ((void(*)(U,U))0x1002c20c)(lut_buf,LUT65_BYTES+512);
        dsb();
#ifdef M9_ADAPTIVE
        if(!nv65_header(lut_buf)) return LUT_BAD_HEADER;
#endif
#ifdef FN_RECIPE
        /* Packed NV65 nodes contain three 8-bit samples, no reserved bits. */
        const U *node=(const U *)(uintptr_t)(lut_buf+512);
        for(U i=0;i<65u*65u*65u;i++)
            if(node[i] & ~(255u | (255u<<11) | (255u<<22))) return LUT_BAD_HEADER;
#endif
        *hash=checksum((const U *)(uintptr_t)lut_buf,LUT65_BYTES/4);
    }
    return status;
}

#ifdef M10
void m9_init(struct m9_box *x,U lut_buf,U lut_path,U callback) {
    *(U *)(x+1)=callback;
#else
void m9_init(struct m9_box *x,U lut_buf,U lut_path) {
#endif
    x->lut_status=fn_load_table(lut_buf,lut_path,&x->lut_hash);
}

static U take(struct m9_box *x) {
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

static void give(struct m9_box *x) {
    struct audit *j=&x->j;
    if(j->ownership!=OWNED && j->ownership!=PENDING) return;
    dsb();
    j->ownership=PENDING;
    j->attempts++;
    if(x->mutex!=RD(MUTEX) || !pool_lock(1)) return;
    U p=x->handle;
    struct fixed f;
    if(fixed(8,&f) && f.free<3 && meta(p) && x->mutex==RD(MUTEX) && active(p)) {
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

#ifdef M10
static void return_spare(struct m9_box *);
static int has_spare(struct m9_box *);
#endif
static void release(struct m9_box *x) {
    T t=lb2_now(14);
#ifdef M10
    if(has_spare(x)) return_spare(x);
    else
#endif
    give(x);
    x->j.return_us+=(U)(lb2_now(15)-t);
}

#ifdef M10
static void ml_enqueue(struct m9_box *,U);
#endif
void m9_start(struct m9_box *x,U msg) {
#ifdef M10
    ml_enqueue(x,msg);
#else
    if(RD(msg+16)==OP && RD(msg+12)==0x1021640b) {
        x->queued=0;
        x->queued_at=lb2_now(5);
        barrier();
        x->queued=msg;
    }
#endif
}

static U expired(struct m9_box *x,T t) {
    return t<x->start || t-x->start>=CUT_US;
}

#ifdef M10
#include "m10.h"
#include "jpeg_previews.h"
#else
static void sample_pair(struct m9_box *x,U sidx) {
    U off=((sidx*37u)&511u)*2u+((sidx&3u)*1024u);
    x->staging_pairs[sidx][0]=HALF(x->in+off)|(HALF(x->in+B+off)<<16);
    x->staging_pairs[sidx][1]=HALF(x->out+off)|(HALF(x->out+B+off)<<16);
}

static U process(struct m9_box *x,U src_y,U src_uv,U table,T a) {
    struct audit *j=&x->j;
    T t=lb2_now(6);
    j->age=(U)(a-x->start);
    if(expired(x,t) || a<x->start || t<a) return CLOCK_ERROR;
    U status=take(x);
    T b=lb2_now(7);
    j->borrow_us=(U)(b-t);
    if(status) return status;
    if(expired(x,b) || b<t) return TIMEOUT;
    for(U k=0;k<2;k++) {
        m8_row(j->base+k*S,PTR(x->in));
        dsb();
        j->bench_bytes+=W;
        t=lb2_now(8);
        j->bench=(U)(t-b);
        if(t<b || expired(x,t) || t-b>=2000) return BENCH_TIMEOUT;
    }
    if(!j->bench) return CLOCK_ERROR;
#ifdef M9_ADAPTIVE
    U cached=m9_prepare_rows(x,src_uv,table);
    T ready=lb2_now(17);
    if(ready<t || expired(x,ready)) return TIMEOUT;
    j->lut+=(U)(ready-t);
    t=ready;
#endif
    U acc=0,sidx=0;
    for(U y=0;y<H;y+=4) {
        if(expired(x,t)) return TIMEOUT;
        for(U k=0;k<4;k++) {
            m8_row(PTR(x->in)+W*k,src_y+(y+k)*S);
            m8_row(PTR(x->in)+B+W*k,src_uv+(y+k)*S);
        }
        T u=lb2_now(9);
        j->copy+=(U)(u-t);
        if(u<t || expired(x,u)) return TIMEOUT;
#ifdef M9_ADAPTIVE
        if(cached) nv65_cached_pairs(table,PTR(x->in),PTR(x->in)+B,PTR(x->out),PTR(x->out)+B,B/2);
        else
#endif
        nv65_pairs(table,PTR(x->in),PTR(x->in)+B,PTR(x->out),PTR(x->out)+B,B/2);
        T v=lb2_now(10);
        j->lut+=(U)(v-u);
        if(v<u || expired(x,v)) return TIMEOUT;
        for(U k=0;k<4;k++) {
            m8_row(j->base+(y+k)*S,PTR(x->out)+W*k);
            m8_row(j->base+GAP+(y+k)*S,PTR(x->out)+B+W*k);
        }
        dsb();
        t=lb2_now(11);
        j->write+=(U)(t-v);
        j->rows=y+4;
        if(t<v || expired(x,t)) return TIMEOUT;
        acc+=256;
        if(acc>=696) {
            acc-=696;
            if(sidx<256) sample_pair(x,sidx++);
        }
    }
    dsb();
    return PUBLISHED;
}

#endif
static void configure(struct m9_box *x,U msg,U p) {
    if(!x->armed || x->owner!=msg) return;
    struct audit *j=&x->j;
#ifdef M10
    U width=ml_of(x)->d.width,height=ml_of(x)->d.height,pitch=ml_of(x)->stride;
#else
    U width=W,height=H,pitch=S;
#endif
    /* The codec may reconstruct the parameter block on a quality retry.
     * Rebind the existing lease, never transform an already graded plane. */
    U y=RD(p+112);
    if(RD(msg+20)!=j->desc || BYTE(p+24)!=1 || HALF(p+26)!=width || HALF(p+28)!=height ||
       (y!=x->src_y && (!j->submits || y!=j->base)) || RD(p+116)!=y+GAP ||
       RD(p+120)!=pitch || RD(p+124)!=pitch) {
        j->status=PARAM_CHANGED;
        if(!j->submits) { x->armed=0; release(x); }
        return;
    }
    if(!j->submits) {
        T t=lb2_now(13);
        j->commit_us=(U)(t-x->start);
        if(expired(x,t)) { x->armed=0; j->status=TIMEOUT; j->timeout=1; release(x); return; }
    }
    dsb();
    *(U *)(uintptr_t)(p+112)=j->base;
    *(U *)(uintptr_t)(p+116)=j->base+GAP;
    j->codec_valid=0; j->codec_bytes=0; j->codec_status=UNKNOWN;
    j->submits++;
}

void m9_bind(struct m9_box *x,U msg,U p) {
#ifdef M10
    if(x->armed && x->owner==msg && ml_of(x)->preview_gap) {
        preview_bind(x,msg,p);
        return;
    }
#endif
    if(x->armed && x->owner==msg) configure(x,msg,p);
}

void m9_done(struct m9_box *x,U msg,U flags) {
    if(!x->armed || msg!=x->owner) return;
    struct audit *j=&x->j;
    j->flags|=flags;
    if(!(flags&1u) || RD(msg+20)!=j->desc || j->completions+1!=j->submits) return;
    j->completions++;
    j->codec_status=BYTE(j->desc+0x40);
    j->codec_bytes=RD(j->desc+0x48);
    j->codec_valid=1;
}

static void record_shot(struct m9_box *x) {
    struct audit *j=&x->j;
    U slot=x->n_records&15u;
    struct m9_shot *sh=x->shots+slot;
#ifdef M10
    for(U k=0;k<12;k++) ((U *)&ml_of(x)->log[slot])[k]=((U *)&ml_of(x)->d)[k];
#ifdef FN_RECIPE
    U table=FN_TABLE(ml_of(x)->shot_recipe);
    ml_of(x)->shot_hash[slot]=table ? FN_HASH(table) : 0;
#else
    ml_of(x)->shot_hash[slot]=x->lut_hash;
#endif
#endif
    sh->seq=x->cur_seq;
    sh->src_y=x->src_y;
    sh->dst_base=j->base;
    sh->status=j->status;
    sh->ownership=j->ownership;
    sh->before=j->before;
    sh->after=j->after;
    sh->returned=j->returned;
    sh->copy_us=j->copy;
    sh->lut_us=j->lut;
    sh->write_us=j->write;
    sh->elapsed_us=j->elapsed;
    sh->orig_us=j->orig;
    sh->codec_bytes=j->codec_bytes;
    sh->flags_and_status=((j->codec_valid&1u)<<24)|((j->codec_status&0xffu)<<16)|(j->flags&0xffffu);
    sh->error=j->error;
    x->n_records++;
    if(x->n_records>16) x->dropped++;
    x->last_status=j->status;
}

U m9_call(struct m9_box *x,U msg,U early,U lut_buf) {
#ifdef FN_RECIPE
    /* Freeze the publication boundary before any path can be preempted. */
    U cutoff=ml_cutoff(ml_of(x));
#endif
    U d=RD(msg+20);
    U w=HALF(d+2),h=HALF(d+4),op=RD(msg+16);
#ifdef M10
    U bit=preview_bit(w,h);
    if(bit && op==OP && !early) return preview_call(x,msg,d,bit,lut_buf);
    if(((w!=W || h!=H) && (w!=LW || h!=LH)) || op!=OP) return original(msg,early);
    /* A stock/busy main must also invalidate retries from the previous still. */
    U epoch=__atomic_add_fetch(&ml_of(x)->main_epoch,1,__ATOMIC_ACQ_REL);
    if(early) return original(msg,early);
    U pitch=w==LW?LW:S;
#else
    if(w!=W || h!=H || op!=OP || early) return original(msg,early);
    U pitch=S;
#endif
    if(!enter(&x->writer)) {
#ifdef FN_RECIPE
        ml_drop(ml_of(x),msg,cutoff);
#endif
        return original(msg,early);
    }

    struct audit *j=&x->j;
    for(U k=0;k<32;k++) ((U *)j)[k]=0;
    T a=lb2_now(0);
    U mode=BYTE(d),sy=RD(d+12),sc=RD(d+16),y=RD(d+20),uv=RD(d+24);
#ifdef M10
    struct ml *ml=ml_of(x);
    for(U k=0;k<12;k++) ((U *)&ml->d)[k]=0;
    ml->d.width=w; ml->d.height=h; ml->stride=pitch;
#endif
    x->src_y=y;
    x->total_m++;
    x->cur_seq=x->total_m;
    j->index=x->cur_seq;

    U paired=0;
#ifdef M10
    T q_at=0;
#ifdef FN_RECIPE
    lut_buf=FN_TABLE(ml_take(x,msg,&q_at,cutoff));
    if(q_at!=(T)-1
#else
    if(ml_dequeue(x,msg,&q_at)
#endif
       && a>=q_at && a-q_at<8000000u) {
        j->age=(U)(a-q_at);
        x->start=a;
        paired=1;
    }
#else
    if(x->queued==msg && RD(msg+12)==0x1021640b && op==OP) {
        barrier();
        x->start=x->queued_at;
        x->queued=0;
        paired=1;
    }
#endif

    if(x->quarantined) {
        j->status=NO_COMPLETION; x->skipped_error++;
#ifdef M16
#ifdef FN_RECIPE
    } else if(!lut_buf &&
#else
    } else if((!lut_buf || x->lut_status!=LUT_READY) &&
#endif
              !fx_any_pixel_effect((const struct fx_state *)(uintptr_t)ml_of(x)->fx_ptr)) {
        j->status=UNSEEN; x->skipped_no_lut++;
#else
    } else if(!lut_buf || x->lut_status!=LUT_READY) {
        j->status=UNSEEN; x->skipped_no_lut++;
#endif
    } else {
        struct fixed p8,p9;
        U cfg=BYTE(0xc265d2e4);
        int ok8=fixed(8,&p8),ok9=fixed(9,&p9);
        if(!ok8 || !ok9 || cfg!=2 || mode!=1 || sy!=pitch || sc!=pitch ||
           uv<=y || uv-y!=GAP || !is_m_source(y) || p9.free>=3) {
            j->status=BAD_LAYOUT; x->skipped_error++;
#ifndef M10
        } else if(p8.free<2) {
            j->status=POOL_LOW; j->before=p8.free; x->skipped_pool_low++;
#endif
        } else if(!paired || RD(msg+12)!=0x1021640b) {
            j->status=NOT_SYNC; x->skipped_error++;
        } else {
            j->callback=0x1021640b;
            j->desc=d;
            x->owner=msg;
            j->status=process(x,y,y+GAP,lut_buf,a);
            T stop=lb2_now(16);
            j->elapsed=(U)(stop-x->start);
            if(j->status==PUBLISHED && expired(x,stop)) j->status=TIMEOUT;
            if(j->status==TIMEOUT || j->status==BENCH_TIMEOUT) x->skipped_timeout++;
            else if(j->status==POOL_LOW) x->skipped_pool_low++;
            else if(j->status!=PUBLISHED) x->skipped_error++;
            if(j->status==PUBLISHED) x->armed=1;
            else if(j->ownership==OWNED) release(x);
        }
    }

    T b=lb2_now(17);
    U result=original(msg,early);
    T c=lb2_now(2);
    x->armed=0; x->owner=0;
    j->orig=(U)(c-b); j->rc=result;
    if(j->ownership==OWNED) {
        if(j->submits!=j->completions) {
            j->ownership=QUARANTINE;
            x->quarantined=1;
            j->status=NO_COMPLETION;
            x->skipped_error++;
        } else {
            if(j->status==PUBLISHED && !j->submits) {
                j->status=PARAM_CHANGED; x->skipped_error++;
            } else if(j->status==PUBLISHED &&
                      (result!=1 || !j->codec_valid || j->codec_status!=0 ||
                       !j->codec_bytes || !(j->flags&1u))) {
                j->status=ENCODE_ERROR; x->skipped_error++;
            } else if(j->status==PUBLISHED) {
                x->published_m++;
                for(U i=0;i<256;i++) {
                    x->live_pairs[i][0]=x->staging_pairs[i][0];
                    x->live_pairs[i][1]=x->staging_pairs[i][1];
                }
            }
            release(x);
#ifdef M10
            /* Error bit 2 (returned != before) is informational under concurrent
             * multi-shot activity; quarantine only on structural/free errors. */
            if(j->ownership!=RETURNED || (j->error&~2u)) x->quarantined=1;
#else
            if(j->ownership!=RETURNED || j->error) x->quarantined=1;
#endif
        }
    }

    record_shot(x);
#ifdef M10
    ml->preview_mask=j->status==PUBLISHED && !x->quarantined ? 7u : 0u;
#ifdef FN_RECIPE
    ml->preview_hash=lut_buf ? FN_HASH(lut_buf) : 0;
#else
    ml->preview_hash=x->lut_hash;
#endif
    ml->preview_start=c;
    ml->preview_epoch=epoch;
    for(U i=0;i<3;i++) preview_record(x,i,UNSEEN);
    for(U i=0;i<3;i++) for(U k=0;k<8;k++) ml->preview_diag[i][k]=0;
#endif
    barrier(); x->writer=0;
    return result;
}

static int binary(struct m9_box *x,U path) {
    U obj[16],fd=open_file(path,0x301,obj);
    if(fd==UNKNOWN) return 0;
    int ok=write_file(fd,PTR(&x->wire),sizeof x->wire,sizeof x->wire);
    if(!close_file(fd) || !ok) return 0;
    fd=open_file(path,0,obj);
    if(fd==UNKNOWN) return 0;
    U dst=PTR(&x->readback);
    ((void(*)(U,U))0x1002c20c)(dst,sizeof x->wire);
    ok=read_file(PTR(obj),dst,sizeof x->wire,sizeof x->wire);
    if(!close_file(fd) || !ok) return 0;
    for(U i=0;i<sizeof x->wire;i+=4)
        if(RD(dst+i)!=RD(PTR(&x->wire)+i)) return 0;
    return 1;
}

static U format_log(struct m9_box *x) {
    char *p=x->text;
    *p++='M'; *p++='9'; *p++='1';
    for(U i=3;i<16;i++) {
        U v=((const U *)&x->wire)[i];
        *p++=' ';
        for(int sh=28;sh>=0;sh-=4) {
            U d=(v>>sh)&15u;
            *p++=(char)(d<10u?'0'+d:'A'+d-10u);
        }
    }
    *p++='\r'; *p++='\n';
    return PTR(p)-PTR(x->text);
}

static int summary(struct m9_box *x,U path) {
    U obj[16],fd;
    U buf=PTR(&x->readback);
    /* Reopening Firmware Version after a burst must refresh the same M91
       record. Only replace a file that still matches our previous export. */
    if(x->logged_len) {
        if(x->logged_len>512) return 0;
        fd=open_file(path,0,obj);
        if(fd==UNKNOWN) return 0;
        int same=read_file(PTR(obj),buf,7+x->logged_len,6+x->logged_len);
        if(!close_file(fd) || !same) return 0;
        for(U i=0;i<x->logged_len;i++)
            if(BYTE(buf+6+i)!=(unsigned char)x->text[512+i]) return 0;
    }
    fd=open_file(path,2,obj);
    if(fd==UNKNOWN) return 0;
    int ok=read_file(PTR(obj),buf,x->logged_len?6:7,6) && RD(buf)==0x31303d53 && HALF(buf+4)==0x0a0d;
    U len=format_log(x);
    if(ok) ok=write_file(fd,PTR(x->text),len,512);
    if(!close_file(fd) || !ok) return 0;
    for(U i=0;i<len;i++) x->text[512+i]=x->text[i];
    x->logged_len=len;
    return 1;
}

U m9_export(struct m9_box *x,U path,U log) {
    U er=0x4d390000u|((x->lut_status&15u)<<12)|(x->published_m&255u);
    if(!enter(&x->locked)) return er|0x400u;
    if(!enter(&x->writer)) { barrier(); x->locked=0; return er|0x400u; }
    struct m9_wire *w=&x->wire;
    for(U k=0;k<sizeof *w/4;k++) ((U *)w)[k]=0;
    w->magic=0x3156394du;
    w->version=1;
    w->bytes=sizeof *w;
    w->lut_status=x->lut_status;
    w->lut_hash=x->lut_hash;
    w->total_m=x->total_m;
    w->published_m=x->published_m;
    w->skipped_no_lut=x->skipped_no_lut;
    w->skipped_pool_low=x->skipped_pool_low;
    w->skipped_timeout=x->skipped_timeout;
    w->skipped_error=x->skipped_error;
    w->quarantined=x->quarantined;
    w->last_status=x->last_status;
    w->n_records=x->n_records;
    w->dropped=x->dropped;
    for(U i=0;i<16;i++) {
        const U *src=(const U *)(x->shots+i);
        U *dst=(U *)(w->shots+i);
        for(U k=0;k<16;k++) dst[k]=src[k];
    }
    for(U i=0;i<256;i++) {
        w->sample_pairs[i][0]=x->live_pairs[i][0];
        w->sample_pairs[i][1]=x->live_pairs[i][1];
    }
#ifdef M10
    w->reserved[0]=0x30314c4d;
    for(U i=0;i<16*12;i++) w->reserved[1+i]=((U *)ml_of(x)->log)[i];
    w->reserved[193]=0x31565250u; /* PRV1 */
    for(U i=0;i<3;i++) for(U k=0;k<8;k++)
        w->reserved[194+i*8+k]=ml_of(x)->preview_diag[i][k];
    for(U i=0;i<16;i++) w->reserved[218+i]=ml_of(x)->shot_hash[i];
    for(U i=0;i<3;i++) for(U k=0;k<2;k++)
        w->reserved[234+2*i+k]=ml_of(x)->preview_history[i][k];
#endif
    w->hash=checksum((const U *)w,15)^checksum((const U *)w+16,sizeof *w/4-16);
    barrier(); x->writer=0;

    if(x->quarantined) er|=0x800u;
    if(!BYTE(0xc180ffe4)) { er|=0x300u; goto done; }
    if(!binary(x,path)) er|=0x100u;
    if(!summary(x,log)) er|=0x200u;
done:
    barrier(); x->locked=0;
    return er;
}

#ifdef M16
void m16_set_fx(struct m9_box *x, U fx_ptr) {
    ml_of(x)->fx_ptr = fx_ptr;
}
U m16_fx_soft_prepare(struct fx_state *fx, U src_y, U stride, U w, U h) {
    return (U)fx_soft_prepare(fx, src_y, stride, w, h);
}
void m16_fx_soft_row(const struct fx_state *fx, U row_addr, U y, U w, U who) {
    fx_soft_row(fx, row_addr, y, w, who);
}
void m16_fx_grain_row(const struct fx_state *fx, U row_addr, U y, U w, U seed, U is_preview) {
    fx_grain_row(fx, row_addr, y, w, seed, (int)is_preview);
}
void m16_fx_lut_blend_row(U in_y, U in_uv, U out_y, U out_uv, U w, U strength_idx) {
    fx_lut_blend_row(in_y, in_uv, out_y, out_uv, w, strength_idx);
}
U m16_fx_date_stamp(struct fx_state *fx, U y_base, U uv_base, U ys, U cs, U w, U h, U aspect_mask) {
    return (U)fx_date_stamp_plane(fx, y_base, uv_base, ys, cs, w, h, aspect_mask);
}
void m16_fx_crd_hook(struct fx_state *fx, struct fx_crd_writer *w) {
    fx_crd_hook(fx, w);
}
void m16_fx_latch_shot(struct fx_state *fx, U ctx) {
    fx_latch_shot(fx, ctx);
}
#endif
