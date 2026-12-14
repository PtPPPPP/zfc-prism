"""One-shot C 1.81 review experiment. The UI only exports a finished record."""
import struct
from hashlib import sha256

from ..assembly import constant, invoke
from .card_loader import ZfcLoaderConfig
from .photo_observer import PAGE, _entry, _guard

SITE = 0x1021625C
N = 640*424
CAPACITY = 2*N+63
TABLE_SHA = "d2a77631a61c847521e6830b882758a3e03bb8b94aafc44e19709ca58ed8f552"


def install(plan, kernel, symbols, table):
    assert sha256(table).hexdigest() == TABLE_SHA
    cfg = ZfcLoaderConfig()
    slot = plan.alloc(struct.pack("<II", 0, CAPACITY)+bytes(72), name="dma_slot")
    path = plan.alloc(b"A:\\ZFC\\DMA640.BIN\0", name="dma_path")
    code = plan.alloc(kernel, is_code=True, thumb=True, name="dma_cpu")
    plan.alloc(bytes(-plan.address % 64), name="dma_align")
    lut = plan.alloc(table, name="dma_lut")
    raw = plan.alloc(bytes(CAPACITY), name="dma_arena")
    worker = code+symbols["dma640"]
    plan.features["dma"] = dict(slot=slot, record=slot+16, lut=lut, raw=raw,
                                worker=worker, stamp=code+symbols["lb2_stamp"])
    # At 625a the original task has already loaded r0. It remains live.
    _entry(plan, SITE, "add r1,sp,#0x138; add r2,sp,#0xf8; ldrb r3,[r0]; strb.w r3,[sp,#4];", f"""
        push.w {{r0-r12,lr}};
        add r0,sp,#120;
        {constant('r1',slot)}
        {constant('r2',lut)}
        {constant('r3',raw)}
        {invoke(worker)}
        pop.w {{r0-r12,lr}};
    """, "dma_job")
    _entry(plan, PAGE, "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;", f"""
        push.w {{r0-r12,lr}};
        sub sp,#56;
        {constant('r8',slot+12)}
        {_guard('r8','busy')}
        {constant('r10',cfg.page0_record+32)}
        {constant('r9',0x64000000)}
        ldr r0,[r8,#-4];
        cmp r0,#1;
        bne report;
        dmb sy;
        ldr r0,[r8,#16];
        orr r9,r9,r0;
        orr r9,r9,#256;
        {constant('r0',cfg.sd_mount_flag)}
        ldrb r0,[r0];
        cmp r0,#0;
        beq report;
        mov r0,sp;
        movs r1,#56;
        {invoke(cfg.memset_zero)}
        mov r0,sp;
        {constant('r1',path)}
        {invoke(cfg.fs_set_path)}
        mov r0,sp;
        movw r1,#0x301;
        movs r2,#0;
        {invoke(cfg.fs_open)}
        {constant('r1',cfg.fs_success)}
        cmp r0,r1;
        bne report;
        ldr r7,[sp,#8];
        movs r0,#0;
        str r0,[sp,#40];
        mov r0,r7;
        add r1,r8,#4;
        movs r2,#64;
        add r3,sp,#40;
        {invoke(cfg.fd_write)}
        mov r6,r0;
        mov r0,r7;
        {invoke(cfg.fd_close)}
        orrs r0,r6;
        bne report;
        ldr r0,[sp,#40];
        cmp r0,#64;
        bne report;
        bic r9,r9,#256;
    report:
        str r9,[r10];
        movs r0,#0;
        dmb sy;
        str r0,[r8];
    busy:
        clrex;
        add sp,#56;
        pop.w {{r0-r12,lr}};
    """, "dma_export")
