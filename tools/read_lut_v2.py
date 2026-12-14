"""Read CPU640 v2 records or the WL.LOG fallback. Standard library only."""
import argparse
import json
import math
from pathlib import Path
import re
import struct

L_PIXELS = 5568*3712
SPECS = ((160,120,2000,5000),(160,120,2000,5000),
         (640,424,5000,23000),(640,424,12000,23000))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def log_line(r):
    prefix = (f"B2 M={r['mask']:08X} C={r['cpu_cal_us']:08X} P={r['prep_us']:08X} "
              f"I={r['iterations']:08X} G=")
    groups = ["/".join(f"{g[k]:08X}" for k in ("prep_us","lut_us","clean_us","rows_done"))
              for g in r["groups"]]
    return (prefix + ",".join(groups) + "\r\n").encode("ascii")


def parse(data):
    require(len(data)==256, "Expected a 256-byte CPU640 v2 record")
    w = struct.unpack("<64I",data)
    require(w[:3]==(0x32424C5A,2,256), "Wrong magic, version or length")
    check=0
    for word in w[:-1]:
        check=(check*33+word)&0xffffffff
    require(w[-1]==check, "Record checksum failed")
    require(w[11]==100000 and w[56:59]==(8000,2000,4000)
            and w[59]<=4 and w[60:63]==(8,181,0), "Unknown timing profile")
    require(w[4] and w[5] and not (w[4]|w[5]|w[6])%64
            and w[6]==w[5]+2*640*424 and w[6]+2*640*424<=2**32
            and w[4]+1099012<=2**32 and (w[4]+1099012<=w[5] or w[6]+2*640*424<=w[4]),
            "Invalid memory layout")
    groups=[]
    for i,spec in enumerate(SPECS):
        a=16+i*10
        require(w[a:a+4]==spec,"Unexpected dimensions or limits")
        prep,prepared,lut,rows,clean,state=w[a+4:a+10]
        require(state<=3 and rows<=prepared<=spec[1] and prepared%8==rows%8==0
                and (not state or prepared) and (state or not (prep|prepared|lut|rows|clean))
                and (state>=2 or not (lut|rows|clean)) and (state==3 or not clean)
                and (state!=3 or rows==spec[1]),"Invalid group progress")
        require(bool(w[3]&(16<<i))==(prep>=spec[2]) and
                bool(w[3]&(1<<i))==(lut>=spec[3]) and
                bool(w[3]&(256<<i))==(clean>=2000), "Inconsistent deadline flags")
        require(state==3 or w[3] & ((17<<i)|0xa000), "Unexplained partial result")
        groups.append(dict(prep_us=prep,prepared_rows=prepared,lut_us=lut,rows_done=rows,
                           clean_us=clean,clean_called=state==3,stage=state))
    require(w[7]+w[9]+sum(g["lut_us"]+g["clean_us"] for g in groups)+sum(w[12:16])<=w[10],
            "Inconsistent total duration")
    require(bool(w[3]&8192)==(w[10]>=100000),"Invalid aggregate timeout")
    scans={k:(w[12+i] if i<w[59] else None) for i,k in enumerate(
        ("lut_hot_us","lut_stride_us","pool_hot_us","pool_stride_us"))}
    result=dict(source="LBCPU.BIN",version=2,mask=w[3],lut_base=hex(w[4]),src_base=hex(w[5]),
                dst_base=hex(w[6]),cpu_cal_us=w[7],iterations=w[8],prep_us=w[9],total_us=w[10],
                budget_us=w[11],scan=scans,groups=groups)
    return validate(result)


def parse_log(data):
    lines=[x for x in data.splitlines(keepends=True) if x.startswith(b"B2 ")]
    require(len(lines)==1 and len(lines[0])==194, "Missing or ambiguous B2 log line")
    vals=[int(x,16) for x in re.findall(rb"[0-9A-F]{8}",lines[0])]
    require(len(vals)==20,"Malformed summary")
    groups=[dict(zip(("prep_us","lut_us","clean_us","rows_done"),vals[i:i+4]))
            for i in range(4,20,4)]
    r=dict(source="WL.LOG",version=2,mask=vals[0],cpu_cal_us=vals[1],
           prep_us=vals[2],iterations=vals[3],groups=groups)
    require(log_line(r)==lines[0],"Unexpected log layout")
    return validate(r)


def validate(r):
    mask=r["mask"]
    require(mask<65536 and 0<r["iterations"]<=1000000 and r["iterations"]%125000==0,
            "Unexpected mask or calibration")
    require(r["prep_us"]==sum(g["prep_us"] for g in r["groups"]),"Preparation mismatch")
    if not mask & (1<<15):
        require(r["cpu_cal_us"]>0 and (r["iterations"]==1000000 or mask&0x3000),
                "Invalid calibration duration")
    r["er"]=f"{0x6F200000|mask:08X}" if mask else "6B020000"
    r["timeout_mask"]=f"0x{mask&0x7fff:04X}"
    r["flags"]=[name for b,name in enumerate(("calibration","global","probe","clock_error"),12)
                if mask & (1<<b)]
    for i,(g,(width,height,prep_limit,lut_limit)) in enumerate(zip(r["groups"],SPECS)):
        require(g["rows_done"]<=height and g["rows_done"]%8==0,"Invalid row count")
        require(bool(mask & (16<<i)) == (g["prep_us"]>=prep_limit)
                and bool(mask & (1<<i)) == (g["lut_us"]>=lut_limit)
                and bool(mask & (256<<i)) == (g["clean_us"]>=2000),
                "Group deadline mismatch")
        require(g["rows_done"]==height or mask & ((17<<i)|0xa000),
                "Incomplete result without a timeout")
        require(g["rows_done"] or not g["lut_us"],"Duration without output")
        g.update(width=width,total_rows=height,input="random" if i%2 else "smooth",
                 prep_limit_us=prep_limit,lut_limit_us=lut_limit,
                 deadlines=[k for bit,k in ((0,"lut"),(4,"prep"),(8,"clean")) if mask&(1<<(bit+i))])
    return r


def analyse(r, cycles=1.0, reference=None):
    """Per-row extrapolations are estimates. Clock calibration requires an external CPI."""
    require(math.isfinite(cycles) and cycles>0, "Invalid cycles per loop")
    require(reference is None or (math.isfinite(reference) and reference>0), "Invalid reference")
    valid="clock_error" not in r["flags"]
    rate=r["iterations"]/r["cpu_cal_us"] if valid and r["cpu_cal_us"] else None
    r["calibration"]=dict(loop_Miter_s=round(rate,4) if rate else None,
        assumed_cycles_per_iteration=cycles,
        conditional_MHz=round(rate*cycles,3) if rate else None,
        relative_to_reference=round(rate/reference,4) if rate and reference else None,
        interpretation="假设原厂时基为微秒。循环吞吐量乘假设周期数，不能单独确认主频或 DVFS。")
    for g in r["groups"]:
        pixels=g["width"]*g["rows_done"]
        ns=1000*g["lut_us"]/pixels if valid and pixels and g["lut_us"] else None
        g.update(ns_per_pixel=round(ns,4) if ns else None,
                 estimated_L_seconds=round(ns*L_PIXELS/1e9,5) if ns else None,
                 partial=g["rows_done"]!=g["total_rows"])
    comparisons={}
    for i in (0,2):
        a,b=r["groups"][i:i+2]
        x,y=a["ns_per_pixel"],b["ns_per_pixel"]
        comparisons[str(a["width"])]=dict(random_over_smooth=round(y/x,4) if x and y else None,
            partial=a["partial"] or b["partial"],same_rows=a["rows_done"]==b["rows_done"])
    r["comparisons"]=comparisons
    for area in ("lut","pool"):
        if "scan" in r:
            h,s=(r["scan"][area+k] for k in ("_hot_us","_stride_us"))
            r["scan"][area+"_stride_over_hot"]=round(s/h,4) if valid and h and s else None
    if "scan" in r:
        scan=r["scan"]
        for key in ("lut_hot","lut_stride","pool_hot","pool_stride"):
            interval=scan[key+"_us"]
            scan[key+"_ns_per_load"]=round(interval*1000/4096,4) if valid and interval else None
        a,b=scan["pool_hot_us"],scan["lut_hot_us"]
        scan["pool_over_lut_hot"]=round(a/b,4) if valid and a and b else None
    r["next_steps"]=decide(r)
    return r


def decide(r):
    if "clock_error" in r["flags"]:
        return ["计时器异常，先核实时基，不推断性能。"]
    steps=[]
    if r["mask"] & 0xf0:
        steps.append("准备触及分项预算。优先减少输入生成开销，按实际完成行数比较。")
    if "global" in r["flags"]:
        steps.append("总预算触发。跳过项无有效测量，先在小尺寸复核。")
    relative=r["calibration"]["relative_to_reference"]
    if relative is not None and relative<0.8:
        steps.append("循环吞吐低于参考的八成。在高频拍摄路径重测同一循环，排查 DVFS 及抢占。")
    elif relative is None:
        steps.append("缺少同机对照。在高频拍摄路径重测同一循环，提供 --reference-miter-s。")
    scan=r.get("scan",{})
    pool=scan.get("pool_over_lut_hot")
    if pool and pool>=2:
        steps.append("同址重复读时图像池慢于表区至少两倍，优先对照两处实际页属性。")
    if r["source"]=="WL.LOG":
        steps.append("文本兜底缺地址、探针和总耗时，无法据此确认内存属性。")
    ratios=[v["random_over_smooth"] for v in r["comparisons"].values()
            if v["random_over_smooth"] is not None]
    if any(v["partial"] for v in r["comparisons"].values()):
        steps.append("存在未完成的组，部分行外推和倍率仅供初筛。")
    if not ratios:
        steps.append("缺少成对样本，暂不判断缓存。")
    elif max(ratios)>=2:
        steps.append("随机输入明显变慢，优先切 33³ 做同条件精度和局部性对照。")
    elif r["mask"] & 0xf or any(g["lut_us"]>=0.8*g["lut_limit_us"] for g in r["groups"]):
        steps.append("两类输入差距不足两倍且接近预算，查 Non-Cacheable 内存池、地址映射与总线竞争。")
    elif not r["mask"] and len(ratios)==2:
        steps.append("四项完成且有分项余量，可继续 65³ 私有小图测试。")
    else:
        steps.append("先复核触发的预算和读探针，暂不调整表大小。")
    return steps


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path,help="LBCPU.BIN or WL.LOG")
    parser.add_argument("--log",type=Path,help="Cross-check the matching WL.LOG")
    parser.add_argument("--cycles-per-iter",type=float,default=1.0)
    parser.add_argument("--reference-miter-s",type=float,help="Same loop in a known reference state")
    args=parser.parse_args()
    try:
        data=args.file.read_bytes()
        r=parse_log(data) if data.startswith((b"S=",b"B2 ")) else parse(data)
        if args.log:
            require(log_line(r)==log_line(parse_log(args.log.read_bytes())), "Binary/log mismatch")
        print(json.dumps(analyse(r,args.cycles_per_iter,args.reference_miter_s),indent=2,ensure_ascii=False))
    except (ValueError,OSError) as err:
        parser.error(str(err))


if __name__=="__main__":
    main()
