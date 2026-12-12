"""Read-only NOR BootLoader (0x10000000..0x1001FFFF) dump & IMU selector diagnostic module."""

from __future__ import annotations

from ..assembly import assemble, constant, invoke
from ..diagnostics import NOR_BOOT_BASE, NOR_BOOT_SIZE, analyze_nor_boot, parse_diag_text
from ..plan import Plan
from .card_loader import ZfcLoaderConfig

NOR_CHUNK_SIZE = 0x1000  # 4 KiB write chunks (32 chunks total)

# 0x10219BC0..0x10219BD2 writes GPIO 0x77 status byte at [0xC1807DDC] (1=ICM-42605, 0=0x1D accel)
# and 16-bit logical pin ID (0x0077) at [0xC1807DDE].
IMU_SELECTOR_ADDR = 0xC1807DDC

NOR_DUMP_PATH = "A:\\ZFC\\NORBOOT.BIN"
DIAG_LOG_PATH = "A:\\ZFC\\DIAG.TXT"

DIAG_TEMPLATE = (
    b"IMU=00\r\n"
    b"IMU_WORD=00000000\r\n"
    b"CPU=00000000\r\n"
    b"BL0=00000000\r\n"
    b"BL1=00000000\r\n"
    b"DUMP=00000000\r\n"
)
assert len(DIAG_TEMPLATE) == 84


def _nor_diag_source(
    cfg: ZfcLoaderConfig,
    *,
    dump_path_addr: int,
    diag_path_addr: int,
    diag_tmpl_addr: int,
) -> str:
    """Return Thumb-2 source for read-only NOR boot dump + [0xC1807DDC] diagnostic logger."""
    assert cfg.memset_zero is not None and cfg.memcpy_arm is not None
    assert cfg.fs_set_path is not None and cfg.fs_open is not None
    assert cfg.fd_write is not None and cfg.fd_close is not None
    assert cfg.pool_alloc is not None and cfg.pool_free is not None
    assert cfg.cpu_count is not None
    c = constant
    # Frame: sp+0..40 = FS handle, sp+40..44 = written out-word, sp+48..132 = DIAG.TXT (84B)
    return f"""
        push {{r4-r10, lr}};
        sub sp, #144;
        movs r7, #0;

        /* 1. Initialize stack buffer sp+48..132 from template (via ARM memcpy) */
        add r0, sp, #48;
        {c('r1', diag_tmpl_addr)}
        movs r2, #{len(DIAG_TEMPLATE)};
        {invoke(cfg.memcpy_arm, thumb=False)}

        /* 2. Allocate 4 KiB DRAM bounce buffer (fd_write rejects direct NOR VA 0x10000000 with 0x80005013) */
        mov.w r0, #{NOR_CHUNK_SIZE};
        movs r1, #0;
        {invoke(cfg.pool_alloc, thumb=True)}
        mov r10, r0;
        cmp r0, #0;
        beq diag_format;

        /* 3. Open A:\\ZFC\\NORBOOT.BIN (mode 0x301) and stream read-only 0x10000000..0x1001FFFF */
        mov r0, sp;
        movs r1, #40;
        {invoke(cfg.memset_zero, thumb=True)}
        mov r0, sp;
        {c('r1', dump_path_addr)}
        {invoke(cfg.fs_set_path, thumb=True)}
        mov r0, sp;
        movw r1, #0x301;
        movs r2, #0;
        {invoke(cfg.fs_open, thumb=True)}
        {c('r1', cfg.fs_success)}
        cmp r0, r1;
        bne dump_free;

        ldr r5, [sp, #8];
        movs r6, #0;
        {c('r8', NOR_BOOT_BASE)}
        {c('r9', NOR_BOOT_SIZE)}
    dump_loop:
        mov r0, r10;
        add r1, r8, r6;
        mov.w r2, #{NOR_CHUNK_SIZE};
        {invoke(cfg.memcpy_arm, thumb=False)}
        movs r0, #0;
        str r0, [sp, #40];
        mov r0, r5;
        mov r1, r10;
        mov.w r2, #{NOR_CHUNK_SIZE};
        add r3, sp, #40;
        {invoke(cfg.fd_write, thumb=True)}
        cmp r0, #0;
        bne dump_close;
        ldr r1, [sp, #40];
        add r7, r7, r1;
        add r6, r6, #{NOR_CHUNK_SIZE};
        cmp r1, #{NOR_CHUNK_SIZE};
        bne dump_close;
        cmp r6, r9;
        blo dump_loop;
    dump_close:
        mov r0, r5;
        {invoke(cfg.fd_close, thumb=True)}
        cmp r0, #0;
        beq dump_free;
        movs r7, #0;
    dump_free:
        mov r0, r10;
        {invoke(cfg.pool_free, thumb=True)}

        /* 4. Format DIAG.TXT hex fields in sp+48..132 */
    diag_format:
        add r5, sp, #48;
        {c('r0', IMU_SELECTOR_ADDR)}
        ldrb r0, [r0];
        adds r1, r5, #4;
        movs r2, #2;
        bl fmt_hex;

        {c('r0', IMU_SELECTOR_ADDR)}
        ldr r0, [r0];
        adds r1, r5, #17;
        movs r2, #8;
        bl fmt_hex;

        {c('r0', cfg.cpu_count)}
        ldr r0, [r0];
        adds r1, r5, #31;
        movs r2, #8;
        bl fmt_hex;

        {c('r0', NOR_BOOT_BASE)}
        ldr r0, [r0];
        adds r1, r5, #45;
        movs r2, #8;
        bl fmt_hex;

        {c('r0', NOR_BOOT_BASE + 4)}
        ldr r0, [r0];
        adds r1, r5, #59;
        movs r2, #8;
        bl fmt_hex;

        mov r0, r7;
        adds r1, r5, #74;
        movs r2, #8;
        bl fmt_hex;

        /* 4. Write A:\\ZFC\\DIAG.TXT (mode 0x301) */
        mov r0, sp;
        movs r1, #40;
        {invoke(cfg.memset_zero, thumb=True)}
        mov r0, sp;
        {c('r1', diag_path_addr)}
        {invoke(cfg.fs_set_path, thumb=True)}
        mov r0, sp;
        movw r1, #0x301;
        movs r2, #0;
        {invoke(cfg.fs_open, thumb=True)}
        {c('r1', cfg.fs_success)}
        cmp r0, r1;
        bne diag_exit;
        ldr r4, [sp, #8];
        mov r0, r4;
        mov r1, r5;
        movs r2, #{len(DIAG_TEMPLATE)};
        add r3, sp, #40;
        {invoke(cfg.fd_write, thumb=True)}
        mov r0, r4;
        {invoke(cfg.fd_close, thumb=True)}

    diag_exit:
        movs r0, #0;
        add sp, #144;
        pop {{r4-r10, pc}};

    fmt_hex:
        movs r3, #8;
        subs r3, r3, r2;
        lsls r3, r3, #2;
        lsls r0, r3;
    fmt_loop:
        cmp r2, #0;
        beq fmt_done;
        lsrs r3, r0, #28;
        cmp r3, #10;
        blo fmt_digit;
        adds r3, #7;
    fmt_digit:
        adds r3, #0x30;
        strb r3, [r1], #1;
        lsls r0, r0, #4;
        subs r2, #1;
        b fmt_loop;
    fmt_done:
        bx lr;
    """


def install_nor_diag(plan: Plan, cfg: ZfcLoaderConfig | None = None) -> int:
    """Install the read-only NOR boot dump + IMU diagnostic init callback into a WLCP card Plan."""
    if not plan.card:
        raise ValueError("install_nor_diag requires a card=True WLCP Plan")
    if cfg is None:
        cfg = ZfcLoaderConfig()
    cfg.require_full_symbols()

    dump_path_addr = plan.alloc(NOR_DUMP_PATH.encode("ascii") + b"\x00", name="nor_dump_path")
    diag_path_addr = plan.alloc(DIAG_LOG_PATH.encode("ascii") + b"\x00", name="nor_diag_path")
    diag_tmpl_addr = plan.alloc(DIAG_TEMPLATE, name="nor_diag_template")

    entry_addr = plan.address
    code = assemble(
        _nor_diag_source(
            cfg,
            dump_path_addr=dump_path_addr,
            diag_path_addr=diag_path_addr,
            diag_tmpl_addr=diag_tmpl_addr,
        ),
        entry_addr,
    )
    allocated = plan.alloc(code, is_code=True, thumb=True, name="nor_diag_init")
    assert allocated == entry_addr
    plan.on_load(entry_addr)
    plan.features["nor_diag"] = {
        "entry": hex(entry_addr),
        "size": len(code),
        "nor_base": hex(NOR_BOOT_BASE),
        "nor_size": NOR_BOOT_SIZE,
        "imu_selector_addr": hex(IMU_SELECTOR_ADDR),
        "dump_path": NOR_DUMP_PATH,
        "diag_path": DIAG_LOG_PATH,
    }
    return entry_addr
