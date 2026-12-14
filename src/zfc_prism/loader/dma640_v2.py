"""One-shot C 1.81 review experiment. The UI only exports a finished record."""
import struct
from hashlib import sha256

from ..assembly import constant, invoke
from .card_loader import ZfcLoaderConfig
from .photo_observer import PAGE, _entry, _guard

SITE = 0x1021625C
N = 640*424
P = 640*16
CAPACITY = 128+4*P+2*N+63
PALETTE = ((206,90,144),(81,192,114),(178,88,70),(94,112,213),
           (190,153,169),(85,134,83),(195,160,98),(97,172,185))


def install(plan, kernel, symbols, table, photo):
    from .lut_benchmark import NONLINEAR
    from .lut_benchmark_v3 import PHOTO
    assert sha256(table).hexdigest()==NONLINEAR
    assert sha256(photo).hexdigest()==PHOTO
    sample=photo[:P]+photo[19200:19200+P]
    marker=[(64 if y>128 else 236,128,128) for y,_,_ in PALETTE]
    palette=b"".join(bytes([y])*4+bytes([u,v])*2 for y,u,v in (*PALETTE,*marker))
    assert len(palette)==128 and len(sample)==2*P
    cfg=ZfcLoaderConfig()
    slot=plan.alloc(struct.pack("<II",0,CAPACITY)+bytes(140),name="bars_slot")
    rec=slot+16
    line=plan.alloc(bytes(292),name="bars_summary")
    path=plan.alloc(b"A:\\ZFC\\DMA640.BIN\0",name="bars_path")
    log=plan.alloc(b"A:\\ZFC\\WL.LOG\0",name="bars_log")
    code=plan.alloc(kernel,is_code=True,thumb=True,name="bars_cpu")
    plan.alloc(bytes(-plan.address % 64),name="bars_align")
    lut=plan.alloc(table,name="bars_lut")
    plan.alloc(bytes(-plan.address % 64),name="bars_gap")
    raw=plan.alloc(palette+sample+bytes(CAPACITY-128-2*P),name="bars_arena")
    worker=code+symbols["dma_bars"]
    plan.features["dma"]=dict(slot=slot,record=rec,lut=lut,raw=raw,worker=worker,
                               stamp=code+symbols["lb2_stamp"],line=line)
    install_hooks(plan, cfg, slot, line, path, log, code, lut, raw, worker,
                  code+symbols["bars_line"], 0x64020000)


def install_hooks(plan, cfg, slot, line, path, log, code, lut, raw, worker, formatter, er):
    """Shared 128-byte report and deferred exporter for DM64 v2 and v3."""
    rec=slot+16
    # At 625a the original task has already loaded r0. It remains live.
    _entry(plan, SITE, "add r1,sp,#0x138; add r2,sp,#0xf8; ldrb r3,[r0]; strb.w r3,[sp,#4];", f"""
        push.w {{r0-r12,lr}};
        add r0,sp,#120;
        {constant('r1',slot)}
        {constant('r2',lut)}
        {constant('r3',raw)}
        {invoke(worker)}
        pop.w {{r0-r12,lr}};
    """, "bars_job")
    # The resident has just created a six-byte status file. Open read/write
    # without truncation, read to EOF and refuse a different prefix or length.
    def export(label, path, buf, size, bit, append=False):
        prefix = f"""
            mov r0,sp;
            add r1,sp,#48;
            movs r2,#7;
            add r3,sp,#40;
            {invoke(cfg.fs_read)}
            {constant('r1',cfg.fs_success)}
            cmp r0,r1;
            bne {label}_bad;
            ldr r0,[sp,#40];
            cmp r0,#6;
            bne {label}_bad;
            ldr r0,[sp,#48];
            {constant('r1',int.from_bytes(b'S=01','little'))}
            cmp r0,r1;
            bne {label}_bad;
            ldrh r0,[sp,#52];
            movw r1,#0x0a0d;
            cmp r0,r1;
            bne {label}_bad;
        """ if append else ""
        return f"""
            mov r0,sp;
            movs r1,#56;
            {invoke(cfg.memset_zero)}
            mov r0,sp;
            {constant('r1',path)}
            {invoke(cfg.fs_set_path)}
            mov r0,sp;
            movw r1,#{2 if append else 0x301};
            movs r2,#0;
            {invoke(cfg.fs_open)}
            {constant('r1',cfg.fs_success)}
            cmp r0,r1;
            bne {label}_failed;
            ldr r7,[sp,#8];
            {prefix}
            movs r0,#0;
            str r0,[sp,#40];
            mov r0,r7;
            {constant('r1',buf)}
            movw r2,#{size};
            add r3,sp,#40;
            {invoke(cfg.fd_write)}
            cmp r0,#0;
            bne {label}_bad;
            ldr r0,[sp,#40];
            movw r1,#{size};
            cmp r0,r1;
            beq {label}_close;
        {label}_bad:
            orr r9,r9,#{bit};
        {label}_close:
            mov r0,r7;
            {invoke(cfg.fd_close)}
            cmp r0,#0;
            beq {label}_done;
        {label}_failed:
            orr r9,r9,#{bit};
        {label}_done:
        """

    _entry(plan, PAGE, "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;", f"""
        push.w {{r0-r12,lr}};
        sub sp,#56;
        {constant('r8',slot+12)}
        {_guard('r8','busy')}
        {constant('r10',cfg.page0_record+32)}
        {constant('r9',er)}
        ldr r0,[r8,#-4];
        cmp r0,#1;
        bne report;
        dmb sy;
        ldr r0,[r8,#16];
        orr r9,r9,r0;
        orr r9,r9,#768;
        {constant('r0',cfg.sd_mount_flag)}
        ldrb r0,[r0];
        cmp r0,#0;
        beq report;
        bic r9,r9,#768;
        {export("binary",path,rec,128,256)}
        ldr r0,[r8,#132];
        cmp r0,#1;
        beq report;
        {constant('r0',rec)}
        {constant('r1',line)}
        {invoke(formatter)}
        {export("text",log,line,292,512,True)}
        tst r9,#512;
        bne report;
        movs r0,#1;
        str r0,[r8,#132];
    report:
        str r9,[r10];
        movs r0,#0;
        dmb sy;
        str r0,[r8];
    busy:
        clrex;
        add sp,#56;
        pop.w {{r0-r12,lr}};
    """, "bars_export")
