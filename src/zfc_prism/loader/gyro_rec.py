"""C 1.81 recording-lifecycle 6-axis ICM-42605 gyro telemetry card module (G1).

Captures 20-byte GYRO.TS6 records (<Q CNTPCT/48 us + >6h BE16 AX..GZ) into a private DRAM ring
during movie recording (zero SD I/O while recording) and exports GYRO.TS6 / GYRO.INF / WL.LOG
on the Setup -> Firmware Version page (0x104D030C).
"""
from __future__ import annotations

from pathlib import Path
import struct

from ..assembly import assemble, constant, invoke, jump
from ..plan import Plan
from ..wlcp import LINK_BASE
from .card_loader import ZfcLoaderConfig
from .lut_combo import compile_thumb_kernel
from .photo_observer import PAGE, _entry

MOVIE_START_SITE = 0x102874D4
MP4_SAMPLE_SITE = 0x10449D06
MP4_STOP_SITE = 0x102EC940
SITES = [MOVIE_START_SITE, MP4_SAMPLE_SITE, MP4_STOP_SITE, PAGE]

DEFAULT_I2C_BASE = 0x2C019000
DEFAULT_MAX_SAMPLES = 4096
RECORD_BYTES = 20
BOX_BYTES = 1536
READBACK_OFFSET = 512
TEXT_OFFSET = 1024
STATUS_OFFSET = 60
ER_IDLE = 0x47310000

G1_SOURCES = ("gyro_rec.c", "dma640_clean.S")
G1_KEEP_SYMBOLS = ("gyro_rec_start", "gyro_rec_sample", "gyro_rec_stop", "gyro_rec_export")

TS6_PATH = b"A:\\ZFC\\GYRO.TS6\0"
INF_PATH = b"A:\\ZFC\\GYRO.INF\0"
LOG_PATH = b"A:\\ZFC\\WL.LOG\0"


def compile_g1_kernel(media_dir: Path | None = None) -> tuple[bytes, dict[str, int]]:
    """Compile the dual-base-verified Thumb-2 G1 kernel."""
    root = Path(__file__).resolve().parents[3]
    mdir = root / "src/media" if media_dir is None else media_dir
    return compile_thumb_kernel(mdir, G1_SOURCES, "gyro_rec_sample", G1_KEEP_SYMBOLS)


def install(
    plan: Plan,
    kernel: bytes,
    symbols: dict[str, int],
    *,
    max_samples: int = DEFAULT_MAX_SAMPLES,
    i2c_base: int = DEFAULT_I2C_BASE,
    install_page: bool = True,
) -> dict[str, int]:
    """Install G1 recording-lifecycle gyro hooks and Firmware Version exporter into a card Plan."""
    if not plan.card:
        raise ValueError("gyro_rec.install requires a card=True WLCP Plan")
    if max_samples <= 0:
        raise ValueError("max_samples must be positive")

    arena = plan.alloc(bytes(BOX_BYTES), name="gyro_arena")
    align_pad = (-plan.address) & 63
    if align_pad:
        plan.alloc(bytes(align_pad), name="gyro_ring_align")
    ring_bytes = max_samples * RECORD_BYTES
    ring = plan.alloc(bytes(ring_bytes + 64), name="gyro_ring")
    plan.put(arena, struct.pack("<3I", i2c_base, ring, max_samples))

    ts6_path = plan.alloc(TS6_PATH, name="gyro_ts6_path")
    inf_path = plan.alloc(INF_PATH, name="gyro_inf_path")
    log_path = plan.alloc(LOG_PATH, name="gyro_log_path")

    cpu = plan.alloc(kernel, is_code=True, thumb=True, name="gyro_cpu")
    m: dict[str, int] = {k: cpu + symbols[k] for k in (*G1_KEEP_SYMBOLS, "dma_clean")}
    m.update(
        arena=arena,
        ring=ring,
        ring_bytes=ring_bytes,
        max_samples=max_samples,
        i2c_base=i2c_base,
        ts6_path=ts6_path,
        inf_path=inf_path,
        log_path=log_path,
        readback=arena + READBACK_OFFSET,
        text=arena + TEXT_OFFSET,
    )

    def go(pc: int) -> str:
        return constant("r12", pc | 1) + " bx r12;"

    # Boot init: publish idle ER status without touching I2C or SD card.
    boot_entry = plan.address
    boot_code = assemble(
        f"""
        {constant('r0', arena)}
        {constant('r1', ER_IDLE)}
        str r1, [r0, #{STATUS_OFFSET}];
        movs r0, #0;
        bx lr;
        """,
        boot_entry,
    )
    plan.alloc(boot_code, is_code=True, thumb=True, name="gyro_boot")
    plan.on_load(boot_entry)
    m["gyro_boot"] = boot_entry

    # 1. Movie start / reset hook at 0x102874D4 (10 B displaced).
    start_tramp = plan.address
    start_code = assemble(
        f"""
        {invoke(0x102EFE3E)}
        push.w {{r0-r3, r12, lr}};
        {constant('r0', arena)}
        {invoke(m['gyro_rec_start'])}
        pop.w {{r0-r3, r12, lr}};
        movs r0, #0;
        {invoke(0x1045D2F0)}
        {go(MOVIE_START_SITE + 10)}
        """,
        start_tramp,
    )
    expected_start = assemble("bl #0x102efe3e; movs r0, #0; bl #0x1045d2f0;", MOVIE_START_SITE)
    assert len(expected_start) == 10
    plan.alloc(start_code, is_code=True, thumb=True, name="gyro_start_tramp")
    plan.edit(
        MOVIE_START_SITE,
        jump(MOVIE_START_SITE, start_tramp, length=10),
        "gyro_start_hook",
        expected=expected_start,
        is_code=True,
        thumb=True,
    )
    m["start_tramp"] = start_tramp

    # 2. Per-frame MP4 sample hook at 0x10449D06 (12 B displaced).
    sample_tramp = plan.address
    sample_code = assemble(
        f"""
        push.w {{r0-r3, r12, lr}};
        mov r3, r2;
        mov r2, r1;
        mov r1, r0;
        {constant('r0', arena)}
        {invoke(m['gyro_rec_sample'])}
        pop.w {{r0-r3, r12, lr}};
        push.w {{r0-r11, lr}};
        sub sp, #0xc;
        mov r6, r2;
        movs r4, r0;
        mov sl, r1;
        {go(MP4_SAMPLE_SITE + 12)}
        """,
        sample_tramp,
    )
    expected_sample = assemble(
        "push.w {r0-r11, lr}; sub sp, #0xc; mov r6, r2; movs r4, r0; mov sl, r1;",
        MP4_SAMPLE_SITE,
    )
    assert len(expected_sample) == 12
    plan.alloc(sample_code, is_code=True, thumb=True, name="gyro_sample_tramp")
    plan.edit(
        MP4_SAMPLE_SITE,
        jump(MP4_SAMPLE_SITE, sample_tramp, length=12),
        "gyro_sample_hook",
        expected=expected_sample,
        is_code=True,
        thumb=True,
    )
    m["sample_tramp"] = sample_tramp

    # 3. Movie stop / MP4 header builder hook at 0x102EC940 (12 B displaced).
    stop_tramp = plan.address
    stop_code = assemble(
        f"""
        {invoke(0x102EC808)}
        mov r1, r5;
        mov r0, r4;
        {invoke(0x102EC628)}
        push.w {{r0-r3, r12, lr}};
        {constant('r0', arena)}
        {invoke(m['gyro_rec_stop'])}
        pop.w {{r0-r3, r12, lr}};
        {go(MP4_STOP_SITE + 12)}
        """,
        stop_tramp,
    )
    expected_stop = assemble(
        "bl #0x102ec808; mov r1, r5; mov r0, r4; bl #0x102ec628;",
        MP4_STOP_SITE,
    )
    assert len(expected_stop) == 12
    plan.alloc(stop_code, is_code=True, thumb=True, name="gyro_stop_tramp")
    plan.edit(
        MP4_STOP_SITE,
        jump(MP4_STOP_SITE, stop_tramp, length=12),
        "gyro_stop_hook",
        expected=expected_stop,
        is_code=True,
        thumb=True,
    )
    m["stop_tramp"] = stop_tramp

    # 4. Firmware Version page exporter at 0x104D030C.
    if install_page:
        _entry(
            plan,
            PAGE,
            "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",
            f"""
            push.w {{r0-r12,lr}};
            {constant('r0', arena)}
            {constant('r1', ts6_path)}
            {constant('r2', inf_path)}
            {constant('r3', log_path)}
            {invoke(m['gyro_rec_export'])}
            {constant('r1', ZfcLoaderConfig().page0_record + 32)}
            str r0, [r1];
            pop.w {{r0-r12,lr}};
            """,
            "gyro_page",
        )
        m["page_hook"] = PAGE

    plan.features["gyro_rec"] = m
    return m


def build_gyro_rec_plan(
    stock_eg: bytes,
    *,
    tail_base: int = LINK_BASE,
    max_samples: int = DEFAULT_MAX_SAMPLES,
    i2c_base: int = DEFAULT_I2C_BASE,
    install_page: bool = True,
    strict: bool = True,
    kernel: bytes | None = None,
    symbols: dict[str, int] | None = None,
) -> tuple[Plan, dict[str, int]]:
    """Build a standalone WLCP card Plan containing G1."""
    if kernel is None or symbols is None:
        kernel, symbols = compile_g1_kernel()
    plan = Plan(stock_eg, tail_base=tail_base, card=True, strict=strict)
    syms = install(
        plan,
        kernel,
        symbols,
        max_samples=max_samples,
        i2c_base=i2c_base,
        install_page=install_page,
    )
    return plan, syms
