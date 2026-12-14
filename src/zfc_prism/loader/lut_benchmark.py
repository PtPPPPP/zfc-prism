"""Isolated one-shot synthetic NV16 benchmark. The sole hook is the version page."""
from hashlib import sha256
import struct

from ..assembly import constant, invoke
from .card_loader import ZfcLoaderConfig
from .photo_observer import _entry, _guard, PAGE

SIZE = 640*424
MAGIC = 0x31424C5A
SUCCESS = 0x6B000000
FAILURE = 0x6F000000
NONLINEAR = "ae3e580573cb409e6f3c30f44e6de630692196ada1c1c5ddfdd9e22e50c05319"


def decode(data):
    if len(data) != 64:
        raise ValueError("Expected exactly 64 bytes")
    words = struct.unpack("<16I", data)
    check = 0
    for v in words[:-1]:
        check = (check*33+v) & 0xffffffff
    if check != words[-1] or words[:5] != (MAGIC,640,424,SIZE,100000) or words[6] != SIZE:
        raise ValueError("Invalid CPU benchmark record")
    if words[14] != 0xb6daf496:
        raise ValueError("Private output differs from the fixed CPU640 reference")
    elapsed, clean, total = words[7:10]
    start, end = struct.unpack_from("<QQ",data,40)
    if (not elapsed or end-start != elapsed or total >= words[4]
            or words[5]+elapsed+clean > total):
        raise ValueError("Incomplete or inconsistent benchmark interval")
    return dict(process_us=elapsed,clean_us=clean,setup_us=words[5],total_us=total,
                l_process_estimate_us=round(elapsed*5568*3712/SIZE),
                output_check=hex(words[14]),er=f"{SUCCESS+elapsed:08X}")


def install_benchmark(plan, kernel, offset, table):
    if not plan.card or not 0 <= offset < len(kernel) or offset % 2:
        raise ValueError("Invalid isolated CPU test")
    # Hard-pin the generated table (including the 64 offset triples).
    if sha256(table).hexdigest() != NONLINEAR:
        raise ValueError("Unexpected baked NV65 data")
    cfg=ZfcLoaderConfig()
    cfg.require_full_symbols()
    lock=plan.alloc(bytes(64),name="lb_once")
    record=plan.alloc(bytes(64),name="lb_record")
    name=plan.alloc(b"A:\\ZFC\\LBCPU.BIN\0",name="lb_name")
    code=plan.alloc(kernel,is_code=True,thumb=True,name="lb_cpu")
    plan.alloc(bytes(-plan.address%64),name="lb_align")
    lut=plan.alloc(table,name="lb_lut")
    plan.features["bench"]=dict(code=code,record=record,lut=lut,lock=lock)
    _entry(plan,PAGE,"push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",f"""
        push.w {{r0-r12,lr}};
        sub sp,#48;
        {constant('r8',lock)}
        {_guard('r8','busy')}
        {constant('r10',cfg.page0_record+32)}
        {constant('r9',FAILURE)}
        {constant('r0',cfg.sd_mount_flag)}
        ldrb r0,[r0];
        cmp r0,#0;
        beq fail;
        {constant('r0',4*SIZE+63)}
        movs r1,#0;
        {invoke(cfg.pool_alloc)}
        mov r4,r0;
        cmp r0,#0;
        beq alloc_failed;
        adds r1,r0,#63;
        bcs invalid;
        bic r1,r1,#63;
        {constant('r0',lut)}
        {constant('r6',record)}
        mov r2,r6;
        {invoke(code+offset)}
        mov r5,r0;
        b free;
    invalid:
        movs r5,#1;
    free:
        mov r0,r4;
        {invoke(cfg.pool_free)}
        add r9,r5;
        cmp r5,#0;
        bne fail;
        mov r0,sp;
        movs r1,#44;
        {invoke(cfg.memset_zero)}
        mov r0,sp;
        {constant('r1',name)}
        {invoke(cfg.fs_set_path)}
        mov r0,sp;
        movw r1,#0x301;
        movs r2,#0;
        {invoke(cfg.fs_open)}
        adds r9,#7;
        {constant('r1',cfg.fs_success)}
        cmp r0,r1;
        bne fail;
        ldr r7,[sp,#8];
        mov r0,r7;
        mov r1,r6;
        movs r2,#64;
        add r3,sp,#40;
        {invoke(cfg.fd_write)}
        mov r0,r7;
        {invoke(cfg.fd_close)}
        adds r9,#1;
        cmp r0,#0;
        bne fail;
        ldr r0,[sp,#40];
        cmp r0,#64;
        bne fail;
        {constant('r9',SUCCESS)}
        ldr r0,[r6,#28];
        add r9,r0;
        b fail;
    alloc_failed:
        adds r9,#1;
    fail:
        str r9,[r10];
        dmb ish;
    busy:
        clrex;
        add sp,#48;
        pop.w {{r0-r12,lr}};
    ""","lb_version_page")
