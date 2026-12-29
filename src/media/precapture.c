// SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
// Copyright (c) 2026 Wonder Lantern Z30 contributors, https://github.com/WonderLantern/wonder-lantern-z30.
// See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
// Z fc C 1.81. Local SD JPEG only. No task query, sleep, allocation or I/O on SAVE.
#include "precapture.h"

static void cache(u32 ptr,u32 size,int clean) {
    ((void (*)(u32,u32))(clean ? 0x1002c1e4u:0x1002c20cu))(ptr,(size+63)&~63u);
    __asm__ volatile("dsb sy" ::: "memory");
}

static int config(struct queue *q,int write) {
    u32 *p=q->cfg,actual=0;
    int fd=FW(0x102c63d4,int,u32,u32,u32)(q->path,write ? 0x301:0,0x20);
    if (fd<0) return 0;
    if (write) {
        p[0]=0x31435057;
        p[1]=q->mode;
        for (u32 i=2;i<7;i++) p[i]=0;
        p[7]=~(p[0]+p[1]);
    }
    cache((u32)p,64,write);
    u32 rc=FW((write ? 0x102c647a:0x102c644a),u32,int,u32 *,u32,u32 *)(fd,p,write?32:64,&actual);
    if (!write) cache((u32)p,64,0);
    if (FW(0x102c63fe,u32,int)(fd) || rc || actual!=32) return 0;
    if (p[0]!=0x31435057 || p[1]>3 || p[7]!=~(p[0]+p[1])) return 0;
    for (u32 i=2;i<7;i++) if (p[i]) return 0;
    q->mode=p[1];
    return 1;
}

void pc_init(struct queue *q,u32 path,u32 sdk,u32 callback) {
    FW(0x1019890c,void,void *,u32)(q,sizeof(*q));
    q->sdk=sdk; q->callback=callback;
    q->path=path;
    config(q,0);
}

static int take(u32 *p) {
    u32 zero=0;
    return __atomic_compare_exchange_n(p,&zero,1,0,__ATOMIC_ACQUIRE,__ATOMIC_RELAXED);
}
static u32 unlock(struct queue *q,u32 result) {
    STORE(q->lock,0);
    return result;
}

u32 pc_cycle(struct queue *q) {
    if (!take(&q->guard)) return q->mode;
    if (q->phase==IDLE || q->phase==FINISHED) {
        STORE(q->pending,0);
        u32 old=q->mode;
        STORE(q->mode,(old+1)&3);
        if (!config(q,1)) STORE(q->mode,old);
    }
    STORE(q->guard,0);
    return q->mode;
}

static u32 fault(struct queue *q,u32 code) {
    STORE(q->fault,code);
    STORE(q->phase,FAULT);
    return code;
}
static int separate(u32 a,u32 n,u32 b,u32 m) {
    return a+n<=b || b+m<=a;
}
static int ram(u32 p,u32 n) {
    return p>=0xc0000000u && p<0xf0000000u && n<=0xf0000000u-p;
}
static int osd_ram(u32 p,u32 n) {
    return (p>=0x34000000u && p<0x3a400000u && n<=0x3a400000u-p) || ram(p,n);
}
static int private_space(u32 p,u32 n) {
    // Exclude OS, file task, callback slots, all pool descriptors and filler.
    return ram(p,n) && p>=0xc2800000 && separate(p,n,FILLER,512);
}
static int external(struct queue *q,u32 p,u32 n) {
    if (!private_space(p,n) || !separate(p,n,(u32)q,sizeof(*q))) return 0;
    for (u32 i=0;i<q->limit;i++) {
        struct block *b=&q->blocks[i];
        if (b->address && !separate(p,n,b->address,b->capacity)) return 0;
    }
    return 1;
}
static int owns_block(struct block *b) {
    return !(b->lease&3) && ram(b->lease,8) && WORD(b->lease)==(u32)b &&
           WORD(b->lease+4)==b->node && !(b->node&3) && ram(b->node,16) &&
           WORD(b->node+8)==b->lease && WORD(b->node)==b->address &&
           WORD(b->node+4)==b->capacity;
}
static int pool_ready(void) {
    // Only this verified variable-block layout. In particular, do not
    // take the fixed block fallback, which ignores the requested size.
    return !WORD(0xc18102cc) && !WORD(POOL+0x2f6c) &&
           WORD(POOL)==0xd4e00000u && WORD(0xc265d1a4+JPEG_POOL*4)==WORD(POOL) &&
           WORD(POOL+4)==80*POOL_UNIT && WORD(POOL+8)==POOL_UNIT &&
           BYTE(POOL+0xd)==1 && BYTE(POOL+0x2f28)==1 &&
           WORD(POOL+0x10)==80 && WORD(POOL+0x2f24)==0x13c;
}
static int release_blocks(struct queue *q) {
    for (u32 i=SLOTS;i;i--) {
        struct block *b=&q->blocks[i-1];
        if (!b->lease) continue;
        if (!pool_ready() || !owns_block(b)) return 0;
        if (FW(0x100cc264,u32,u32,u32)(b->lease,JPEG_POOL)!=1) return 0;
        b->lease=0; b->node=0; b->address=0; b->capacity=0;
    }
    return 1;
}
static int headroom(u32 slots) {
    // Same contiguous-space question used by the stock 0x101459b4 gate.
    return pool_ready() &&
           FW(0x100cc318,u32,u32,u32)(JPEG_POOL,FRAME_BYTES)>=slots+2 &&
           FW(0x100cc318,u32,u32,u32)(JPEG_POOL,STOCK_WORK+(slots ? FRAME_BYTES:0))>0;
}
static u32 reserve_blocks(struct queue *q) {
    // Fixed pools ignore the requested byte count. Variable pools can round
    // or clamp it. Validate the actual extent before touching a single byte.
    q->stride=FRAME_BYTES;
    for (u32 i=0;i<q->limit;i++) {
        if (!headroom(q->limit-i)) return NO_MEMORY;
        struct block *b=&q->blocks[i];
        u32 lease=FW(0x100cc1ee,u32,void *,u32,u32)(b,JPEG_POOL,FRAME_BYTES);
        if (!lease) return NO_MEMORY;
        b->lease=lease;
        if ((lease&3) || !ram(lease,8)) return IO_ERROR;
        u32 node=b->node=WORD(lease+4);
        if ((node&3) || !ram(node,16)) return IO_ERROR;
        u32 addr=WORD(node), size=WORD(node+4);
        int usable=addr>=WORD(POOL) && addr<=WORD(POOL)+WORD(POOL+4)-FRAME_BYTES &&
                   !(addr&63) && size==FRAME_BYTES && private_space(addr,size) &&
                   external(q,addr,size) && separate(addr,size,lease,8) &&
                   separate(addr,size,node,16);
        b->address=addr; b->capacity=size;
        if (!owns_block(b)) return IO_ERROR;
        if (!usable) return NO_MEMORY;
    }
    if (!headroom(0)) return NO_MEMORY;
    for (u32 i=0;i<q->limit;i++)
        cache(q->blocks[i].address,FRAME_BYTES,0);
    return OK;
}

// Only an owner with an independently established media generation may arm.
// The SW0 and listener hooks cannot issue these tickets.
u32 pc_begin(struct queue *q,u32 epoch,u32 origin,u32 media) {
    if (!epoch || !media || q->mode<2 || q->mode>3 || !private_space((u32)q,sizeof(*q))) return INVALID;
    if (!take(&q->guard)) return BUSY;
    u32 rc=BUSY;
    if ((q->phase==IDLE || q->phase==FINISHED) && !q->worker &&
        (int32_t)(epoch-q->epoch)>0) {
        FW(0x1019890c,void,void *,u32)(&q->magic,sizeof(*q)-offsetof(struct queue,magic));
        q->limit=q->mode==2 ? 3:5;
        q->epoch=epoch; q->origin=origin; q->window=WINDOW; q->media=media;
        q->magic=MAGIC;
        rc=reserve_blocks(q);
        if (rc==OK) STORE(q->phase,LIVE);
        else if (rc==IO_ERROR || !release_blocks(q)) rc=fault(q,IO_ERROR);
        else STORE(q->phase,FINISHED);
    }
    STORE(q->guard,0);
    return rc;
}

// First physical decision wins, even while another task copies a large frame.
// Store time relative to arm, biased by 1 so zero means no decision yet.
u32 pc_edge(struct queue *q,u32 epoch,u32 tick,u32 full) {
    u32 expected=0,delta=tick-q->origin;
    if (LOAD(q->phase)!=LIVE || epoch!=q->epoch || delta>=0x7fffffffu || full>1) return INVALID;
    return __atomic_compare_exchange_n(&q->edge,&expected,full ? delta+1 : CANCEL,
            0,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE) ? OK : BUSY;
}

static u32 clock_ms(void) {
    uint64_t t;
    FW(0x101d6708,void,uint64_t *)(&t);
    return (u32)(t/1000);
}

void pc_keys(struct queue *q,u32 current,u32 previous) {
    if (!q->mode) return;
    if (q->sw0!=current) STORE(q->sw0,current);
    if (q->mode<2) return;
    u32 keys=current&(HALF|FULL);
    if (keys!=HALF) {
        if (q->pending) STORE(q->pending,0);
    } else if (!(previous&(HALF|FULL)) &&
               (q->phase==IDLE || q->phase==FINISHED)) {
        if (!q->pending) STORE(q->pending,1);
    }
    if (q->phase==LIVE && LOAD(q->phase)==LIVE && !LOAD(q->edge) && keys!=HALF)
        pc_edge(q,q->epoch,clock_ms(),!!(keys&FULL));
}

static u32 slot(u32 index) { return FW(0x10060f70,u32,u32)(index); }
static int owned(struct queue *q) {
    return q->callback && slot(0x46)==q->callback && !slot(0x47);
}
static int busy(void) { return BYTE(CAP+1) || BYTE(CAP+8) || BYTE(CAP+9); }
static int media_ok(struct queue *q) {
    return !q->source || LOAD(q->source->media)==q->media;
}
static int batch_ok(struct queue *q) {
    return !q->source || (media_ok(q) && (LOAD(q->complete) || owned(q)));
}

u32 pc_complete(struct queue *q,u32 event) {
    if (event==0x04100046 && LOAD(q->source) && LOAD(q->phase)==LIVE)
        STORE(q->complete,1);
    return 0;
}

// Only a count acknowledged by the stock listener can publish an exposure.
// Never hold a queue lock over the original listener (it can call us back).
u32 pc_input(struct queue *q,u32 event,u32 arg,u32 (*original)(u32,u32)) {
    if (!q->mode || (event!=0x04100078 && event!=0x04100079)) return original(event,arg);
    q->events++;
    if (!q->source) return original(event,arg);
    struct capture_source *src=LOAD(q->source);
    if (!src || LOAD(q->phase)!=LIVE) return original(event,arg);
    u32 n=LOAD(q->count), tick=clock_ms(), stage=BYTE(CAP+8);
    int valid=owned(q) && (stage==2 || stage==3) && WORD(CAP+0x40)==n;
    u32 owner=0,id=0;
    if (event==0x04100078) {
        valid=valid && arg && WORD(arg)==1 && n<BURST && LOAD(src->sequence)==n+1;
        owner=src->owner; id=src->id;
    }
    u32 result=original(event,arg);
    if (!valid || !media_ok(q) || LOAD(q->phase)!=LIVE || LOAD(q->terminal)) {
        fault(q,INVALID);
    } else if (event==0x04100079) {
        if (!LOAD(q->complete) || busy() || WORD(CAP+0x40) || slot(0x46) || slot(0x47))
            fault(q,INVALID);
        else STORE(q->terminal,1);
    } else if (!owned(q) || WORD(CAP+0x40)!=n+1 || LOAD(src->sequence)!=n+1 ||
               !id || (id&0xe000000fu) || (owner&3) || !external(q,owner,0x3a8) ||
               (n && (int32_t)(tick-q->jobs[n-1].tag.tick)<=0)) {
        fault(q,INVALID);
    } else {
        for (u32 i=0;i<n;i++) {
            struct job *j=&q->jobs[i];
            if (j->tag.id==id || LOAD(j->tag.owner)==owner) {
                fault(q,INVALID);
                return result;
            }
        }
        struct job *j=&q->jobs[n];
        j->tag.epoch=q->epoch; j->tag.id=id; j->tag.owner=owner; j->tag.tick=tick;
        j->state=TRACKED;
        STORE(q->count,n+1);
    }
    return result;
}

static int match(struct queue *q,const struct stamp *t,int retired) {
    u32 r=t->request,o=t->owner,i=t->info;
    if (((r|o|i)&3) || !external(q,r,0x4734) || !external(q,o,0x3a8) ||
        !external(q,i,sizeof(q->info))) return 0;
    return !WORD(r+4) && WORD(r+12)==o && WORD(o+0x3a4)==i &&
        BYTE(i+0x220)==3 &&
        !BYTE(i+0xe7) && !BYTE(i+0x25b2) && WORD(r+0xb0)==t->id &&
        WORD(r+0xb8)==i && WORD(r+0x7c)==(retired ? 0u:1u) &&
        WORD(o+0x324)==(retired ? 0u:t->lease) && (retired || WORD(o+0x320));
}
// Called by the serialized controller while this single-file request is valid.
// All tracked exposures must be in order. Reserve eight terminal entries.
u32 pc_track(struct queue *q,const struct stamp *t) {
    if (LOAD(q->source) || t->epoch!=q->epoch || !t->id || (t->id&0xe0000000u) || (t->id&15u) ||
        !t->lease || (t->tick-q->origin)>=0x7fffffffu || !match(q,t,0)) return INVALID;
    if (!take(&q->lock)) return BUSY;
    u32 n=q->count,phase=LOAD(q->phase);
    if (n>=MAX_JOBS || (phase!=LIVE && !(phase==SEALED && n<q->expected)))
        return unlock(q,INVALID);
    if (n && (int32_t)(t->tick-q->jobs[n-1].tag.tick)<=0) return unlock(q,INVALID);
    for (u32 k=0;k<n;k++) {
        struct job *j=&q->jobs[k];
        if (t->id==j->tag.id || (LOAD(j->state)<RETIRED &&
            (LOAD(j->tag.request)==t->request || LOAD(j->tag.owner)==t->owner ||
             LOAD(j->tag.info)==t->info || LOAD(j->tag.lease)==t->lease)))
            return unlock(q,INVALID);
    }
    struct job *j=&q->jobs[n];
    j->tag=*t;
    COPY(j->date,t->info+0x261c,12);
    j->state=TRACKED;
    STORE(q->count,n+1);
    return unlock(q,n+1>=MAX_JOBS-8 ? STOP:OK);
}

void pc_enter(struct queue *q,u32 request) {
    if (q->mode<2) {
        if (q->mode==1) q->measured++;
        return;
    }
    if (q->phase!=LIVE && q->phase!=SEALED) return;
    if (LOAD(q->phase)!=LIVE && LOAD(q->phase)!=SEALED) return;
    if (!batch_ok(q)) { fault(q,IO_ERROR); return; }
    u32 count=LOAD(q->count);
    if (q->source && ((request&3) || !external(q,request,0x4734) ||
                      WORD(FILE_SLOT) || WORD(FILE_SLOT+4))) return;
    for (u32 k=0;k<count;k++) {
        struct job *j=&q->jobs[k];
        if (LOAD(j->state)!=TRACKED) continue;
        if (q->source) {
            // Bind the file lease only now. A later exposure can finish first.
            u32 owner=j->tag.owner;
            if (WORD(request+12)!=owner || WORD(request+0xb0)!=j->tag.id) continue;
            j->tag.request=request;
            j->tag.info=WORD(owner+0x3a4);
            j->tag.lease=WORD(owner+0x324);
            if (!j->tag.lease) { fault(q,INVALID); return; }
        }
        if (j->tag.request!=request) continue;
        if (LOAD(q->active) || !match(q,&j->tag,0)) { fault(q,INVALID); return; }
        if (q->source) COPY(j->date,j->tag.info+0x261c,12);
        q->active_limit=count;
        STORE(j->state,QUEUED);
        STORE(q->active,k+1);
        return;
    }
}

static int parts(struct queue *q,u32 record,struct part *p,u32 length) {
    // Use the body's mode-0 order. Validate all lengths and marker bytes
    // before choosing a victim, so a broken frame cannot evict a good one.
    if (length<4 || length>q->stride || WORD(record+28) ||
        FW(0x102b5066,u32,u32)(0)!=6) return 0;
    u32 banks=WORD(record+12),headers=WORD(record+16);
    if ((banks|headers)&3 || !external(q,banks,0x18) || !external(q,headers,0x24)) return 0;
    u32 detail=WORD(banks+0x14);
    if ((detail&1) || !external(q,detail,14)) return 0;
    for (u32 k=0;k<3;k++) {
        u32 node=WORD(banks+(k ? 8+4*k:0));
        if ((!k || node) && ((node&3) || !external(q,node,16))) return 0;
        if (node && (WORD(node+12)<2 || (k==2 && WORD(record+0x24)>WORD(node+12)-2)))
            return 0;
    }
    u32 sum=0,first=0,last=0;
    for (u32 k=0;k<6;k++) {
        u32 kind=FW(0x102b4988,u32,u32,u32)(0,k);
        u32 rc=FW(0x102b4936,u32,u32,u32,u32,struct part *)(0,record,kind,&p[k]);
        if (rc==1) { p[k].logical=0; continue; }
        u32 n=p[k].logical,pad=p[k].pad;
        if (rc || !n || n>length-sum || pad>512 || pad>n ||
            !external(q,p[k].addr,n-pad)) return 0;
        if (!sum) first=p[k].addr;
        if ((!sum && n-pad<2) || (sum+n==length && (pad || n<2))) return 0;
        last=p[k].addr+n-pad;
        sum+=n;
    }
    return sum==length && BYTE(first)==255 && BYTE(first+1)==216 &&
           BYTE(last-2)==255 && BYTE(last-1)==217;
}
static int keep(const struct queue *q,const struct job *j,u32 edge) {
    u32 t=j->tag.tick-q->origin;
    return edge!=CANCEL && (!edge || (t<edge && edge-1-t<=q->window));
}
// Intentional drops belong to the batch (the worker rolls back their IDs).
// A failed lease must instead leave the current ID with the native writer.
static u32 copy_frame(struct queue *q,struct job *j,u32 record) {
    struct part p[6];
    u32 bytes=WORD(record+24);
    if (!keep(q,j,LOAD(q->edge)) || !parts(q,record,p,bytes)) { q->dropped++; return OK; }
    u32 banks=WORD(record+12);
    COPY(j->dimensions,WORD(banks)+2,4);
    COPY(j->detail,WORD(banks+0x14)+12,2);
    j->scene=BYTE(j->tag.info+0x2650);
    j->flag=BYTE(j->tag.info+0x33c);
    u32 used=0;
    struct job *old=0;
    // The SD task is the only ring producer. Choose the oldest exposure,
    // not the first JPEG to finish encoding.
    for (u32 k=0;k<q->active_limit;k++) {
        struct job *f=&q->jobs[k];
        if (!f->slot) continue;
        used|=1u<<(f->slot-1);
        if (!old) old=f;
    }
    u32 slot=1;
    while (used & (1u<<(slot-1))) slot++;
    if (slot>q->limit) {
        if (!old || old>j) { q->dropped++; return OK; }
        slot=old->slot;
    }
    struct block *b=&q->blocks[slot-1];
    if (!owns_block(b)) return fault(q,IO_ERROR);
    u32 dst=b->address;
    for (u32 k=0;k<6;k++) {
        if (!p[k].logical) continue;
        u32 n=p[k].logical-p[k].pad;
        if (n) COPY(dst,p[k].addr,n);
        if (p[k].pad) COPY(dst+n,0xc2890588u,p[k].pad);
        dst+=p[k].logical;
    }
    if (!owns_block(b) || !batch_ok(q) || LOAD(q->phase)==FAULT) return fault(q,IO_ERROR);
    if (old && old->slot==slot) {
        old->slot=0;
        q->dropped++;
    }
    j->bytes=bytes;
    j->slot=slot;
    q->cached++;
    return OK;
}

u32 pc_intercept(struct queue *q,u32 request,u32 mode,u32 record) {
    if (q->mode<2 || (q->phase!=LIVE && q->phase!=SEALED)) return 0;
    if (LOAD(q->phase)!=LIVE && LOAD(q->phase)!=SEALED) return 0;
    u32 ticket=LOAD(q->active);
    if (!ticket || WORD(FILE_SLOT)!=request || WORD(FILE_SLOT+4) || record!=request+0xb0) return 0;
    struct job *j=&q->jobs[ticket-1];
    if (!batch_ok(q)) { fault(q,IO_ERROR); return 0; }
    if (mode!=(j->tag.id&15u)) return 0;
    if (LOAD(j->state)!=QUEUED || j->tag.request!=request || !match(q,&j->tag,0))
        return 0;
    u32 edge=LOAD(q->edge);
    if (edge && edge!=CANCEL && j->tag.tick-q->origin>=edge-1) {
        STORE(j->state,FORWARDED);
        return 0;
    }
    STORE(j->state,COPYING);
    u32 rc=copy_frame(q,j,record);
    if (rc!=OK || LOAD(q->phase)==FAULT) {
        STORE(j->state,FORWARDED);
        return 0;
    }
    STORE(j->state,CAPTURED);
    return 1;
}
// Inspect while the native notification still owns the request. Publish the
// drain count only AFTER forwarding that notification. Never read it again.
u32 pc_leave(struct queue *q,u32 request) {
    if (!q->mode || !q->active) return 0;
    u32 ticket=LOAD(q->active);
    if (!ticket) return 0;
    struct job *j=&q->jobs[ticket-1];
    u32 state=LOAD(j->state);
    if (request!=j->tag.request) return 0;
    if ((state!=CAPTURED && state!=FORWARDED) || WORD(FILE_SLOT) ||
        !match(q,&j->tag,1) || BYTE(request+0x10c)) {
        fault(q,IO_ERROR);
        return 0;
    }
    if (state==FORWARDED) q->post++;
    STORE(j->tag.request,0); STORE(j->tag.owner,0);
    STORE(j->tag.info,0); STORE(j->tag.lease,0);
    STORE(j->state,state==FORWARDED ? NATIVE_DONE:RETIRED);
    return ticket;
}
void pc_ack(struct queue *q,u32 ticket) {
    if (!ticket || LOAD(q->active)!=ticket) return;
    u32 state=LOAD(q->jobs[ticket-1].state);
    if (state==RETIRED || state==NATIVE_DONE) {
        STORE(q->retired,LOAD(q->retired)+1);
        STORE(q->active,0);
    }
}
// Terminal native capture accounting, not the return from the start request.
u32 pc_end(struct queue *q,u32 epoch,u32 expected,u32 now) {
    if (epoch!=q->epoch || !LOAD(q->edge) || LOAD(q->phase)!=LIVE) return INVALID;
    if (!take(&q->lock)) return BUSY;
    if (expected!=q->count || expected>MAX_JOBS) return unlock(q,fault(q,INVALID));
    q->expected=expected;
    q->sealed_at=now;
    STORE(q->phase,SEALED);
    return unlock(q,OK);
}

static int rollback(u32 id) {
    // The stock SD rejection path (0x102b49d6) discards the flush result.
    // Surface that failure even though ID cleanup itself has no useful ack.
    FW(0x10459c4c,void,u32)(id);
    return FW(0x10362356,u32,u32)(0) || FW(0x10459fb0,u32,u32)(0)==SDK_OK;
}
static u32 store(struct queue *q,struct job *j) {
    u32 id=j->tag.id;
    struct block *b=&q->blocks[j->slot-1];
    if (!owns_block(b)) return IO_ERROR;
    u32 data=b->address;
    u32 record[14] __attribute__((aligned(8)));
    FW(0x1019890c,void,void *,u32)(record,sizeof(record));
    record[0]=id; record[2]=(u32)q->info; record[6]=j->bytes;
    COPY(q->info+0x261c,j->date,12);
    q->info[0x2650]=j->scene; q->info[0x33c]=j->flag;
    u32 node[2],detail[4],banks[6],drive=0;
    FW(0x1019890c,void,void *,u32)(node,sizeof(node));
    FW(0x1019890c,void,void *,u32)(detail,sizeof(detail));
    FW(0x1019890c,void,void *,u32)(banks,sizeof(banks));
    COPY((u32)node+2,j->dimensions,4);
    COPY((u32)detail+12,j->detail,2);
    banks[0]=(u32)node; banks[5]=(u32)detail; record[3]=(u32)banks;
    FW(0x102ae7cc,void,u32,u32 *)(0x041e0001,&drive);
    FW(0x102b07f4,void,u32,u32 *)(0,record);
    u32 object=FW(0x10459e20,u32,u32)(id);
    if (!object) { rollback(id); return IO_ERROR; }
    if (FW(0x10459ed4,u32,u32)(object)!=SDK_OK) {
        rollback(id);
        FW(0x10459b00,void,u32)(object);
        return IO_ERROR;
    }
    u32 status=0;
    // Unlike the stock segment loop, require the actual count as well as
    // SDK_OK. A failed/short write is terminal, never replay a partial ID.
    cache(data,j->bytes,1);
    for (u32 sent=0;sent<j->bytes;) {
        u32 n=j->bytes-sent,actual=0;
        if (n>0x100000) n=0x100000;
        if (!media_ok(q) || FW(0x102b4dc4,u32,u32)(id) ||
            FW(0x10459fd0,u32,u32,u32,u32,u32 *)(object,data+sent,n,&actual)!=SDK_OK ||
            actual!=n) { status=3; break; }
        sent+=n;
    }
    // Native finalizer owns close, object release, conditional flush and
    // notification. It also handles rollback on a write error.
    u32 result=FW(0x102b4d24,u32,u32,u32,u32 *)(object,status,record);
    return (status || result) ? IO_ERROR:OK;

}
static u32 step(struct queue *q,u32 now,u32 media) {
    if (LOAD(q->phase)==FAULT) return q->fault;
    if (LOAD(q->phase)==FINISHED) return DONE;
    if (LOAD(q->phase)==LIVE && media!=q->media) return fault(q,IO_ERROR);
    if (LOAD(q->phase)==LIVE && now-q->origin>=20000) return fault(q,TIMEOUT);
    if (LOAD(q->phase)!=SEALED) return BUSY;
    if (!take(&q->lock)) return BUSY;
    if (media!=q->media) return unlock(q,fault(q,IO_ERROR));
    if (now-q->sealed_at>=20000) return unlock(q,fault(q,TIMEOUT));
    if (LOAD(q->active) || LOAD(q->retired)!=q->expected ||
        WORD(FILE_SLOT) || WORD(FILE_SLOT+4)) {
        return unlock(q,BUSY);
    }
    q->sealed_at=now;
    if (q->cursor==q->count) {
        if (!release_blocks(q)) return unlock(q,fault(q,IO_ERROR));
        STORE(q->phase,FINISHED);
        return unlock(q,DONE);
    }
    struct job *j=&q->jobs[q->cursor++];
    if (j->state==NATIVE_DONE) return unlock(q,OK);
    if (j->state!=RETIRED) return unlock(q,fault(q,INVALID));
    // A late edge can share a millisecond with a cached exposure. Only an
    // actual FORWARDED completion is evidence that stock wrote the JPEG.
    u32 edge=LOAD(q->edge);
    j->state=WRITING;
    unlock(q,OK);
    // Recheck the same drive and ID gates as 0x102b4a12. Never act on an
    // old reservation when media readiness or its generation is uncertain.
    u32 status=0;
    if (FW(0x103622c6,u32,u32,u32,u32 *)(0,1,&status)==SDK_OK+7 ||
        !(FW(0x10198112,u32,u32)(0x3100)&255) ||
        FW(0x102b4dc4,u32,u32)(j->tag.id)) return fault(q,IO_ERROR);
    if (!j->slot || edge==CANCEL || (int32_t)(edge-1-(j->tag.tick-q->origin))>(int32_t)q->window) {
        if (!rollback(j->tag.id)) return fault(q,IO_ERROR);
        j->state=CANCELLED; q->cancelled++;
    } else {
        if (store(q,j)!=OK) return fault(q,IO_ERROR);
        j->state=SAVED; q->saved++;
    }
    j->slot=0;
    return OK;
}
// One reservation per worker turn. Synchronous firmware calls can re-enter
// through notifications, so do not hold the producer lock across them.
// media is a controller-issued generation, zero while blocked.
u32 pc_step(struct queue *q,u32 epoch,u32 now,u32 media) {
    if (epoch!=q->epoch || q->magic!=MAGIC) return INVALID;
    if (!take(&q->worker)) return BUSY;
    u32 result=step(q,now,media);
    STORE(q->worker,0);

    return result;
}

// LCD only. The stock LV compositor repaints the backing plane on transitions.
// Keep our previous pixels per buffer, skip unchanged draws, and clean only the
// 12-row icon band (34,560 B) instead of flushing the entire 3 MiB D-cache.
void pc_icon(struct queue *q) {
    int has_any=(q->icon || q->icon_fb[0] || q->icon_fb[1]);
    if ((!q->mode && !has_any) || BYTE(0xc1825b01)) return;
    // M15 LCD live plane. Clear on its first inactive commit.
    u32 live=WORD(0x20145200)&1;
    if (!live && !has_any) return;
    u32 dim=FW(0x1044b652,u32,u32)(0),handle=WORD(0xc1823da0);
    if (!dim || WORD(dim)!=(720u|(480u<<16)) || !handle) return;
    u32 fb=FW(0x1021553e,u32,u32)(handle);
    if (!osd_ram(fb,720u*480u*4u) || handle!=WORD(0xc1823da0) || BYTE(0xc1825b01)) return;
    u32 color=(!live || !q->mode) ? 0 : q->phase==FAULT ? 0xffff4030u :
        q->phase==LIVE && q->cached ? 0xff48ff80u : 0xffe0e0e0u;
    u32 bars=color ? (q->mode==2 ? 3u : q->mode==3 ? 5u : 0u) : 0u;
    int m0=(q->icon_fb[0]==fb), m1=(q->icon_fb[1]==fb);
    if (!color && !m0 && !m1) return;
    u32 s=m0 ? 0u : m1 ? 1u : (!q->icon_fb[0] ? 0u : !q->icon_fb[1] ? 1u : ((q->icon_meta>>8)&1u));
    u32 old_col=(m0 || m1) ? q->icon_col[s] : 0u;
    u32 old_bars=(m0 || m1) ? ((q->icon_meta>>(s*4u))&0xfu) : 0u;
    if ((m0 || m1) && old_col==color && old_bars==bars) {
        if (!color) return;
        volatile u32 *base=(u32 *)fb;
        if (base[42u*720u+44u]==color && base[53u*720u+63u]==color &&
            (!bars || base[47u*720u+47u]==color))
            return;
    }
    int dirty=0;
    for (u32 y=0;y<12;y++) for (u32 x=0;x<20;x++) {
        int on=(!x || x==19 || !y || y==11 || (y>=4 && y<8 && x>=3 && x<3+bars*3));
        volatile u32 *p=(u32 *)fb+(42+y)*720+44+x;
        u32 cur=*p;
        if (on && color) {
            if ((cur==old_col || !cur || cur==0xb8000000u) && cur!=color) { *p=color; dirty=1; }
        } else if (old_col && cur==old_col) {
            *p=0; dirty=1;
        }
    }
    q->icon_fb[s]=color ? fb : 0u;
    q->icon_col[s]=color;
    u32 next=color ? (s^1u) : s;
    q->icon_meta=(q->icon_meta & ~((0xfu<<(s*4u))|0x100u)) | (bars<<(s*4u)) | (next<<8);
    q->icon=(q->icon_col[0] || q->icon_col[1]) ? (color ? color : (q->icon_col[0] ? q->icon_col[0] : q->icon_col[1])) : 0u;
    if (dirty) cache(fb+42u*720u*4u,12u*720u*4u,1);
}

// Serialized task-context entry. The simulator supplies only the unproven
// admission/media/exposure source and worker scheduling. Never run from SAVE.
static int ready(struct queue *q,struct capture_source *src) {
    return (LOAD(q->sw0)&(HALF|FULL))==HALF && LOAD(src->admitted)==1 &&
           LOAD(src->media) && !LOAD(src->sequence) && !busy() &&
           !WORD(FILE_SLOT) && !WORD(FILE_SLOT+4) && !slot(0x46) && !slot(0x47);
}

static u32 abandon(struct queue *q) {
    if (!release_blocks(q)) return fault(q,IO_ERROR);
    STORE(q->source,NULL);
    STORE(q->phase,FINISHED);
    return REFUSED;
}

static u32 start_burst(struct queue *q,struct capture_source *src,u32 now) {
    if (!__atomic_exchange_n(&q->pending,0,__ATOMIC_ACQ_REL)) return BUSY;
    if (!ready(q,src)) return REFUSED;
    u32 request[5];
    request[0]=request[1]=request[3]=0;
    request[2]=1; request[4]=BURST;
    u32 rc=pc_begin(q,q->epoch+1,now,LOAD(src->media));
    if (rc!=OK) return rc;
    if (!ready(q,src) || LOAD(src->media)!=q->media) return abandon(q);
    STORE(q->source,src);
    rc=((u32 (*)(u32 *,u32))q->sdk)(request,q->callback);
    if (LOAD(q->phase)==FAULT) return q->fault;
    if (rc && !busy() && !q->count && !q->complete && !slot(0x46) && !slot(0x47))
        return abandon(q);
    if (rc || !owned(q) || !media_ok(q) || BYTE(CAP+8)!=2 || BYTE(CAP+9) ||
        WORD(CAP+0x38)!=1 || !WORD(CAP+0x3c) || WORD(CAP+0x3c)>BURST)
        return fault(q,INVALID);
    return STARTED;
}

// Only the owning worker may stop a burst, including after a SAVE fault.
static void stop_burst(struct queue *q) {
    if (!q->stopping && !LOAD(q->complete) && owned(q) &&
        WORD(CAP+0x38)==1 && BYTE(CAP+8)==2) {
        u32 zero=0;
        q->stopping=1;
        FW(0x1020b3d2,void,u32 *)(&zero);
    }
}

u32 pc_poll(struct queue *q,struct capture_source *src) {
    if (!src || q->mode<2) return REFUSED;
    u32 phase=LOAD(q->phase);
    u32 now=clock_ms();
    if (phase==IDLE || phase==FINISHED) return start_burst(q,src,now);
    if (src!=LOAD(q->source)) return REFUSED;
    if (phase==FAULT || !batch_ok(q)) {
        if (phase!=FAULT) fault(q,IO_ERROR);
        stop_burst(q);
        return q->fault;
    }
    if (phase==SEALED) {
        u32 rc=pc_step(q,q->epoch,now,LOAD(src->media));
        if (rc==DONE) STORE(q->source,NULL);
        return rc;
    }
    if (LOAD(q->terminal)) {
        if (!LOAD(q->edge)) pc_edge(q,q->epoch,now,0);
        return pc_end(q,q->epoch,LOAD(q->count),now);
    }
    u32 n=LOAD(q->count),edge=LOAD(q->edge);
    int expired=now-q->origin>=20000;
    int post=edge && ((n && q->jobs[n-1].tag.tick-q->origin>=edge-1) ||
                       now-q->origin>=edge-1+2000);
    if (!q->stopping && (expired || n>=BURST || edge==CANCEL ||
                         (post && !(LOAD(q->sw0)&FULL)))) {
        if (!owned(q) || WORD(CAP+0x38)!=1) return fault(q,INVALID);
        if (!edge) pc_edge(q,q->epoch,now,0);
        stop_burst(q);
        return expired ? fault(q,TIMEOUT):STOP;
    }
    return expired ? fault(q,TIMEOUT):BUSY;
}
