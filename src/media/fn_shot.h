/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * https://github.com/WonderLantern/wonder-lantern-z30
 * Session ownership adapted for C 1.81. See THIRD_PARTY_NOTICES.md.
 *
 * Each 64-byte aligned bank has room after its NV65 nodes, before the
 * adaptive index at 1088 KiB. Low two bits of a published word hold strength.
 * Only the recipe worker may publish or request reuse of the retired bank.
 */
/* These offsets are used for synthetic codec state in the Unicorn fixtures. */
_Static_assert(offsetof(struct ml,q_wr)==168 && offsetof(struct ml,q_msg)==172 &&
               offsetof(struct ml,q_at)==192 && offsetof(struct ml,q_guard)==392 &&
               offsetof(struct ml,q_overwrites)==416 && offsetof(struct ml,q_ticket)==420 &&
               offsetof(struct ml,q_contention)==436, "Fn queue fixture ABI");
_Static_assert(offsetof(struct ml,live_recipe)==388 && offsetof(struct ml,stride)==452 &&
               offsetof(struct ml,d)==460 && offsetof(struct ml,preview_hash)==1280 &&
               offsetof(struct ml,preview_gap)==1284 && offsetof(struct ml,main_epoch)==1288 &&
               offsetof(struct ml,preview_diag)==1296, "Fn codec fixture ABI");
#define FN_TABLE(tag) ((tag) & ~3u)
#define FN_HASH(table) (*(U *)(uintptr_t)((table)+LUT65_BYTES))
_Static_assert(LUT65_BYTES+4 < INDEX_KIB*1024, "bank hash before adaptive index");

void fn_publish(struct m9_box *x,U table,U strength,U hash) {
    struct ml *p=ml_of(x);
    if(table && table!=FN_TABLE(p->live_recipe)) FN_HASH(table)=hash;
    x->lut_status=table ? LUT_READY : LUT_MISSING;
    x->lut_hash=hash;
    __atomic_store_n(&p->live_recipe,table|strength,__ATOMIC_RELEASE);
}

/* Lock order is writer then queue. After the scan a producer can only
 * acquire the current bank. The worker alone changes the live bank. */
U fn_reusable(struct m9_box *x,U table) {
    struct ml *p=ml_of(x);
    if(!table || !enter(&x->writer)) return 0;
    if(!enter(&p->q_guard)) {
        __atomic_store_n(&x->writer,0,__ATOMIC_RELEASE);
        return 0;
    }
    int ok=FN_TABLE(__atomic_load_n(&p->live_recipe,__ATOMIC_ACQUIRE))!=table;
    for(U i=0;i<4;i++)
        if(__atomic_load_n(&p->q_ticket[i],__ATOMIC_ACQUIRE) &&
           FN_TABLE(p->queued_recipe[i])==table) ok=0;
    __atomic_store_n(&p->q_guard,0,__ATOMIC_RELEASE);
    if(FN_TABLE(p->shot_recipe)==table && p->preview_epoch==p->main_epoch) {
        T now=lb2_now(0);
        if(now<p->preview_start || now-p->preview_start<8000000u) ok=0;
        else {
            /* Expire every size, including a first, very late preview. */
            p->preview_epoch=p->main_epoch-1;
            p->shot_recipe=0;
        }
    }
    barrier(); x->writer=0;
    return ok;
}
