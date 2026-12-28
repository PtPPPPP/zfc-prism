/* C 1.81 sound service. Only the menu/boot thread touches SD or converts PCM.
 * Busy is held from queue submission to the final stock completion callback. */
#define SOUND_PAGE 962u
#define SOUND_TITLE 276u /* mutually exclusive with picker row 8 */
#define S_SOUND 33u
#define S_FILE 35u
#define S_VOLUME 37u
#define S_TEST 39u
#define S_RELOAD 41u
#define S_STOCK 43u
#define S_BUSY 45u
#define S_FAIL 47u
#define S_WAV 49u
#define SOUND_CFG 0x31444e53u
#define WAV_SPACE 17344u
#define PCM_MAX (8640u*24u)
#define IO_OK 0x04370080u
#define CALL4(fn,a,b,c,d) (((U(*)(U,U,U,U))(uintptr_t)((fn)|1u))(a,b,c,d))
#define SYNC_RANGE(a,n) (((void(*)(U,U))0x1002c20cu)(a,n))
extern void dma_clean(U,U);
struct sound {
    U slot, gain, busy, length, wav, callback, result, saved;
    U paths[6]; /* config, SHUTTER.WAV, 1..4 */
    U input_bytes, last_row;
    /* Align the actual DMA buffer inside this allocation at runtime. */
    U diag_path, shots, mode, silent, sent, rejected, formats, packets;
    U started, completed, error, exported, shot_slot, shot_bytes, blocked, last_busy;
    uint8_t config[128];
};
_Static_assert(sizeof(struct sound)==256,"sound state");
static U cfg_buffer(struct sound *s) { return (PTR(s->config)+63u)&~63u; }

static U sound_io(U path,U buf,U size,U write) {
    U obj[16],done=0;
    if(!BYTE(0xc180ffe4)) return 0;
    CALL2(0x1019890c,PTR(obj),64);
    CALL2(0x103370ae,PTR(obj),path);
    if(CALL3(0x103370b2,PTR(obj),write?0x301u:0u,0)!=IO_OK) return 0;
    U fd=obj[2],ok=1;
    if(write) {
        dma_clean(buf,size);
        ok=CALL4(0x102c647a,fd,buf,size,PTR(&done))==0 && done==size;
    } else {
        SYNC_RANGE(buf,size);
        while(done<size) {
            U n=0;
            if(CALL4(0x10337224,PTR(obj),buf+done,size-done,PTR(&n))!=IO_OK ||
               n>size-done) { ok=0; break; }
            if(!n) break;
            done+=n;
        }
        SYNC_RANGE(buf,size);
    }
    return !CALL1(0x102c63fe,fd) && ok ? done : 0;
}

U sound_convert(U src,U n,U dst,U gain) {
    if(n<46 || n>17324 || (n&1) || gain<1 || gain>8 ||
       RD(src)!=0x46464952 || RD(src+4)!=n-8 || RD(src+8)!=0x45564157 ||
       RD(src+12)!=0x20746d66 || RD(src+16)!=16 || RD(src+20)!=0x10001 ||
       RD(src+24)!=8000 || RD(src+28)!=16000 || RD(src+32)!=0x100002 ||
       RD(src+36)!=0x61746164 || RD(src+40)!=n-44) return 0;
    U *p=(U *)(uintptr_t)dst;
    for(U i=44;i<n;i+=2) {
        int v=((int16_t)HALF(src+i)*(int)gain)>>2;
        if(v>32767) v=32767;
        if(v< -32768) v= -32768;
        U pair=(uint16_t)v*0x10001u;
        for(U j=0;j<6;j++) *p++=pair;
    }
    return (n-44)*12;
}

static void sound_load(struct sound *s,U reload) {
    s->length=0;
    if(reload) s->input_bytes=0;
    if(s->slot<2) return;
    if(!s->wav) {
        U p=CALL2(0x1020da74,WAV_SPACE+PCM_MAX+63u,0);
        if(!p) return;
        s->wav=(p+63u)&~63u;
    }
    if(!s->input_bytes)
        s->input_bytes=sound_io(s->paths[s->slot-1],s->wav,WAV_SPACE,0);
    U pcm=s->wav+WAV_SPACE;
    s->length=sound_convert(s->wav,s->input_bytes,pcm,s->gain);
    if(s->length) dma_clean(pcm,s->length);
    else s->input_bytes=0;
}

static U sound_checksum(U slot,U gain) {
    return ~(SOUND_CFG ^ (slot*33u) ^ (gain<<16));
}
void sound_init(struct sound *s) {
    U buf=cfg_buffer(s);
    s->gain=4;
    s->slot=0;
    s->length=0;
    s->input_bytes=0;
    if(sound_io(s->paths[0],buf,64,0)==16 && RD(buf)==SOUND_CFG &&
       RD(buf+4)<=6 && RD(buf+8)>=1 && RD(buf+8)<=8 &&
       RD(buf+12)==sound_checksum(RD(buf+4),RD(buf+8))) {
        s->slot=RD(buf+4);
        s->gain=RD(buf+8);
        sound_load(s,1);
    }
    s->saved=1;
    s->last_row=99;
}
static U sound_save(struct sound *s) {
    U buf=cfg_buffer(s),sum=sound_checksum(s->slot,s->gain);
    WR(buf,SOUND_CFG); WR(buf+4,s->slot); WR(buf+8,s->gain); WR(buf+12,sum);
    if(sound_io(s->paths[0],buf,16,1)!=16) return 0;
    WR(buf,0);
    return sound_io(s->paths[0],buf,64,0)==16 && RD(buf)==SOUND_CFG &&
           RD(buf+4)==s->slot && RD(buf+8)==s->gain && RD(buf+12)==sum;
}

static U sound_claim(struct sound *s) {
    U idle=0;
    return __atomic_compare_exchange_n(&s->busy,&idle,1,0,__ATOMIC_ACQUIRE,__ATOMIC_RELAXED);
}
static void sound_release(struct sound *s) {
    __atomic_store_n(&s->busy,0,__ATOMIC_RELEASE);
}
U sound_complete(struct sound *s,U event,U info) {
    if(!info || BYTE(info)!=18) return 1;
    if(event==0x04180022u) s->started++;
    if(event==0x04180023u) {
        s->completed++;
        s->error=RD(info+4);
        if(RD(info+4)) s->result=S_FAIL;
        sound_release(s);
    }
    return 1;
}

static U sound_play(struct sound *s) {
    if(!s->slot || BYTE(0xc1889048)) return 0;
    U job=CALL2(0x1020da74,12,0);
    if(!job) return 0;
    U rec=CALL2(0x1020da74,36,0);
    if(rec) {
        CALL2(0x1019890c,rec,36);
        WR(rec,1); WR(rec+4,31); WR(rec+24,1); WR(rec+28,18);
        WR(rec+32,s->callback);
        WR(job,rec); WR(job+4,0x101db79f); WR(job+8,0);
        __atomic_thread_fence(__ATOMIC_RELEASE);
        if(CALL2(0x10096d38,0x0418001e,job)) return 1;
        CALL1(0x1020da86,rec);
    }
    CALL1(0x1020da86,job);
    return 0;
}
U sound_trigger(struct sound *s) {
    if(!s->slot) return 0;
    s->shots++;
    s->mode=CALL1(0x10197ddc,0x188c);
    if(s->mode) return 0;
    s->silent=CALL1(0x10197ddc,0x046c);
    if(!sound_claim(s)) { s->blocked++; return 0; }
    s->shot_slot=s->slot;
    s->shot_bytes=s->length;
    s->last_busy=BYTE(0xc1889048);
    /* A selected WAV is explicit opt-in, including EFCS and mechanical
     * stills. Without a WAV these already have the physical shutter. */
    if(s->length || s->silent==1) {
        if(sound_play(s)) { s->sent++; return 1; }
        s->rejected++;
    }
    sound_release(s);
    return 0;
}

/* Return 2 for the original path. Never intercept another audio client's data. */
U sound_route(struct sound *s,U arg,U data) {
    if(BYTE(0xc21c0384)!=18 || RD(0xc21c0388)!=s->callback ||
       !__atomic_load_n(&s->busy,__ATOMIC_ACQUIRE) || !s->length) return 2;
    if(data) s->packets++;
    else s->formats++;
    U packet[6];
    packet[0]=data?s->wav+WAV_SPACE:0x01010502;
    packet[1]=s->length;
    packet[2]=data;
    packet[3]=0; packet[4]=0; packet[5]=0;
    return CALL2(data?0x1006b6fe:0x1006b540,PTR(packet),arg)==1;
}

void sound_action(struct sound *s,U row) {
    if(row>3) return;
    s->last_row=row;
    if(!sound_claim(s)) { s->result=S_BUSY; return; }
    s->result=S_DONE;
    if(row==2) {
        if(!s->slot) s->result=S_OFF;
        else if(sound_play(s)) return;
        else s->result=S_FAIL;
    } else {
        if(row==0) s->slot=s->slot==6?0:s->slot+1;
        if(row==1) s->gain=s->gain==8?1:s->gain+1;
        sound_load(s,row!=1);
        if(row!=3 || !s->saved) s->saved=sound_save(s);
    }
    sound_release(s);
}


/* On-demand snapshot on menu entry. Never write to SD in a shot callback. */
static U sound_export(struct sound *s) {
    if(!s->shots || s->exported==s->shots) return 1u;
    U buf=cfg_buffer(s);
    WR(buf,0x31444e53);
    for(U k=1;k<16;k++) WR(buf+4*k,RD(PTR(&s->diag_path)+4*k));
    WR(buf+44,s->busy);
    if(sound_io(s->diag_path,buf,64,1)!=64) return 0u;
    if(!RD(buf+44)) s->exported=RD(buf+4);
    return 1u;
}
