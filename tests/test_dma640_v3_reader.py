"""Synthetic DM64 v3 fixtures, including exact clock boundaries."""
from io import BytesIO
from pathlib import Path
import struct

import pytest


@pytest.fixture(scope="module")
def reader():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
        import read_dma640_v3
    return read_dma640_v3


def record(changes=None):
    a=0xc2e50000
    words=[0x34364d44,3,128,1,0xcea00000,0xcea42400,a,a+640*424,
           0xc2d30000,a-5120,1200,360,200,100,1860,16000,
           37000,154,55014,424,15,0,424,4,2,80000,6000,7,32,640,424]
    for i,x in (changes or {}).items():
        words[i]=x
    h=0
    for x in words:
        h=(h*33^x)&0xffffffff
    return struct.pack("<32I",*words,h)


def test_pair(reader):
    b=record()
    log=reader.log_bytes(b)
    r,w=reader.read_records(b,log)
    assert not w and reader.read_records(None,log)[0]==r
    result=reader.diagnose(r)
    assert result["speedup_vs_ldrb"]["LDMIA"]==12
    assert result["projected_L_total_seconds"]==round(53154*5568*3712/(640*424)/1e6,6)
    assert sum(result["stage_percent_excluding_bench"].values())==pytest.approx(100,abs=.002)
    assert reader.read_records(b[:-1],log)[1]
    with pytest.raises(ValueError):
        reader.read_records(b,reader.log_bytes(record({10:1201,11:359})))


def test_subbudget(reader):
    r=reader.parse(record({10:6000,11:0,12:0,13:0,14:6000,18:59154,20:1,21:1}))
    assert reader.diagnose(r)["speedup_vs_ldrb"]["LDMIA"] is None
    assert r["state"]=="published"


def test_partial(reader):
    r=reader.parse(record({3:3,15:60000,16:18140,17:0,18:80000,19:40,22:44,27:5}))
    d=reader.diagnose(r)
    assert d["projected_L_total_seconds"] is None
    assert d["projected_L_stage_seconds"]["copy"]==round(.06*5568*3712/(44*640),6)
    assert d["projected_L_stage_seconds"]["lut"]==round(.01814*5568*3712/(40*640),6)


@pytest.mark.parametrize("change",[{1:2},{3:3},{4:0},{6:5},{8:8},{10:0},{15:1},{19:420},
                                  {20:3},{21:1},{22:419},{23:8},{27:5},{28:16},{29:800}])
def test_invalid(reader,change):
    with pytest.raises(ValueError):
        reader.parse(record(change))


def test_jpeg(reader,tmp_path):
    from PIL import Image
    def jpg(size,color):
        b=BytesIO()
        Image.new("RGB",size,color).save(b,format="JPEG")
        return b.getvalue()
    main=jpg((5568,3712),"navy")
    preview=jpg((640,424),"orange")
    # Insert a nested preview inside APP2.
    nested=main[:2]+b"\xff\xe2"+struct.pack(">H",len(preview)+2)+preview+main[2:]
    out=tmp_path/"pair"
    reader.compare(nested,out)
    assert (out/"preview640.jpg").read_bytes()==preview
    with Image.open(out/"comparison.png") as pair:
        assert pair.getpixel((10,80))[2]>110 and pair.getpixel((680,80))[0]>230
    with pytest.raises(ValueError):
        reader.compare(nested+preview,out)
    with pytest.raises(ValueError):
        reader.compare(main,out)
