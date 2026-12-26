/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * https://github.com/WonderLantern/wonder-lantern-z30
 * C 1.81 adaptation of session, sdload and photo LUT selection.
 * See THIRD_PARTY_NOTICES.md. Included only in the Fn selector kernel.
 */
#define FX_DECLS_ONLY
#include "photo_fx.h"
#include "fn_recipe_abi.h"
#define PREV_MAGIC 0x31524e46u
_Static_assert(offsetof(struct m11_box,recipe)==144,"menu context");

static int valid_previous(const U *w) {
    return w[0]==PREV_MAGIC && w[1]==1 && w[2]<=16 && w[3]<=1 &&
        w[4]<=3 && w[5]<=2 && w[6]<=2 && w[7]<=2 && w[8]>=1 && w[8]<=6 &&
        w[9]<=1 && w[10]<=5 && w[11]<=7 && w[12]<=16 && !(w[2] && w[12]) &&
        checksum(w,15)==w[15];
}

static void fn_restore(struct m11_box *s) {
    struct recipe *r=s->recipe;
    U *w=s->cfg_readback;
    if(read_exact(r->backup_path,PTR(w),64) && valid_previous(w)) {
        for(U i=0;i<16;i++) r->previous[i]=w[i];
        r->undo=1;
        s->active_slot=w[2]; s->lv_enable=w[3];
    }
    if(s->active_slot && !(s->slot_mask & (1u<<s->active_slot))) {
        s->active_slot=0; r->status=2;
    }
}

/* Keep a verified, complete previous tuple until both legacy files have
 * been closed and read back. Never overwrite a pending undo on retry. */
static int verified(struct m11_box *s,U path) {
    U *w=s->cfg_wire;
    w[15]=checksum(w,15);
    if(!write_cfg_file(path,PTR(w),64) || !read_exact(path,PTR(s->cfg_readback),64)) return 0;
    for(U i=0;i<16;i++) if(s->cfg_readback[i]!=w[i]) return 0;
    return 1;
}
static int persist(struct recipe *r) {
    struct m11_box *s=r->s;
    U *w=s->cfg_wire;
    if(r->undo!=1) {
        /* Keep the last durable tuple in RAM even when the card rejects
         * the very first backup write and the user makes another change. */
        r->undo=2;
        for(U i=0;i<16;i++) w[i]=r->previous[i];
        if(!verified(s,r->backup_path)) return 0;
        r->undo=1;
    }
    for(U i=0;i<16;i++) w[i]=0;
    w[0]=LUTCFG_MAGIC; w[1]=1; w[2]=s->active_slot; w[3]=s->lv_enable;
    set_zfc_cfg(s->path_buf);
    if(!verified(s,PTR(s->path_buf))) return 0;
    w[0]=FX_CFG_MAGIC;
    for(U i=2;i<=10;i++) w[i]=RD(PTR(r->fx)+4*i);
    if(!verified(s,r->fx->cfg_path)) return 0;
    for(U i=0;i<16;i++) w[i]=0;
    if(!verified(s,r->backup_path)) {
        /* Both primary files are already committed & verified. Refresh FNPREV
         * using a local buffer so r->previous stays consistent if the second
         * write also fails; always report incomplete cleanup (saved=0). */
        U committed[16];
        committed[0]=PREV_MAGIC; committed[1]=1; committed[2]=s->active_slot; committed[3]=s->lv_enable;
        for(U i=2;i<=10;i++) committed[i+2]=RD(PTR(r->fx)+4*i);
        committed[13]=committed[14]=0; committed[15]=checksum(committed,15);
        for(U i=0;i<16;i++) w[i]=committed[i];
        if(verified(s,r->backup_path)) {
            for(U i=0;i<16;i++) r->previous[i]=committed[i];
        }
        return 0;
    }
    r->undo=0;
    return 1;
}

U fn_snapshot(struct recipe *r,U *out) {
    if(!r || !out || !__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE) ||
       !try_enter(&r->gate)) return 0;
    out[0]=r->generation; out[1]=r->s->slot_mask|1u;
    out[2]=r->s->active_slot; out[3]=r->fx->lut_strength;
    out[4]=r->fx->np3_slot; out[5]=r->status;
    __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE);
    return 1;
}

U fn_label(struct recipe *r,U slot,char *out,U zh) {
    if(!out) return 0;
    out[0]=0;
    if(!r || slot>16 || !__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE)) return 0;
    if(slot) {
        const char *n=r->s->names[slot-1];
        if(!*n || (n[0]=='S' && n[1]=='L' && n[2]=='O' && n[3]=='T' && n[4]==' ' && !n[7])) {
            fmt_2d(out,slot); out[2]=0; return 0;
        }
    }
    return m11_get_slot_name(r->s,slot,out,zh);
}

static U queue(struct recipe *r,U gen,U slot,U strength,U lv,U pc) {
    if(r->status==1 || r->writing) return 2;
    if(gen!=r->generation) return 3;
    if(slot>16 || strength>3 || pc>16 || (slot && !(r->s->slot_mask&(1u<<slot)))) return 4;
    if(!slot) strength=r->fx->lut_strength;
    if(slot) pc=0;
    if(slot==r->s->active_slot && strength==r->fx->lut_strength &&
       pc==r->fx->np3_slot && lv==r->s->lv_enable) return 0;
    r->slot=slot; r->strength=strength; r->lv=lv; r->pc=pc;
    r->status=1;
    return 1;
}
static U kick(struct recipe *r,U rc) {
    __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE);
    if(rc==1) FN2(0x101989a8)(PTR(r->task),1);
    return rc;
}
U fn_submit(struct recipe *r,U gen,U slot,U strength) {
    if(!r || !__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE) || !try_enter(&r->gate)) return 2;
    return kick(r,queue(r,gen,slot,strength,r->s->lv_enable,r->fx->np3_slot));
}
U fn_menu(struct recipe *r,U kind,U value) {
    if(!__atomic_load_n(&r->ready,__ATOMIC_ACQUIRE) || !try_enter(&r->gate)) return 2;
    U slot=r->s->active_slot, strength=r->fx->lut_strength, lv=r->s->lv_enable, pc=r->fx->np3_slot;
    if(kind==CHANGE_ASSIGN) {
        if(r->status==1 || r->writing) return kick(r,2);
        r->assign_request=1;
        r->status=1;
        return kick(r,1);
    }
    if(kind==CHANGE_SLOT) slot=value;
    else if(kind==CHANGE_STRENGTH) strength=(strength+1)&3u;
    else if(kind==CHANGE_LV) lv^=1;
    else if(kind==CHANGE_PC) { pc=value; if(pc) slot=0; }
    else return kick(r,4);
    return kick(r,queue(r,r->generation,slot,strength,lv,pc));
}

static void stage_lv(struct recipe *r) {
    struct m11_box *s=r->s;
    U path=0;
    if(r->slot && r->lv) {
        build_slot_path(s->path_buf,1,r->slot);
        path=PTR(s->path_buf);
        if(r->slot==1 && !file_exists(path)) set_zfc_file(s->path_buf,'L','V','L','U','T');
    }
    FN2(s->fn_lv_init)(r->shadow,path);
}
static void worker_lock(U *word) {
    while(!try_enter(word)) CALL(0x10217026,1);
}

void fn_worker(struct recipe *r) {
    worker_lock(&r->gate);
    if(r->status!=1 || r->writing) { __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE); return; }
    U do_assign=r->assign_request;
    r->assign_request=0;
    r->writing=1;
    __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE);
    struct m11_box *s=r->s;
    U x=s->m9_arena_ptr, y=s->lv_arena_ptr, result=2;
    U bank=s->m9_lut, hash=RD(x+180);
    int replace=r->slot!=s->active_slot, preview=replace || r->lv!=s->lv_enable;
    if(!wait_enter(&s->locked)) goto done;
    if(do_assign) {
        U old_assigned=CALL(r->assigned,r->strip);
        U old_prop=CALL(0x1045d964u,0x1045u);
        U action=old_assigned ? r->clear : r->select;
        CALL(action,r->strip);
        FN2(r->encode)(r->strip,PTR(s->cfg_wire));
        int ok=0;
        if(write_cfg_file(r->strip_path,PTR(s->cfg_wire),32) &&
           read_exact(r->strip_path,PTR(s->cfg_readback),32)) {
            ok=1;
            for(U i=0;i<8;i++) if(s->cfg_wire[i]!=s->cfg_readback[i]) ok=0;
        }
        if(!ok) {
            CALL(old_assigned ? r->select : r->clear,r->strip);
            FN2(0x1045d970u)(0x1045u,old_prop);
            /* Best-effort restore on disk in case write succeeded but readback failed. */
            FN2(r->encode)(r->strip,PTR(s->cfg_wire));
            (void)write_cfg_file(r->strip_path,PTR(s->cfg_wire),32);
            result=3;
        } else {
            /* Decouple FNCFG result from any unrelated FNPREV undo flag. */
            result=0;
        }
        goto unlock;
    }
    if(replace && r->slot) {
        if(!r->standby && s->active_slot) {
            U addr=FN2(0x1020da74)(1920u*1024+64,0);
            if(!addr) goto unlock;
            r->standby=(addr+63u)&~63u;
        }
        if(r->standby) bank=r->standby;
        if(!bank || !FN2(r->reusable)(x,bank)) goto unlock;
        if(s->legacy_mode) set_zfc_file(s->path_buf,'L','U','T','6','5');
        else build_slot_path(s->path_buf,0,r->slot);
        if(FN3(r->load)(bank,PTR(s->path_buf),PTR(&hash))!=1) goto unlock;
    }
    if(preview) stage_lv(r);
    U *old=r->previous;
    if(!r->undo) {
        old[0]=PREV_MAGIC; old[1]=1; old[2]=s->active_slot; old[3]=s->lv_enable;
        for(U i=2;i<=10;i++) old[i+2]=RD(PTR(r->fx)+4*i);
        old[13]=old[14]=0; old[15]=checksum(old,15);
    }
    U *lvw=(U *)(uintptr_t)(y+LV_OFF_WRITER);
    if(preview && !wait_enter(lvw)) goto unlock;
    if(r->pc!=r->fx->np3_slot && !FN4(r->select_np3)(r->np3,r->pc,0,0)) {
        if(preview) __atomic_store_n(lvw,0,__ATOMIC_RELEASE);
        goto unlock;
    }
    if(preview) {
        for(U i=0;i<12;i+=4) WR(y+i,RD(r->shadow+i));
        if(RD(y)==1) for(U i=2048;i<7168;i+=4) WR(y+i,RD(r->shadow+i));
        __atomic_store_n(lvw,0,__ATOMIC_RELEASE);
    }
    worker_lock(&r->gate);
    if(bank!=s->m9_lut) { r->standby=s->m9_lut; s->m9_lut=bank; WR(r->cell,bank); }
    FN4(r->publish)(x,r->slot ? bank : 0,r->strength,r->slot ? hash : 0);
    s->active_slot=r->slot; s->lv_enable=r->lv;
    r->fx->lut_strength=r->strength; r->fx->np3_slot=r->pc;
    s->switches++; r->generation++;
    __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE);
    format_display(s,y);
    s->last_er=compute_er(s,x,y,0,0,0); WR(ER_SLOT_ADDR,s->last_er);
    r->fx->saved=persist(r);
    result=r->fx->saved ? 0 : 3;
unlock:
    __atomic_store_n(&s->locked,0,__ATOMIC_RELEASE);
done:
    worker_lock(&r->gate);
    r->status=result; r->writing=0;
    __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE);
}

void fn_boot(struct recipe *r) {
    struct m11_box *s=r->s;
    U x=s->m9_arena_ptr;
    FN4(r->publish)(x,s->active_slot ? s->m9_lut : 0,r->fx->lut_strength,RD(x+180));
    CALL0(r->strip_init);
    if(read_exact(r->strip_path,PTR(s->cfg_readback),32))
        FN2(r->decode)(r->strip,PTR(s->cfg_readback));
    U *task=r->task,*c=r->config;
    c[0]=1; c[1]=40; c[2]=8192; c[4]=0x2d43465a; c[5]=0x4e46;
    FN2(0x10198aac)(PTR(task+8),PTR(c+4));
    if((int)task[8]<=0) return;
    task[11]=r->callback|1u; task[12]=1;
    FN3(0x10216f52)(PTR(task),0x1019895d,PTR(c));
    if((int)task[0]<=0 || CALL(0x101989a2,PTR(task))) return;
    r->generation=1;
    __atomic_store_n(&r->ready,1,__ATOMIC_RELEASE);
}
