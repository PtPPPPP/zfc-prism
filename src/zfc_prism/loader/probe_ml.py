"""Read-only IMPJPGCO observer. No new initializers and no DMA edits."""
from ..assembly import assemble, constant, invoke, jump
from .photo_observer import _entry, _guard, PAGE
from .card_loader import ZfcLoaderConfig

SITE=0x10216346
ER=0x4d4c0000
SIZE=1824


def install(plan,kernel,symbols):
    cfg=ZfcLoaderConfig()
    slot=plan.alloc(bytes(1812),name="ml_slot")
    rec=plan.alloc(bytes(SIZE),name="ml_report")
    line=plan.alloc(bytes(52),name="ml_summary")
    path=plan.alloc(b"A:\\ZFC\\PRBML.BIN\0",name="ml_path")
    log=plan.alloc(b"A:\\ZFC\\WL.LOG\0",name="ml_log")
    code=plan.alloc(kernel,is_code=True,thumb=True,name="ml_cpu")
    worker=code+symbols["ml_call"]
    formatter=code+symbols["ml_freeze"]
    plan.features["ml"]=dict(slot=slot,record=rec,line=line,worker=worker,freeze=formatter,
                             stamp=code+symbols["lb2_stamp"])
    # Both 1801 and 1803 converge here. r1 is the early flag, r5 the message.
    # The original success conditional assigns r6 to r4. Preserve the shared
    # notification epilogue (including the 1802 path) at 0x10216350.
    entry=plan.address
    body=assemble(f"""
        mov r2,r1; mov r1,r5;
        {constant('r0',slot)}
        {invoke(worker)}
        cbz r0,notify;
        mov r4,r6;
    notify:
        {constant('r12',0x10216351)}
        bx r12;
    """,entry)
    plan.alloc(body,is_code=True,thumb=True,name="ml_job")
    expected=assemble("mov r0,r5; bl 0x10216206; cbz r0,done; mov r4,r6; done: nop;",SITE)[:10]
    plan.edit(SITE,jump(SITE,entry,length=10),"ml_job",expected=expected,is_code=True,thumb=True)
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
        {constant('r9',ER)}
        {constant('r0',slot)}
        {constant('r1',rec)}
        {constant('r2',line)}
        {invoke(formatter)}
        cmp r0,#0;
        beq report;
        orr r9,r9,r0;
        orr r9,r9,#768;
        {constant('r0',cfg.sd_mount_flag)}
        ldrb r0,[r0];
        cmp r0,#0;
        beq report;
        bic r9,r9,#768;
        {export("binary",path,rec,SIZE,256)}
        ldr r0,[r8,#4];
        cmp r0,#1;
        beq report;
        {export("text",log,line,49,512,True)}
        tst r9,#512;
        bne report;
        movs r0,#1;
        str r0,[r8,#4];
    report:
        str r9,[r10];
        movs r0,#0;
        dmb sy;
        str r0,[r8];
    busy:
        clrex;
        add sp,#56;
        pop.w {{r0-r12,lr}};
    """, "ml_export")
