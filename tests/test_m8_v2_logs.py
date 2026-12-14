"""Host-only rejection tests. Recompute checksums to exercise semantic checks."""
import struct
from pathlib import Path
import pytest


@pytest.fixture(scope='module')
def reader():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(Path(__file__).resolve().parents[1]/'tools'))
        import read_m8
    return read_m8


def snapshot(m,version=2,change=None):
    size=m.SIZE if version==2 else m.V1_SIZE
    v=[0]*(size//4)
    v[:7]=[0x3256384d if version==2 else 0x3156384d,version,size,2,0,0,20]
    base=0xf1cd6800
    y=0xf6bae800
    n=4224*2784
    v[8:40]=[1,1,2,2,1,1,2,base,36,696,1392,696,2784,3500,10,30000,
             1,1,1,8352,20,20,3510,0,0,1,0x1021640b,0xc2babc08,1,1000,0,1]
    if version==2:
        v[93184//4:104320//4]=[1,2,1,1]*696
    else:
        v[8]=8
        v[36:38]=[0,0]
    blocks=[]
    for i in range(2):
        r=[1+i,0x42181801,1,4176,2784,4224,4224,y,y+m.GAP,m.GAP,m.GAP+n,2*n,
           10000,10000,0,2,3,2,1,3,2,0,1,30000,20,5000+i*40000,0]
        row=r+[m.checksum(r)]
        v[64+28*i:92+28*i]=row
        if version==1:
            if not i: blocks.extend(row)
            continue
        dst=y if i else base
        d=[i+1,1,dst,dst+m.GAP,1-i,4,4,4,4,4,1490,0,1500,0,5010,0,5,0xc2babc08,1,1,0,1000,1,0,0,1,1]
        if change: change(i,v,d)
        detail=d+[m.checksum(d)]
        v[22784+i*28:22812+i*28]=detail
        blocks.extend(row+detail)
    v[7]=m.checksum(v[:7])^m.checksum(v[8:])
    values=v[3:40]+blocks
    if version==2:
        chars=b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
        log=b'S=01\r\nM82 '+bytes(chars[(x>>s)&63] for x in values for s in range(30,-1,-6))
    else:
        log=b'S=01\r\nM8'+b''.join(b' %08X'%x for x in values)
    return struct.pack(f'<{len(v)}I',*v),log+b'\r\n'


def test_two_m_and_version_isolation(reader):
    raw,log=snapshot(reader)
    v1,old=snapshot(reader,1)
    assert len(log)==906
    r=reader.parse(raw,log)
    assert r['job']['codec_status']==0 and r['job']['codec_valid']==1
    assert reader.text_only(log)['rows']==r['rows']
    assert r['rows'][1]['detail']['pointer_check']=='原指针'
    assert r['stripes']['lut_us']['quarters']==[348]*4
    prior=reader.parse(v1,old)
    assert prior['job']['status']==8 and prior['projection'] is None
    for d,l in [(raw,old),(v1,log),(raw,log[:-3]+b'?\r\n'),(raw,log[:10]+b'Z'+log[11:])]:
        with pytest.raises(ValueError):
            reader.parse(d,l)


@pytest.mark.parametrize('bad',['unobserved','inverted','empty','missing','other_msg',
                                'second_y','second_uv','second_replaced','stripes','unmatched'])
def test_false_success_rejected(reader,bad):
    def change(i,v,d):
        if not i:
            if bad=='unobserved': v[36]=d[19]=0
            if bad=='inverted': v[31]=d[20]=1
            if bad=='empty': v[37]=d[21]=0
            if bad=='missing': v[25]=d[18]=0
            if bad=='other_msg': d[17]+=4
            if bad=='stripes': v[93184//4]=0
            if bad=='unmatched': d[26]=0
        elif bad=='second_y': d[2]+=64
        elif bad=='second_uv': d[3]+=64
        elif bad=='second_replaced': d[4]=1
    with pytest.raises(ValueError):
        reader.parse(*snapshot(reader,change=change))
