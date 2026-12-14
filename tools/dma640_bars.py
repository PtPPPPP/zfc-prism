"""Independent NV16 reference and DM64 v2 wire decoder. Python 3 standard library."""
import struct

W,H=640,424
N=W*H
P=W*16
COLORS=((206,90,144),(81,192,114),(178,88,70),(94,112,213),
        (190,153,169),(85,134,83),(195,160,98),(97,172,185))
FIELDS=("magic version size status src_y src_uv dst_y dst_uv lut_buf photo tmp "
        "fill_us reg_cal_us read_src_us read_dst_us lut16_us probe_us clean_us total_us "
        "rows completed flags src_sum dst_sum signature iterations pixels limit sub_limit tag pattern check").split()
STATUS={1:"published",2:"no_slot",3:"timeout",4:"bad_clock",5:"invalid",6:"unknown_source"}


def expected():
    line_y=b"".join(bytes([y])*80 for y,u,v in COLORS)
    line_c=b"".join(bytes([u,v])*40 for y,u,v in COLORS)
    y=bytearray()
    uv=bytearray()
    for i in range(H):
        if i%32 in range(16,20):
            y.extend((bytes([64])*80+bytes([236])*80)*4)
            uv.extend(bytes([128])*640)
        else:
            y.extend(line_y)
            uv.extend(line_c)
    return bytes(y+uv)


def log_bytes(data):
    return b"S=01\r\nD2"+b"".join(b" %08X"%v for v in struct.unpack("<32I",data))+b"\r\n"


def parse(data):
    if len(data)!=128:
        raise ValueError("DM64 v2 record length")
    words=struct.unpack("<32I",data)
    h=0
    for x in words[:-1]:
        h=((h*33)^x)&0xffffffff
    r=dict(zip(FIELDS,words))
    if words[:3]!=(0x34364d44,2,128) or h!=words[-1] or words[25:29]!=(200000,P,80000,20000) or r["pattern"]!=1:
        raise ValueError("DM64 v2 header, limits or checksum")
    st=r["status"]
    if st not in STATUS or r["rows"]>424 or r["rows"]%8 or r["completed"] not in (0,1,3,7,15) or r["flags"]&~3:
        raise ValueError("inconsistent record")
    if r["fill_us"]+r["probe_us"]+r["clean_us"]!=r["total_us"] or sum(words[12:16])!=r["probe_us"]:
        raise ValueError("inconsistent durations")
    if (st==3)!=(r["total_us"]>=80000):
        raise ValueError("inconsistent deadline")
    if st==1:
        if (r["rows"]!=424 or r["tag"]!=6 or not r["clean_us"] or not r["fill_us"]
                or words[4:6]!=(0xcea00000,0xcea42400) or r["dst_uv"]!=r["dst_y"]+N
                or not all(a and a%64==0 for a in words[6:11])
                or not (r["lut_buf"]+1099012<=r["photo"] and r["photo"]+2*P==r["tmp"]
                        and r["tmp"]+2*P==r["dst_y"])
                or (r["completed"]!=15 and not r["flags"])
                or bool(r["flags"]&1)!=(r["probe_us"]>=20000)):
            raise ValueError("inconsistent publication")
        for i,t in enumerate(words[12:16]):
            if r["completed"]&(1<<i) and t==0:
                raise ValueError("missing probe")
    r["er"]=f"{0x64020000+st:08X}"
    r["state"]=STATUS[st]
    return r
