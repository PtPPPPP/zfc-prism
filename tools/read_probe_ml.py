"""Offline PROBE-ML verification, geometry and conservative capacity recommendation."""
import argparse
import json
from pathlib import Path
import struct

SIZE=1824
FIELDS=("seq message mode width height y_stride uv_stride src_y src_uv uv_gap span_bytes "
        "active_stride_bytes pool1_free pool1_max flags config pool8_total pool8_free pool8_reclaim "
        "pool9_total pool9_free pool9_reclaim result orig_encode_us probe_us time_lo time_hi check").split()
M=(4176,2784)
L=(5568,3712)
NEED=2*(4224*2816)+2047
BASES={8:0xef56a800,9:0xf6bae800}
FLAGS={1:"geometry",2:"heap unstable",4:"heap budget",8:"pool8 unknown",16:"pool9 unknown",
       32:"clock",64:"probe >=1ms"}


def checksum(words):
    h=0
    for v in words:
        h=((h*33)^v)&0xffffffff
    return h


def log_bytes(raw):
    return b"S=01\r\nML"+b"".join(b" %08X"%x for x in struct.unpack_from("<5I",raw,12))+b"\r\n"


def parse(raw,log):
    if len(raw)!=SIZE or log!=log_bytes(raw):
        raise ValueError("PRBML.BIN 长度或 WL.LOG 摘要不匹配")
    h=struct.unpack_from("<8I",raw)
    n=h[3]
    if h[:3]!=(0x314c4d50,1,SIZE) or not 1<=n<=16 or (h[4] and n!=16):
        raise ValueError("PML1 头或条数异常")
    data=struct.unpack_from(f"<{n*28}I",raw,32)
    if checksum(h[:7])^checksum(data)!=h[7] or any(raw[32+112*n:]):
        raise ValueError("摘要校验或空白区异常")
    rows=[]
    flags=0
    for i in range(n):
        v=data[i*28:i*28+28]
        if checksum(v[:-1])!=v[-1] or v[0]!=i+1 or v[1] not in (0x42181801,0x42181803):
            raise ValueError("事件编号、消息或校验错误")
        r=dict(zip(FIELDS,v))
        f=r["flags"]
        flags|=f
        if f&~127 or bool(f&64)!=(v[24]>=1000) or not f&32 and not v[23]:
            raise ValueError("标志或时钟异常")
        if not f&1:
            _,_,mode,w,height,sy,sc,y,uv,gap,span,packed=v[:12]
            if not (mode==1 and 0<w<=min(sy,sc) and 0<height<=8192 and max(sy,sc)<=16384
                    and y and gap==uv-y>=sy*height and span==gap+sc*height and y+span<2**32
                    and packed==(sy+sc)*height):
                raise ValueError("平面几何不一致")
        if f&6:
            r["pool1_free"]=r["pool1_max"]=None
        elif not v[13]<=v[12]<=26214400:
            raise ValueError("池 1 容量不一致")
        for id,off,bit in [(8,16,8),(9,19,16)]:
            prefix=f"pool{id}_"
            total,free,reclaim=v[off:off+3]
            if f&bit:
                for key in ("total","free","reclaim","used"):
                    r[prefix+key]=None
            else:
                if total!=3 or free+reclaim>total:
                    raise ValueError("专用池计数不一致")
                r[prefix+"used"]=total-free
        r["start_us"]=v[25]+(v[26]<<32)
        r["issues"]=[s for bit,s in FLAGS.items() if f&bit]
        r["kind"]={M:"M",L:"L"}.get((v[3],v[4]),"other")
        rows.append(r)
    if flags!=h[5] or max(r['probe_us'] for r in rows)!=h[6]:
        raise ValueError("摘要内容异常")
    return dict(count=n,dropped=h[4],flags=flags,peak_us=h[6],rows=rows)


def decide(d):
    mains={k:[r for r in d['rows'] if r['kind']==k] for k in ('M','L')}
    stats={}
    for k,group in mains.items():
        stats[k]={}
        for field in ('pool1_free','pool1_max','pool8_free','pool9_free'):
            samples=[r[field] for r in group]
            stats[k][field+'_min']=min(samples) if samples and None not in samples else None
    # A source physically in an allegedly empty pool invalidates that
    # candidate. Addresses alone cannot grant ownership of spare slots.
    conflicts=sorted(i for i,start in BASES.items() if any(
        start<=r["src_y"]<start+3*0x276c000 and r[f"pool{i}_free"]==3
        for kind in mains.values() for r in kind))
    def recommendation():
        if d['dropped'] or not all(mains.values()):
            return "证据不完整，缺 M/L 或有截断。核对真实主图分支，暂不选池。"
        selected=mains['M']+mains['L']
        if any(r['flags'] or r['result']!=1 or r['config']!=2 for r in selected):
            return "主图存在异常、未知池、非配置 2 或原厂失败，暂不选池。"
        for r in selected:
            sy,sc,gap=r['y_stride'],r['uv_stride'],r['uv_gap']
            if (sy!=sc or (r['kind']=='M' and (sy not in (4176,4224) or
                    gap not in (4176*2784,11626496,4224*2784,4224*2816))) or
                    (r['kind']=='L' and (sy!=5568 or gap!=5568*3712))):
                return "实测布局超出已核对范围，先核实存储高度与 UV 间距。"
        ranked=[]
        for i in BASES:
            if i in conflicts:
                continue
            free_m,free_l=(stats[k][f"pool{i}_free_min"] for k in ("M","L"))
            if free_m:
                ranked.append((min(free_m,free_l),free_m,-i))
        if ranked:
            count,free_m,neg=max(ranked)
            return (f"优先评估 M 独立副本使用池 {-neg}，M 最少 {free_m} 块，M/L 合并最少 {count} 块立即空闲。"
                    "须另证借还、写带宽及超时余量，不授权分配或直接上 L。")
        if stats['M']['pool1_max_min']>=NEED:
            return "M 拍摄时池 1 连续块算术上能容纳，余量和并发风险未解除。维持暂缓，先核实池压力。"
        return "暂无线性副本候选，保持只读。回收队列不计可借块。"
    return dict(minima=stats,source_conflicts=conflicts,m_request=NEED,recommendation=recommendation())


def render(d):
    lines=['序号 类型 消息 模式 配置 尺寸 步幅Y/UV Y/UV地址 间距 跨度 池1总闲/最大 池8闲/占/总(+回收) 池9闲/占/总(+回收) 编码µs 探针µs 状态']
    for r in d['rows']:
        def pool(i):
            return '/'.join(str(r[f'pool{i}_{k}']) for k in ('free','used','total'))+f"(+{r[f'pool{i}_reclaim']})"
        lines.append(f"{r['seq']:02} {r['kind']} {r['message']:08X} {r['mode']} {r['config']} {r['width']}x{r['height']} {r['y_stride']}/{r['uv_stride']} "
            f"{r['src_y']:08X}/{r['src_uv']:08X} {r['uv_gap']} {r['span_bytes']} "
            f"{r['pool1_free']}/{r['pool1_max']} {pool(8)} {pool(9)} {r['orig_encode_us']} {r['probe_us']} "
            f"rc={r['result']} {','.join(r['issues'])}")
    verdict=decide(d)
    for k,v in verdict['minima'].items():
        largest=v['pool1_max_min']
        need=NEED if k=='M' else 41338879
        lines.append(f"{k} 池1最小连续余量减申请量(B) {largest-need if largest is not None else '未知'}，"
                     f"池8/9最少立即空闲 {v['pool8_free_min']}/{v['pool9_free_min']}")
    lines.append(f"记录 {d['count']}，丢弃 {d['dropped']}，探针峰值 {d['peak_us']} µs")
    if verdict['source_conflicts']:
        lines.append(f"源地址落在计数全闲的池 {verdict['source_conflicts']}，该池排除。")
    lines.append(verdict['recommendation'])
    return '\n'.join(lines)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--bin',type=Path,required=True)
    ap.add_argument('--log',type=Path,required=True)
    ap.add_argument('--json',action='store_true')
    args=ap.parse_args()
    try:
        d=parse(args.bin.read_bytes(),args.log.read_bytes())
    except (ValueError,OSError) as exc:
        ap.error(str(exc))
    print(json.dumps(dict(**d,**decide(d)),ensure_ascii=False,indent=2) if args.json else render(d))
