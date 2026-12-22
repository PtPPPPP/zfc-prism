/* C 1.81 live view. Only the menu thread does file I/O. */
#define VIEW_PAGE 963u
#define VIEW_TITLE 270u
#define S_VIEW 51u
#define S_ALL 61u
#define S_NATIVE 63u
#define VIEW_CFG 0x31574556u
#define FOCAL_DESC 0xc182bf28u
#define HIST_DESC  0xc182a3ecu

struct view {
    U cfg_path, log_path;
    volatile U zebra, pages;   /* photo request and histogram page bits for Thumb hooks */
    U focal, pattern, level, hist, saved, owned;
    volatile U updates, last_mm10, photo_calls, hist_calls, last_disp;
    uint8_t buffer[128];
};
_Static_assert(offsetof(struct view,zebra)==8 && offsetof(struct view,pages)==12,"view hooks");
_Static_assert(offsetof(struct view,photo_calls)==48 && offsetof(struct view,last_disp)==56,"view log");
_Static_assert(sizeof(struct view)<=192,"view storage");

static U *view_buffer(struct view *v) {
    return (U *)(uintptr_t)((PTR(v->buffer)+63u)&~63u);
}

/* Entry 0 is the stock mm label. Only undo a visibility bit we set ourselves. */
static void view_label(struct view *v,U mm10) {
    U entry=RD(FOCAL_DESC+0x30);
    if(entry!=0xc182bef8u) return;
    volatile uint8_t *show=(volatile uint8_t *)(uintptr_t)(entry+1);
    if(v->focal && mm10 && mm10<=30000 && RD(entry+0x24)) {
        if(!*show) {
            *show=1;
            v->owned=1;
        }
    } else if(v->owned) {
        if(*show==1) *show=0;
        v->owned=0;
    }
}

void view_focal(struct view *v,U mm10) {
    v->updates++;
    v->last_mm10=mm10;
    view_label(v,mm10);
}

static void view_apply(struct view *v) {
    v->zebra=v->pattern ? v->pattern | ((v->level+1)<<8) : 0;
    U pages=v->hist==0 ? 4 : v->hist==1 ? 12 : v->hist==2 ? 15 : 0;
    v->pages=pages;
    /* All nine native layout variants use three nibbles of DISP bits. */
    for(U i=4;i<=36;i+=4) {
        WR(HIST_DESC+i,pages*0x111u);
        WR(FOCAL_DESC+i,v->focal==2 ? 0xfffu : 0x111u);
    }
    if(!v->focal && v->owned) view_label(v,0);
}

void view_init(struct view *v) {
    U *p=view_buffer(v);
    v->focal=1;
    v->pattern=0;
    v->level=1;
    v->hist=1;
    v->saved=1;
    U n=sound_io(v->cfg_path,PTR(p),64,0);
    if(n==16 && p[0]==VIEW_CFG && p[1]<3 && p[2]<3 && (p[3]&255)<8 &&
       ((p[3]>>8)&255)<4 && (p[3]>>16)==(0xa55au^p[1]^(p[2]<<4)^(p[3]&65535))) {
        v->focal=p[1];
        v->pattern=p[2];
        v->level=p[3]&255;
        v->hist=(p[3]>>8)&255;
    }
    view_apply(v);
}

void view_action(struct view *v,U row) {
    if(row==0) v->focal=v->focal==2 ? 0 : v->focal+1;
    else if(row==1) v->pattern=v->pattern==2 ? 0 : v->pattern+1;
    else if(row==2) v->level=(v->level+1)&7;
    else if(row==3) v->hist=(v->hist+1)&3;
    else return;
    view_apply(v);
    U *p=view_buffer(v);
    p[0]=VIEW_CFG;
    p[1]=v->focal;
    p[2]=v->pattern;
    U val=v->level | (v->hist<<8);
    p[3]=val | ((0xa55au^p[1]^(p[2]<<4)^val)<<16);
    v->saved=sound_io(v->cfg_path,PTR(p),16,1)==16;
}

static void view_export(struct view *v) {
    U *p=view_buffer(v);
    p[0]=VIEW_CFG;
    p[1]=v->updates;
    p[2]=v->last_mm10;
    p[3]=v->photo_calls;
    p[4]=v->zebra;
    p[5]=v->hist_calls;
    p[6]=v->last_disp;
    p[7]=v->pages;
    sound_io(v->log_path,PTR(p),32,1);
}
