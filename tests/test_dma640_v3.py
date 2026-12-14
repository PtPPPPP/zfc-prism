"""Actual C 1.81 task and submit registers, emulated services and shadow DMA."""
import struct
import random
from pathlib import Path
import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
from test_photo_observer import stock, LOAD, PAGE, CLOCK, check_static
from test_photo_co_lifecycle import run_co
from zfc_prism.loader.dma640_v3 import SITE, N
from zfc_prism.wlcp import relocate, unpack_wlcp, LINK_BASE

ROOT=Path(__file__).resolve().parents[1]
DIGEST="f88a499bf19b23165fc4ad132b7c8d3847474c75476956db604a99302fb4d066"
SRC=0xcea00000
CLEAN=0x1002c1e4
ORIGINAL=random.Random(181).randbytes(2*N)
@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/"tools"))
        from build_dma640_v3 import build
    blob,plan,feature=build()
    check_static(stock,feature,1650296,DIGEST,[SITE,PAGE],entry_names={"bars_job","bars_export"})
    patch=unpack_wlcp(blob)
    m={k:v+LOAD-LINK_BASE for k,v in (plan.features["dma"]|plan.features["routines"]).items()}
    # A single unstriped invocation on the identical input with the shipped table.
    from test_photo_observer import UnicornHarness,PARAMS
    e=UnicornHarness()
    e.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    e.write(SRC,ORIGINAL)
    dst=m["raw"]+5120
    e.write(PARAMS,struct.pack("<8I",SRC,SRC+N,dst,dst+N,N,N,N,0))
    assert e.call_thumb(m["nv65_run"],(m["lut"],1099012,PARAMS),max_insns=20000000).r0==1
    m["expected"]=e.read(dst,2*N)
    assert m["expected"]!=ORIGINAL
    return patch,m


@pytest.mark.parametrize("name",["copy_byte","copy_word","copy_double","copy_multi"])
def test_alignment(artifact,name):
    from test_photo_observer import UnicornHarness
    patch,m=artifact
    e=UnicornHarness()
    e.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    dst=m["raw"]
    e.write(SRC,ORIGINAL[:4096])
    for i in range(32):
        for j in range(32):
            for n in (97+i, (0,1,3,4,7,8,31,32,33,1280,2560)[(i+2*j)%11]):
                e.write(dst,b"!"*2700)
                e.call_thumb(m[name],(dst+64+j,SRC+i,n))
                assert e.read(dst,2700)==b"!"*(64+j)+ORIGINAL[i:i+n]+b"!"*(2636-j-n)
    assert e.read(SRC,4096)==ORIGINAL[:4096]


class Task:
    def __init__(self,artifact,case):
        self.patch,self.m=artifact
        self.case=case
        self.dst=self.m["raw"]+2*640*4
        self.shadow=bytearray(2*N)
        self.lines=[]
        self.stamps=0
        self.submits=0

    def attach(self,emu,planes):
        self.planes=planes
        emu.write(LOAD,relocate(self.patch.tail,self.patch.relocs,LOAD-LINK_BASE))
        for e in self.patch.edits:
            emu.write(e.address,relocate(e.replacement,e.relocs,LOAD-LINK_BASE))
        if self.case=="no_slot":
            emu.write(self.m["slot"]+4,struct.pack("<I",2*N-1))
        emu.write(planes[0],ORIGINAL)
        def forbidden(*args):
            raise AssertionError("unexpected buffer access")
        bypass=self.case in ("other","unknown")
        emu._uc.hook_add(UC_HOOK_MEM_WRITE | (UC_HOOK_MEM_READ if bypass else 0),
                         forbidden,begin=planes[0],end=planes[0]+2*N-1)
        if bypass or self.case=="no_slot":
            emu._uc.hook_add(UC_HOOK_MEM_WRITE,forbidden,begin=self.dst,end=self.dst+2*N-1)

        with pytest.MonkeyPatch.context() as mp:
            mp.syspath_prepend(str(ROOT/"tools"))
            from dma640_stripes import parse
        self.expected=self.m["expected"]
        self.parse=parse
        self.now=2**32-50
        def service(cpu,pc,size,data):
            a=cpu.reg_read(UC_ARM_REG_R0)
            if pc==CLOCK:
                self.stamps+=1
                self.now+=100
                if (self.case,self.stamps) in [("timeout",8),("late",218),("global_probe",2),("mid_lut",9)]:
                    self.now+=80000
                if (self.case,self.stamps) in [("a",2),("src",3),("dst",4),("lut",5)]:
                    self.now+=6000
                value=50 if self.case=="clock" else self.now
                emu.write(a,struct.pack("<Q",value))
                cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
            elif pc==CLEAN:
                assert a in (self.dst,self.dst+N) and cpu.reg_read(UC_ARM_REG_R1)==N
                if not self.lines:
                    emu._uc.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,forbidden,
                                     begin=self.dst,end=self.dst+2*N-1)
            else:
                off=a-self.dst
                assert 0<=off<2*N and a%64==0
                self.shadow[off:off+64]=emu.read(a,64)
                self.lines.append(a)
                cpu.reg_write(UC_ARM_REG_PC,pc+4)
        for pc in (CLOCK,CLEAN,CLEAN+16):
            emu._uc.hook_add(UC_HOOK_CODE,service,begin=pc,end=pc)

    def on_submit(self,emu,bound):
        self.submits+=1
        assert emu.read(self.planes[0],2*N)==ORIGINAL
        status,rows,passes={"timeout":(3,4,0),"mid_lut":(3,8,0),"clock":(4,0,0),
                            "no_slot":(2,0,0),"unknown":(6,0,0),"other":(0,0,0),
                            "late":(3,424,1),"global_probe":(3,0,0)}.get(self.case,(1,424,1))
        assert self.lines==list(range(self.dst,self.dst+2*N,64))*passes
        if passes:
            assert self.shadow==self.expected==emu.read(self.dst,2*N)
        rec=emu.read(self.m["record"],128)
        if self.case=="other":
            assert rec==bytes(128) and not self.stamps and bound==self.planes
            return
        r=self.parse(rec)
        assert (r["status"],r["rows"])==(status,rows)
        if status==1:
            assert bound==(self.dst,self.dst+N)
            assert r["completed"]=={"a":1,"src":3,"dst":7}.get(self.case,15)
            assert r["flags"]==int(self.case!="ok")
            assert r["copy_total_us"]==r["lut_total_us"]==10600
            assert r["clean_us"]==100
        else:
            assert bound==self.planes
            if self.case=="timeout":
                assert r["copied"]==8
                assert emu.read(self.dst,640*4)==self.expected[:640*4]
                assert not any(self.shadow)


@pytest.mark.parametrize("case",["ok","timeout","late","clock","no_slot","unknown","other",
                                 "a","src","dst","lut","global_probe","mid_lut"])
@pytest.mark.parametrize("message",[0x42181801,0x42181803])
def test_task(stock,artifact,case,message):
    task=Task(artifact,case)
    w,h=(5568,3712) if case=="other" else (640,424)
    src=SRC+64 if case=="unknown" else SRC
    attempts=3 if message==0x42181801 else 1
    run_co(stock,message,attempts,task,geometry=(w,h,(src,src+N)),max_insns=20000000)
    assert task.submits==attempts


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
    e.write(m["slot"]+8,struct.pack("<I",int(case!="pending")))
    e.write(m["record"]+12,struct.pack("<I",3))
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
            assert e.read(b,18).split(b"\0")[0] in (b"A:\\ZFC\\DMA640.BIN",b"A:\\ZFC\\WL.LOG")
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
            assert (a,b,c) in [(7,m["record"],128),(8,m["line"],292)]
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
    assert er=={"ok":0x64030003,"pending":0x64030000,"nomount":0x64030303,
                "prefix":0x64030203,"logshort":0x64030203}.get(case,0x64030103)
    assert e.read(m["slot"]+12,4)==bytes(4)
    if case not in ("pending","nomount","prefix"):
        assert files[8].startswith(b"D3 ") and files[8].endswith(b"\r\n")
        assert struct.pack("<32I",*[int(x,16) for x in files[8].split()[1:]])==e.read(m["record"],128)
    if case=="ok":
        e.call_thumb(PAGE)  # must not append twice
        assert events.count(cfg.fs_read)==1


@pytest.mark.parametrize("case",["mode","sy","sc","busy","raw_null","raw_alias","raw_wrap"])
def test_preflight(stock,artifact,case):
    from test_photo_observer import UnicornHarness, BASE, PARAMS
    patch,m=artifact
    e=UnicornHarness()
    e.write(BASE,stock)
    e.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    p=bytearray(184)
    struct.pack_into("<BxHH",p,24,2 if case=="mode" else 1,640,424)
    struct.pack_into("<4I",p,112,SRC,SRC+N,640+(case=="sy"),640+(case=="sc"))
    e.write(PARAMS,bytes(p))
    if case=="busy":
        e.write(m["slot"],struct.pack("<I",1))
    before=e.read(m["slot"],80)
    raw={"raw_alias":SRC,"raw_null":0,"raw_wrap":0xffffffc0}.get(case,m["raw"])
    result=e.call_thumb(m["worker"],(PARAMS,m["slot"],m["lut"],raw))
    assert e.read(PARAMS,184)==p
    if case.startswith("raw_"):
        assert result.r0==2
    else:
        assert result.r0==0 and e.read(m["slot"],80)==before
