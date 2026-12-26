/* M10 shares M9's log and submission protocol. The extension follows m9_box.
 * Index 0 owns the JPEG request. Index 1 never calls FS, pool or codec APIs. */
#define LW 5568u
#define LH 3712u
#define P16 0xc1dbc4e0u
#define P16_BASE 0xd4e00000u
#define P16_END 0xe55e8000u
#define OWNER_TAG 0x4d4c5041u
#define CHUNK 16u
#define WORK_PRI 40u
/* Stock chg_pri syscall wrapper at 0x10035e48 is ARM mode (no | 1u!). */
static inline U set_pri(U pri) { return ((U(*)(U,U))(uintptr_t)0x10035e48)(0,pri); }
_Static_assert(LW*LH==GAP && GAP*2==BLOCK, "L geometry");
_Static_assert(P16==0xc1d8cde0u+16*0x2f70u, "pool 16");
struct ml_diag {
    U width,height,pool,caller_rows,helper_rows,caller_cpu,helper_cpu;
    U ready,palette,prepare_us,process_us,joined;
};
struct ml {
    U callback,init,task[32],config[8];
    U q_wr,q_msg[4];
    T q_at[4];
    _Alignas(64) U gate,next,stop;
#ifdef FN_RECIPE
    U live_recipe, q_guard, queued_recipe[4], shot_recipe, q_overwrites;
    U q_ticket[4], q_contention;
#endif
    /* The immutable job parameters can share one line with the lease. */
    _Alignas(64) U table;
    U stride,lease;
    struct ml_diag d,log[16];
    /* Last successful still and its three separately encoded previews. */
    U preview_mask, preview_hash, preview_gap;
    U main_epoch, preview_epoch;
    U preview_diag[3][8];
    U shot_hash[16];
    U pv_msg[3];
    T pv_at[3],preview_start;
    U preview_history[3][2]; /* 4 bits per size per shot, same ring as log */
#ifdef M16
    U fx_ptr;
#endif
};
_Static_assert(sizeof(struct ml)<=1536,"private area");
static struct ml *ml_of(struct m9_box *x) { return (struct ml *)(x+1); }
#ifdef FN_RECIPE
#include "fn_shot.h"
#endif
static U preview_bit(U w,U h) {
    if(w==1620 && h==1080) return 1;
    if(w==640 && h==424) return 2;
    if(w==160 && h==120) return 4;
    return 0;
}
#ifdef FN_RECIPE
/* A ticket, not the reusable firmware message pointer, owns a record.
 * q_guard serializes payload access. No task calls or waiting under it.
 * Drop can run even when the guard is held: it only retires a ticket,
 * never changes a payload. Zero is empty. Compare modulo 2^32 within
 * a dispatch lifetime (far less than half a counter cycle). */
static inline U ml_cutoff(struct ml *p) {
    return __atomic_load_n(&p->q_wr,__ATOMIC_ACQUIRE);
}

static inline int ml_after(U ticket,U cutoff) {
    return cutoff-ticket>=0x80000000u;
}

static int ml_retire(struct ml *p,U i,U msg,U cutoff) {
    U ticket=__atomic_load_n(&p->q_ticket[i],__ATOMIC_ACQUIRE);
    if(!ticket || ml_after(ticket,cutoff) ||
       __atomic_load_n(&p->q_msg[i],__ATOMIC_RELAXED)!=msg) return 0;
    return __atomic_compare_exchange_n(&p->q_ticket[i],&ticket,0,0,
                                       __ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE);
}

static void ml_drop(struct ml *p,U msg,U cutoff) {
    for(U i=0;i<4;i++) ml_retire(p,i,msg,cutoff);
}

static int ml_claim(struct ml *p,U msg,U cutoff) {
    if(enter(&p->q_guard)) return 1;
    __atomic_add_fetch(&p->q_contention,1,__ATOMIC_RELAXED);
    ml_drop(p,msg,cutoff);
    return 0;
}
#endif

static void ml_enqueue(struct m9_box *x,U msg) {
    if(RD(msg+16)!=OP || RD(msg+12)!=0x1021640b) return;
    U d=RD(msg+20),w=HALF(d+2),h=HALF(d+4);
    if((w!=W || h!=H) && (w!=LW || h!=LH) && !preview_bit(w,h)) return;
    struct ml *p=ml_of(x);
    U bit=preview_bit(w,h);
    if(bit) {
        U index=bit>>1;
        p->pv_at[index]=lb2_now(5);
        __atomic_store_n(&p->pv_msg[index],msg,__ATOMIC_RELEASE);
        return;
    }
#ifdef FN_RECIPE
    U cutoff=ml_cutoff(p);
    T stamp=lb2_now(5);
    if(!ml_claim(p,msg,cutoff)) return;
    U last=ml_cutoff(p);
    U ticket=last+1u;
    if(!ticket) ticket=1;
    U slot=(ticket-1u)&3u;
    /* Replace a duplicate in its own slot. Prefer empty slots on wrap
     * so a retry cannot evict another queued still. */
    U target=4, oldest=slot, oldest_id=last;
    for(U n=0;n<4;n++) {
        U i=(slot+n)&3u;
        U id=__atomic_load_n(&p->q_ticket[i],__ATOMIC_ACQUIRE);
        if(!id) {
            if(target==4) target=i;
        } else if(__atomic_load_n(&p->q_msg[i],__ATOMIC_RELAXED)==msg) {
            /* A newer producer finished while this one sampled the clock. */
            if(ml_after(id,cutoff)) goto release_queue;
            target=i;
            break;
        } else if(last-id>last-oldest_id) {
            oldest_id=id;
            oldest=i;
        }
    }
    if(target==4) {
        /* Never displace a newer publication after a delayed enqueue. */
        if(ml_after(oldest_id,cutoff)) goto release_queue;
        target=oldest;
    }
    slot=target;
    U old=__atomic_exchange_n(&p->q_ticket[slot],0,__ATOMIC_ACQ_REL);
    if(old && __atomic_load_n(&p->q_msg[slot],__ATOMIC_RELAXED)!=msg)
        __atomic_add_fetch(&p->q_overwrites,1,__ATOMIC_RELAXED);
    p->queued_recipe[slot]=__atomic_load_n(&p->live_recipe,__ATOMIC_ACQUIRE);
    p->q_at[slot]=stamp;
    __atomic_store_n(&p->q_msg[slot],msg,__ATOMIC_RELAXED);
    __atomic_store_n(&p->q_ticket[slot],ticket,__ATOMIC_RELEASE);
    __atomic_store_n(&p->q_wr,ticket,__ATOMIC_RELEASE);
release_queue:
    __atomic_store_n(&p->q_guard,0,__ATOMIC_RELEASE);
#else
    U s=p->q_wr++&3u;
    p->q_at[s]=lb2_now(5);
    __atomic_store_n(&p->q_msg[s],msg,__ATOMIC_RELEASE);
#endif
}

#ifdef FN_RECIPE
/* The caller owns x->writer until the shot and preview pins are installed. */
static U ml_take(struct m9_box *x,U msg,T *at,U cutoff) {
    struct ml *p=ml_of(x);
    *at=(T)-1;
    p->shot_recipe=0;
    if(RD(msg+12)!=0x1021640b || RD(msg+16)!=OP || !ml_claim(p,msg,cutoff)) return 0;
    for(U i=0;i<4;i++) {
        if(!ml_retire(p,i,msg,cutoff)) continue;
        *at=p->q_at[i];
        p->shot_recipe=p->queued_recipe[i];
        break;
    }
    __atomic_store_n(&p->q_guard,0,__ATOMIC_RELEASE);
    return p->shot_recipe;
}

U fn_take(struct m9_box *x,U msg,T *at) {
    return ml_take(x,msg,at,ml_cutoff(ml_of(x)));
}
#else
static int ml_dequeue(struct m9_box *x,U msg,T *at) {
    if(RD(msg+12)!=0x1021640b || RD(msg+16)!=OP) return 0;
    struct ml *p=ml_of(x);
    for(U i=0;i<4;i++) {
        if(__atomic_load_n(&p->q_msg[i],__ATOMIC_ACQUIRE)==msg) {
            *at=p->q_at[i];
            __atomic_store_n(&p->q_msg[i],0,__ATOMIC_RELEASE);
            return 1;
        }
    }
    return 0;
}
#endif

static int has_spare(struct m9_box *x) { return ml_of(x)->lease!=0; }
static U p16_ok(void) {
    return BYTE(0xc265d2e4)==2 && RD(P16)==P16_BASE &&
        RD(P16+4)==P16_END-P16_BASE && BYTE(P16+0x2f28)==1 &&
        !RD(P16+0x2f6c) && !RD(0xc18102cc);
}
static U meta_ptr(U a) { return !(a&3) && a>=0xc2800000 && a<=0xc5ffffe0; }
static U spare(struct m9_box *x) {
    struct ml *p=ml_of(x);
    struct audit *j=&x->j;
    p->d.pool=16;
    if(!p16_ok()) return POOL_LOW;
    j->before=FN2(0x100cc318)(16,BLOCK);
    if(j->before<2 || j->before>6) return POOL_LOW;
    U w=FN3(0x100cc1ee)(OWNER_TAG,16,BLOCK);
    if(!w) return POOL_LOW;
    p->lease=w;
    j->ownership=OWNED;
    if(!meta_ptr(w) || RD(w)!=OWNER_TAG || !meta_ptr(RD(w+4))) return UNSAFE;
    U h=RD(w+4),b=RD(h),size=RD(h+4);
    x->handle=h;
    if(RD(h+8)!=w || (b&63) || b<P16_BASE || b>P16_END-BLOCK ||
       size<BLOCK || size>P16_END-b || !p16_ok()) return UNSAFE;
    j->after=FN2(0x100cc318)(16,BLOCK);
    if(!j->after || j->after>=j->before) return POOL_LOW;
    /* Only use the stock non-cacheable class, including the last byte. */
    if(CALL(0x1021558a,b) || CALL(0x1021558a,b+BLOCK-1)) return UNSAFE;
    j->base=b;
    return 0;
}
static void return_spare(struct m9_box *x) {
    struct ml *p=ml_of(x);
    struct audit *j=&x->j;
    U w=p->lease;
    dsb();
    if(j->ownership!=OWNED || !p16_ok() || !meta_ptr(w) || RD(w)!=OWNER_TAG ||
       !meta_ptr(x->handle) || RD(w+4)!=x->handle || RD(x->handle+8)!=w ||
       !FN2(0x100cc264)(w,16)) {
        j->ownership=QUARANTINE; x->quarantined=1; j->error|=8;
        return;
    }
    j->ownership=RETURNED;
    j->returned=FN2(0x100cc318)(16,BLOCK);
    x->handle=0; p->lease=0;
}
static U core_id(void) {
    U id;
    __asm__ volatile("mrc p15,0,%0,c0,c0,5":"=r"(id));
    return id&255;
}
static void start_helper(struct ml *p) {
    if(p->init || p->d.caller_cpu>1) return;
    p->init=2;
    U *c=p->config,*task=p->task;
    c[0]=2-p->d.caller_cpu; c[1]=WORK_PRI; c[2]=4096;
    c[4]=0x2d43465a; c[5]=0x0054554c;
    FN2(0x10198aac)(PTR(task+8),PTR(c+4));
    if((int)task[8]<=0) return;
    task[11]=p->callback; task[12]=1;
    FN3(0x10216f52)(PTR(task),0x1019895d,PTR(c));
    if((int)task[0]<=0 || CALL(0x101989a2,PTR(task))) return;
    p->init=1;
}
extern void ml_row(U,U,U);
static void run_rows(struct m9_box *x,U who) {
    struct ml *p=ml_of(x);
    struct ml_diag *d=&p->d;
    U width=d->width,stride=p->stride;
    U in=PTR(x->in)+who*2*LW,out=PTR(x->out)+who*2*LW;
    U done=0;
    while(!__atomic_load_n(&p->stop,__ATOMIC_ACQUIRE)) {
        U start=__atomic_fetch_add(&p->next,CHUNK,__ATOMIC_RELAXED);
        if(start>=d->height) break;
        U end=start+CHUNK;
        if(end>d->height) end=d->height;
        for(U y=start;y<end;y++) {
            U src=x->src_y+y*stride,dst=x->j.base+y*stride;
            ml_row(in,src,width);
            ml_row(in+width,src+GAP,width);
#ifdef M16
            struct fx_state *fx=(struct fx_state *)(uintptr_t)p->fx_ptr;
#ifdef BATCH3
            if(fx && fx->b3 && RD(fx->b3))
                ((void(*)(U,U,U,U))fx->row)(fx->b3,in,y,width);
#endif
            if(fx && fx->soft_gw) fx_soft_row(fx,in,y,width,who);
            if(p->table) {
                if(d->palette) nv65_cached_pairs(p->table,in,in+width,out,out+width,width/2);
                else nv65_pairs(p->table,in,in+width,out,out+width,width/2);
                if(fx && FX_STRENGTH(p,fx)) fx_lut_blend_row(in,in+width,out,out+width,width,FX_STRENGTH(p,fx));
            } else {
                ml_row(out,in,width);
                ml_row(out+width,in+width,width);
            }
            if(fx && fx_grain_on(fx)) fx_grain_row(fx,out,y,width,fx->fx_seed,0);
#else
            if(d->palette) nv65_cached_pairs(p->table,in,in+width,out,out+width,width/2);
            else nv65_pairs(p->table,in,in+width,out,out+width,width/2);
#endif
            ml_row(dst,out,width);
            ml_row(dst+GAP,out+width,width);
            U q=width==LW?y/14:y/10;
            if(q<256 && y==q*(width==LW?14:10)) {
                U off=((q*37u)&2047)*2;
                x->staging_pairs[q][0]=HALF(in+off)|(HALF(in+width+off)<<16);
                x->staging_pairs[q][1]=HALF(out+off)|(HALF(out+width+off)<<16);
            }
            done++;
        }
        if(!who && expired(x,lb2_now(9))) __atomic_store_n(&p->stop,1,__ATOMIC_RELEASE);
    }
    dsb();
    if(who) d->helper_rows=done;
    else d->caller_rows=done;
}
void ml_worker(struct m9_box *x) {
    struct ml *p=ml_of(x);
    U old=1;
    if(!__atomic_compare_exchange_n(&p->gate,&old,2,0,__ATOMIC_ACQUIRE,__ATOMIC_RELAXED)) return;
    p->d.helper_cpu=core_id();
    if(p->d.helper_cpu!=p->d.caller_cpu) run_rows(x,1);
    __atomic_store_n(&p->gate,0,__ATOMIC_RELEASE);
}
static U process(struct m9_box *x,U src_y,U src_uv,U table,T a) {
    struct audit *j=&x->j;
    struct ml *p=ml_of(x);
    struct ml_diag *d=&p->d;
    T t=lb2_now(6);
    if(a<x->start || t<a || expired(x,t) || src_y!=x->src_y) return CLOCK_ERROR;
    d->caller_cpu=core_id(); d->helper_cpu=UNKNOWN;
    start_helper(p);
    d->ready=p->init;
    d->pool=8;
    U status=take(x);
    if(status==POOL_LOW && j->ownership==NONE) status=spare(x);
    if(status) return status;
    T b=lb2_now(7);
    if(b<t || expired(x,b)) return TIMEOUT;
    ml_row(j->base,PTR(x->in),d->width);
    ml_row(j->base+p->stride,PTR(x->in),d->width);
    dsb();
    t=lb2_now(8);
    if(t<=b || t-b>=2000 || expired(x,t)) return BENCH_TIMEOUT;
    set_pri(WORK_PRI);
#ifdef M16
    struct fx_state *fx=(struct fx_state *)(uintptr_t)p->fx_ptr;
#ifdef BATCH3
    if(fx && fx->b3)
        ((void(*)(U,U,U,U))fx->prepare)(fx->b3,src_y,p->stride,d->width|(d->height<<16));
#endif
    int soft_ok=fx_soft_prepare(fx,src_y,p->stride,d->width,d->height);
#ifdef FN_RECIPE
    int lut_ok=table!=0u;
#else
    int lut_ok=(table!=0u && x->lut_status==LUT_READY);
#endif
    d->palette=lut_ok ? m9_prepare_rows(x,src_uv,table,d->width) : 0u;
#else
    d->palette=m9_prepare_rows(x,src_uv,table,d->width);
#endif
    T ready=lb2_now(17);
    if(ready<t || expired(x,ready)) { set_pri(0); return TIMEOUT; }
    d->prepare_us=(U)(ready-t);
#ifdef M16
    p->next=0; p->stop=0; p->table=lut_ok ? table : 0u;
#else
    p->next=0; p->stop=0; p->table=table;
#endif
    if(p->init==1 && p->config[0]==2-d->caller_cpu) {
        __atomic_store_n(&p->gate,1,__ATOMIC_RELEASE);
        FN2(0x101989a8)(PTR(p->task),1);
    }
    run_rows(x,0);
    /* Close unclaimed work before joining. A late wake may not touch a
     * returned lease. If executing, the helper owns its current chunk. */
    U pending=1;
    __atomic_compare_exchange_n(&p->gate,&pending,0,0,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE);
    while(__atomic_load_n(&p->gate,__ATOMIC_ACQUIRE)) CALL(0x10217026,1);
#ifdef M16
    if(soft_ok && fx) fx->soft_hits++;
    if(fx_grain_on(fx)) fx->grain_hits++;
    if(fx_stamp_on(fx)) {
        U aspect=fx->aspect_override ? fx->aspect_override : (fx->view_mask_ptr ? RD(fx->view_mask_ptr) : 0u);
        fx_date_stamp_plane(fx,j->base,j->base+GAP,p->stride,p->stride,d->width,d->height,aspect);
    }
    if(fx) fx->fx_shots++;
#endif
    set_pri(0);
    d->joined=1;
    T end=lb2_now(10);
    d->process_us=(U)(end-ready);
    j->lut=d->process_us+d->prepare_us;
    j->rows=d->caller_rows+d->helper_rows;
    if(p->stop || j->rows!=d->height || end<ready || expired(x,end)) return TIMEOUT;
    return PUBLISHED;
}
