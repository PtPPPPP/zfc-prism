"""CPU640 v3 binary and text reader. Python standard library, offline only."""
import argparse
import json
from pathlib import Path
import re
import struct

N=160*120
L=5568*3712
NAMES=("copy_photo","65_smooth","65_photo","65_random","33_smooth","33_photo","33_random")
LIMITS=(2500,6000,11000,18500,7000,11500,18000)
SIGNATURES=(4059755452,3550094656,743231667,2044884091,3550094656,1966759858,2653045788)


def check(ok,message):
    if not ok:
        raise ValueError(message)


def log_line(r):
    head=(f"B3 M={r['mask']:08X} C={r['cpu_cal_us']:08X} P={r['prep_us']:08X} "
          f"I={r['iterations']:08X} G=")
    body=",".join("/".join(f"{g[k]:08X}" for k in ("prep_us","us","clean_us","rows_done"))
                  for g in r["groups"])
    return (head+body+"\r\n").encode("ascii")


def validate(r):
    mask=r["mask"]
    check(mask<1<<24 and 0<r["iterations"]<=1000000 and r["iterations"]%125000==0,
          "Invalid mask or iteration count")
    check(r["prep_us"]==sum(g["prep_us"] for g in r["groups"]),"Invalid preparation total")
    if not mask&(1<<23):
        check(r["cpu_cal_us"] and (r["iterations"]==1000000 or mask&(3<<21)),"Invalid timer")
    r["er"]=f"{(0x70000000|mask) if mask else 0x6B030000:08X}"
    r["flags"]=[k for j,k in enumerate(("cal","global","clock"),21) if mask&(1<<j)]
    for i,g in enumerate(r["groups"]):
        rows=g["rows_done"]
        check(0<=rows<=120 and rows%8==0 and (rows or not g["us"]),"Invalid height")
        flags=[]
        for j,field,limit in ((0,"us",LIMITS[i]),(7,"prep_us",2000),(14,"clean_us",400)):
            active=bool(mask&(1<<(i+j)))
            check(active==(g[field]>=limit),"Inconsistent timeout flag")
            if active:
                flags.append({0:"compute",7:"prep",14:"clean"}[j])
        check(rows==120 or "compute" in flags or "prep" in flags or mask&(3<<22),
              "Unexplained incomplete group")
        check(not ("prep" in flags and rows),"Preparation failure with measured rows")
        check(not g["clean_us"] or (rows==120 and "compute" not in flags),"Invalid Clean")
        g.update(name=NAMES[i],deadline_us=LIMITS[i],total_rows=120,timeout=flags)
    return r


def parse(data):
    check(len(data)==256,"Expected 256 bytes")
    w=struct.unpack("<64I",data)
    check(w[:3]==(0x33424c5a,3,256) and w[13]==100000,"Invalid ZLB3 header")
    v=0
    for x in w[:-1]:
        v=(33*v+x)&0xffffffff
    check(v==w[-1],"Checksum failure")
    check(w[8] and w[11] and all(not x%64 for x in w[8:13])
          and w[9]==w[8]+1099072 and w[10]==w[9]+147904 and w[12]==w[11]+2*N
          and max(w[10],w[12])+2*N<=2**32 and (w[10]+2*N<=w[11] or w[12]+2*N<=w[8]),
          "Invalid buffer layout")
    groups=[]
    for i in range(7):
        a=14+i*7
        prep,elapsed,rows,deadline,clean,stage,sig=w[a:a+7]
        check(deadline==LIMITS[i] and stage<=4,"Unexpected profile")
        check((stage or not prep) and (stage>=2 or not rows) and (stage>=3 or not clean)
              and (stage<3 or rows==120) and (stage==4 or not sig),"Unexpected stage")
        check(stage==4 or w[3]&((1<<i)|(128<<i)|(3<<22)),"Unfinished stage")
        if stage==4:
            check(sig==SIGNATURES[i],f"Output signature mismatch in {NAMES[i]}")
        groups.append(dict(prep_us=prep,us=elapsed,rows_done=rows,clean_us=clean,
                           stage=stage,signature=hex(sig) if stage==4 else None))
    check(w[6]+w[7]+sum(g["us"]+g["clean_us"] for g in groups)<=w[4],"Inconsistent total")
    check(bool(w[3]&(1<<22))==(w[4]>=100000),"Global budget mismatch")
    return validate(dict(source="LBCPU.BIN",version=3,mask=w[3],total_us=w[4],iterations=w[5],
                         cpu_cal_us=w[6],prep_us=w[7],lut65_base=hex(w[8]),lut33_base=hex(w[9]),
                         photo_base=hex(w[10]),src_base=hex(w[11]),dst_base=hex(w[12]),groups=groups))


def parse_log(data):
    lines=[x for x in data.splitlines(keepends=True) if x.startswith(b"B3 ")]
    check(len(lines)==1 and len(lines[0])==302,"Missing or ambiguous B3 summary")
    w=[int(x,16) for x in re.findall(rb"[0-9A-F]{8}",lines[0])]
    check(len(w)==32,"Bad summary field count")
    groups=[dict(zip(("prep_us","us","clean_us","rows_done"),w[a:a+4])) for a in range(4,32,4)]
    r=dict(source="WL.LOG",version=3,mask=w[0],iterations=w[3],cpu_cal_us=w[1],prep_us=w[2],groups=groups)
    check(log_line(r)==lines[0],"Bad summary encoding")
    return validate(r)


def decision(r,visual,better,hardware):
    if not hardware:
        return "未声明真机数据。只输出测量指标，不锁定规格。"
    if r["source"]!="LBCPU.BIN" or r["flags"]:
        return "摘要缺少输出校验或全局计时异常，先复核完整记录。"
    group=r["groups"]
    if any(group[i]["timeout"] or group[i]["stage"]!=4 or not group[i]["us"] for i in (0,2,5)):
        return "拷贝或实拍组不完整，保留部分外推，重测后再定。"
    # Compare in integer microseconds, never compare rounded display values.
    a,b=group[2]["us"]*L,group[5]["us"]*L
    if min(a,b)>3500000*N:
        return "两者均超过 3.5 秒，评估 17³ 或另测高频路径，NEON 仍需独立审核。"
    if a<=2800000*N and better:
        return "65³ 达标且画质优势已确认，评估保留 65³ 或双档。下一步可规划小图 DMA 验证。"
    if b<=3000000*N and visual=="pass":
        return "建议锁定 33³。下一步规划 640×424 DMA 可见性实拍验证，仍需单独审核。"
    if b<=3000000*N and visual=="pending":
        return "33³ 时间达标，待核对渐变与样片断层后决定。"
    if a<=2800000*N:
        return "65³ 时间达标，复核色彩优势及 33³ 画质后评估保留或双档。"
    return "阈值或画质未同时满足，暂不锁定，增加同机对照。"


def analyse(r,visual="pending",better=False,hardware=False):
    valid="clock" not in r["flags"]
    r["loop_Miter_s"]=round(r["iterations"]/r["cpu_cal_us"],4) if valid and r["cpu_cal_us"] else None
    base=None
    for i,g in enumerate(r["groups"]):
        n=g["rows_done"]*160
        ns=g["us"]*1000/n if valid and n and g["us"] else None
        if i==0 and n==N and not g["timeout"]:
            base=ns
        g.update(ns_per_pixel=round(ns,5) if ns else None,
                 estimated_L_seconds=round(ns*L/1e9,6) if ns else None,
                 partial=n!=N,excess_over_copy_ns=round(ns-base,5) if ns and base and i else None,
                 copy_fraction=round(base/ns,5) if ns and base and i else None)
    r["decision"]=decision(r,visual,better,hardware)
    r["limits"]="完整 LUT 时间用于决策。差值为相对拷贝基线的增量，含重叠访存；部分行结果只供参考。"
    return r


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file",type=Path)
    ap.add_argument("--log",type=Path)
    ap.add_argument("--hardware",action="store_true",help="explicitly identify camera measurements")
    ap.add_argument("--visual-33",choices=("pass","fail","pending"),default="pending")
    ap.add_argument("--better-65",action="store_true",help="65³ visibly better, independently reviewed")
    a=ap.parse_args()
    try:
        raw=a.file.read_bytes()
        r=parse_log(raw) if raw.startswith((b"B3 ",b"S=")) else parse(raw)
        if a.log:
            check(log_line(parse_log(a.log.read_bytes()))==log_line(r),"Cross-boot log mismatch")
        print(json.dumps(analyse(r,a.visual_33,a.better_65,a.hardware),ensure_ascii=False,indent=2))
    except (ValueError,OSError) as e:
        ap.error(str(e))


if __name__=="__main__":
    main()
