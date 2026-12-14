"""Parse DM64 and scan 640x424 JPEG streams, including streams nested in a Nikon MPO."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess

N=640*424
STATUS={1:"published",2:"no_slot",3:"timeout",4:"bad_clock",5:"invalid",6:"unknown_source"}
FIELDS="magic version size status src uv dst chroma prep_us lut_us clean_us total_us rows limit table check".split()
EXPECTED=bytes([197])*N+bytes([40,64])*(N//2)


def parse(data):
    if len(data)!=64:
        raise ValueError("DM64 length")
    words=struct.unpack("<16I",data)
    r=dict(zip(FIELDS,words,strict=True))
    check=0
    for word in words[:-1]:
        check=((check*33)^word)&0xffffffff
    if words[:3]!=(0x34364d44,1,64) or words[-1]!=check:
        raise ValueError("DM64 header/checksum")
    st=r["status"]
    if (st not in STATUS or r["limit"]!=80000 or r["rows"]%8 or r["rows"]>424
            or r["total_us"]!=r["prep_us"]+r["lut_us"]+r["clean_us"]):
        raise ValueError("DM64 fields")
    if st==1 and (r["rows"]!=424 or not (0<r["total_us"]<r["limit"])
            or not min(r["prep_us"],r["lut_us"],r["clean_us"])
            or (r["src"],r["uv"])!=(0xcea00000,0xcea42400)
            or not r["dst"] or r["dst"]%64 or r["chroma"]!=r["dst"]+N):
        raise ValueError("inconsistent publication")
    if st==3 and r["total_us"]<r["limit"]:
        raise ValueError("inconsistent timeout")
    r["state"]=STATUS[st]
    r["er"]=f"{0x64000000+st:08X}"
    for name in ("src","uv","dst","chroma","table"):
        r[name]=hex(r[name])
    if st==1:
        r["lut_ns_px"]=round(r["lut_us"]*1000/N,3)
    r["sha256"]=sha256(data).hexdigest()
    return r


def dimensions(data,start):
    # Walk marker lengths, skipping APP/EXIF sections (which may contain JPEGs).
    i=start+2
    while i+8<len(data) and data[i]==255:
        code=data[i+1]
        if code==255:
            i+=1
            continue
        if code in (0xc0,0xc1,0xc2):
            h,w=struct.unpack_from(">HH",data,i+5)
            return w,h
        size=int.from_bytes(data[i+2:i+4],"big")
        if size<2 or code in (0xda,0xd9):
            break
        i+=size+2
    return None


def scan(frame):
    if len(frame)!=2*N:
        raise ValueError("expected one full 640x424 frame")
    got=bytearray(frame)
    got[N::2]=frame[N:N+N//2]
    got[N+1::2]=frame[N+N//2:]
    suspicious=[]
    worst=0
    for i in range(0,2*N,64):
        diff=[abs(a-b) for a,b in zip(got[i:i+64],EXPECTED[i:i+64])]
        worst=max(worst,max(diff))
        count=sum(x>48 for x in diff)
        if count>=32 or max(diff)>16:
            suspicious.append(dict(plane="Y" if i<N else "UV",row=(i%N)//640,
                                   x_byte=i%640,over48=count,peak=max(diff)))
    return dict(peak=worst,suspect_lines=len(suspicious),
                strong_lines=sum(d["over48"]>=32 for d in suspicious),first=suspicious[:24])


def inspect(data):
    pos=-1
    streams=[]
    while True:
        pos=data.find(b"\xff\xd8\xff",pos+1)
        if pos<0:
            break
        dims=dimensions(data,pos)
        if not dims:
            continue
        row=dict(offset=pos,width=dims[0],height=dims[1])
        streams.append(row)
        if dims!=(640,424):
            continue
        cmd=["ffmpeg","-v","error","-xerror","-threads","1","-f","mjpeg","-i","pipe:0",
             "-frames:v","1","-pix_fmt","yuvj422p","-f","rawvideo","pipe:1"]
        frame=subprocess.run(cmd,input=data[pos:],stdout=subprocess.PIPE,check=True).stdout
        row.update(scan(frame))
    return dict(sha256=sha256(data).hexdigest(),streams=streams)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("record",type=Path)
    cli.add_argument("jpeg",nargs="?",type=Path)
    args=cli.parse_args()
    record=parse(args.record.read_bytes())
    report=dict(record=record,verdict="log_only")
    if args.jpeg:
        report["jpeg"]=inspect(args.jpeg.read_bytes())
        previews=[r for r in report["jpeg"]["streams"] if "peak" in r]
        if record["status"]!=1:
            report["verdict"]="bypass_no_DMA_conclusion"
        elif len(previews)!=1:
            report["verdict"]="missing_or_ambiguous_preview"
        elif previews[0]["suspect_lines"]:
            report["verdict"]="unexpected_colour_or_stripes"
        else:
            report["verdict"]="preview_matches_check_main_image_manually"
    print(json.dumps(report,indent=2))
    return int(args.jpeg is not None and not report["verdict"].startswith("preview_matches"))


if __name__=="__main__":
    raise SystemExit(main())
