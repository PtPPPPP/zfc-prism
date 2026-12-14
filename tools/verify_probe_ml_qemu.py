"""Isolated virtual SDs, synthetic input and host clock. No physical DMA evidence."""
import json
import struct
import tempfile
from pathlib import Path
from hashlib import sha256
from build_probe_ml import build, OUT
from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                     _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from verify_wlcp_qemu import (LANGUAGES, PROP_SET_FN, PROP_GET_FN, PROP_LANGUAGE_ID, UI_LANG_SYNC_FN,
                              CLEAR_BLOCKER_FN, START_APP_FN, APPMENU_OBJ, NAV_SEQUENCE, MENU_KEY_FN, KEY_LEFT)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from read_probe_ml import parse,log_bytes,render,decide
from zfc_prism.wlcp import LINK_BASE


def exercise(s,cfg,m,profile):
    # Inject only host clock values and a simulated encoder return. No test
    # logic in WLCP. The real task dispatch, wrapper and UI run on the guest.
    mem=s.remote.memory
    def word(addr):
        return int.from_bytes(mem(addr,4),'little')
    def put(a,b):
        assert s.remote.command(f"M{a:x},{len(b):x}:"+b.hex())=="OK"
    raw=int(s.input(cfg.pool_alloc,[512,0])["registers"]["r0"],16)
    assert raw
    desc=raw+128
    heap=[int(s.input(fn,[1])["registers"]["r0"],16) for fn in (0x1020dac4,0x1020dae6)]
    out=dict(heap=heap)
    for i in (8,9):
        base=0xc1d8cde0+i*0x2f70
        out[str(i)]=[word(base+off) for off in (0x2c,0x1c,0x2f34)]
    print("native counters",out,flush=True)
    shapes=[(4176,2784,4176,4224*2816),(160,120,160,160*120),
            (640,424,640,640*424),(1620,1080,1664,1664*1080),
            (5568,3712,5568,5568*3712), (160,120,160,160*120),
            (640,424,640,640*424),(1620,1080,1664,1664*1080)]
    events=shapes*2+shapes[:2] if profile=="limit" else shapes
    for i,(w,h,stride,gap) in enumerate(events,1):
        y=0xf6bae800 if w>2000 else 0xcea00000
        kind=0x42181803 if i%2==0 else 0x42181801
        # 1019fd9a is an existing BX LR, used as inert notify callback.
        msg=bytes(12)+struct.pack("<4I",0x1019fd9b,kind,desc,desc)
        buf=struct.pack("<BxHH6x4I",1,w,h,stride,stride,y,y+gap)+bytes(196)
        put(raw,msg)
        put(desc,buf)
        tags=[]
        calls=[]
        def capture(remote,r):
            if int(r["r15"],16)==0x10216206:
                assert int(r['r0'],16)==raw and int(r['r1'],16)==int(i%2==0)
                assert mem(desc,len(buf))==buf
                calls.append(i)
                regs=bytearray.fromhex(remote.command('g'))
                struct.pack_into('<I',regs,0,int(profile!="failure" or i!=1))
                struct.pack_into('<I',regs,60,int(r['r14'],16)&~1)
                assert remote.command('G'+regs.hex())=='OK'
                return dict(stock_return_simulated=True)
            tag=int(r['r4'],16)
            tags.append(tag)
            t=2**32-1000+(i-1)*100000+[0,12,15012+i*1000,15016+i*1000,6][tag]
            put(int(r['r13'],16),struct.pack('<Q',t))
            return dict(synthetic_time=t)
        s.input(0x10216314,[raw],observe=[0x10216206,m['stamp']],capture=capture)
        assert calls==[i] and [v for v in tags if v!=4]==([0,1,2,3] if i<=16 else [])
        assert mem(raw,len(msg))==msg and mem(desc,len(buf))==buf
    out.update(count=min(len(events),16),dropped=max(0,len(events)-16),
               expected=mem(m['slot']+20,16*112),unchanged_descriptors=True,encodes=len(events))
    print(profile,"count",word(m["slot"]+4),"first row",struct.unpack("<28I",out["expected"][:112]),flush=True)
    s.input(cfg.pool_free,[raw])
    return None,out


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
        info={k:v+base-LINK_BASE for k,v in plan.features["ml"].items()}
        record,result=exercise(s,cfg,info,profile)
        assert s.remote.memory(info["record"],1824)==bytes(1824)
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
        assert er==0x4d4c0000+result["count"],hex(er)
        assert int.from_bytes(s.remote.memory(cfg.cell_addr,4),"little")==1
        s.input(MENU_KEY_FN,[KEY_LEFT])
        s.run_for(1)
        assert s.frame("leave").read_bytes()!=png.read_bytes()
    finally:
        s.close()
    fs=Fat32Disk(disk)
    record=fs.read_file("ZFC","PRBML.BIN")
    report=parse(record,fs.read_file("ZFC","WL.LOG"))
    assert report["count"]==result["count"] and report["dropped"]==result["dropped"]
    assert record[32:]==result.pop("expected")
    print(render(report),flush=True)
    assert report["rows"][0]["result"]==int(profile!="failure")
    assert all(r["flags"]==0 for r in report["rows"])
    assert all(r["orig_encode_us"]==15000+r["seq"]*1000 for r in report["rows"])
    assert all(r["probe_us"]==16 for r in report["rows"])
    for row in report["rows"]:
        assert [row["pool1_free"],row["pool1_max"]]==result["heap"]
        for i in (8,9):
            assert [row[f"pool{i}_{k}"] for k in ("total","free","reclaim")]==result[str(i)]
    for name,wh in (("M",(4176,2784)),("L",(5568,3712))):
        r=next(r for r in report["rows"] if r["kind"]==name)
        assert (r["width"],r["height"])==wh and r["uv_gap"]==((4224*2816) if name=="M" else 5568*3712)
    assert ("暂不选池" in decide(report)["recommendation"])==(profile!="pair")
    assert fs.read_file("ZFC","WL.LOG")==log_bytes(record)
    assert fs.read_file("ZFC","WL.PAT")==blob and fs.read_file("ZFC","PRBML.BIN")==record
    (s.out/"WL.LOG").write_bytes(log_bytes(record))
    (s.out/"PRBML.BIN").write_bytes(record)
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    print(label,hex(er),"exit and SD OK",flush=True)
    return dict(label=label,scope="synthetic QEMU",er=hex(er),menu_sha256=sha256(png.read_bytes()).hexdigest(),
                copy_reject=0,unmodeled=0,log=log_bytes(record).decode(),record=record.hex(),**result)


if __name__=="__main__":
    blob,plan,_=build()
    out=Path(tempfile.mkdtemp(prefix="probe-ml-",dir=QEMU/".local"))
    print(out,flush=True)
    rows=[run(out,blob,plan,a,b,p) for (a,b),p in zip(LANGUAGES,("pair","limit","failure"),strict=True)]
    assert len({r["menu_sha256"] for r in rows})==3
    (OUT/"qemu.json").write_text(json.dumps(dict(wlcp_sha256=sha256(blob).hexdigest(),boots=rows),indent=2)+"\n")
