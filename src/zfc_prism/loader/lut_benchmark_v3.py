"""One-shot, version-page-only CPU640 v3 diagnostic for an isolated review card."""
from hashlib import sha256

from ..assembly import constant, invoke
from .card_loader import ZfcLoaderConfig
from .lut_benchmark import NONLINEAR
from .photo_observer import PAGE, _entry, _guard

SIZE = 160*120
SMALL = "4ba5ed672d5d2f3b0f189189ebd0b7666b2ae7504ff21d217c52cc67d2acd35f"
PHOTO = "7dcf268c4a71fbd67c2bc6d87374336046597b10d70e106766495ce9b8a503d1"
SUCCESS = 0x6B030000
ERROR = 0x70000000
LINE = b"B3 M=00000000 C=00000000 P=00000000 I=00000000 G=" + b",".join(
    [b"00000000/00000000/00000000/00000000"] * 7) + b"\r\n"
assert len(LINE) == 302 and LINE.index(b"G=") == 47


def install_v3(plan, kernel, symbols, table, small, photo):
    if not plan.card or sha256(table).hexdigest() != NONLINEAR:
        raise ValueError("Expected private card and pinned NV65 table")
    if sha256(small).hexdigest() != SMALL or sha256(photo).hexdigest() != PHOTO:
        raise ValueError("Expected pinned hard-clamped NV33 and photo")
    if any(v % 2 or not 0 <= v < len(kernel) for v in symbols.values()):
        raise ValueError("Invalid text offset")
    cfg = ZfcLoaderConfig()
    cfg.require_full_symbols()
    lock = plan.alloc(bytes(64), name="lb3_once")
    rec = plan.alloc(bytes(256), name="lb3_record")
    line = plan.alloc(LINE + bytes(18), name="lb3_line")
    binary = plan.alloc(b"A:\\ZFC\\LBCPU.BIN\0", name="lb3_bin")
    log = plan.alloc(b"A:\\ZFC\\WL.LOG\0", name="lb3_log")
    code = plan.alloc(kernel, is_code=True, thumb=True, name="lb3_cpu")
    plan.alloc(bytes(-plan.address % 64), name="lb3_align")
    lut = plan.alloc(table, name="lb3_lut")
    plan.alloc(bytes(-plan.address % 64), name="lb3_pad33")
    lut33 = plan.alloc(small, name="lb3_small")
    plan.alloc(bytes(-plan.address % 64), name="lb3_pad_photo")
    image = plan.alloc(photo, name="lb3_photo")
    if lut33-lut != 1099072 or image-lut33 != 147904:
        raise ValueError("Unexpected embedded asset stride")
    plan.features["bench"] = dict(code=code, record=rec, lut=lut, lock=lock, line=line,
                                  lut33=lut33, photo=image,
                                  stamp=code+symbols["lb2_stamp"])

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
        {constant('r8',lock)}
        {_guard('r8','busy')}
        {constant('r10',cfg.page0_record+32)}
        {constant('r9',1<<24)}
        {constant('r0',cfg.sd_mount_flag)}
        ldrb r0,[r0];
        cmp r0,#0;
        beq report;
        {constant('r0',4*SIZE+63)}
        movs r1,#0;
        {invoke(cfg.pool_alloc)}
        mov r4,r0;
        cmp r0,#0;
        beq report;
        adds r1,r0,#63;
        bcs release;
        bic r1,r1,#63;
        {constant('r0',lut)}
        {constant('r2',rec)}
        {constant('r3',line)}
        {invoke(code+symbols['lb3_main'])}
        mov r9,r0;
    release:
        mov r0,r4;
        {invoke(cfg.pool_free)}
        tst r9,#16777216;
        bne report;
        {export("bin",binary,rec,256,1<<25)}
        {export("log",log,line,len(LINE),1<<26,True)}
    report:
        cmp r9,#0;
        bne failure;
        {constant('r9',SUCCESS)}
        b publish;
    failure:
        {constant('r0',ERROR)}
        orr r9,r9,r0;
    publish:
        str r9,[r10];
        dmb ish;
    busy:
        clrex;
        add sp,#56;
        pop.w {{r0-r12,lr}};
    """, "lb3_page")
