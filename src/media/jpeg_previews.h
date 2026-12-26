/* C 1.81 still JPEG previews. Process a separate, non-cacheable lease;
 * never modify the camera's input planes, queue message or descriptor. */
static int preview_layout(U bit,U sy,U pitch,U gap) {
    /* Both observed banks in M8 v2, including the eight padded 1664-byte
       rows separating the 1620x1080 planes. */
    if(bit==1) return pitch==1664 && gap==1810432 &&
        (sy==0xcea84800u || sy==0xcef1fe00u);
    if(bit==2) return pitch==640 && gap==271360 &&
        (sy==0xcea00000u || sy==0xcee9b600u);
    return bit==4 && pitch==160 && gap==19200 &&
        (sy==0xcedf8800u || sy==0xcf293e00u);
}

static U preview_render(struct m9_box *x,U table) {
    struct ml *p=ml_of(x);
    struct audit *j=&x->j;
    U pitch=p->stride,gap=p->preview_gap;
    U rc=take(x);
    if(rc==POOL_LOW && j->ownership==NONE) rc=spare(x);
    if(rc) return rc;
    U in=PTR(x->in),out=PTR(x->out);
    /* ml_row accepts the aligned pitch, never the odd tail of 1620.
       Transform only active pairs. Padding is private and deterministic. */
    for(U k=p->d.width;k<pitch;k+=4) {
        *(U *)(uintptr_t)(out+k)=0;
        *(U *)(uintptr_t)(out+pitch+k)=0x80808080u;
    }
    set_pri(WORK_PRI);
#ifdef M16
    struct fx_state *fx=(struct fx_state *)(uintptr_t)p->fx_ptr;
    int soft_ok=fx_soft_prepare(fx,x->src_y,pitch,p->d.width,p->d.height);
#ifdef FN_RECIPE
    int lut_ok=table!=0u;
#else
    int lut_ok=(table!=0u && x->lut_status==LUT_READY);
#endif
#endif
    for(U y=0;y<p->d.height;y++) {
        if(!(y&63u) && expired(x,lb2_now(9))) break;
        U off=y*pitch;
        ml_row(in,x->src_y+off,pitch);
        ml_row(in+pitch,x->src_y+gap+off,pitch);
#ifdef M16
        if(soft_ok && fx) fx_soft_row(fx,in,y,p->d.width,0u);
        if(lut_ok) {
            nv65_pairs(table,in,in+pitch,out,out+pitch,p->d.width/2);
            if(fx && FX_STRENGTH(p,fx)) fx_lut_blend_row(in,in+pitch,out,out+pitch,p->d.width,FX_STRENGTH(p,fx));
        } else {
            ml_row(out,in,pitch);
            ml_row(out+pitch,in+pitch,pitch);
        }
        if(fx && fx_grain_on(fx)) fx_grain_row(fx,out,y,p->d.width,fx->fx_seed,1);
#else
        nv65_pairs(table,in,in+pitch,out,out+pitch,p->d.width/2);
#endif
        ml_row(j->base+off,out,pitch);
        ml_row(j->base+gap+off,out+pitch,pitch);
        j->rows++;
    }
#ifdef M16
    if(j->rows==p->d.height && fx_stamp_on(fx) && p->d.width>=320u) {
        U aspect=fx->aspect_override ? fx->aspect_override : (fx->view_mask_ptr ? RD(fx->view_mask_ptr) : 0u);
        fx_date_stamp_plane(fx,j->base,j->base+gap,pitch,pitch,p->d.width,p->d.height,aspect);
    }
#endif
    dsb();
    set_pri(0);
    T end=lb2_now(10);
    j->elapsed=(U)(end-x->start);
    return j->rows==p->d.height && !expired(x,end) ? PUBLISHED : TIMEOUT;
}

/* A single preview can be submitted repeatedly as JPEG quality changes.
 * Rebind the same processed planes on every attempt, even if stock code
 * reconstructs its parameter block. Never release an in-flight lease. */
static void preview_bind(struct m9_box *x,U msg,U params) {
    struct ml *p=ml_of(x);
    struct audit *j=&x->j;
    U y=RD(params+112),gap=p->preview_gap;
    if(RD(msg+20)!=j->desc || BYTE(params+24)!=1 ||
       HALF(params+26)!=p->d.width || HALF(params+28)!=p->d.height ||
       (y!=x->src_y && y!=j->base) || RD(params+116)!=y+gap ||
       RD(params+120)!=p->stride || RD(params+124)!=p->stride) {
        j->status=PARAM_CHANGED;
        return;
    }
    dsb();
    *(U *)(uintptr_t)(params+112)=j->base;
    *(U *)(uintptr_t)(params+116)=j->base+gap;
    j->codec_valid=0;
    j->submits++;
}

static void preview_record(struct m9_box *x,U index,U status) {
    U slot=(x->n_records-1)&15u,shift=4*(slot&7u);
    U *word=&ml_of(x)->preview_history[index][slot>>3];
    *word=(*word&~(15u<<shift))|(status<<shift);
}

#ifdef FN_RECIPE
U fn_preview(struct m9_box *x,U bit,U retry) {
    struct ml *p=ml_of(x);
    if(!bit || (bit!=1 && bit!=2 && bit!=4) || x->quarantined ||
       p->preview_epoch!=__atomic_load_n(&p->main_epoch,__ATOMIC_ACQUIRE) ||
       (retry && p->preview_diag[bit>>1][0]!=PUBLISHED)) return 0;
    U tag=p->shot_recipe,table=FN_TABLE(tag);
    return table && FN_HASH(table)==p->preview_hash ? tag : 0;
}
#endif

static U preview_call(struct m9_box *x,U msg,U d,U bit,U table) {
    if(!enter(&x->writer)) return original(msg,0);
    struct ml *p=ml_of(x);
    struct audit *j=&x->j;
    U i=bit>>1, *log=p->preview_diag[i];
    U y=RD(d+20),pitch=RD(d+12),gap=RD(d+24)-y;
    U queued=__atomic_exchange_n(&p->pv_msg[i],0,__ATOMIC_ACQ_REL);
    T now=lb2_now(0);
    U rc=UNSEEN;
    /* A second queue job is distinct from a quality retry inside original().
     * Only replay a successful size from this still, with a fresh enqueue,
     * unchanged bank and LUT, and a bounded lifetime. */
    U retry=!(p->preview_mask&bit);
    if(!x->quarantined && p->preview_epoch==__atomic_load_n(&p->main_epoch,__ATOMIC_ACQUIRE) &&
       (!retry || log[0]==PUBLISHED)) {
        p->preview_mask&=~bit;
#ifdef M16
        struct fx_state *fx=(struct fx_state *)(uintptr_t)p->fx_ptr;
        int fx_on=fx_any_pixel_effect(fx);
#ifdef FN_RECIPE
        table=FN_TABLE(fn_preview(x,bit,retry));
        if(!table && (!fx_on || FN_TABLE(p->shot_recipe))) rc=LUT_CHANGED;
#else
        if(!fx_on && (x->lut_status!=LUT_READY || x->lut_hash!=p->preview_hash)) rc=LUT_CHANGED;
        else if(fx_on && x->lut_status==LUT_READY && x->lut_hash!=p->preview_hash) rc=LUT_CHANGED;
#endif
#else
        if(x->lut_status!=LUT_READY || x->lut_hash!=p->preview_hash) rc=LUT_CHANGED;
#endif
        else if(queued!=msg || RD(msg+12)!=0x1021640b || now<p->pv_at[i] ||
                now-p->pv_at[i]>=8000000u) rc=NOT_SYNC;
        else if(retry && (p->pv_at[i]<p->preview_start ||
                          now-p->preview_start>=8000000u)) rc=PREVIEW_EXPIRED;
        else if(retry && log[1]!=y) rc=BANK_CHANGED;
        else if(BYTE(d)!=1 || RD(d+16)!=pitch || BYTE(0xc265d2e4)!=2 ||
                !preview_layout(bit,y,pitch,gap)) rc=BAD_LAYOUT;
        else {
            for(U k=0;k<32;k++) ((U *)j)[k]=0;
            p->d.width=HALF(d+2); p->d.height=HALF(d+4);
            p->stride=pitch; p->preview_gap=gap;
            x->src_y=y; x->start=now; j->desc=d;
            j->status=preview_render(x,table);
            x->owner=msg; x->armed=j->status==PUBLISHED;
            U result=original(msg,0);
            x->armed=0; x->owner=0; p->preview_gap=0;
            if(j->ownership==OWNED) {
                if(j->submits!=j->completions) {
                    j->ownership=QUARANTINE; j->status=NO_COMPLETION;
                    x->quarantined=1;
                } else {
                    if(j->status==PUBLISHED && (!j->submits || result!=1 ||
                       !j->codec_valid || j->codec_status || !j->codec_bytes))
                        j->status=ENCODE_ERROR;
                    release(x);
                    if(j->ownership!=RETURNED || (j->error&~2u)) x->quarantined=1;
                }
            }
            log[0]=j->status; log[1]=y; log[2]=j->rows; log[3]=j->elapsed;
            log[4]=j->submits; log[5]=j->completions; log[6]=j->codec_bytes;
            log[7]=j->ownership;
            preview_record(x,i,retry && j->status==PUBLISHED ? REQUEUED : j->status);
            barrier(); x->writer=0;
            return result;
        }
        for(U k=2;k<8;k++) log[k]=0;
        log[0]=rc; log[1]=y;
        preview_record(x,i,rc);
    }
    barrier(); x->writer=0;
    return original(msg,0);
}
