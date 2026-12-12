"""SD table initialization for the C 1.81 photo LUT. No JPEG hook is installed."""
from ..assembly import assemble, constant, invoke
from ..plan import Plan
from .card_loader import ZfcLoaderConfig

LUT_BYTES = 17**3 * 3
LUT_PATH = b"A:\\ZFC\\LUT.BIN\0"
READY, OPEN_FAILED, WRONG_LENGTH, IO_FAILED = range(1, 5)


def install_photo_table(plan: Plan):
    """Initialize a private RGB8 table. Consumers may read it only when status is READY."""
    if not plan.card:
        raise ValueError("Photo table initialization requires an SD module")
    cfg = ZfcLoaderConfig()
    cfg.require_full_symbols()
    status = plan.alloc(bytes(4), name="photo_table_status")
    # A separate surplus byte detects trailing data, including a full-sized short read.
    table = plan.alloc(bytes(LUT_BYTES + 1), name="photo_table_storage")
    path = plan.alloc(LUT_PATH, name="photo_table_path")
    entry = plan.address
    code = assemble(f"""
        push {{r4-r8, lr}};
        sub sp, #48;
        {constant('r4', status)}
        movs r0, #0;
        str r0, [r4];
        mov r0, sp;
        movs r1, #40;
        {invoke(cfg.memset_zero)}
        mov r0, sp;
        {constant('r1', path)}
        {invoke(cfg.fs_set_path)}
        mov r0, sp;
        movs r1, #0;
        movs r2, #0;
        {invoke(cfg.fs_open)}
        {constant('r8', cfg.fs_success)}
        movs r7, #{OPEN_FAILED};
        cmp r0, r8;
        bne done;
        {constant('r5', table)}
        movw r6, #{LUT_BYTES + 1};
    read_more:
        mov r0, sp;
        mov r1, r5;
        mov r2, r6;
        add r3, sp, #40;
        {invoke(cfg.fs_read)}
        movs r7, #{IO_FAILED};
        cmp r0, r8;
        bne close_file;
        ldr r0, [sp, #40];
        cmp r0, r6;
        bhi close_file;
        movs r7, #{WRONG_LENGTH};
        cmp r0, #0;
        beq at_eof;
        adds r5, r5, r0;
        subs r6, r6, r0;
        bne read_more;
        b close_file;
    at_eof:
        cmp r6, #1;
        bne close_file;
        movs r7, #{READY};
    close_file:
        mov r0, sp;
        {invoke(cfg.fs_close)}
        cmp r0, r8;
        beq done;
        movs r7, #{IO_FAILED};
    done:
        str r7, [r4];
        add sp, #48;
        pop {{r4-r8, pc}};
    """, entry)
    plan.alloc(code, is_code=True, thumb=True, name="photo_table_init")
    plan.on_load(entry)
    plan.features["photo_table"] = dict(status=status, table=table, entry=entry, code_bytes=len(code))


def install_photo_worker(plan: Plan, kernel: bytes, entry_offset: int):
    """Install the SD reader and explicit NV16 worker without registering a camera callback."""
    if entry_offset < 0 or entry_offset % 2 or entry_offset >= len(kernel):
        raise ValueError("Invalid Thumb entry in the photo kernel")
    install_photo_table(plan)
    fields = plan.features["photo_table"]
    target = plan.alloc(kernel, is_code=True, thumb=True, name="photo_nv16_kernel") + entry_offset
    entry = plan.address
    code = assemble(f"""
        mov r2, r0;
        {constant('r1', fields['status'])}
        ldr r0, [r1];
        cmp r0, #{READY};
        bne inactive;
        {constant('r0', fields['table'])}
        movw r1, #{LUT_BYTES};
        b.w #{target};
    inactive:
        movs r0, #0;
        bx lr;
    """, entry)
    plan.alloc(code, is_code=True, thumb=True, name="photo_nv16_if_ready")
    plan.features["photo_worker"] = dict(entry=entry)
