"""Exercise the reviewed bytes with C 1.81 dispatch, submit and quality retry."""
import struct
from pathlib import Path

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4
from test_photo_observer import stock, LOAD, PAGE, CLOCK, check_static, UnicornHarness, BASE, DESC
from test_photo_co_lifecycle import run_co
from zfc_prism.loader.probe_ml import SITE
from zfc_prism.wlcp import relocate, unpack_wlcp, LINK_BASE

ROOT=Path(__file__).resolve().parents[1]
DIGEST="32c9f2c7a2aff01fdd34638e946828d6232684a12d3e5d24dde041ae99152426"
LO=0xc3b21810
HEAD=0xc2b01c60
A8=0xc1d8cde0+8*0x2f70
Y=0xf6bae800
MSG=0x31000000


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/"tools"))
        from build_probe_ml import build
        import read_probe_ml
    blob,plan,feature=build()
    check_static(stock,feature,6416,DIGEST,[SITE,PAGE],entry_names={"ml_job","ml_export"})
    m={k:v+LOAD-LINK_BASE for k,v in plan.features["ml"].items()}
    m["parser"]=read_probe_ml
    return unpack_wlcp(blob),m


def words(*v):
    return struct.pack(f"<{len(v)}I",*v)


class Probe:
    def __init__(self,artifact,case="normal"):
        self.patch,self.m=artifact
        self.case=case
        self.submissions=0
        self.ticks=0

    def attach(self,e,planes):
        self.e=e
        self.planes=planes
        e.write(LOAD,relocate(self.patch.tail,self.patch.relocs,LOAD-LINK_BASE))
        for edit in self.patch.edits:
            e.write(edit.address,relocate(edit.replacement,edit.relocs,LOAD-LINK_BASE))
        def forbidden(*args):
            raise AssertionError("camera buffer / blocked API accessed")
        e._uc.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,forbidden,begin=Y,end=Y+0x276bfff)
        for address in (0x100cc318,0x100cc336,0x1020dac4,0x1020dae6,0x1002c1e4):
            e._uc.hook_add(UC_HOOK_CODE,forbidden,begin=address,end=address)
        e.write(0xc265d2e4,b"\2")
        e.write(A8,bytes(2*0x2f70))
        for i,start in enumerate((0xef56a800,Y)):
            obj=A8+i*0x2f70
            e.write(obj,words(start,0x7644000,0x276c000))
            e.write(obj+0x1c,words(1+i))
            e.write(obj+0x2c,words(3))
            e.write(obj+0x2f34,words(1-i))
        e.write(0xc1f8ae2c,words(0x1000002,0x1900000,LO))
        e.write(0xc18ecfe4,words(20,0xc2b01c10))
        e.write(HEAD-24,words(0x1000002,0,0,0x1900000,LO-8,0))
        # Two equal-sized free nodes, then a larger size class.
        e.write(HEAD,words(LO,LO+512))
        e.write(LO-8,words(LO+64,0,LO+512,HEAD,LO+136,LO+136))
        e.write(LO+120,words(LO+192,0,0,0,LO+8,LO+8))
        e.write(LO+504,words(LO+1536,0,HEAD,LO,LO+520,LO+520))
        for addr,n in ((A8,2*0x2f70),(HEAD-24,32),(LO-8,1600),(DESC,28),(0xc1f8ae2c,12)):
            e._uc.hook_add(UC_HOOK_MEM_WRITE,forbidden,begin=addr,end=addr+n-1)
        def service(cpu,pc,size,data):
            tag=cpu.reg_read(UC_ARM_REG_R4)
            t=2**32-50+[0,10,20010,20012,5][tag]
            if self.case=="budget" and tag==4:
                t+=350
            if self.case=="budget" and tag in (1,2,3):
                t+=350
            if self.case=="slow" and tag==3:
                t+=1000
            self.ticks+=1
            e.write(cpu.reg_read(UC_ARM_REG_R0),struct.pack("<Q",t))
            cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
        e._uc.hook_add(UC_HOOK_CODE,service,begin=CLOCK,end=CLOCK)

    def on_submit(self,e,bound):
        assert bound==self.planes
        self.submissions+=1

    def freeze(self):
        e,m=self.e,self.m
        n=e.call_thumb(m["freeze"],(m["slot"],m["record"],m["line"])).r0
        raw=e.read(m["record"],1824)
        log=b"S=01\r\n"+e.read(m["line"],49)
        parsed=m["parser"].parse(raw,log)
        assert n==parsed["count"]
        return raw,log,parsed


@pytest.mark.parametrize("message,attempts,width,height,gap",[
    (0x42181801,3,4176,2784,4224*2816),(0x42181803,1,5568,3712,5568*3712)])
def test_native(stock,artifact,message,attempts,width,height,gap):
    p=Probe(artifact)
    run_co(stock,message,attempts,p,geometry=(width,height,(Y,Y+gap)))
    assert p.submissions==attempts
    raw,log,d=p.freeze()
    assert d["count"]==1 and not d["flags"]
    r=d["rows"][0]
    assert (r["src_y"],r["src_uv"],r["span_bytes"])==(Y,Y+gap,gap+height*width)
    assert (r["pool1_free"],r["pool1_max"])==(1152,1024)
    assert (r["pool8_used"],r["pool8_free"],r["pool8_reclaim"],r["pool9_free"])==(2,1,1,2)
    assert (r["orig_encode_us"],r["probe_us"],r["result"])==(20000,12,1)
    for data,text in ((raw[:-1],log),(raw,log[:-1]),(raw[:58]+b"X"+raw[59:],log),
                      (raw[:-1]+b"X",log)):
        with pytest.raises(ValueError):
            p.m["parser"].parse(data,text)


@pytest.mark.parametrize("case",["limit","bad_link","cutoff","budget","layout","busy","slow","geometry","empty"])
def test_limits(stock,artifact,case):
    p=Probe(artifact,case)
    e=UnicornHarness()
    e.write(BASE,stock)
    p.attach(e,(Y,Y+4224*2816))
    m=p.m
    e.write(MSG,bytes(16)+words(0x42181801,DESC))
    e.write(DESC,struct.pack("<BxHH6x4I",1,4176,2784,4176,4176,*p.planes))
    if case=="bad_link":
        e.write(HEAD,words(0x10))
    if case in ("cutoff","budget"):
        for i in range(65):
            a=LO+128*i
            e.write(a-8,words(a+64,0,HEAD,HEAD,LO+128*((i+1)%65)+8,LO+128*((i-1)%65)+8))
        e.write(HEAD,words(LO,LO))
    if case=="layout":
        e.write(A8+0x1c,words(4))
    if case=="busy":
        e.write(m["slot"],words(1))
    if case=="geometry":
        e.write(DESC+24,words(Y+16))
    if case=="empty":
        e.write(HEAD,words(HEAD,HEAD))
    calls=[]
    def original(cpu,pc,size,user):
        assert cpu.reg_read(UC_ARM_REG_R0)==MSG and cpu.reg_read(UC_ARM_REG_R1)==0
        calls.append(pc)
        cpu.reg_write(UC_ARM_REG_R0,0)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    e._uc.hook_add(UC_HOOK_CODE,original,begin=0x10216206,end=0x10216206)
    n=18 if case=="limit" else 1
    for i in range(n):
        assert e.call_thumb(m["worker"],(m["slot"],MSG,0)).r0==0
    assert len(calls)==n and e.read(m["record"],1824)==bytes(1824)
    if case=="busy":
        assert p.ticks==0 and e.read(m["slot"]+4,8)==bytes(8)
        return
    raw,log,d=p.freeze()
    assert (d["count"],d["dropped"])==(min(n,16),max(n-16,0))
    assert d["flags"]==dict(bad_link=2,cutoff=4,budget=4,layout=8,slow=64,geometry=1).get(case,0)
    if case=="limit":
        assert p.ticks==64
    if case=="empty":
        assert d["rows"][0]["pool1_free"]==0
    if case in ("bad_link","cutoff","budget"):
        assert d["rows"][0]["pool1_free"] is None
    e.write(m["slot"]+4,words(0))
    assert p.freeze()==(raw,log,d)
@pytest.mark.parametrize("case",["ok","nomount","pending","open","short","close","write","prefix","logshort"])
def test_deferred(stock,artifact,case):
    from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP
    from zfc_prism.assembly import assemble
    from zfc_prism.loader.card_loader import ZfcLoaderConfig
    from test_photo_observer import UnicornHarness, BASE
    cfg=ZfcLoaderConfig()
    patch,m=artifact
    e=UnicornHarness()
    e.write(BASE,stock)
    e.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    edit=patch.edits[1]
    e.write(PAGE,relocate(edit.replacement,edit.relocs,LOAD-LINK_BASE))
    e.write(PAGE+10,assemble("add sp,#0x54; pop.w {r4-r11,pc};",PAGE+10))
    e.write(cfg.sd_mount_flag,bytes([case!="nomount"]))
    e.write(cfg.page0_record,bytes(44))
    e.write(m["slot"]+4,struct.pack("<I",int(case!="pending")))
    events=[]
    files={}
    def service(cpu,pc,size,user):
        a,b,c,d=(cpu.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
        assert cpu.reg_read(UC_ARM_REG_SP)%8==0
        events.append(pc)
        ret=0
        if pc==cfg.memset_zero:
            e.write(a,bytes(b))
        elif pc==cfg.fs_set_path:
            assert e.read(b,18).split(b"\0")[0] in (b"A:\\ZFC\\PRBML.BIN",b"A:\\ZFC\\WL.LOG")
        elif pc==cfg.fs_open:
            assert b in (0x301,2)
            ret=0 if case=="open" and b==0x301 else cfg.fs_success
            e.write(a+8,struct.pack("<I",7 if b==0x301 else 8))
        elif pc==cfg.fs_read:
            assert c==7
            e.write(b,b"S=00\r\n" if case=="prefix" else b"S=01\r\n")
            e.write(d,struct.pack("<I",6))
            ret=cfg.fs_success
        elif pc==cfg.fd_write:
            assert (a,b,c) in [(7,m["record"],1824),(8,m["line"],49)]
            assert a!=8 or a not in files
            files[a]=e.read(b,c)
            e.write(d,struct.pack("<I",c-int((case,a) in (("short",7),("logshort",8)))))
            ret=int(case=="write" and a==7)
        else:
            assert pc==cfg.fd_close and a in (7,8)
            ret=int(case=="close" and a==7)
        cpu.reg_write(UC_ARM_REG_R0,ret)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for addr in (cfg.memset_zero,cfg.fs_set_path,cfg.fs_open,cfg.fs_read,cfg.fd_write,cfg.fd_close):
        e._uc.hook_add(UC_HOOK_CODE,service,begin=addr,end=addr)
    e.call_thumb(PAGE)
    er=int.from_bytes(e.read(cfg.page0_record+32,4),"little")
    assert er=={"ok":0x4d4c0001,"pending":0x4d4c0000,"nomount":0x4d4c0301,
                "prefix":0x4d4c0201,"logshort":0x4d4c0201}.get(case,0x4d4c0101)
    assert e.read(m["slot"]+12,4)==bytes(4)
    if case not in ("pending","nomount","prefix"):
        assert files[8].startswith(b"ML ") and files[8].endswith(b"\r\n")
        assert struct.pack("<5I",*[int(x,16) for x in files[8].split()[1:]])==e.read(m["record"]+12,20)
    if case=="ok":
        e.call_thumb(PAGE)  # must not append twice
        assert events.count(cfg.fs_read)==1



def test_selection(artifact):
    parser=artifact[1]["parser"]
    d=dict(dropped=0,rows=[dict(kind=k,flags=0,result=1,config=2,src_y=Y,y_stride=w,uv_stride=w,
        uv_gap=gap,pool1_free=25000000,pool1_max=24000000,pool8_free=1,pool9_free=2)
        for k,w,gap in [("M",4176,4224*2816),("L",5568,5568*3712)]])
    assert "池 9" in parser.decide(d)["recommendation"]
    d["rows"][0]["pool9_free"]=3
    assert parser.decide(d)["source_conflicts"]==[9]
    assert "池 8" in parser.decide(d)["recommendation"]
    d["rows"][0]["pool8_free"]=0
    assert "暂缓" in parser.decide(d)["recommendation"]
    d["rows"][0]["pool1_max"]=1500000
    assert "保持只读" in parser.decide(d)["recommendation"]
    d["rows"][0]["flags"]=2
    assert "暂不选池" in parser.decide(d)["recommendation"]
