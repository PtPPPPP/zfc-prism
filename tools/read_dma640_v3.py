"""Inspect a v3 record pair and optionally a matching untouched camera JPEG."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct

from dma640_jpeg import extract
from dma640_stripes import W,H,N,parse,log_bytes


def read_records(binary=None,log=None):
    records=[]
    warnings=[]
    if binary is not None:
        try:
            records.append(("DM64",parse(binary)))
        except ValueError as exc:
            warnings.append(str(exc))
    if log is not None:
        try:
            if len(log)!=298 or not log.startswith(b"S=01\r\nD3 "):
                raise ValueError("WL.LOG prefix/size")
            b=struct.pack("<32I",*[int(x,16) for x in log[9:].split()])
            if log_bytes(b)!=log:
                raise ValueError("WL.LOG non-canonical")
            records.append(("WL.LOG",parse(b)))
        except (ValueError,struct.error) as exc:
            warnings.append(str(exc))
    if not records:
        raise ValueError("没有完整可校验的 v3 记录 "+str(warnings))
    if len(records)==2 and records[0][1]!=records[1][1]:
        raise ValueError("双日志不一致，先检查是否混入上一轮文件")
    if len(records)<2:
        warnings.append("仅一份日志有效，请核对屏显和本轮文件时间")
    return records[0][1],warnings


def diagnose(r):
    names=("LDRB","LDR","LDRD","LDMIA")
    bench=dict(zip(names,r["bench_us"]))
    ratios={k:round(bench["LDRB"]/t,4) if t else None for k,t in bench.items()}
    parts=dict(copy=r["copy_total_us"],lut=r["lut_total_us"],clean=r["clean_us"])
    duration=sum(parts.values())
    share={k:round(100*t/duration,3) if duration else None for k,t in parts.items()}
    # A timeout between copy and LUT can leave a complete extra stripe in scratch.
    rows=dict(copy=r["copied"],lut=r["rows"],clean=H if r["clean_us"] else 0)
    estimates={k:round(t*5568*3712/(W*rows[k])/1e6,6) if rows[k] and t and r["status"] in (1,3)
               else None for k,t in parts.items()}
    complete=all(v is not None for v in estimates.values())
    return dict(bench_us=bench,speedup_vs_ldrb=ratios,bench_budget_hit=bool(r["flags"]),
                stage_us=parts,stage_percent_excluding_bench=share,
                rows_done=f'{r["rows"]}/{H}',rows_copied=r["copied"],
                projected_L_stage_seconds=estimates,
                projected_L_total_seconds=round(duration*5568*3712/N/1e6,6) if complete else None,
                estimate_note="按各项完成行数线性外推，缺项不计总值。未含探针、编码与存卡。",
                status=r["state"],er=r["er"],elapsed_us=r["total_us"])


def compare(jpeg,out):
    from PIL import Image,ImageDraw
    streams,preview=extract(jpeg)
    with Image.open(BytesIO(jpeg)) as main, Image.open(BytesIO(preview)) as small:
        if main.size!=(5568,3712) or small.size!=(W,H):
            raise ValueError("expected L 5568x3712 and 640x424 preview")
        # Keep both streams in sensor orientation. Fit without cropping either edge.
        main=main.convert("RGB").resize((636,H),Image.Resampling.LANCZOS)
        small=small.convert("RGB")
    pair=Image.new("RGB",(2*W+12,H+36),"#181b21")
    pair.paste(main,(2,36))
    pair.paste(small,(W+12,36))
    draw=ImageDraw.Draw(pair)
    for x,label in ((12,"MAIN   5568 x 3712   /   fit"),(W+24,"EMBEDDED   640 x 424   /   1:1")):
        draw.text((x,11),label,fill="white")
    out.mkdir(parents=True,exist_ok=False)
    (out/"preview640.jpg").write_bytes(preview)
    main.save(out/"main.png")
    pair.save(out/"comparison.png")
    return dict(streams=streams,jpeg_sha256=sha256(jpeg).hexdigest(),
                preview_sha256=sha256(preview).hexdigest(),comparison=str(out/"comparison.png"))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bin",type=Path)
    ap.add_argument("--log",type=Path)
    ap.add_argument("--jpeg",type=Path)
    ap.add_argument("--out",type=Path,default=Path("dma640-v3-check"))
    args=ap.parse_args()
    r,warnings=read_records(args.bin.read_bytes() if args.bin else None,
                            args.log.read_bytes() if args.log else None)
    result=dict(**diagnose(r),record=r,warnings=warnings)
    if args.jpeg:
        result["images"]=compare(args.jpeg.read_bytes(),args.out)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
