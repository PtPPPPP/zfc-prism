"""Host JPEG round-trips and independent fault injection. No camera evidence."""
from pathlib import Path
import struct
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]
N=640*424


@pytest.fixture(scope="module")
def reader():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/"tools"))
        import read_dma640_v2
    return read_dma640_v2


def jpeg(nv,q=2):
    return subprocess.run(["ffmpeg","-v","error","-f","rawvideo","-s","640x424",
        "-pix_fmt","yuvj422p","-i","pipe:0","-c:v","mjpeg","-q:v",str(q),
        "-threads","1","-f","mjpeg","pipe:1"],input=nv[:N]+nv[N::2]+nv[N+1::2],
        stdout=subprocess.PIPE,check=True).stdout


def record(reader,status=1,reg=560,src=110,dst=65,lut=1400):
    total=reg+src+dst+lut
    base=0xc2d80000
    y=base+40960
    clean=300 if status==1 else 80000
    words=[0x34364d44,2,128,status,0xcea00000,0xcea42400,y,y+N,0xc2c00000,base,base+20480,
           2300,reg,src,dst,lut,total,clean,2300+total+clean,424,15,0,11,2834560,0xb349b24a,
           200000,10240,80000,20000,6,1]
    h=0
    for x in words:
        h=((h*33)^x)&0xffffffff
    return struct.pack("<32I",*words,h)


@pytest.mark.parametrize("q",[2,5,10])
def test_clean(reader,q):
    b=record(reader)
    jpg=jpeg(reader.expected(),q)
    blob=b"header"+jpg+b"trailing data"
    streams,preview=reader.extract(blob)
    assert len(streams)==1 and preview==jpg
    result=reader.analyse(b,reader.log_bytes(b),blob)
    assert result["scan"]["matches"] and result["scan"]["marker_rows"]==52
    assert result["scan"]["edges_y8"]==list(range(80,640,80))


@pytest.mark.parametrize("plane",[0,N])
@pytest.mark.parametrize("offset",[0,64,16*640+128,19*640+256,212*640+576,N-64])
def test_zero_line(reader,plane,offset):
    nv=bytearray(reader.expected())
    i=plane+offset
    nv[i:i+64]=bytes(64)
    result=reader.scan(reader.decode(jpeg(nv)))
    assert not result["matches"]
    assert any(f["plane"]==("UV" if plane else "Y") and f["index"]==offset//64 and
               f["bad"]>=32 for f in result["first"])


@pytest.mark.parametrize("case",["swap","shift","marker","duplicate","missing"])
def test_geometry(reader,case):
    nv=bytearray(reader.expected())
    if case in ("missing","duplicate"):
        with pytest.raises(ValueError):
            reader.extract(b"none" if case=="missing" else jpeg(nv)*2)
        return
    if case=="swap":
        nv[N::2],nv[N+1::2]=nv[N+1::2],nv[N::2]
    elif case=="shift":
        nv[:N]=nv[1:N]+nv[:1]
    else:
        nv[16*640:17*640]=nv[:640]
    result=reader.scan(reader.decode(jpeg(nv)))
    assert not result["matches"]
    if case=="swap":
        assert result["chroma_order"]=="possible CrCb"
    if case=="marker":
        assert 16 in result["marker_errors"]


def test_log_safety(reader):
    b=record(reader)
    line=reader.log_bytes(b)
    for bad in (b[:-1],bytes(128),b+bytes(1)):
        with pytest.raises(ValueError):
            reader.read_records(bad)
        assert reader.read_records(bad,line)[0]==reader.parse(b)
    with pytest.raises(ValueError):
        reader.read_records(b,reader.log_bytes(record(reader,3)))
    assert reader.read_records(None,line)[0]==reader.parse(b)
    assert reader.read_records(b,b"S=01\r\n")[1]
    report=reader.analyse(record(reader,3),None,jpeg(bytes(2*N)))
    assert report["verdict"]=="bypass_no_DMA_conclusion" and "scan" not in report


@pytest.mark.parametrize("reg,src,lut,word",[(3000,120,1300,"抢占"),(560,560,1600,"原图"),
                                            (560,90,9200,"共享总线"),(560,90,1400,"菜单切片")])
def test_diagnosis(reader,reg,src,lut,word):
    b=record(reader,reg=reg,src=src,lut=lut)
    r=reader.analyse(b,reader.log_bytes(b))
    assert not r["warnings"] and word in "".join(r["probes"]["assessment"])
    assert r["probes"]["reg_ns_per_loop"]==reg/200
