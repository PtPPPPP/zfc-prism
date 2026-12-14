"""Isolated virtual SDs, synthetic input and host clock. No physical DMA evidence."""
import json
import struct
import tempfile
from pathlib import Path
from hashlib import sha256
from build_m8 import build, OUT
from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                     _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from verify_wlcp_qemu import (LANGUAGES, PROP_SET_FN, PROP_GET_FN, PROP_LANGUAGE_ID, UI_LANG_SYNC_FN,
                              CLEAR_BLOCKER_FN, START_APP_FN, APPMENU_OBJ, NAV_SEQUENCE, MENU_KEY_FN, KEY_LEFT)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.wlcp import LINK_BASE


import types
from zfc_prism.loader.m8 import SIZE

# Increase only the host diagnostic recorder capacity for 696 x 4 stamps.
# No breakpoint, clock replacement or fake hardware handler is in the WLCP.
def long_trace():
    fn=display_session.call
    code=fn.__code__
    if 256 in code.co_consts:
        code=code.replace(co_consts=tuple(5000 if v==256 else v for v in code.co_consts))
        g=types.FunctionType(code,fn.__globals__,fn.__name__,fn.__defaults__)
        g.__kwdefaults__=fn.__kwdefaults__
        display_session.call=g


def words(*args):
    return struct.pack(f"<{len(args)}I",*args)


def exercise(s,cfg,m,profile):
    long_trace()
    raw=int(s.input(cfg.pool_alloc,[1024,0])['registers']['r0'],16)
    assert raw
    desc,ctx,table=raw+128,raw+400,raw+600
    mem=s.remote.memory
    def word(a):
        return int.from_bytes(mem(a,4),'little')
    def put(a,b):
        assert s.remote.command(f'M{a:x},{len(b):x}:'+b.hex())=='OK'
    pool=0xc1da4960
    orig=mem(0xc1809064,32)
    before=word(pool+28)
    assert before==3
    held=[]
    if profile=='low':
        for i in range(2):
            held.append(int(s.input(0x10126776,[pool,0])['registers']['r0'],16))
        assert word(pool+28)==1
    # Model an active pool 9 source, reserving the real first slot in QEMU only.
    src_pool=pool+0x2f70
    source=int(s.input(0x10126776,[src_pool,0])['registers']['r0'],16)
    y=word(source)
    assert y==0xf6bae800
    put(y,bytes(range(128)))
    put(y+20668416,bytes([128])*128)
    put(0xc1809064,words(0,ctx,table)+bytes(20))
    put(table,words(0,0,0x10054db3))
    clock=2**32-10000
    counts=[]
    for i,(w,h,pitch,gap) in enumerate([(4176,2784,4224,20668416),(640,424,640,271360),
                                          (4176,2784,4224,20668416) if profile in ("normal","error") else (5568,3712,5568,20668416),(160,120,160,19200)]):
        src=y if w>2000 else 0xcea00000
        buf=struct.pack('<BxHH6x4I',1,w,h,pitch,pitch,src,src+gap)
        put(desc,buf+bytes(224-len(buf)))
        put(raw,bytes(12)+words(0x1021640b,0x42181801,desc,0))
        bound=[]
        stamps=[]
        def capture(remote,r):
            nonlocal clock
            pc=int(r['r15'],16)
            a,b,c,d=(int(r['r'+str(k)],16) for k in range(4))
            if pc==m['lb2_stamp']:
                tag=int(r['r4'],16)
                stamps.append(tag)
                if tag==21 and i==2: clock+=600  # synthetic pool-1 delay
                clock+={8:75,9:580,10:3000,11:570,12:10}.get(tag,4)
                if profile=="timeout" and tag==9 and len(stamps)>14:
                    clock+=3500000
                put(int(r['r13'],16),struct.pack('<Q',clock))
                return {}
            rc=1
            if pc==0x1019f274:
                bound.append(list(struct.unpack('<II',mem(b+112,8))))
                assert word(b+120)==word(b+124)==pitch
            if pc==0x1011ab98:
                assert b==5 and d==1000
                put(c,words(1))
                failed=not i and (profile=="error" or (profile=="retry" and len(bound)==1))
                put(desc+64,bytes([int(failed)]))
                put(desc+72,words(0 if failed else 123456))
                clock+=29358
            if pc==0x10054db2:
                rc=int(not (profile=='retry' and i==0 and len(bound)==1))
            regs=bytearray.fromhex(remote.command('g'))
            struct.pack_into('<I',regs,0,rc)
            struct.pack_into('<I',regs,60,0x10054db4)
            assert remote.command('G'+regs.hex())=='OK'
            return {}
        # Synthetic queue boundary. Stock dispatch, configuration call site,
        # wait loop, notification, LUT, clock reads and allocator lists execute.
        s.input(m["m8_start"],[m["slot"],raw],observe=[m['lb2_stamp']],capture=capture)
        res=s.input(0x10216314,[raw],seconds=200,
            observe=[m['lb2_stamp'],0x1019f13a,0x1019f238,0x1011ab88,0x10054db2,
                     0x1019f274,0x1019f4d4,0x1011ab98,0x1019f1aa,0x1011ab80],capture=capture)
        audit=struct.unpack('<32I',mem(m['slot']+1812,128))
        print(profile,i,len(stamps),bound,audit,flush=True)
        assert not res['observation_limit_reached']
        assert mem(desc,28)==buf and mem(y,128)==bytes(range(128))
        assert word(pool+28)==(1 if held else 3)
        out=audit[7] if not i and profile in ('retry','normal','error') else src
        assert bound==[[out,out+gap]]*(2 if not i and profile=='retry' else 1)
        detail=struct.unpack('<28I',mem(m['wire']+91136+i*112,112))
        assert detail[1:4]==(len(bound),*bound[-1])
        if i==2:
            assert detail[0]==(2 if w==4176 else 4) and not detail[4] and detail[8]>=600
        if not i:
            assert audit[0]==dict(retry=1,normal=1,low=2,timeout=6,error=8)[profile]
            if not held:
                assert audit[2:7]==(2,3,2,2,3)
            if profile in ('normal','retry','error'):
                passes=1+(profile=='retry')
                assert audit[16:18]==(passes,passes) and audit[12]==2784
                assert audit[23]==int(profile=='error') and audit[28]==1
                assert detail[23]==int(profile in ('error','retry'))
                assert mem(out,128)!=mem(src,128)
        counts.append(dict(geometry=[w,h],submit=bound,timestamps=len(stamps)))
    put(0xc1809064,orig)
    for slot in held:
        s.input(0x10126782,[pool,slot])
    s.input(0x10126782,[src_pool,source])
    s.input(cfg.pool_free,[raw])
    assert word(pool+28)==word(src_pool+28)==3
    return dict(calls=counts,status=audit[0],pool_after=word(pool+28))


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
        m={k:v+base-LINK_BASE for k,v in plan.features["m8"].items()}
        result=exercise(s,cfg,m,profile)
        trace=[]
        def capture(remote,r):
            pc=int(r['r15'],16)
            args=[int(r['r'+str(k)],16) for k in range(3)]
            if pc==0x1002c1e4 and args[0] in (m['wire'],m['text']):
                trace.append(['clean',*args[:2]])
            if pc==cfg.fd_write and args[1] in (m['wire'],m['text']):
                trace.append(['write',*args[1:]])
            return {}
        diag=dict(observe=[0x1002c1e4,cfg.fd_write],capture=capture)
        s.input(PROP_SET_FN,[PROP_LANGUAGE_ID,lang_id])
        assert int(s.input(PROP_GET_FN,[PROP_LANGUAGE_ID])["registers"]["r0"],16)==lang_id
        s.input(UI_LANG_SYNC_FN,[])
        s.input(CLEAR_BLOCKER_FN,[])
        s.run_for(1)
        s.input(START_APP_FN,[APPMENU_OBJ,1])
        s.run_for(3)
        for name,event in NAV_SEQUENCE:
            s.input(MENU_KEY_FN,[event],**diag)
            if name!='open_fw_version': s.run_for(0.8)
        if not trace:
            s.run_to(0x104d0316,seconds=40,**diag)
        s.run_for(1)
        png=s.frame('m8')
        er=int.from_bytes(s.remote.memory(cfg.page0_record+32,4),'little')
        print(label,hex(er),trace,flush=True)
        assert er==0x4d380004+(result['status']<<12)
        assert trace==[['clean',m['wire'],SIZE],['write',m['wire'],SIZE],
                       ['clean',m['text'],1024],['write',m['text'],900]]
        expected=s.remote.memory(m['wire'],SIZE)
        assert s.remote.memory(m['text'],900).startswith(b'M82 ')
        line=s.remote.memory(m['text'],900)
        assert int.from_bytes(s.remote.memory(cfg.cell_addr,4),'little')==1
        s.input(MENU_KEY_FN,[KEY_LEFT])
        s.run_for(1)
        assert s.frame("leave").read_bytes()!=png.read_bytes()
    finally:
        s.close()
    fs=Fat32Disk(disk)
    data=fs.read_file("ZFC","M8.BIN")
    log=fs.read_file("ZFC","WL.LOG")
    assert data==expected and log==b'S=01\r\n'+line and fs.read_file("ZFC","WL.PAT")==blob
    dev=(s.out/"devices.log").read_text(errors="replace")
    assert not any(k in dev for k in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
    (OUT/(profile+'.bin')).write_bytes(data)
    (OUT/(profile+'.log')).write_bytes(log)
    return dict(label=label,scope="synthetic QEMU",er=hex(er),menu_sha256=sha256(png.read_bytes()).hexdigest(),
        binary_sha256=sha256(data).hexdigest(),log_sha256=sha256(log).hexdigest(),
        copy_reject=0,unmodeled=0,trace=trace,bytes_equal=True,**result)


if __name__=="__main__":
    blob,plan,_=build()
    out=Path(tempfile.mkdtemp(prefix="m8-v2-",dir=QEMU/".local"))
    print(out,flush=True)
    from concurrent.futures import ThreadPoolExecutor
    long_trace()
    profiles=list(zip(LANGUAGES,("low","timeout","retry"),strict=True))+[(LANGUAGES[0],"normal"),(LANGUAGES[1],"error")]
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(lambda v: run(out,blob,plan,*v[0],v[1]),profiles))
    assert len({r["menu_sha256"] for r in rows[:3]})==3
    (OUT/"qemu.json").write_text(json.dumps(dict(wlcp_sha256=sha256(blob).hexdigest(),boots=rows),indent=2)+"\n")
