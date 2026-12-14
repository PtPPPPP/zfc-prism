"""CPU640 v3 tests with a controlled clock and isolated file handles."""
import hashlib
from pathlib import Path
import struct

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_PC, UC_ARM_REG_SP)
from test_photo_observer import stock, LOAD, check_static
from test_nv65_bench import prepare, WORK, CLEAN
from zfc_prism.assembly import assemble, disassemble
from zfc_prism.plan import Plan
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.lut_benchmark_v3 import SIZE
from zfc_prism.loader.lut_benchmark_v3 import ERROR, SUCCESS, PAGE
from zfc_prism.loader.photo_observer import CLOCK

DIGEST="800f14173ecd4fead682fce6c9d9e522338f4a0973a7af408d4575956ddd043a"
LOG=b"A:\\ZFC\\WL.LOG"
BIN=b"A:\\ZFC\\LBCPU.BIN"


@pytest.fixture(scope="module")
def reader():
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
        import read_lut_v3
        return read_lut_v3


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
        from build_lut_v3 import build
    blob,_,feature=build()
    assert hashlib.sha256(blob).hexdigest()==DIGEST
    plan=Plan(stock,tail_base=LOAD,card=True)
    feature(plan)
    return feature,blob,plan.features["bench"]


def test_static(artifact,stock):
    feature,blob,info=artifact
    check_static(stock,feature,1289648,DIGEST,[PAGE],entry_names={"lb3_page"})
    assert info["lut"]%64==info["record"]%64==0
    emu,_=prepare(stock,artifact)
    loop=info["code"]+1120
    assert [x.mnemonic for x in disassemble(emu.read(loop,6),loop)]==["subs","bne","bx"]


@pytest.mark.parametrize("case",[
    "ok","prep","lut","clean","total","backwards","stuck","cal","nv33_timeout","nomount","alloc",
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
    # Trace actual writes, including accidental stores restored before return.
    src=WORK+64
    writes=[]
    def protect(cpu,access,address,size,value,user):
        if address>=info["lut"] or not tags or tags[-1]<16 or (tags[-1]-16)%8 not in (0,1):
            writes.append((address,size))
    for lo,hi in ((src,src+2*SIZE-1),(info["lut"],info["photo"]+2*SIZE-1)):
        emu._uc.hook_add(UC_HOOK_MEM_WRITE,protect,begin=lo,end=hi)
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
            if case=="prep" and tag==41 and tags.count(tag)==3: step=2000
            if case=="lut" and tag==35 and tags.count(tag)==9: step=11000
            if case=="total" and tag==19: step=100000
            if case=="clean" and tag==21: step=400
            if case=="nv33_timeout" and tag==67: step=18000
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
            assert a==7 and c==(256 if path==BIN else 302)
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
    assert not writes
    n=len(events)
    assert emu.call_thumb(PAGE,(124,)).r0==124 and len(events)==n
    assert emu.read(WORK,64)==emu.read(WORK+64+4*SIZE,64)==b"!"*64
    er=struct.unpack("<I",emu.read(cfg.page0_record+32,4))[0]
    assert events.count(cfg.pool_free)==int(case not in ("nomount","alloc"))
    mask={"nomount":1<<24,"alloc":1<<24,"prep":1<<10,"lut":4,"clean":1<<14,
          "total":(1<<22)|1,"stuck":1<<23,"backwards":1<<23,"cal":1<<21,"nv33_timeout":64}.get(case,0)
    if case.startswith("bin_"): mask=1<<25
    if case.startswith("log_") or case=="prefix": mask=1<<26
    if case=="both": mask=6<<24
    assert er==(ERROR|mask if mask else SUCCESS),hex(er)
    if case in ("nomount","alloc","both"):
        assert files=={LOG:b"S=01\r\n"}
        return
    r=reader.parse(emu.read(info["record"],256))
    assert r["mask"]==mask&0xffffff
    if case=="prefix": assert files[LOG]==b"S=01\r\nx"
    if not mask&(1<<26):
        assert files[LOG]==b"S=01\r\n"+reader.log_line(r)
        assert reader.parse_log(files[LOG])["cpu_cal_us"]==r["cpu_cal_us"]
    if not mask&(1<<25):
        assert reader.parse(files[BIN])==r
    if case=="lut":
        assert [g["rows_done"] for g in r["groups"]]==[120,120,72,120,120,120,120]
        assert r["groups"][2]["us"]==11080 and len(clean)==6
    if case=="prep":
        assert r["groups"][3]["rows_done"]==0 and r["groups"][4]["rows_done"]==120
    if case=="ok":
        assert len(clean)==7 and len(tags)==184
        assert r["iterations"]==1000000 and r["cpu_cal_us"]==80
        assert r["prep_us"]==350 and r["total_us"]==1830
        assert r["src_base"]==hex(WORK+64)
        assert [g["us"] for g in r["groups"]]==[150]*7
        for bad in (files[BIN][:-1],files[BIN]+b"x",bytes(256),files[BIN][:-1]+bytes([files[BIN][-1]^1])):
            with pytest.raises(ValueError): reader.parse(bad)
        for bad in (files[LOG][:-1],files[LOG]*2,b"S=01\r\n"):
            with pytest.raises(ValueError): reader.parse_log(bad)
        assert "不锁定" in reader.analyse(r)["decision"]


@pytest.mark.parametrize("a,b,visual,better,message",[
    (3100,2786,"pass",False,"锁定 33"),
    (2500,2750,"pass",True,"双档"),
    (3400,3600,"pass",False,"17³"),
    (3000,2700,"pending",False,"断层"),
    (3000,2700,"fail",False,"暂不锁定"),
    (3000,2787,"pass",False,"暂不锁定")])
def test_decision(reader,a,b,visual,better,message):
    groups=[dict(prep_us=1,us=x,clean_us=1,rows_done=120,stage=4)
            for x in (200,2000,a,10500,2200,b,8000)]
    r=reader.validate(dict(groups=groups,source="LBCPU.BIN",mask=0,cpu_cal_us=2900,
                           iterations=1000000,prep_us=7))
    result=reader.analyse(r,visual,better,True)
    assert message in result["decision"]
    assert result["groups"][5]["estimated_L_seconds"]==round(5568*3712*b/19200/1e6,6)
    assert result["groups"][2]["excess_over_copy_ns"]==round((a-200)*1000/19200,5)


def test_nv33_assembly(reader,artifact,stock,monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
    from lut_v3_expected import source,expected,signature,convert,OUT
    from nv65_verify import execute
    from zfc_prism.wlcp import unpack_wlcp
    from zfc_prism.loader.lut_benchmark_v3 import PHOTO
    from nv33_table import descriptor
    blob=unpack_wlcp(artifact[1])
    info=artifact[2]
    kernel=blob.tail[info["code"]-LOAD:info["code"]-LOAD+2868]
    table=(OUT/"nonlinear-hard.nv33").read_bytes()
    assert table[:4096]==descriptor()
    for a,b,c,d,p,q in struct.iter_unpack("<4B2H",table[:4096]):
        assert a+b+c+d==8 and p<q<4492 and (p|q)%4==0
    assert hashlib.sha256(source(0)).hexdigest()==PHOTO
    assert tuple(signature(expected(i)) for i in range(7))==reader.SIGNATURES
    for i,name in ((2,"65"),(5,"33-hard")):
        assert expected(i)==(OUT/f"photo-{name}.nv16").read_bytes()
    # Full 512 fractional keys, with upper boundary nodes and odd Y residue.
    packed=bytes(x for i in range(512) for x in (248+(i&7),247-(i&7),
                 248+((i>>3)&7),248+(i>>6)))
    for mode in ("identity-hard","nonlinear-hard","nonlinear-soft"):
        lut=(OUT/f"{mode}.nv33").read_bytes()
        out,_=execute((kernel,524),lut,packed,True)
        plain=bytearray()
        for j in (0,2):
            plain.extend(x for k in range(0,len(packed),4) for x in packed[k+j:k+j+2])
        ref=convert(plain,lut,33)
        assert all(out[k:k+4]==ref[k//2:k//2+2]+ref[1024+k//2:1026+k//2] for k in range(0,len(packed),4))
        if mode.startswith("identity"):
            assert out==packed


def test_cube(reader,monkeypatch,tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
    from nv33_table import pack_lut17,bake,OUT
    cube=tmp_path/"identity.cube"
    cube.write_text("LUT_3D_SIZE 2\n"+"".join(f"{r} {g} {b}\n" for b in range(2)
                                                for g in range(2) for r in range(2)))
    path=tmp_path/"id.rgb"
    pack_lut17(cube,path)
    assert bake(path.read_bytes())==(OUT/"identity-hard.nv33").read_bytes()
