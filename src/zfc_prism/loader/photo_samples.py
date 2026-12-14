"""JP5: observe a small fixed grid at the C 1.81 IMPJPGCO configuration boundary."""
from ..assembly import constant
from ..plan import Plan
from .card_loader import ZfcLoaderConfig
from .photo_observer import (HEADER, RECORD, PREPARE_CO, _capture, _entry, _install_export)

WIDTH, HEIGHT = 5568, 3712
COLS, ROWS = 12, 8
DX, DY = WIDTH // COLS, HEIGHT // (2 * ROWS)
POINTS = tuple((DX//2 + x*DX, DY//2 + y*DY) for y in range(ROWS) for x in range(COLS))
GRID_BYTES = len(POINTS) * 4
ROW_BYTES = RECORD.size + GRID_BYTES
PLANE_BYTES = WIDTH * HEIGHT
LOW, HIGH = 0xF6000000, 0xFE000000
ER_BASE = 0x4A500000
PATH = b"A:\\ZFC\\JP5_00.BIN\0"
EMPTY = HEADER.pack(b"JPO5", ROW_BYTES, 0, 0)


def matches_main(mode, width, height, ys, cs, y, c):
    return ((mode, width, height, ys, cs) == (1, WIDTH, HEIGHT, WIDTH, WIDTH)
            and y % 2048 == 0 and LOW <= y <= HIGH - 2*PLANE_BYTES
            and c == y + PLANE_BYTES)


def decode_grid(data):
    if len(data) < HEADER.size:
        raise ValueError("Truncated JP5 file")
    magic, size, count, lost = HEADER.unpack_from(data)
    if magic != b"JPO5" or size != ROW_BYTES or count > 1 or lost > 1:
        raise ValueError("Unexpected JP5 schema or flags")
    if len(data) != HEADER.size + size*count:
        raise ValueError("Invalid JP5 length")
    if not count:
        return dict(lost=bool(lost), sample=None)
    ts, desc, tag, width, height, ys, cs, y, c = RECORD.unpack_from(data, HEADER.size)
    if not ts or not desc or tag != 0x301 or not matches_main(tag & 255, width, height, ys, cs, y, c):
        raise ValueError("Invalid main image descriptor")
    raw = data[HEADER.size+RECORD.size:]
    return dict(lost=bool(lost), sample=dict(time_us=ts, descriptor=desc, plane0=y, plane1=c,
                                            grid=[tuple(raw[i:i+4]) for i in range(0, len(raw), 4)]))


def install_photo_samples(plan: Plan):
    """Capture at most one eligible frame per boot. No image or device writes."""
    if not plan.card:
        raise ValueError("JP5 requires an SD module")
    cfg = ZfcLoaderConfig()
    cfg.require_full_symbols()
    state = plan.alloc(bytes(64), name="jp5_state")
    header = plan.alloc(EMPTY + bytes(ROW_BYTES), name="jp5_main")
    path = plan.alloc(PATH, name="jp5_path")
    plan.alloc(bytes(-plan.address % 64), name="jp5_align")
    empty = plan.alloc(EMPTY + bytes(64-len(EMPTY)), name="jp5_empty")
    scratch = plan.alloc(bytes(HEADER.size+ROW_BYTES+1), name="jp5_readback")
    plan.features["jp5"] = dict(state=state, header=header)
    # Check an unsigned bounded interval before addition. Neither plane has
    # been dereferenced yet. The secondary plane is sampled only in its first half.
    guard = f"""
        ldr r0, [r4, #4];
        cmp r0, #0;
        bne.w release;
        ldrb r0, [r5];
        cmp r0, #1;
        bne.w release;
        movw r1, #{WIDTH};
        ldrh r0, [r5, #2];
        cmp r0, r1;
        bne.w release;
        ldr r0, [r5, #12];
        cmp r0, r1;
        bne.w release;
        ldr r0, [r5, #16];
        cmp r0, r1;
        bne.w release;
        ldrh r0, [r5, #4];
        movw r1, #{HEIGHT};
        cmp r0, r1;
        bne.w release;
        ldr r0, [r5, #20];
        lsls r1, r0, #21;
        bne.w release;
        {constant('r1', LOW)}
        cmp r0, r1;
        blo.w release;
        {constant('r1', HIGH-2*PLANE_BYTES)}
        cmp r0, r1;
        bhi.w release;
        mov r8, r0;
        {constant('r1', PLANE_BYTES)}
        add r0, r1;
        ldr r1, [r5, #24];
        cmp r0, r1;
        bne.w release;
    """
    fields = f"""
        str r5, [r7, #8];
        movw r0, #0x301;
        str r0, [r7, #12];
        movw r0, #{WIDTH};
        str r0, [r7, #16];
        str r0, [r7, #24];
        str r0, [r7, #28];
        movw r0, #{HEIGHT};
        str r0, [r7, #20];
        mov r0, r8;
        {constant('r1', PLANE_BYTES)}
        add r1, r0;
        str r0, [r7, #32];
        str r1, [r7, #36];
        adds r7, #{RECORD.size};
        {constant('r2', WIDTH*(DY//2) + DX//2)}
        add r0, r2;
        add r1, r2;
        {constant('r8', WIDTH*DY - COLS*DX)}
        movs r5, #{ROWS};
    grid_row:
        movs r2, #{COLS};
    grid_column:
        ldrh r3, [r0];
        strh r3, [r7];
        ldrh r3, [r1];
        strh r3, [r7, #2];
        adds r7, #4;
        addw r0, r0, #{DX};
        addw r1, r1, #{DX};
        subs r2, #1;
        bne grid_column;
        add r0, r8;
        add r1, r8;
        subs r5, #1;
        bne grid_row;
    """
    _entry(plan, PREPARE_CO,
           "push {r4,r5,lr}; movs r2,#0; str r2,[r1,#8]; str r2,[r1,#12]; movs r3,#1;",
           _capture(state, header, "mov r5,r0;", fields, guard=guard, row_size=ROW_BYTES),
           "jp5_co_grid")
    _install_export(plan, cfg, state, header, empty, path, scratch, er_base=ER_BASE,
                    limit=1, row_size=ROW_BYTES)
