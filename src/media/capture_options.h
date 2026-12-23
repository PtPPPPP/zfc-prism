/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * https://github.com/WonderLantern/wonder-lantern-z30
 * See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
 * Z fc C 1.81 port of red_night and the capture menu selectors. */
#define CAP_PAGE 966u
#define CAP_TITLE 273u
#define CAP_FIRST 0x2447u
#define CAP_LABEL 133u
#define CAP_MAGIC 0x31504143u

struct capture {
    volatile uint8_t choice[7]; /* bitrate, slow, rotation, NEF, red, MTP, AF */
    uint8_t saved;
    U path, wire, stock_gamma;
    U osd_owned, old_matrix[3], gamma_pending;
};

typedef U (*gamma_fn)(U,U,const uint16_t *,const uint16_t *,const uint16_t *);

static U lcd_context(void) {
    U ctx = RD(0xc1808170u + 0x1cu);
    return ctx && RD(ctx+4u)==0x4000u ? ctx : 0u;
}

U capture_gamma(U ctx, U bank, const uint16_t *r, const uint16_t *g,
                const uint16_t *b, struct capture *s) {
    gamma_fn stock = (gamma_fn)(uintptr_t)s->stock_gamma;
    U mode = s->choice[4];
    if (mode < 1 || mode > 3 || !ctx || !r || !g || !b || ctx != lcd_context())
        return stock(ctx,bank,r,g,b);
    uint16_t red[33], zero[33];
    U scale = mode==1 ? 256u : mode==2 ? 140u : 72u;
    for (U i=0; i<33; ++i) {
        red[i] = (uint16_t)((r[i]*scale)>>8);
        zero[i] = 0;
    }
    return stock(ctx,bank,red,zero,zero);
}

/* Preserve the active panel's own matrix. Re-latch after a standby reset. */
static void capture_osd(struct capture *s) {
    U mode=s->choice[4], tint=mode==4 ? 64u : mode==5 ? 35u : 0u;
    if (!tint && !s->osd_owned) return;
    if (!(RD(0x20146100u)&1u)) return;
    volatile U *m=(volatile U *)(uintptr_t)0x20146840u;
    if (tint) {
        if (!s->osd_owned) {
            for (U i=0;i<3;i++) s->old_matrix[i]=m[i];
            s->osd_owned=1;
        } else if (m[0]==tint && !m[1] && !m[2]) return;
        m[0]=tint; m[1]=0; m[2]=0;
    } else {
        for (U i=0;i<3;i++) m[i]=s->old_matrix[i];
        s->osd_owned=0;
    }
    WR(0x20146110u,1);
    __asm__ volatile("dsb sy" ::: "memory");
}

void capture_tick(struct capture *s) {
    if (!s->choice[4] && !s->gamma_pending && !s->osd_owned) return;
    if (BYTE(0xc1825b01u) || !lcd_context()) return;
    capture_osd(s);
    if (!s->gamma_pending || !(RD(0x20145200u)&1u)) return;
    uint16_t r[34],g[34],b[34];
    CALL3(0x1027f818u,PTR(r),PTR(g),PTR(b));
    U ctl=RD(0x20145510u), bank=1u^((ctl>>16)&1u);
    if (!capture_gamma(lcd_context(),bank,r,g,b,s)) {
        WR(0x20145510u,(ctl&~4u)|(bank<<2)|2u);
        __asm__ volatile("dsb sy" ::: "memory");
        s->gamma_pending=0;
    }
}

static U capture_max(U row) {
    return row==4 ? 5u : (row==0 || row==3) ? 2u : 1u;
}

/* Independent 32-byte record, aligned to the camera's DMA cache line. */
static U capture_checksum(const U *p) {
    U h=CAP_MAGIC;
    for (U i=0;i<7;i++) h=(h*33u)^p[i];
    return h;
}

U capture_decode(struct capture *s, const U *p, U n) {
    if (n!=32 || p[0]!=CAP_MAGIC || p[7]!=capture_checksum(p)) return 0;
    const uint8_t *choices=(const uint8_t *)(p+1);
    for (U i=0;i<7;i++) if (choices[i]>capture_max(i)) return 0;
    for (U i=0;i<7;i++) s->choice[i]=choices[i];
    return 1;
}

static void capture_load(struct capture *s) {
    U buf=(s->wire+63u)&~63u;
    s->saved=1;
    if (!capture_decode(s,(const U *)(uintptr_t)buf,sound_io(s->path,buf,64,0))) return;
    if (s->choice[4]) {
        s->gamma_pending=s->choice[4]<=3;
        capture_tick(s);
    }
}

static void capture_action(struct capture *s,U row) {
    U v=s->choice[row];
    s->choice[row]=v>=capture_max(row) ? 0u : v+1u;
    if (row==4) {
        if (v<=3) s->gamma_pending=1;
        capture_tick(s);
    }
    U buf=(s->wire+63u)&~63u;
    U *p=(U *)(uintptr_t)buf;
    p[0]=CAP_MAGIC;
    for (U i=1;i<7;i++) p[i]=0;
    for (U i=0;i<7;i++) ((uint8_t *)(p+1))[i]=s->choice[i];
    p[7]=capture_checksum(p);
    s->saved=sound_io(s->path,buf,32,1)==32;
}
