"""Actual C 1.81 task and submit registers, emulated services and shadow DMA."""
import struct
from pathlib import Path
import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
from test_photo_observer import stock, LOAD, PAGE, CLOCK, check_static
from test_photo_co_lifecycle import run_co
from zfc_prism.loader.dma640 import SITE, N
from zfc_prism.wlcp import relocate, unpack_wlcp, LINK_BASE

ROOT=Path(__file__).resolve().parents[1]
DIGEST="faaafaf7ea64504518cf39ac9d54ae69603ddab95cf19f4dc8f4c9ce14e9d953"
SRC=0xcea00000
CLEAN=0x1002c1e4
EXPECTED=bytes([197])*N+bytes([40,64])*(N//2)
ORIGINAL=bytes(range(256))*(2*N//256)
PRE=bytes(255-x for x in EXPECTED)


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/"tools"))
        from build_dma640 import build
    blob,plan,feature=build()
    check_static(stock,feature,1643732,DIGEST,[SITE,PAGE],entry_names={"dma_job","dma_export"})
    return unpack_wlcp(blob),{k:v+LOAD-LINK_BASE for k,v in plan.features["dma"].items()}


class Task:
    def __init__(self,artifact,case):
        self.patch,self.m=artifact
        self.case=case
        self.dst=(self.m["raw"]+63)&~63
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
        def service(cpu,pc,size,data):
            a=cpu.reg_read(UC_ARM_REG_R0)
            if pc==CLOCK:
                self.stamps+=1
                value=2**32-50+self.stamps*100
                if self.case=="timeout" and self.stamps==7: value+=80000
                if self.case=="late" and self.stamps==56: value+=80000
                if self.case=="clock": value=50
                emu.write(a,struct.pack("<Q",value))
                cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
            elif pc==CLEAN:
                assert a in (self.dst,self.dst+N) and cpu.reg_read(UC_ARM_REG_R1)==N
            else:
                off=a-self.dst
                assert 0<=off<2*N and a%64==0
                self.shadow[off:off+64]=emu.read(a,64)
                self.lines.append(a)
                if len(self.lines)==2*N//64: assert self.shadow==PRE
                cpu.reg_write(UC_ARM_REG_PC,pc+4)
        for pc in (CLOCK,CLEAN,CLEAN+16):
            emu._uc.hook_add(UC_HOOK_CODE,service,begin=pc,end=pc)

    def on_submit(self,emu,bound):
        self.submits+=1
        assert emu.read(self.planes[0],2*N)==ORIGINAL
        status,rows,passes={"ok":(1,424,2),"timeout":(3,40,1),"clock":(4,0,1),
                            "no_slot":(2,0,0),"unknown":(6,0,0),"other":(0,0,0),
                            "late":(3,424,2)}[self.case]
        assert self.lines==list(range(self.dst,self.dst+2*N,64))*passes
        rec=struct.unpack("<16I",emu.read(self.m["record"],64))
        assert (rec[3],rec[12])==(status,rows)
        if self.case=="ok":
            assert bound==(self.dst,self.dst+N)
            assert self.shadow==EXPECTED==emu.read(self.dst,2*N)
        else:
            assert bound==self.planes
            if self.case=="timeout":
                assert emu.read(self.dst,640*40)==EXPECTED[:640*40]
                assert self.shadow==PRE
            if self.case=="other":
                assert rec==(0,)*16 and not self.stamps


@pytest.mark.parametrize("case",["ok","timeout","late","clock","no_slot","unknown","other"])
@pytest.mark.parametrize("message",[0x42181801,0x42181803])
def test_task(stock,artifact,case,message):
    task=Task(artifact,case)
    w,h=(5568,3712) if case=="other" else (640,424)
    src=SRC+64 if case=="unknown" else SRC
    attempts=3 if message==0x42181801 else 1
    run_co(stock,message,attempts,task,geometry=(w,h,(src,src+N)),max_insns=20000000)
    assert task.submits==attempts


@pytest.mark.parametrize("case",["ok","nomount","pending","open","short","close","write"])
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
    def service(cpu,pc,size,user):
        a,b,c,d=(cpu.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
        assert cpu.reg_read(UC_ARM_REG_SP)%8==0
        events.append(pc)
        ret=0
        if pc==cfg.memset_zero:
            e.write(a,bytes(b))
        elif pc==cfg.fs_set_path:
            assert e.read(b,18)==b"A:\\ZFC\\DMA640.BIN\0"
        elif pc==cfg.fs_open:
            assert b==0x301
            ret=0 if case=="open" else cfg.fs_success
            e.write(a+8,struct.pack("<I",7))
        elif pc==cfg.fd_write:
            assert (a,b,c)==(7,m["record"],64)
            e.write(d,struct.pack("<I",c-int(case=="short")))
            ret=int(case=="write")
        else:
            assert pc==cfg.fd_close and a==7
            ret=int(case=="close")
        cpu.reg_write(UC_ARM_REG_R0,ret)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for addr in (cfg.memset_zero,cfg.fs_set_path,cfg.fs_open,cfg.fd_write,cfg.fd_close):
        e._uc.hook_add(UC_HOOK_CODE,service,begin=addr,end=addr)
    e.call_thumb(PAGE)
    er=int.from_bytes(e.read(cfg.page0_record+32,4),"little")
    assert er=={"ok":0x64000003,"pending":0x64000000}.get(case,0x64000103)
    assert e.read(m["slot"]+12,4)==bytes(4)
    assert (cfg.fd_close in events)==(case not in ("pending","nomount","open"))


@pytest.mark.parametrize("pos",[None,0,N-64,N,2*N-64,5*640+64,N+5*640+64])
def test_jpeg(monkeypatch,pos):
    import subprocess
    monkeypatch.syspath_prepend(str(ROOT/"tools"))
    from read_dma640 import inspect
    nv=bytearray(EXPECTED)
    if pos is not None:
        nv[pos:pos+64]=PRE[pos:pos+64]
    jpg=subprocess.run(["ffmpeg","-v","error","-f","rawvideo","-s","640x424",
                        "-pix_fmt","yuvj422p","-i","pipe:0","-c:v","mjpeg","-q:v","2",
                        "-threads","1","-f","mjpeg","pipe:1"],check=True,stdout=subprocess.PIPE,
                       input=nv[:N]+nv[N::2]+nv[N+1::2]).stdout
    row=inspect(b"prefix"+jpg)["streams"][0]
    assert row["offset"]==6 and row["strong_lines"]==int(pos is not None)
    if pos is None:
        assert row["suspect_lines"]==0
    else:
        hit=next(f for f in row["first"] if f["over48"]>=32)
        assert (hit["plane"],hit["row"],hit["x_byte"])==("Y" if pos<N else "UV",(pos%N)//640,pos%640)


def test_record_parser(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"tools"))
    from read_dma640 import parse
    words=[0x34364d44,1,64,1,SRC,SRC+N,LOAD,LOAD+N,100,5300,100,5500,424,80000,0]
    h=0
    for w in words:
        h=((h*33)^w)&0xffffffff
    record=struct.pack("<16I",*words,h)
    assert parse(record)["state"]=="published"
    for bad in (record[:-1],record+b"!",bytes(64),record[:5]+b"!"+record[6:]):
        with pytest.raises(ValueError):
            parse(bad)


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
