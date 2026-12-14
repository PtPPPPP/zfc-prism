"""Analyse DMA640 v2 evidence. Python 3, FFmpeg. No camera or card writes."""
import argparse
from dma640_jpeg import dimensions, extract
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
from dma640_bars import W,H,N,P,COLORS,expected,parse,log_bytes

ADDRESS=("src_y","src_uv","dst_y","dst_uv","lut_buf","photo","tmp")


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
            if len(log)!=298 or not log.startswith(b"S=01\r\nD2 "):
                raise ValueError("WL.LOG prefix/size")
            b=struct.pack("<32I",*[int(x,16) for x in log[9:].split()])
            if log_bytes(b)!=log:
                raise ValueError("WL.LOG non-canonical")
            records.append(("WL.LOG",parse(b)))
        except (ValueError,struct.error) as exc:
            warnings.append(str(exc))
    if not records:
        raise ValueError("没有完整可校验的 v2 记录 "+str(warnings))
    if len(records)==2 and records[0][1]!=records[1][1]:
        raise ValueError("双日志不一致，先检查是否混入上一轮文件")
    if len(records)<2:
        warnings.append("仅一份日志有效，请核对屏显和本轮文件时间")
    return records[0][1],warnings


def diagnose(r):
    done=r["completed"]
    fields={k:f"0x{r[k]:08X}" for k in ADDRESS}
    regions={k:("未设置" if not r[k] else
                "JP4/DSC_7910 源区" if 0xcea00000<=r[k]<0xcea00000+2*N else
                "落入 QEMU 池 0 参考范围" if 0xc2b21010<=r[k]<0xc3b21010 else
                "其他区域") for k in ADDRESS}
    ns=r["reg_cal_us"]*1000/r["iterations"] if done&1 else None
    ratio=r["read_src_us"]/r["read_dst_us"] if done&6==6 else None
    lut=r["lut16_us"]*1000/P if done&8 else None
    result=dict(addresses=fields,regions=regions,reg_ns_per_loop=ns,
                reg_vs_2_81=ns/2.81 if ns else None,src_over_dst=ratio,
                lut16_ns_px=lut,fill_plus_clean_us=r["fill_us"]+r["clean_us"] if r["clean_us"] else None)
    errors=[]
    if done&4 and r["dst_sum"]!=2834560:
        errors.append("目标区读取校验不符")
    if done&8 and r["signature"]!=0xb349b24a:
        errors.append("独立 LUT 输出抽样错误")
    result["probe_errors"]=errors
    notes=[]
    if r["flags"]&1:
        notes.append("探针总预算已到，缺失项不参与推断。")
    if r["flags"]&2:
        notes.append("独立 LUT 校验未通过，检查试验区边界。")
    if ns is not None and ns>=4*2.81:
        notes.append("优先查抢占或频率变化。分段重复寄存器标定，比较尖峰与持续变慢。")
    if ratio is not None and ratio>=3 and not errors:
        notes.append("原图读取明显慢，优先查源区映射和冷缓存差异。对调读取次序、复读同一区域，再测分块搬运。")
    if lut is not None and not errors:
        if lut>=600:
            notes.append("私有 LUT 路径也慢。若标定正常，优先检查 LUT 所在内存的映射及共享总线竞争，比较预热前后。")
        elif 100<=lut<=200:
            notes.append("私有 LUT 接近菜单切片基线。若源区未显著变慢，优先检查偶发抢占、真实图像局部性和长帧负载。")
        else:
            notes.append("私有 LUT 位于非典型区间。复测同一切片并分块记录，不单独归因。")
    if not notes:
        notes.append("证据不足，待有效探针数据。")
    result["assessment"]=notes
    result["limits"]="单次墙钟对照无法确认内存属性、区分抢占与降频，或唯一归因于 L2 / DDR。"
    return result


def decode(jpg):
    frame=subprocess.run(["ffmpeg","-v","error","-xerror","-threads","1","-f","mjpeg",
            "-i","pipe:0","-frames:v","1","-pix_fmt","yuvj422p","-f","rawvideo","pipe:1"],
            input=jpg,stdout=subprocess.PIPE,check=True).stdout
    if len(frame)!=2*N:
        raise ValueError("decoded frame size")
    got=bytearray(frame)
    got[N::2]=frame[N:N+N//2]
    got[N+1::2]=frame[N+N//2:]
    return bytes(got)


def scan(nv,detail_limit=40):
    if len(nv)!=2*N:
        raise ValueError("NV16 size")
    ref=expected()
    # Seven inter-bar Y edges plus complete marker-row classification.
    edges=[v for v in range(1,W) if abs(nv[8*W+v]-nv[8*W+v-1])>48]
    expected_edges=list(range(80,640,80))
    marker=[]
    wrong_edges=[]
    for y in range(H):
        line=nv[y*W:(y+1)*W]
        score=sum(sum(line[k:k+80])-sum(line[k+80:k+160]) for k in range(0,W,160))
        if score<0:
            marker.append(y)
        if any(abs(line[x]-line[x-1])<48 for x in expected_edges):
            wrong_edges.append(y)
    wanted=[y for y in range(H) if 16<=y%32<20]
    def avg(i):
        return round(sum(nv[i:i+32])/32,1)
    colors=[(avg(8*W+x),round(sum(nv[N+8*W+x:N+8*W+x+32:2])/16,1),
             round(sum(nv[N+8*W+x+1:N+8*W+x+32:2])/16,1)) for x in range(24,640,80)]
    color_error=max(abs(a-b) for u,v in zip(COLORS,colors) for a,b in zip(u,v))
    swapped_error=max(abs(a-b) for (y,u,v),seen in zip(COLORS,colors)
                      for a,b in zip((y,v,u),seen))
    order="CbCr" if color_error<=16 else "possible CrCb" if swapped_error<=16 else "unknown"
    errors=[]
    for i in range(0,2*N,64):
        got=nv[i:i+64]
        delta=[abs(a-b) for a,b in zip(got,ref[i:i+64])]
        bad=sum(x>=32 for x in delta)
        if bad>=24 or max(delta)>48:
            errors.append(dict(plane="Y" if i<N else "UV",row=(i%N)//W,x_byte=i%W,
                               index=(i%N)//64,peak=max(delta),bad=bad,
                               near_zero=sum(x<=20 for x in got)))
    return dict(edges_y8=edges[:32],edge_rows_bad=wrong_edges[:32],
                marker_errors=sorted(set(marker)^set(wanted))[:32],marker_rows=len(marker),
                colors_y8=colors,max_color_error=color_error,suspect_lines=len(errors),
                first=errors[:detail_limit],chroma_order=order,matches=not errors and marker==wanted and edges==expected_edges
                and not wrong_edges and color_error<=16)


def analyse(binary=None,log=None,jpeg=None):
    r,warnings=read_records(binary,log)
    result=dict(record=r,warnings=warnings,probes=diagnose(r),verdict="log_only")
    if r["status"]!=1:
        result["verdict"]="bypass_no_DMA_conclusion"
    if jpeg is not None:
        streams,preview=extract(jpeg)
        frame=decode(preview)
        result.update(streams=streams,jpeg_sha256=sha256(jpeg).hexdigest(),
                      preview_sha256=sha256(preview).hexdigest())
        if r["status"]==1:
            result["scan"]=scan(frame)
            result["verdict"]=("pattern_matches_check_main_manually" if result["scan"]["matches"]
                               else "review_geometry_colour_or_lines")
    return result


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bin",type=Path)
    cli.add_argument("--log",type=Path)
    cli.add_argument("--jpeg",type=Path)
    cli.add_argument("--preview",type=Path,help="save the embedded JPEG to a new local file")
    args=cli.parse_args()
    binary,log,jpg=(p.read_bytes() if p else None for p in (args.bin,args.log,args.jpeg))
    r=analyse(binary,log,jpg)
    if args.preview and jpg:
        with args.preview.open("xb") as f:
            f.write(extract(jpg)[1])
    print(json.dumps(r,indent=2,ensure_ascii=False))
    return int(bool(r["warnings"] or r["probes"]["probe_errors"] or
                    (jpg and r["verdict"]!="pattern_matches_check_main_manually")))


if __name__=="__main__":
    raise SystemExit(main())
