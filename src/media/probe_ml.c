/* C 1.81 IMPJPGCO observer. Only the stock encoder owns the message,
 * descriptor and planes. All records are private, one producer per call. */
#include <stdint.h>
typedef uint32_t U;
typedef uint64_t T;
#define RD(a) (*(volatile const U *)(uintptr_t)(a))
#define BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))
#define HALF(a) (*(volatile const uint16_t *)(uintptr_t)(a))
#define CALL(fn,a) (((U(*)(U))(uintptr_t)((fn)|1u))(a))
enum { LIMIT=16, BAD_GEOM=1, HEAP=2, BUDGET=4, P8=8, P9=16,
       BAD_CLOCK=32, SLOW=64, UNKNOWN=0xffffffffu };
struct fixed { U total,free,reclaim; };
struct row {
    U seq,msg,mode,w,h,sy,sc,y,uv,gap,span,packed;
    U free1,max1,flags,config;
    struct fixed pools[2];
    U result,orig_us,probe_us,start_lo,start_hi,check;
};
struct report { U magic,version,size,n,dropped,flags,peak,check; struct row rows[LIMIT]; };
struct slot { U writer,n,dropped,ui,logged; struct row rows[LIMIT]; };
_Static_assert(sizeof(struct row)==112 && sizeof(struct report)==1824,"wire");
_Static_assert(sizeof(struct slot)==1812,"slot");
extern T lb2_now(U);
static inline void barrier(void) { __asm__ volatile("dmb ish":::"memory"); }
static int enter(U *p) {
    U value,rc;
    __asm__ volatile("ldrex %0,[%2]\n movs %1,#1\n cmp %0,#0\n bne 1f\n"
                     "strex %1,%3,[%2]\n1: clrex\n dmb ish"
                     :"=&r"(value),"=&r"(rc):"r"(p),"r"(1):"cc","memory");
    return !rc;
}
static U checksum(const U *p,U n) {
    U h=0;
    while(n--) h=h*33 ^ *p++;
    return h;
}

/* Bypass the potentially sleeping pool locks. Only call the three leaf
 * readers on fixed-layout objects. Separate reclaim candidates from free. */
static int fixed(U id,struct fixed *out) {
    U a=0xc1d8cde0u+id*0x2f70u;
    if(BYTE(a+13) || BYTE(a+0x2f28) || RD(a+0x2f6c) ||
       RD(a+8)!=0x276c000 || RD(a)!=(id==8?0xef56a800:0xf6bae800) ||
       RD(a+4)!=0x7644000) return 0;
    U t=CALL(0x101a2286,a),f=CALL(0x101a2280,a),q=CALL(0x10187292,a+0x2f2c);
    barrier();
    if(t!=3 || f>t || q>t-f || t!=RD(a+0x2c) || f!=RD(a+0x1c) ||
       q!=RD(a+0x2f34) || BYTE(a+13) || RD(a+0x2f6c)) return 0;
    out->total=t; out->free=f; out->reclaim=q;
    return 1;
}

/* Same size-class lists as 1004991c..988. Never take the RTOS global lock
 * from the capture path. Check every link before dereference. */
struct stats { U total,largest,count,hash; };
static int walk(struct stats *r,T start) {
    const U pool=0xc1f8ae2c, ctl=0xc18ecfe4;
    U id=RD(pool),lo=RD(pool+8),len=RD(pool+4),table=RD(ctl+4),idx=id&65535;
    if(!idx || idx>RD(ctl) || idx>64 || (table&3) || table<0xc2a00000 ||
       table>0xc2b20000 || len!=0x1900000 || (lo&7) ||
       lo<0xc3000000 || lo>0xc6000000) return HEAP;
    U obj=table+(idx-1)*48,root=obj+32,hi=lo+len;
    if(RD(obj+8)!=id || RD(obj+20)!=len || RD(obj+24)!=lo-8) return HEAP;
    U cur=RD(root),prev=root,last=0,sum=0,num=0,hash=lo;
    while(cur!=root) {
        if(cur<lo || cur>hi-16 || (cur&7) || RD(cur+4)!=prev) return HEAP;
        U end=RD(cur-8);
        if(end<cur+16 || end>hi || (end&7) || end-cur<last) return HEAP;
        last=end-cur;
        U first=cur+8,node=first;
        do {
            if(++num>64) return BUDGET;
            if(!(num&7) && lb2_now(4)-start>=350) return BUDGET;
            if(node<lo+8 || node>hi-8 || (node&7))
                return HEAP;
            if(last>len-sum || RD(node-16)!=node-8+last) return HEAP;
            sum+=last;
            hash=(hash*33)^node^last;
            U next=RD(node);
            if(next<lo+8 || next>hi-8 || (next&7) || RD(next+4)!=node) return HEAP;
            node=next;
        } while(node!=first);
        prev=cur; cur=RD(cur);
    }
    if(RD(root+4)!=prev || RD(pool)!=id || RD(ctl+4)!=table) return HEAP;
    r->total=sum; r->largest=last; r->count=num; r->hash=hash;
    return 0;
}
static void sample(struct row *r,T start) {
    struct stats a,b;
    r->config=BYTE(0xc265d2e4);
    if(!fixed(8,r->pools)) r->flags|=P8;
    if(!fixed(9,r->pools+1)) r->flags|=P9;
    if(BYTE(0xc265d2e4)!=r->config) r->flags|=P8|P9;
    r->free1=r->max1=UNKNOWN;
    U err=walk(&a,start);
    barrier();
    if(!err) err=walk(&b,start);
    if(err) r->flags|=err;
    else if(a.total!=b.total || a.largest!=b.largest || a.count!=b.count || a.hash!=b.hash)
        r->flags|=HEAP;
    else { r->free1=a.total; r->max1=a.largest; }
}
static inline U original(U msg,U early) {
    return ((U(*)(U,U))(uintptr_t)0x10216207)(msg,early);
}
U ml_call(struct slot *s,U msg,U early) {
    if(!enter(&s->writer)) return original(msg,early);
    U i=s->n;
    if(i>=LIMIT) {
        if(s->dropped!=UNKNOWN) s->dropped++;
        barrier(); s->writer=0;
        return original(msg,early);
    }
    T a=lb2_now(0);
    struct row *r=s->rows+i;
    U d=RD(msg+20);
    r->seq=i+1; r->msg=RD(msg+16);
    r->mode=BYTE(d); r->w=HALF(d+2); r->h=HALF(d+4);
    r->sy=RD(d+12); r->sc=RD(d+16); r->y=RD(d+20); r->uv=RD(d+24);
    if(r->mode!=1 || !r->w || !r->h || r->w>r->sy || r->w>r->sc ||
       r->sy>16384 || r->sc>16384 || r->h>8192 || !r->y || r->uv<=r->y ||
       r->uv-r->y<r->sy*r->h || r->uv>UNKNOWN-r->sc*r->h) r->flags|=BAD_GEOM;
    else {
        r->gap=r->uv-r->y;
        r->span=r->gap+r->sc*r->h;
        r->packed=(r->sy+r->sc)*r->h;
    }
    sample(r,a);
    T b=lb2_now(1);
    U result=original(msg,early);
    T c=lb2_now(2);
    r->result=result;
    r->start_lo=(U)b; r->start_hi=(U)(b>>32);
    r->orig_us=(U)(c-b);
    T e=lb2_now(3);
    if(b<a || c<=b || e<c || c-b>UNKNOWN || b-a>UNKNOWN || e-c>UNKNOWN-(U)(b-a))
        r->flags|=BAD_CLOCK;
    r->probe_us=(U)(b-a+e-c);
    if(r->probe_us>=1000) r->flags|=SLOW;
    r->check=checksum((const U *)r,27);
    barrier();
    s->n=i+1;
    barrier(); s->writer=0;
    return result;
}

/* UI only. Freeze an immutable prefix. No UI lock held by the JPEG task. */
U ml_freeze(struct slot *s,struct report *out,char *line) {
    if(!out->n) {
        U n=*(volatile U *)&s->n;
        if(!n || n>LIMIT) return 0;
        barrier();
        out->magic=0x314c4d50; out->version=1; out->size=sizeof *out;
        out->n=n; out->dropped=s->dropped;
        for(U i=0;i<n;i++) {
            const U *src=(const U *)(s->rows+i);
            U *dst=(U *)(out->rows+i);
            for(U j=0;j<28;j++) dst[j]=src[j];
            out->flags|=s->rows[i].flags;
            if(s->rows[i].probe_us>out->peak) out->peak=s->rows[i].probe_us;
        }
        out->check=checksum((const U *)out,7)^checksum((const U *)out->rows,n*28);
    }
    *line++='M'; *line++='L';
    for(U i=3;i<8;i++) {
        U x=((U *)out)[i];
        *line++=' ';
        for(int j=28;j>=0;j-=4) {
            U k=(x>>j)&15;
            *line++=k+(k<10?'0':'A'-10);
        }
    }
    *line++='\r'; *line='\n';
    return out->n;
}
