"""Verify exact isolated CPU benchmark. Use controlled timer and filesystem services."""
import hashlib
from pathlib import Path
import struct
import shutil
import pytest
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,
                               UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_SP)
from test_photo_observer import stock, BASE, LOAD, PAGE, UnicornHarness, check_static
from zfc_prism.loader.lut_benchmark import install_benchmark,decode,SIZE,FAILURE,SUCCESS
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.photo_observer import CLOCK
from zfc_prism.assembly import assemble
from zfc_prism.plan import Plan
from zfc_prism.wlcp import unpack_wlcp,relocate,LINK_BASE

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs/phase3/lut-bench"
DIGEST="998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254"
WORK=0x32000000
CLEAN=0x1002C1E4


@pytest.fixture(scope="module")
def artifact(stock):
    if not shutil.which("arm-none-eabi-gcc") or not (OUT/"nonlinear.nv65").is_file():
        pytest.skip("Requires local ARM compiler and generated NV65 fixtures")
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/"tools"))
        from nv65_verify import build_fast
        from zfc_prism.loader.card_loader import build_card_patch
    kernel,offset=build_fast(bench=True)
    table=(OUT/"nonlinear.nv65").read_bytes()
    def feature(plan):
        install_benchmark(plan,kernel,offset,table)
    blob,_=build_card_patch(stock,features=[feature])
    assert hashlib.sha256(blob).hexdigest()==DIGEST
    plan=Plan(stock,tail_base=LOAD,card=True)
    feature(plan)
    return feature,blob,plan.features["bench"]


def prepare(stock,artifact):
    _,blob,info=artifact
    patch=unpack_wlcp(blob)
    emu=UnicornHarness()
    emu.write(BASE,stock)
    emu.write(LOAD,relocate(patch.tail,patch.relocs,LOAD-LINK_BASE))
    for edit in patch.edits:
        assert emu.read(edit.address,len(edit.expected))==edit.expected
        emu.write(edit.address,relocate(edit.replacement,edit.relocs,LOAD-LINK_BASE))
    return emu, info


def test_static(artifact,stock):
    feature,blob,info=artifact
    check_static(stock,feature,1100792,DIGEST,[PAGE],entry_names={"lb_version_page"})
    assert not info['record']%64
    assert not info['lut']%64
    # Both native cache routines step by 64, require nonzero length.
    for addr,op in ((CLEAN,0xee070f3a),(0x1002c20c,0xee070f36)):
        words=struct.unpack_from("<10I",stock,addr-BASE)
        assert words==(0xe3c0003f,0xe281103f,0xe1a01321,0xf57ff04f,op,
                       0xe2800040,0xe2511001,0x1afffffb,0xf57ff04f,0xe12fff1e)


@pytest.mark.parametrize("case",["ok","nomount","noalloc","busy","prepare_timeout","timeout",
                                 "stuck","clean_timeout","open","short","close"])
def test_record(stock,artifact,case):
    emu,info=prepare(stock,artifact)
    cfg=ZfcLoaderConfig()
    emu.write(PAGE+10,assemble("add sp,#0x54; pop.w {r4-r11,pc};",PAGE+10))
    emu.write(cfg.sd_mount_flag,bytes([case!="nomount"]))
    emu.write(cfg.page0_record,bytes(44))
    if case=="busy":
        emu.write(info["lock"],struct.pack("<I",1))
    emu.write(WORK,b"!"*(4*SIZE+128))
    events,files,lines=[],[],[]
    now=(1<<32)-1500
    ticks=0
    def service(cpu,pc,size,user):
        nonlocal now,ticks
        a,b,c,d=(cpu.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
        assert cpu.reg_read(UC_ARM_REG_SP)%8==0
        events.append(pc)
        ret=0
        if pc==cfg.pool_alloc:
            assert (a,b)==(4*SIZE+63,0)
            ret=0 if case=="noalloc" else WORK+8
        elif pc==cfg.pool_free:
            assert a==WORK+8
        elif pc==CLOCK:
            ticks+=1
            if case!="stuck":
                now+=100000 if (case,ticks) in (("prepare_timeout",2),("timeout",109),
                                                ("clean_timeout",163)) else 10
            emu.write(a,struct.pack("<Q",now))
        elif pc==CLEAN:
            assert a==WORK+64+2*SIZE and b==2*SIZE and not (a|b)&63
            return
        elif pc==CLEAN+16:
            lines.append(a)
            cpu.reg_write(UC_ARM_REG_PC,pc+4)  # Observe all lines without cache effects.
            return
        elif pc==cfg.memset_zero:
            emu.write(a,bytes(b))
        elif pc==cfg.fs_set_path:
            assert emu.read(b,17)==b"A:\\ZFC\\LBCPU.BIN\0"
        elif pc==cfg.fs_open:
            assert b==0x301
            ret=0 if case=="open" else cfg.fs_success
            emu.write(a+8,struct.pack("<I",7))
        elif pc==cfg.fd_write:
            assert a==7 and c==64 and b==info["record"]
            files.append(emu.read(b,c))
            emu.write(d,struct.pack("<I",c-int(case=="short")))
        else:
            assert pc==cfg.fd_close and a==7
            ret=int(case=="close")
        cpu.reg_write(UC_ARM_REG_R0,ret)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for addr in (cfg.pool_alloc,cfg.pool_free,CLOCK,CLEAN,CLEAN+16,cfg.memset_zero,
                 cfg.fs_set_path,cfg.fs_open,cfg.fd_write,cfg.fd_close):
        emu._uc.hook_add(UC_HOOK_CODE,service,begin=addr,end=addr)
    assert emu.call_thumb(PAGE,(123,),max_insns=24000000).r0==123
    assert emu.read(WORK,64)==emu.read(WORK+64+4*SIZE,64)==b"!"*64
    er=struct.unpack("<I",emu.read(cfg.page0_record+32,4))[0]
    if case=="ok":
        result=decode(files[0])
        assert result["process_us"]==530 and result["clean_us"]==10
        assert er==SUCCESS+530
        for bad in (files[0][:-1],files[0]+b"!",b"X"+files[0][1:]):
            with pytest.raises(ValueError):
                decode(bad)
    elif case=="busy":
        assert not events and not er
    else:
        expected={"nomount":0,"noalloc":1,"prepare_timeout":2,"timeout":4,"stuck":5,
                  "clean_timeout":6,"open":7,"short":8,"close":8}
        assert er==FAILURE+expected[case],(hex(er),ticks)
    assert events.count(cfg.pool_free)==int(case not in ("nomount","noalloc","busy"))
    if case in ("ok","clean_timeout","open","short","close"):
        assert lines==list(range(WORK+64+2*SIZE,WORK+64+4*SIZE,64))
    else:
        assert not lines
    events.clear()
    emu.call_thumb(PAGE,(123,))
    assert not events


@pytest.mark.parametrize("case",["ok","overlap","misaligned","short","empty","odd","wrapped","busy","bad_table"])
def test_no_publish(stock,artifact,case):
    emu,info=prepare(stock,artifact)
    src,dst,job=WORK,WORK+0x1000,WORK+0x2000
    sy={"wrapped":0xffffffc0}.get(case,src)
    dy={"overlap":src,"misaligned":dst+1}.get(case,dst)
    n={"odd":191,"empty":0}.get(case,192)
    emu.write(src,bytes(range(192))*2)
    emu.write(dst,b"!"*384)
    emu.write(job,struct.pack("<8I",sy,src+192,dy,dst+192,n,192,192-int(case=="short"),int(case=="busy")))
    before=emu.read(job,32)
    args=(info["lut"],1099012-int(case=="bad_table"),job)
    assert emu.call_thumb(info["code"],args).r0==int(case=="ok")
    assert emu.read(src,384)==bytes(range(192))*2
    if case=="ok":
        assert emu.read(job+28,4)==struct.pack("<I",2)
        saved=emu.read(dst,384)
        assert emu.call_thumb(info["code"],args).r0==0 and emu.read(dst,384)==saved
    else:
        assert emu.read(job,32)==before and emu.read(dst,384)==b"!"*384
