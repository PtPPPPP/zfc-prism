"""Isolated virtual SDs, synthetic input and host clock. No physical DMA evidence."""
import json
import struct
import tempfile
from pathlib import Path
from hashlib import sha256
from build_dma640_v2 import build, OUT
from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                     _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from verify_wlcp_qemu import (LANGUAGES, PROP_SET_FN, PROP_GET_FN, PROP_LANGUAGE_ID, UI_LANG_SYNC_FN,
                              CLEAR_BLOCKER_FN, START_APP_FN, APPMENU_OBJ, NAV_SEQUENCE, MENU_KEY_FN, KEY_LEFT)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from dma640_bars import N, P, parse, log_bytes, expected
from zfc_prism.wlcp import LINK_BASE
SRC=0xcea00000
CLEAN=0x1002c1e4
EXPECTED=expected()
SOURCE=bytes(range(256))*(2*N//256)


def exercise(s,cfg,m,profile):
    raw=int(s.input(cfg.pool_alloc,[1024,0])["registers"]["r0"],16)
    assert raw
    p=raw+256
    dst=m["raw"]+128+4*P
    assert dst%64==(dst+N)%64==(dst+2*N)%64==0
    def read(a,n):
        return b"".join(s.remote.memory(a+i,min(1024,n-i)) for i in range(0,n,1024))
    def put(a,b):
        for j in range(0,len(b),1024):
            chunk=b[j:j+1024]
            assert s.remote.command(f"M{a+j:x},{len(chunk):x}:"+chunk.hex())=="OK"
    def prepare(w,h):
        put(raw,struct.pack("<BxHH6x4I",1,w,h,w,w,SRC,SRC+N)+bytes(484))
        s.input(0x10216532,[raw,p])
        return read(p,184)
    clock=2**32-50
    tags=[]
    cleans=[]
    def capture(remote,r):
        nonlocal clock
        if int(r["r15"],16)==CLEAN:
            cleans.append([int(r[k],16) for k in ("r0","r1")])
            return {"clean":cleans[-1]}
        tag=int(r["r4"],16)
        tags.append(tag)
        step=[10,40,550,100,70,1500,300][tag]
        if (profile,tag)==("probe",3): step=20100
        if (profile,tag)==("timeout",6): step=80000
        clock+=step
        put(int(r["r13"],16),struct.pack("<Q",clock))
        return {"synthetic_us":clock}
    def call():
        res=s.input(m["worker"],[p,m["slot"],m["lut"],m["raw"]],seconds=90,
                    observe=[m["stamp"],CLEAN],capture=capture)
        return int(res["registers"]["r0"],16)
    put(SRC,SOURCE)
    assert read(SRC,2*N)==SOURCE
    initial=read(m["slot"],148)
    for w,h in ((5568,3712),(1620,1080),(640,423),(160,120)):
        saved=prepare(w,h)
        assert call()==0 and saved==read(p,184) and initial==read(m["slot"],148)
    assert not tags and not cleans
    before=prepare(640,424)
    assert struct.unpack_from("<4I",before,112)==(SRC,SRC+N,640,640)
    if profile=="no_slot":
        put(m["slot"]+4,bytes(4))
    status=call()
    print(profile,"status",status,"stamps",len(tags),"clean",cleans,flush=True)
    assert status==dict(success=1,probe=1,timeout=3)[profile]
    after=bytearray(before)
    if status==1:
        struct.pack_into("<II",after,112,dst,dst+N)
    assert read(p,184)==after and read(SRC,2*N)==SOURCE
    assert cleans==[[dst,N],[dst+N,N]]
    record=read(m["record"],128)
    d=parse(record)
    assert d["status"]==status and d["rows"]==424
    assert [d[k] for k in ("src_y","src_uv","dst_y","dst_uv","lut_buf","photo","tmp")]==[
        SRC,SRC+N,dst,dst+N,m["lut"],m["raw"]+128,dst-2*P]
    assert d["fill_us"]==2120 and d["reg_cal_us"]==550
    assert d["src_sum"]==sum(SOURCE[:P]+SOURCE[N:N+P])
    if profile=="probe":
        assert tags==[0]+[1]*53+[2,3,6]
        assert d["completed"]==3 and d["flags"]==1 and d["read_src_us"]==20100
        assert d["read_dst_us"]==d["lut16_us"]==0 and d["clean_us"]==300
        assert read(dst-2*P,2*P)==bytes(2*P)
    else:
        assert tags==[0]+[1]*53+[2,3,4,5,6]
        assert d["completed"]==15 and d["flags"]==0
        assert d["signature"]==0xb349b24a and d["dst_sum"]==2834560
        assert [d[k] for k in ("read_src_us","read_dst_us","lut16_us","clean_us")]==[
            100,70,1500,80000 if profile=="timeout" else 300]
        from lut_v3_expected import convert
        assert read(dst-2*P,2*P)==convert(read(m["raw"]+128,2*P),
                                         (OUT.parent/"lut-bench/nonlinear.nv65").read_bytes(),65)
    view=b"".join(read(a,N) for a in struct.unpack_from("<II",after,112))
    assert view==(EXPECTED if status==1 else SOURCE)
    held=read(dst,2*N)
    assert held==EXPECTED
    assert call()==0 and read(p,184)==after
    assert prepare(640,424)==before and call()==0 and read(p,184)==before
    assert read(dst,2*N)==held and read(m["record"],128)==record
    s.input(cfg.pool_free,[raw])
    return record,dict(status=status,rows=d["rows"],clean=cleans,stamps=len(tags),
                       view_sha256=sha256(view).hexdigest(),original_unchanged=True,
                       retained=True,bypassed_sizes=4)


def run(out,blob,plan,lang,lang_id,profile):
    label=lang+"-"+profile
    disk=out/(label+".img")
    _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
    cfg=ZfcLoaderConfig()
    s=display_session.Session(f"{out.name}/{label}",firmware_image=RESIDENT,sd_image=disk,
        sd_snapshot=False,fresh=True,icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,"Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
    try:
        s.run_to(INIT_SLEEP_PC,seconds=90)
        cell,base=wait_for_autonomous_load(s,cfg,label=label,max_polls=80)
        assert cell==1
        info={k:v+base-LINK_BASE for k,v in plan.features["dma"].items()}
        record,result=exercise(s,cfg,info,profile)
        s.input(PROP_SET_FN,[PROP_LANGUAGE_ID,lang_id])
        assert int(s.input(PROP_GET_FN,[PROP_LANGUAGE_ID])["registers"]["r0"],16)==lang_id
        s.input(UI_LANG_SYNC_FN,[])
        s.input(CLEAR_BLOCKER_FN,[])
        s.run_for(1)
        s.input(START_APP_FN,[APPMENU_OBJ,1])
        s.run_for(3)
        for name,event in NAV_SEQUENCE:
            s.input(MENU_KEY_FN,[event])
            s.run_for(0.8)
        s.run_for(1)
        png=s.frame("dma")
        er=int.from_bytes(s.remote.memory(cfg.page0_record+32,4),"little")
        assert er==0x64020000+result["status"],hex(er)
        assert int.from_bytes(s.remote.memory(cfg.cell_addr,4),"little")==1
        s.input(MENU_KEY_FN,[KEY_LEFT])
        s.run_for(1)
        assert s.frame("leave").read_bytes()!=png.read_bytes()
    finally:
        s.close()
    fs=Fat32Disk(disk)
    assert fs.read_file("ZFC","WL.LOG")==log_bytes(record)
    assert fs.read_file("ZFC","WL.PAT")==blob and fs.read_file("ZFC","DMA640.BIN")==record
    (s.out/"WL.LOG").write_bytes(log_bytes(record))
    (s.out/"DMA640.BIN").write_bytes(record)
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    print(label,hex(er),"exit and SD OK",flush=True)
    return dict(label=label,scope="synthetic QEMU",er=hex(er),menu_sha256=sha256(png.read_bytes()).hexdigest(),
                copy_reject=0,unmodeled=0,log=log_bytes(record).decode(),record=record.hex(),**result)


if __name__=="__main__":
    blob,plan,_=build()
    out=Path(tempfile.mkdtemp(prefix="dma640-v2-",dir=QEMU/".local"))
    print(out,flush=True)
    rows=[run(out,blob,plan,a,b,p) for (a,b),p in zip(LANGUAGES,("success","probe","timeout"),strict=True)]
    assert len({r["menu_sha256"] for r in rows})==3
    (OUT/"qemu.json").write_text(json.dumps(dict(wlcp_sha256=sha256(blob).hexdigest(),boots=rows),indent=2)+"\n")
