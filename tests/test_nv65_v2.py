"""CPU640 v2 tests with a controlled clock and isolated file handles."""
import hashlib
from pathlib import Path
import struct

import pytest
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_PC, UC_ARM_REG_SP)
from test_photo_observer import stock, LOAD, check_static
from test_nv65_bench import prepare, WORK, CLEAN
from zfc_prism.assembly import assemble, disassemble
from zfc_prism.plan import Plan
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.lut_benchmark import SIZE
from zfc_prism.loader.lut_benchmark_v2 import ERROR, SUCCESS, PAGE
from zfc_prism.loader.photo_observer import CLOCK

DIGEST="0f408f30ab692381ef970ef6edb8d26068b9c73206e74f6bfb7ed2bbc86c4120"
LOG=b"A:\\ZFC\\WL.LOG"
BIN=b"A:\\ZFC\\LBCPU.BIN"


@pytest.fixture(scope="module")
def reader():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
        import read_lut_v2
        return read_lut_v2


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
        from build_lut_v2 import build
    blob,_,feature=build()
    assert hashlib.sha256(blob).hexdigest()==DIGEST
    plan=Plan(stock,tail_base=LOAD,card=True)
    feature(plan)
    return feature,blob,plan.features["bench"]


def test_static(artifact,stock):
    feature,blob,info=artifact
    check_static(stock,feature,1102576,DIGEST,[PAGE],entry_names={"lb2_page"})
    assert info["lut"]%64==info["record"]%64==0
    emu,_=prepare(stock,artifact)
    loop=info["code"]+524
    assert [x.mnemonic for x in disassemble(emu.read(loop,6),loop)]==["subs","bne","bx"]


@pytest.mark.parametrize("case",[
    "ok","prep","lut","clean","total","backwards","stuck","cal","probe","nomount","alloc",
    "bin_open","bin_short","bin_close","bin_error","log_open","log_short","prefix","both",
])
def test_page(stock,artifact,reader,case):
    emu,info=prepare(stock,artifact)
    cfg=ZfcLoaderConfig()
    emu.write(PAGE+10,assemble("add sp,#0x54; pop.w {r4-r11,pc};",PAGE+10))
    emu.write(cfg.sd_mount_flag,bytes([0 if case=="nomount" else 4]))
    emu.write(cfg.page0_record,bytes(44))
    emu.write(WORK,b"!"*(4*SIZE+128))
    files={LOG:b"S=01\r\n"+(b"x" if case=="prefix" else b"")}
    events=[]
    tags=[]
    now=(1<<32)-25
    path=None
    clean=[]
    def service(cpu,pc,size,user):
        nonlocal now,path
        a,b,c,d=(cpu.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
        assert cpu.reg_read(UC_ARM_REG_SP)%8==0
        events.append(pc)
        ret=0
        if pc==cfg.pool_alloc:
            assert (a,b)==(4*SIZE+63,0)
            ret=0 if case=="alloc" else WORK+8
        elif pc==cfg.pool_free:
            assert a==WORK+8
        elif pc==CLOCK:
            tag=cpu.reg_read(UC_ARM_REG_R4)
            tags.append(tag)
            step=0 if case=="stuck" else 10
            if case=="backwards" and tag==1: step=-10
            if case=="cal" and tag==1: step=8000
            if case=="prep" and tag==41 and tags.count(tag)==3: step=12000
            if case=="lut" and tag==35 and tags.count(tag)==9: step=23000
            if case=="total" and tag==19: step=100000
            if case=="clean" and tag==21: step=2000
            if case=="probe" and tag==3: step=4000
            now+=step
            emu.write(a,struct.pack("<Q",now))
        elif pc==CLEAN:
            assert a==WORK+64+2*SIZE and not (a|b)&63
            assert b in (2*160*120,2*SIZE)
            clean.append(b)
        elif pc==cfg.memset_zero:
            emu.write(a,bytes(b))
        elif pc==cfg.fs_set_path:
            path=emu.read(b,17).split(b"\0")[0]
            assert path in (LOG,BIN)
        elif pc==cfg.fs_open:
            assert b==(2 if path==LOG else 0x301)
            if case not in ("both","bin_open" if path==BIN else "log_open"):
                ret=cfg.fs_success
                emu.write(a+8,struct.pack("<I",7))
        elif pc==cfg.fs_read:
            assert path==LOG and c==7
            emu.write(b,files[LOG])
            emu.write(d,struct.pack("<I",len(files[LOG])))
            ret=cfg.fs_success
        elif pc==cfg.fd_write:
            assert a==7 and c==(256 if path==BIN else 194)
            n=c-int(case==("bin_short" if path==BIN else "log_short"))
            files[path]=files.get(path,b"")+emu.read(b,n)
            emu.write(d,struct.pack("<I",n))
            ret=int(case=="bin_error" and path==BIN)
        else:
            assert pc==cfg.fd_close and a==7
            ret=int(case=="bin_close" and path==BIN)
        cpu.reg_write(UC_ARM_REG_R0,ret)
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
    for addr in (cfg.pool_alloc,cfg.pool_free,CLOCK,CLEAN,cfg.memset_zero,cfg.fs_set_path,
                 cfg.fs_open,cfg.fs_read,cfg.fd_write,cfg.fd_close):
        emu._uc.hook_add(UC_HOOK_CODE,service,begin=addr,end=addr)
    assert emu.call_thumb(PAGE,(123,),max_insns=55000000).r0==123
    n=len(events)
    assert emu.call_thumb(PAGE,(124,)).r0==124 and len(events)==n
    assert emu.read(WORK,64)==emu.read(WORK+64+4*SIZE,64)==b"!"*64
    er=struct.unpack("<I",emu.read(cfg.page0_record+32,4))[0]
    assert events.count(cfg.pool_free)==int(case not in ("nomount","alloc"))
    mask={"nomount":65536,"alloc":65536,"prep":128,"lut":4,"clean":256,"total":8193,
          "stuck":32768,"backwards":32768,"cal":4096,"probe":16384}.get(case,0)
    if case.startswith("bin_"): mask=1<<17
    if case.startswith("log_") or case=="prefix": mask=1<<18
    if case=="both": mask=6<<16
    assert er==(ERROR|mask if mask else SUCCESS),hex(er)
    if case in ("nomount","alloc","both"):
        assert files=={LOG:b"S=01\r\n"}
        return
    r=reader.parse(emu.read(info["record"],256))
    assert r["mask"]==mask&65535
    if case=="prefix": assert files[LOG]==b"S=01\r\nx"
    if not mask&(1<<18):
        assert files[LOG]==b"S=01\r\n"+reader.log_line(r)
        assert reader.parse_log(files[LOG])["cpu_cal_us"]==r["cpu_cal_us"]
    if not mask&(1<<17):
        assert reader.parse(files[BIN])==r
    if case=="lut":
        assert [g["rows_done"] for g in r["groups"]]==[120,120,72,424]
        assert r["groups"][2]["lut_us"]==23080 and len(clean)==3
    if case=="prep":
        assert r["groups"][3]["rows_done"]==48 and r["groups"][3]["lut_us"]==60
    if case=="ok":
        assert len(clean)==4 and len(tags)==236
        assert r["iterations"]==1000000 and r["cpu_cal_us"]==80
        assert r["prep_us"]==700 and r["total_us"]==2350
        assert r["src_base"]==hex(WORK+64)
        assert [g["lut_us"] for g in r["groups"]]==[150,150,530,530]
        seed=181
        data=bytearray()
        for _ in range(2*SIZE):
            seed=(1664525*seed+1013904223)&0xffffffff
            data.append(seed>>24)
        assert emu.read(WORK+64,2*SIZE)==data
        out=emu.read(WORK+64+2*SIZE,2*SIZE)
        checksum=0
        for v in out[::64]: checksum=(checksum*33+v)&0xffffffff
        assert checksum==0xb6daf496
        for bad in (files[BIN][:-1],files[BIN]+b"x",bytes(256),files[BIN][:-1]+bytes([files[BIN][-1]^1])):
            with pytest.raises(ValueError): reader.parse(bad)
        for bad in (files[LOG][:-1],files[LOG]*2,b"S=01\r\n"):
            with pytest.raises(ValueError): reader.parse_log(bad)
        report=reader.analyse(r,2,20000)
        assert report["comparisons"]["640"]["random_over_smooth"]==1
        assert report["calibration"]["conditional_MHz"]==25000
        assert "高频" in report["next_steps"][0]


def sample_log(reader, mask=0, durations=(300,300,5000,5000)):
    return reader.log_line(dict(mask=mask,cpu_cal_us=2500,prep_us=400,iterations=1000000,
        groups=[dict(prep_us=100,lut_us=duration,clean_us=1,rows_done=height)
                for duration, height in zip(durations,(120,120,424,424))]))


@pytest.mark.parametrize("durations,expected",[
    ((300,300,5000,5000),"继续 65³"),
    ((300,900,5000,15000),"切 33³"),
    ((300,350,20000,20500),"Non-Cacheable")])
def test_advice(reader,durations,expected):
    r=reader.analyse(reader.parse_log(sample_log(reader,durations=durations)))
    assert any(expected in x for x in r["next_steps"])
    assert r["groups"][0]["ns_per_pixel"]==15.625
    assert r["groups"][0]["estimated_L_seconds"]==round(5568*3712*15.625/1e9,5)
    assert r["calibration"]["loop_Miter_s"]==400


def test_reject_impossible_log(reader):
    with pytest.raises(ValueError,match="deadline"):
        reader.parse_log(sample_log(reader,mask=8))
    with pytest.raises(ValueError,match="row count"):
        reader.parse_log(sample_log(reader).replace(b"000001A8",b"000001A9"))
    with pytest.raises(ValueError,match="cycles"):
        reader.analyse(reader.parse_log(sample_log(reader)),cycles=float("nan"))
