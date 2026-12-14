"""Read-only JPEG request telemetry for C 1.81. No pixel access or encoder I/O."""
import struct

from ..assembly import assemble, constant, invoke, jump
from ..plan import Plan
from .card_loader import ZfcLoaderConfig

PREPARE = 0x10125888
PREPARE_CO = 0x10216532
PRODUCE = 0x1009793C
EXIF_WIDTH = 0x102D2AD8
PAGE = 0x104D030C
CLOCK = 0x101D6708
PATH = b"A:\\ZFC\\JP4_00.BIN\0"
LIMIT = 32
HEADER = struct.Struct("<4sIII")
RECORD = struct.Struct("<Q8I")
FIELDS = ("time_us", "descriptor", "mode", "width", "height",
          "stride0", "stride1", "plane0", "plane1")
SOURCES = {0: "prepare", 1: "surface", 2: "exif_width", 3: "prepare_co"}
ER_BASE = 0x4A400000


def export_name(count: int) -> str:
    if not 0 <= count <= LIMIT:
        raise ValueError("Invalid event count")
    return f"JP4_{count:02X}.BIN"


def _stage(number):
    return f"add.w r0, r9, #{number * 256}; str r0, [r10];"


def decode_observations(data: bytes) -> dict:
    """Validate a complete export. Never infer chroma order or ownership from pointers."""
    if len(data) < HEADER.size:
        raise ValueError("Missing JPEG observation header")
    magic, size, count, lost = HEADER.unpack_from(data)
    if magic not in (b"JPO1", b"JPO2", b"JPO4") or size != RECORD.size or lost > 1:
        raise ValueError("Invalid JPEG observation header")
    if count > LIMIT or (magic == b"JPO1" and not count) or len(data) != HEADER.size + count * size:
        raise ValueError("Invalid JPEG observation length")
    rows = [dict(zip(FIELDS, values, strict=True)) for values in RECORD.iter_unpack(data[HEADER.size:])]
    if any(b["time_us"] < a["time_us"] for a, b in zip(rows, rows[1:])):
        raise ValueError("JPEG observation clock moved backwards")
    if magic in (b"JPO2", b"JPO4"):
        for row in rows:
            source, row["mode"] = divmod(row["mode"], 256)
            if source not in SOURCES or (magic == b"JPO2" and source == 3):
                raise ValueError("Unknown JPEG observation source")
            row["source"] = SOURCES[source]
            if source == 2:
                row["selector"] = row.pop("mode")
                for key in ("height", "stride0", "stride1", "plane0", "plane1"):
                    if row.pop(key):
                        raise ValueError("Unexpected EXIF observation field")
    return dict(version=magic.decode(), lost=bool(lost), records=rows)


def _guard(reg, busy):
    # One attempt only. Never stall a camera task on another writer or UI invocation.
    return f"""
        ldrex r2, [{reg}];
        cmp r2, #0;
        bne {busy};
        movs r2, #1;
        strex r3, r2, [{reg}];
        cmp r3, #0;
        bne {busy};
        dmb ish;
    """


def _entry(plan, site, prologue, body, name):
    displaced = assemble(prologue, site)
    entry = plan.address
    code = assemble(f"""
        {body}
        {prologue}
        {constant('r12', (site + len(displaced)) | 1)}
        bx r12;
    """, entry)
    plan.alloc(code, is_code=True, thumb=True, name=name)
    plan.edit(site, jump(site, entry, length=len(displaced)), name,
              expected=displaced, is_code=True, thumb=True)


def _capture(state, header, inputs, fields, *, guard="", row_size=RECORD.size):
    return f"""
        push.w {{r0-r8,lr}};
        {inputs}
        {constant('r4', state)}
        {_guard('r4', 'busy')}
        {guard}
        ldr r6, [r4, #4];
        cmp r6, #{LIMIT};
        bhs full;
        {constant('r7', header + HEADER.size)}
        {"movs" if row_size <= 255 else "movw"} r2, #{row_size};
        mla r7, r6, r2, r7;
        mov r0, r7;
        {invoke(CLOCK)}
        {fields}
        adds r6, #1;
        dmb ish;
        str r6, [r4, #4];
        b release;
    full:
        movs r0, #1;
        str r0, [r4, #8];
    release:
        movs r0, #0;
        dmb ish;
        str r0, [r4];
        b resume;
    busy:
        clrex;
        movs r0, #1;
        str r0, [r4, #8];
    resume:
        pop.w {{r0-r8,lr}};
    """


def install_photo_observer(plan: Plan):
    if not plan.card:
        raise ValueError("JPEG observer requires an SD module")
    cfg = ZfcLoaderConfig()
    cfg.require_full_symbols()
    # Private state: producer guard, committed count, sticky loss, export guard,
    # verified count plus one, verified loss flag. Published rows are never recycled or mutated.
    state = plan.alloc(bytes(64), name="jpeg_observer_state")
    initial = HEADER.pack(b"JPO4", RECORD.size, 0, 0)
    header = plan.alloc(initial + bytes(LIMIT * RECORD.size),
                        name="jpeg_observations")
    path = plan.alloc(PATH, name="jpeg_observer_path")
    # Separate the zero-count export from subsequent snapshots. Do not assume
    # a cause for the V3 readback discrepancy, or change global cache settings.
    plan.alloc(bytes(-plan.address % 64), name="jpeg_align")
    empty = plan.alloc(initial + bytes(64 - len(initial)), name="jpeg_empty_export")
    scratch = plan.alloc(bytes(HEADER.size + LIMIT * RECORD.size + 1), name="jpeg_verify_buffer")
    plan.features["jpeg_observer"] = dict(state=state, header=header)
    planes = """
        ldr r0, [r5, #20];
        str r0, [r7, #32];
        ldr r0, [r5, #24];
        str r0, [r7, #36];
    """
    task_fields = """
        str r5, [r7, #8];
        ldrb r0, [r5];
        {tag}
        str r0, [r7, #12];
        ldrh r0, [r5, #2];
        str r0, [r7, #16];
        ldrh r0, [r5, #4];
        str r0, [r7, #20];
        ldr r0, [r5, #12];
        str r0, [r7, #24];
        ldr r0, [r5, #16];
        str r0, [r7, #28];
    """ + planes
    _entry(plan, PREPARE,
           "push {r4,r5,lr}; movs r2,#0; str r2,[r1,#4]; str r2,[r1,#8];",
           _capture(state, header, "mov r5,r0;", task_fields.format(tag="")), "jpeg_observe_prepare")
    _entry(plan, PREPARE_CO,
           "push {r4,r5,lr}; movs r2,#0; str r2,[r1,#8]; str r2,[r1,#12]; movs r3,#1;",
           _capture(state, header, "mov r5,r0;", task_fields.format(tag="orr r0,r0,#0x300;")),
           "jpeg_observe_prepare_co")
    # The producer's r2 is the destination descriptor, shared with PREPARE
    # on one route. Only read the source fields already used by the producer.
    _entry(plan, PRODUCE, "push.w {r4-r8,lr}; mov r5,r0; ldr r0,[r0];",
           _capture(state, header, "ldr r5,[r0]; mov r8,r2;", """
        str r8, [r7, #8];
        ldrb r0, [r5];
        orr r0, r0, #0x100;
        str r0, [r7, #12];
        ldrh r0, [r5, #10];
        str r0, [r7, #16];
        ldrh r0, [r5, #12];
        str r0, [r7, #20];
        ldrh r0, [r5, #2];
        str r0, [r7, #24];
        ldrh r0, [r5, #4];
        str r0, [r7, #28];
    """ + planes), "jpeg_observe_surface")
    # Patchkit P3 index 31. Match the stock selector. This object is not
    # necessarily a JPEG task, so never read other fields or infer its height.
    _entry(plan, EXIF_WIDTH, "ldrb r2,[r2,#24]; adds r0,#8; ldr r1,[r1,#12]; cmp r2,#6;",
           _capture(state, header, "mov r5,r1; mov r8,r2;", """
        ldrb r0, [r8, #24];
        ldr r1, [r5, #12];
        cmp r0, #6;
        beq select6;
        cmp r0, #7;
        beq select7;
        ldr r1, [r1];
        b width;
    select6:
        ldr r1, [r1, #12];
        b width;
    select7:
        ldr r1, [r1, #16];
    width:
        str r1, [r7, #8];
        orr r0, r0, #0x200;
        str r0, [r7, #12];
        ldrh r0, [r1, #2];
        str r0, [r7, #16];
    """), "jpeg_observe_exif_width")

    _install_export(plan, cfg, state, header, empty, path, scratch)


def _install_export(plan, cfg, state, header, empty, path, scratch, *,
                    er_base=ER_BASE, limit=LIMIT, row_size=RECORD.size):
    """Snapshot one immutable prefix. Both JP4 and JP5 have the same field offsets."""
    _entry(plan, PAGE, "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;", f"""
        push.w {{r0-r12,lr}};
        sub sp, #48;
        {constant('r4', state)}
        add r8, r4, #12;
        {_guard('r8', 'busy')}
        {constant('r10', cfg.page0_record + 0x20)}
        {constant('r9', er_base)}
        {_stage(1)}
        {constant('r0', cfg.sd_mount_flag)}
        ldrb r0, [r0];
        cmp r0, #0;
        beq.w release;
        ldr r5, [r4, #4];
        cmp r5, #{limit};
        bhi.w release;
        dmb ish;
        {constant('r6', header)}
        ldr r0, [r4, #8];
        orrs.w r1, r0, r5;
        bne populated;
        {constant('r6', empty)}
        b snapshot;
    populated:
        str r0, [r6, #12];
        str r5, [r6, #8];
    snapshot:
        add r9, r5;
        add r7, r6, #{HEADER.size};
        mov r1, r5;
    mask:
        cmp r1, #0;
        beq masked;
        ldrb r2, [r7, #13];
        cmp r2, #3;
        bhi.w release;
        movs r3, #1;
        lsls r3, r2;
        orr.w r9, r9, r3, lsl #16;
        {"adds r7," if row_size <= 255 else "addw r7, r7,"} #{row_size};
        subs r1, #1;
        b mask;
    masked:
        sub.w r11, r7, r6;
        ldr r1, [r4, #20];
        cmp r1, r0;
        bne new_export;
        ldr r1, [r4, #16];
        adds r2, r5, #1;
        cmp r1, r2;
        beq.w verified;
    new_export:
        {_stage(2)}
        mov r0, sp;
        movs r1, #44;
        {invoke(cfg.memset_zero)}
        {constant('r1', path)}
        lsrs r2, r5, #4;
        adds r2, #48;
        strb r2, [r1, #11];
        and r2, r5, #15;
        cmp r2, #10;
        blo digit;
        adds r2, #7;
    digit:
        adds r2, #48;
        strb r2, [r1, #12];
        mov r0, sp;
        {invoke(cfg.fs_set_path)}
        mov r0, sp;
        movw r1, #0x301;
        movs r2, #0;
        {invoke(cfg.fs_open)}
        {constant('r1', cfg.fs_success)}
        cmp r0, r1;
        bne.w release;
        {_stage(3)}
        ldr r7, [sp, #8];
        mov r0, r7;
        mov r1, r6;
        mov r2, r11;
        add r3, sp, #40;
        {invoke(cfg.fd_write)}
        mov r0, r7;
        {invoke(cfg.fd_close)}
        ldr r1, [sp, #40];
        cmp r1, r11;
        bne.w release;
        cmp r0, #0;
        beq reopen;
        {_stage(4)}
        b.w release;
    reopen:
        {_stage(5)}
        mov r0, sp;
        movs r1, #44;
        {invoke(cfg.memset_zero)}
        mov r0, sp;
        {constant('r1', path)}
        {invoke(cfg.fs_set_path)}
        mov r0, sp;
        movs r1, #0;
        movs r2, #0;
        {invoke(cfg.fs_open)}
        {constant('r1', cfg.fs_success)}
        cmp r0, r1;
        bne release;
        {_stage(6)}
        movs r7, #0;
    read:
        mov r0, sp;
        {constant('r1', scratch)}
        add r1, r7;
        sub.w r2, r11, r7;
        adds r2, #1;
        add r3, sp, #40;
        {invoke(cfg.fs_read)}
        {constant('r1', cfg.fs_success)}
        cmp r0, r1;
        bne bad_length;
        ldr r1, [sp, #40];
        cmp r1, #0;
        beq close_read;
        sub.w r2, r11, r7;
        cmp r1, r2;
        bhi bad_length;
        add r7, r1;
        b read;
    bad_length:
        movs r7, #0;
    close_read:
        mov r0, sp;
        {invoke(cfg.fs_close)}
        cmp r7, r11;
        bne release;
        {constant('r1', cfg.fs_success)}
        cmp r0, r1;
        beq compare;
        {_stage(7)}
        b release;
    compare:
        {_stage(8)}
        {constant('r1', scratch)}
    next_byte:
        subs r7, #1;
        ldrb r2, [r1, r7];
        ldrb r3, [r6, r7];
        cmp r2, r3;
        bne release;
        cmp r7, #0;
        bne next_byte;
        adds r0, r5, #1;
        str r0, [r4, #16];
        ldr r0, [r6, #12];
        str r0, [r4, #20];
    verified:
        {_stage(9)}
    release:
        movs r0, #0;
        dmb ish;
        str r0, [r8];
        b resume;
    busy:
        clrex;
    resume:
        add sp, #48;
        pop.w {{r0-r12,lr}};
    """, "jpeg_observer_export")
