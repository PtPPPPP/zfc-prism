// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Wonder Lantern Z30 contributors
// https://github.com/WonderLantern/wonder-lantern-z30
// Adapted from modules/focus_lock. Only a calibrated absolute encoder can
// drive this adapter. No C 1.81 lens has a verified decoder yet.
struct lens {
    u32 serial, focal, position, distance_mm, scale, manual;
};
struct limit {
    u32 serial, focal, near, far;
};
struct focus {
    struct lens in;
    struct limit slots[16];
    u32 alert, visible, last, moved, previous, drawn[2];
    u32 painted[2][120];  // 320 x 12 bits per LCD buffer
};

static struct limit *lookup(struct focus *f, int create) {
    struct lens *l=&f->in;
    struct limit *empty=0;
    if (!l->serial || !l->focal || !l->scale || l->scale>0xffffff || l->position>l->scale)
        return 0;
    for (u32 i=0;i<16;i++) {
        struct limit *p=f->slots+i;
        if (p->serial==l->serial && p->focal==l->focal) return p;
        if (!p->serial && !empty) empty=p;
    }
    if (!create || !empty) return 0;
    empty->serial=l->serial;
    empty->focal=l->focal;
    return empty;
}

static int set_limit(struct focus *f,u32 action) {
    struct limit *p=lookup(f,action!=5);
    if (!p) return 0;
    // Zero is unset. This adapter orders encoder values from near to far.
    u32 v=f->in.position+1;
    if (action==3 && (!p->far || v<p->far)) p->near=v;
    else if (action==4 && (!p->near || p->near<v)) p->far=v;
    else if (action==5) p->serial=p->focal=p->near=p->far=0;
    else return 0;
    return 1;
}

static int outside(struct focus *f,u32 target,u32 speed) {
    struct limit *p=lookup(f,0);
    if (!p || speed==0x3fff || target>f->in.scale) return 0;
    return (p->near && target+1<p->near) || (p->far && target+1>p->far);
}

// Seven-segment distance in tenths of a metre, with no font or data tables.
static int distance_pixel(u32 x,u32 y,u32 mm) {
    if (!mm || mm>999949) return 0;
    if (x>=54) {
        x-=54;
        return x<=10 && y>=4 && (x==0 || x==5 || x==10 || y==4); // m
    }
    if (x==39 || x==40) return y>=10;
    if (x>=40) x-=2;
    u32 place=x/10;
    if (place>4) return 0;
    u32 value=(mm+50)/100;
    for (u32 i=place;i<4;i++) value/=10;
    if (place<3 && !value) return 0;
    u32 digit=value%10, bit=1u<<digit;
    x%=10;
    if (x>6) return 0;
    if (y==0) return bit&0x3ed;  // top
    if (y==5) return bit&0x37c;  // middle
    if (y==11) return bit&0x36d; // bottom
    if (!x) return bit&(y<5?0x371:0x145);
    if (x==6) return bit&(y<5?0x39f:0x3fb);
    return 0;
}
