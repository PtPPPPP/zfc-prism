"""DM64 v3. All intervals are microseconds, relative to one clock origin."""
import struct

W,H=640,424
N=W*H
P=W*4
FIELDS=("magic version size status src_y src_uv dst_y dst_uv lut_buf tmp "
        "ldrb ldr ldrd ldm probe_us copy_total_us lut_total_us clean_us total_us "
        "rows completed flags copied stripe bench_rows limit sub_limit tag step width height check").split()
STATUS={1:"published",2:"no_slot",3:"timeout",4:"bad_clock",5:"invalid",6:"unknown_source"}


def log_bytes(data):
    return b"S=01\r\nD3"+b"".join(b" %08X"%v for v in struct.unpack("<32I",data))+b"\r\n"


def parse(data):
    if len(data)!=128:
        raise ValueError("DM64 v3 record length")
    words=struct.unpack("<32I",data)
    h=0
    for x in words[:-1]:
        h=((h*33)^x)&0xffffffff
    r=dict(zip(FIELDS,words))
    if (words[:3]!=(0x34364d44,3,128) or h!=words[-1] or
            words[23:27]!=(4,2,80000,6000) or words[28:31]!=(32,W,H)):
        raise ValueError("DM64 v3 header, limits or checksum")
    st=r["status"]
    rows,copied=r["rows"],r["copied"]
    if (st not in STATUS or not 0<=rows<=copied<=H or copied-rows>4 or rows%4 or copied%4
            or r["completed"] not in (0,1,3,7,15) or r["flags"]!=int(r["probe_us"]>=6000)
            or r["tag"]>7 or bool(r["clean_us"]) and rows!=H):
        raise ValueError("inconsistent record")
    bench=words[10:14]
    if (sum(words[14:18])!=r["total_us"] or sum(bench)!=r["probe_us"] or
            sum(1<<i for i,t in enumerate(bench) if t)!=r["completed"] or
            any(t and sum(bench[:i])>=6000 for i,t in enumerate(bench))):
        raise ValueError("inconsistent durations")
    if (st==3)!=(r["total_us"]>=80000):
        raise ValueError("inconsistent deadline")
    if st in (1,3):
        if (words[4:6]!=(0xcea00000,0xcea42400) or r["dst_uv"]!=r["dst_y"]+N
                or not all(a and a%64==0 for a in words[6:10])
                or not (r["lut_buf"]+1099012<=r["tmp"] and r["tmp"]+2*P==r["dst_y"])
                or r["dst_uv"]+N>2**32 or r["tmp"]<0xcea00000+2*N and r["dst_uv"]+N>0xcea00000
                or r["completed"]!=15 and not r["flags"]
                or bool(copied)!=bool(r["copy_total_us"]) or bool(rows)!=bool(r["lut_total_us"])
                or (st==1 and (rows!=H or r["tag"]!=7 or not r["clean_us"]))):
            raise ValueError("inconsistent render")
    r.update(er=f"{0x64030000+st:08X}",state=STATUS[st],bench_us=list(bench),rows_done=rows)
    return r
