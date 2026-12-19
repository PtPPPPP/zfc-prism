/* M9 only. Use private WLCP storage, never the padding of a camera surface.
 * Offsets in KiB from LUT65. Shared with nv65.S and loader/m9.py. */
#define INDEX_KIB 1088u
#define ROW_KIB (INDEX_KIB+128u)
#define ROW_COUNT 704u
#define END_KIB (ROW_KIB+ROW_COUNT)
#define STRIDE_ROWS 96u
#define VOTES ((H/STRIDE_ROWS)*(W/2))
_Static_assert(LUT65_BYTES+512 <= INDEX_KIB*1024 && END_KIB==1920, "lookup workspace");
_Static_assert(H%STRIDE_ROWS==0 && VOTES<65536, "histogram counters");
_Static_assert(VOTES/ROW_COUNT<127, "cutoff must fit in the unsaturated buckets");
extern void nv65_cached_pairs(U,U,U,U,U,U);

/* Validate all offsets before using a file-provided table index. */
static int nv65_header(U table) {
    const unsigned short *d=(const unsigned short *)(uintptr_t)table;
    for(U i=0;i<64;i++) {
        for(U k=1;k<=3;k++) {
            U wanted=((i&3)>=k)+65u*(((i>>2)&3)>=k)+4225u*((i>>4)>=k);
            if(*d++!=wanted) return 0;
        }
        if(*d++) return 0;
    }
    return 1;
}

static void expand_row(U table,U uv,U slot) {
    const U *nodes=(const U *)(uintptr_t)(table+512);
    U *dst=(U *)(uintptr_t)(table+(slot<<10));
    U u=uv&255,v=uv>>8;
    nodes+=65*((u>>2)+65*(v>>2));
    const unsigned short *delta=(const unsigned short *)(uintptr_t)
        (table+32*((u&3)+4*(v&3)));
    /* Retain the packed sums. Rounding each pixel here would change 4:2:2. */
    for(U j=0;j<64;j++,nodes++) {
        for(U f=0;f<4;f++) {
            const unsigned short *d=delta+4*f;
            *dst++=nodes[0]+nodes[d[0]]+nodes[d[1]]+nodes[d[2]];
        }
    }
}

/* One read-only UV row per 96-row band, using the existing wide copy.
 * The writer lock covers index construction through the last stripe.
 * Return zero for the baseline, or the number of prepared rows. */
__attribute__((noinline))
U m9_prepare_rows(struct m9_box *x,U src_uv,U table
#ifdef M10
                  ,U survey_width
#endif
                  ) {
    unsigned short *idx=(unsigned short *)(uintptr_t)(table+(INDEX_KIB<<10));
    const unsigned short *row=(const unsigned short *)x->in;
    U *freq=(U *)x->out;
    for(U i=0;i<65536;i++) idx[i]=0;
#ifdef M10
    U width=survey_width;
    U step=width==5568?232:174;
    U pitch=width==5568?5568:S;
    U votes=16*(width/2);
    for(U i=0;i<16;i++) {
        ml_row(PTR(x->in),src_uv+(step*i+step/2)*pitch,width);
        for(U p=0;p<width/2;p++) idx[row[p]]++;
    }
#else
    U votes=VOTES;
    for(U y=STRIDE_ROWS/2;y<H;y+=STRIDE_ROWS) {
        m8_row(PTR(x->in),src_uv+y*S);
        for(U p=0;p<W/2;p++) idx[row[p]]++;
    }
#endif
    for(U i=0;i<128;i++) freq[i]=0;
    U excess=0;
    for(U i=0;i<65536;i++) {
        U n=idx[i];
        if(n>127) { excess+=n-127; n=127; }
        freq[n]++;
    }
    U left=ROW_COUNT,covered=excess,cut=127;
    while(cut>1 && freq[cut]<left) {
        left-=freq[cut];
        covered+=cut*freq[cut];
        cut--;
    }
    covered+=cut*(left<freq[cut]?left:freq[cut]);
    /* Conservative estimate, not an on-camera timing claim. A rejected
     * histogram is never used as an offset array. */
    if(covered*100 < votes*35) return 0;
    U used=0;
    for(U i=0;i<65536;i++) {
        U n=idx[i];
        idx[i]=0;
        if(n<cut || (n==cut && !left)) continue;
        if(n==cut) left--;
        if(used>=ROW_COUNT) return 0;
        U slot=ROW_KIB+used++;
        expand_row(table,i,slot);
        idx[i]=(unsigned short)slot;
    }
    return used;
}
