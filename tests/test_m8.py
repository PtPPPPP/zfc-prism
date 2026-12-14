"""Stock C1.81 sender to synchronous dispatcher, real retry and fixed lists.
Only system services, event timing and actual image DMA are synthetic."""
import random
import struct
import sys
from pathlib import Path

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R4, UC_ARM_REG_LR, UC_ARM_REG_PC)
from test_photo_observer import BASE, CLOCK, DESC, LOAD, check_static, UnicornHarness, stock
from zfc_prism.assembly import assemble,constant,invoke
from zfc_prism.loader.m8 import SITES
from zfc_prism.wlcp import relocate,unpack_wlcp,LINK_BASE

ROOT=Path(__file__).resolve().parents[1]
DIGEST="61e802bac8a841d4635d91d072879b45b0aaffa1834fbc0a1a31c5314d4c2698"
A=0xc1da4960
MUTEX=0xc1eb5600
META=0xc2b6d470
SRC,DST=0xf6bae800,0xef56a800
GAP=20668416
W,H,S=4176,2784,4224
SPAN=GAP+S*H


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/'tools'))
        from build_m8 import build
    blob,plan,feature=build()
    check_static(stock,feature,len(blob),DIGEST,SITES,
                 entry_names={'m8_enqueue','m8_job','m8_config','m8_event','m8_page'})
    return unpack_wlcp(blob),{k:v+LOAD-LINK_BASE for k,v in plan.features['m8'].items()}


def words(*v):
    return struct.pack(f'<{len(v)}I',*v)


def tight(plane):
    return b''.join(plane[i:i+W] for i in range(0,len(plane),S))


def reference(e,m,raw):
    # One direct nv65_pairs call with the two tight full-frame planes.
    src=0x40000000
    dst=0x44000000
    wrapper=0x38000000
    n=W*H
    e.write(src,raw)
    e.map_region(dst,2*n)
    e.write(wrapper,assemble(f"""
        push {{r4,lr}}; sub sp,#8;
        {constant('r4',dst+n)} str r4,[sp];
        {constant('r4',n//2)} str r4,[sp,#4];
        {invoke(m['nv65_pairs'])}
        add sp,#8; pop {{r4,pc}};
    """,wrapper))
    e.call_thumb(wrapper,(m['lut'],src,src+n,dst),max_insns=0)
    return e.read(dst,2*n)


def exercise(stock,artifact,case):
    patch,m=artifact
    e=UnicornHarness()
    e.write(BASE,stock)
    e.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    for edit in patch.edits:
        e.write(edit.address,relocate(edit.replacement,edit.relocs,LOAD-LINK_BASE))
    e.write(A,bytes(0x5ee0))
    e.write(0xc18102c8,words(0,0))
    e.write(MUTEX,words(0x10000e4))
    e.write(0xc265d2e4,b'\x02')
    e.write(0xc1f8ae2c,words(0,0,0))
    e.write(0xc18ecfe4,words(0,0))
    free=1 if case=='low' else 2
    for i,base in enumerate((DST,SRC)):
        p=A+i*0x2f70
        e.write(p,words(base,0x7644000,0x276c000,7,104))
        e.write(p+28,words(free))
        e.write(p+44,words(3,META))
    for i in range(3):
        p=META+i*28
        e.write(p,words(DST+i*0x276c000,0x276c000,META+84+104*i,104,0,0,p))
    for root,indices in ((A+20,list(reversed(range(free)))),(A+32,list(range(free,3)))):
        ring=[root]+[META+28*i+16 for i in indices]
        for i,p in enumerate(ring):
            e.write(p,words(ring[(i+1)%len(ring)],ring[i-1]))
    ctx,table,quality,result=[0x31000000+4096*i for i in range(4)]
    e.write(0xc1809064,words(0,ctx,table)+bytes(24))
    e.write(0xc1801cd4,bytes(4))
    e.write(ctx,words(0,result)+bytes(24))
    e.write(result,bytes(160))
    e.write(table,words(0,0,quality|1))
    e.write(quality,bytes(4))
    e.map_region(0x24072000,4096)
    desc=struct.pack('<BxHH6x4I',1,W,H,S,S,SRC,SRC+GAP)
    if case=='geometry':
        desc=desc[:12]+words(W)+desc[16:]
    e.write(DESC,desc+bytes(224-len(desc)))
    full=case in ('success','retry','lost','late','error','busy_return','empty_jpeg','late_loss','second_slot')
    if full or case in ('timeout','bench'):
        e.map_region(SRC,SPAN)
        e.map_region(DST,SPAN)
    if case=='success':
        rng=random.Random(1985)
        y,uv=rng.randbytes(S*H),rng.randbytes(S*H)
        e.write(SRC,y)
        e.write(SRC+GAP,uv)
        e.write(DST,b'\x9d'*SPAN)
        expected=reference(e,m,tight(y)+tight(uv))
    t=2**32-5000
    tasks=[]
    held=False
    frees=0
    def hook(cpu,pc,size,unused):
        nonlocal held,t,frees
        a,b,c,d=[cpu.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        ret=1
        if pc==CLOCK:
            tag=cpu.reg_read(UC_ARM_REG_R4)
            t+={8:100,9:500,10:3100,11:640,12:20}.get(tag,4)
            if (case,tag) in [('late',13),('timeout',10),('queue',0)]:
                t+=3500000
            if case=='bench' and tag==8:
                t+=2000
            e.write(a,struct.pack('<Q',t))
        elif pc==0x101988fa and a==MUTEX:
            assert not held
            held=not (case=='lock' or (case=='busy_return' and b==1))
            ret=int(held)
        elif pc==0x101988de and a==MUTEX:
            assert held
            held=False
            ret=0
        elif pc in (0x101a2216,0x101a2254):
            assert held and a==A
            if pc==0x101a2254:
                assert b==META
                frees+=1
            return
        elif pc==0x1011ab22:
            assert a==0xc1d80308
            cpu.reg_write(UC_ARM_REG_R0,b)
            cpu.reg_write(UC_ARM_REG_PC,0x10216315)
            return
        elif pc==quality:
            ret=int(case not in ('retry','late_loss') or len(tasks)!=1)
        elif pc==0x1011ab98:
            if b==16:
                assert d==5000
            else:
                assert b==5 and d==1000
                if case=='lost' or (case=='late_loss' and len(tasks)==2):
                    ret=0
                else:
                    e.write(c,words(1))
                    failed=case=='error' or (case=='retry' and len(tasks)==1)
                    e.write(result+0x90,words(0 if case=='empty_jpeg' else 1000+len(tasks)))
                    e.write(result+0x98,words(0x20 if failed else 0x60001))
                    cpu.reg_write(UC_ARM_REG_R0,0x41051401)
                    cpu.reg_write(UC_ARM_REG_R1,result)
                    cpu.reg_write(UC_ARM_REG_PC,0x102161b3)
                    return
        cpu.reg_write(UC_ARM_REG_R0,ret)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for pc in (CLOCK,0x101988fa,0x101988de,0x101a2216,0x101a2254,0x1011ab22,quality,
               0x1011ab98,0x1011ab80,0x1011ab88,0x1019F13A,0x1019F238,0x1019F1AA):
        e._uc.hook_add(UC_HOOK_CODE,hook,begin=pc,end=pc)
    def write(cpu,access,addr,size,val,user):
        if val&1:
            assert not held
            tasks.append(struct.unpack('<II',e.read(0x24072430,8)))
    def forbidden(*args):
        raise AssertionError('source or reference modified')
    e._uc.hook_add(UC_HOOK_MEM_WRITE,write,begin=0x24072004,end=0x24072007)
    e._uc.hook_add(UC_HOOK_MEM_WRITE,forbidden,begin=SRC,end=SRC+SPAN-1)
    e._uc.hook_add(UC_HOOK_MEM_WRITE,forbidden,begin=DESC,end=DESC+27)
    e.call_thumb(0x10216430,(DESC,0xffffffff),max_insns=0)
    audit=struct.unpack('<32I',e.read(m['slot']+1812,128))
    print(case,audit,tasks,flush=True)
    assert not held and e.read(DESC,28)==desc
    assert int.from_bytes(e.read(A+28,4),'little')==free-int(case in ('lost','late_loss','busy_return'))
    redirected=full and case!='late'
    dest=DST if redirected else SRC
    assert tasks==[(dest,dest+GAP)]*(2 if case in ('retry','late_loss') else 1)
    assert audit[0]==dict(low=2,lock=3,queue=4,bench=5,timeout=6,late=6,geometry=11,lost=9,
                          error=8,empty_jpeg=8,late_loss=9).get(case,1)
    assert audit[2]==(4 if case in ('lost','late_loss') else 3 if case=='busy_return' else
                      0 if case in ('low','geometry','lock','queue') else 2)
    assert frees==int(audit[2]==2)
    if frees:
        assert audit[3:7]==(2,1,1,2)
    if case in ('lost','late_loss'):
        assert audit[28]==0 and audit[16]==audit[17]+1
    if case in ('success','retry','error','empty_jpeg','second_slot'):
        assert audit[28]==1 and audit[23]==int(case=='error')
        assert bool(audit[29])==(case!='empty_jpeg')
        detail=struct.unpack('<28I',e.read(m['wire']+91136,112))
        assert detail[23]==int(case in ('retry','error','empty_jpeg'))
    if case in ('error','second_slot'):
        second=SRC if case=='error' else SRC+0x276c000
        if second!=SRC:
            e.map_region(second,SPAN)
            e._uc.hook_add(UC_HOOK_MEM_WRITE,forbidden,begin=second,end=second+SPAN-1)
        e.write(DESC,desc[:20]+words(second,second+GAP)+bytes(196))
        e._uc.hook_add(UC_HOOK_MEM_WRITE,forbidden,begin=DST,end=DST+SPAN-1)
        e.call_thumb(0x10216430,(DESC,0xffffffff),max_insns=0)
        assert tasks[-1]==(second,second+GAP) and frees==1 and e.read(A+28,4)==words(2)
        detail=struct.unpack('<28I',e.read(m['wire']+91136+112,112))
        assert detail[:5]==(2,1,second,second+GAP,0)
        assert audit==struct.unpack('<32I',e.read(m['slot']+1812,128))
    if case=='busy_return':
        case='unlocked'
        e.call_thumb(0x10216430,(DESC,0xffffffff),max_insns=0)
        assert frees==1 and e.read(A+28,4)==words(2) and tasks[-1]==(SRC,SRC+GAP)
        assert e.read(m['slot']+1812+8,4)==words(2)
    if case=='success':
        assert audit[12]==H and audit[16:18]==(1,1)
        assert e.read(SRC,S*H)==y and e.read(SRC+GAP,S*H)==uv
        assert e.read(DST+S*H,GAP-S*H)==b'\x9d'*(GAP-S*H)
        out=b''
        for base in (DST,DST+GAP):
            data=e.read(base,S*H)
            assert all(data[i+W:i+S]==b'\x9d'*(S-W) for i in range(0,H*S,S))
            out+=tight(data)
        assert out==expected
        e.call_thumb(0x10216430,(DESC,0xffffffff),max_insns=0)
        assert tasks[-1]==(SRC,SRC+GAP) and frees==1


@pytest.mark.parametrize('case','low geometry queue lock bench timeout late success retry lost busy_return error empty_jpeg late_loss second_slot'.split())
def test_native(stock,artifact,case):
    exercise(stock,artifact,case)


@pytest.mark.parametrize('fault',['none','stale','short','prefix','empty','busy'])
def test_cleaned_export(stock,artifact,fault):
    """Only MVA lines actually visited by stock DCCMVAC become visible to our virtual writer."""
    from zfc_prism.loader.card_loader import ZfcLoaderConfig
    from zfc_prism.loader.m8 import SIZE
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/'tools'))
        from read_m8 import checksum,parse,text_only
    patch,m=artifact
    e=UnicornHarness()
    e.write(BASE,stock)
    e.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    cfg=ZfcLoaderConfig()
    e.write(cfg.sd_mount_flag,b'\1')
    count=0 if fault=='empty' else 16
    e.write(m['slot'],words(int(fault=='busy'),count,2 if count else 0))
    for i in range(count):
        w,h=(5568,3712) if i==1 else (640,424)
        n=w*h
        vals=[i+1,0x42181801,1,w,h,w,w,SRC,SRC+n,n,n*2,n*2,10,8,0,2,3,2,1,3,1,1,1,100,20,i+1,0]
        e.write(m['slot']+20+i*112,words(*vals,checksum(vals)))
        detail=[4 if i==1 else 0,1,SRC,SRC+n,0,4,4,4,4,4,0,0,0,0,0,0,0,0,1,1,0,4000,1,0,0,1,0]
        e.write(m['wire']+91136+i*112,words(*detail,checksum(detail)))
    e.write(m['wire']+2048,random.Random(4).randbytes(91136-2048))
    files={}
    shadow={}
    addresses=[]
    def io(cpu,pc,size,user):
        a,b,c,d=[cpu.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        ret=0
        if pc==0x1002c1f4:
            assert a%64==0
            shadow[a]=e.read(a,64)
            addresses.append(a)
            cpu.reg_write(UC_ARM_REG_PC,pc+4)
            return
        if pc==0x1002c21c:
            cpu.reg_write(UC_ARM_REG_PC,pc+4)
            return
        if pc==cfg.fs_set_path:
            assert e.read(b,16).split(b'\0')[0] in (b'A:\\ZFC\\M8.BIN',b'A:\\ZFC\\WL.LOG')
        elif pc==cfg.fs_open:
            e.write(a+8,words(7 if b==0x301 else 8 if b==2 else 9))
            ret=cfg.fs_success
        elif pc==cfg.fd_write:
            assert b==m['wire' if a==7 else 'text']
            assert addresses==list(range(b,b+(SIZE if a==7 else 1024),64))
            addresses.clear()
            files[a]=b''.join(shadow[k] for k in range(b,b+c,64))[:c]
            assert files[a]==e.read(b,c)
            e.write(d,words(c-int(fault=='short' and a==7)))
        elif pc==cfg.fs_read:
            if e.read(a+8,4)==words(9):
                data=files[7]
                if fault=='stale': data=data[:2048]+bytes(64)+data[2112:]
            else:
                data=b'S=00\r\n' if fault=='prefix' else b'S=01\r\n'
            e.write(b,data)
            e.write(d,words(len(data)))
            ret=cfg.fs_success
        else:
            assert pc==cfg.fd_close
        cpu.reg_write(UC_ARM_REG_R0,ret)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for addr in (cfg.fs_open,cfg.fs_read,cfg.fs_set_path,cfg.fd_write,cfg.fd_close,0x1002c1f4,0x1002c21c):
        e._uc.hook_add(UC_HOOK_CODE,io,begin=addr,end=addr)
    path=m['lut']+1099012
    code=e.call_thumb(m['m8_export'],(m['slot'],path,path+16),max_insns=2000000).r0
    assert code==0x4d380000+dict(empty=0,busy=0x400,none=16,stale=0x110,short=0x110,prefix=0x210)[fault]
    if fault in ('empty','busy'):
        assert not files and not addresses
    elif fault=='none':
        log=b'S=01\r\n'+files[8]
        verdict=parse(files[7],log)
        assert verdict['count']==16 and verdict['dropped']==2
        assert text_only(log)['rows'][0]['kind']=='L'
        for k in [0,448,620,812,2048,91136,91136-64]:
            with pytest.raises(ValueError):
                parse(files[7][:k]+bytes(64)+files[7][k+64:],log)
        with pytest.raises(ValueError):
            parse(files[7],log[:-3]+b'XXX')


def test_sparse_quality(artifact,tmp_path):
    """Synthetic 4:2:2 JPEG and a deliberately displaced 4-row stripe."""
    import numpy as np
    from PIL import Image
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/'tools'))
        from read_m8 import table_bytes,quality
        from lut_v3_expected import convert
    tab=table_bytes()
    y=np.arange(256,dtype=np.uint8)
    lut=np.frombuffer(convert(np.repeat(y,2).tobytes()+bytes([128])*512,tab,65),dtype=np.uint8)
    palette=np.stack([lut[:512:2],lut[512::2],lut[513::2]],axis=1)
    values=np.random.default_rng(8).integers(32,220,size=(H//8,W//8),dtype=np.uint8)
    values=values.repeat(8,0).repeat(8,1)
    im=palette[values]
    i=np.arange(H)[:,None]
    q=np.arange(4)[None,:]
    x=q*1044+((i*37+q*113)&511)*2
    y=values[i,x]
    samples=np.empty((H,4,8),dtype=np.uint8)
    samples[:,:,0]=samples[:,:,1]=y
    samples[:,:,2:4]=128
    samples[:,:,4]=samples[:,:,5]=palette[y,0]
    samples[:,:,6:]=palette[y,1:]
    raw=bytes(2048)+samples.tobytes()
    path=tmp_path/'m.jpg'
    def check():
        Image.fromarray(im,'YCbCr').save(path,quality=96,subsampling=1)
        return quality(raw,path)
    normal=check()
    assert normal['jpeg_mae']<4 and not normal['suspect_rows']
    im[16:20]=im[24:28]
    assert 16 in check()['suspect_rows']
    with pytest.raises(ValueError,match='LUT'):
        quality(raw[:-1]+bytes([raw[-1]^1]),path)
