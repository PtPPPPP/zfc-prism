"""Phase 3B QEMU startup sampler for the ICM-42605 on emulated I²C channel 1.

GYRO.BIN contains a little-endian u32 sample index followed by six big-endian
int16 values (AX, AY, AZ, GX, GY, GZ). tools/gyro_to_jsonl.py can place these
records on an explicitly modeled timeline. Clocked mode writes GYRO.TS6, with
a little-endian u64 CNTPCT/48 before the same axes. Both modes run at card init.
"""

from __future__ import annotations

from ..assembly import assemble, constant, invoke
from ..plan import Plan
from .card_loader import ZfcLoaderConfig

# QEMU test I2C channel 1 (standalone guest drives this channel, ZFC_ICM42605_BUS=1).
ICM_BASE = 0x2C019000

# I2C controller MMIO byte offsets (word registers, see nikon-z30-display.c z30_i2c_access).
CTRL = 0x00          # i=0: CTRL (MASTER=2, READ=1, FIFO_CLEAR=0x40)
STATUS = 0x04        # i=1: STATUS (RX_VALID=0x20, TX_VALID=0x40, busy=0x100)
ADDRESS = 0x08       # i=2: slave address
DATA = 0x0C          # i=3: TX/RX data
ISR = 0x10           # i=4: interrupt status (NACK=4, DONE=1)
TRANSFER_SIZE = 0x14  # i=5: RX byte count

MASTER = 0x02
READ = 0x01
NACK = 0x04
DONE = 0x01
RX_VALID = 0x20
FIFO_CLEAR = 0x40

# ICM-42605 register bank 0 configuration.
REG_GYRO_CONFIG0 = 0x4F
REG_ACCEL_CONFIG0 = 0x50
REG_PWR_MGMT0 = 0x4E
REG_ACCEL_DATA_X1 = 0x1F  # 6 B accel (0x1f..0x24) + 6 B gyro (0x25..0x2a) = 12 B
RAW_SAMPLE_BYTES = 12

SAMPLE_COUNT = 8
RECORD_SIZE = 16          # LE32 index + six BE16 axes
CLOCKED_SIZE = 20         # LE64 counter / 48 + six BE16 axes
CLOCK_READER = 0x101D6708

GYRO_BIN_PATH = "A:\\ZFC\\GYRO.BIN"


def _gyro_card_source(
    cfg: ZfcLoaderConfig,
    *,
    gyro_path_addr: int,
    sample_count: int,
    clocked: bool,
) -> str:
    """Return Thumb-2 source for the timestamped 6-axis sampler."""
    assert cfg.memset_zero is not None and cfg.memcpy_arm is not None
    assert cfg.fs_set_path is not None and cfg.fs_open is not None
    assert cfg.fd_write is not None and cfg.fd_close is not None
    assert cfg.pool_alloc is not None and cfg.pool_free is not None
    c = constant
    total = sample_count * (CLOCKED_SIZE if clocked else RECORD_SIZE)
    # In clocked mode keep the eight-byte timer output at an aligned stack address.
    before_read = f"add r0, sp, #56; {invoke(CLOCK_READER, thumb=True)}" if clocked else ""
    if clocked:
        record_address = "add r6, r9, r9, lsl #2; add r5, r10, r6, lsl #2;"
        prefix = "ldrd r0, r1, [sp, #56]; str r0, [r5]; str r1, [r5, #4]; add r0, r5, #8;"
    else:
        record_address = "mov r6, r9; lsls r6, r6, #4; add r5, r10, r6;"
        prefix = "str r9, [r5]; add r0, r5, #4;"
    # Stack offsets: FS handle 0, write count 40, raw axes 44, aligned clock output 56.
    return f"""
        push {{r4-r11, lr}};
        sub sp, #0x54;
        {c('r8', ICM_BASE)};
        {c('r7', sample_count)};

        /* 1. Configure ICM-42605 (GYRO_CONFIG0, ACCEL_CONFIG0, PWR_MGMT0) */
        movs r0, #{REG_GYRO_CONFIG0};
        movs r1, #0x27;
        bl icm_configure;
        tst r0, #{NACK};
        bne gyro_exit;
        movs r0, #{REG_ACCEL_CONFIG0};
        movs r1, #0x47;
        bl icm_configure;
        tst r0, #{NACK};
        bne gyro_exit;
        movs r0, #{REG_PWR_MGMT0};
        movs r1, #0x0f;
        bl icm_configure;
        tst r0, #{NACK};
        bne gyro_exit;

        /* 2. Allocate record buffer */
        {c('r0', total)};
        movs r1, #0;
        {invoke(cfg.pool_alloc, thumb=True)};
        mov r10, r0;
        cmp r0, #0;
        beq gyro_exit;

        /* 3. Sample loop: select_reg(0x1f) -> read 12 B -> record prefix + raw */
        movs r9, #0;
    gyro_loop:
        movs r0, #{REG_ACCEL_DATA_X1};
        bl icm_select_reg;
        tst r0, #{NACK};
        bne gyro_free;
        {before_read}
        add r0, sp, #44;
        movs r1, #{RAW_SAMPLE_BYTES};
        bl icm_read_bytes;
        cmp r0, #{RAW_SAMPLE_BYTES};
        bne gyro_free;
        {record_address}
        {prefix}
        add r1, sp, #44;
        movs r2, #{RAW_SAMPLE_BYTES};
        {invoke(cfg.memcpy_arm, thumb=False)};
        adds r9, r9, #1;
        cmp r9, r7;
        blo gyro_loop;

        /* 4. Write A:\\ZFC\\GYRO.BIN (mode 0x301) */
        mov r0, sp;
        movs r1, #40;
        {invoke(cfg.memset_zero, thumb=True)};
        mov r0, sp;
        {c('r1', gyro_path_addr)};
        {invoke(cfg.fs_set_path, thumb=True)};
        mov r0, sp;
        movw r1, #0x301;
        movs r2, #0;
        {invoke(cfg.fs_open, thumb=True)};
        {c('r1', cfg.fs_success)};
        cmp r0, r1;
        bne gyro_free;
        ldr r6, [sp, #8];
        movs r0, #0;
        str r0, [sp, #40];
        mov r0, r6;
        mov r1, r10;
        {c('r2', total)};
        add r3, sp, #40;
        {invoke(cfg.fd_write, thumb=True)};
        mov r0, r6;
        {invoke(cfg.fd_close, thumb=True)};
    gyro_free:
        mov r0, r10;
        {invoke(cfg.pool_free, thumb=True)};

    gyro_exit:
        movs r0, #0;
        add sp, #0x54;
        pop {{r4-r11, pc}};

    /* ---- I2C primitives (clobber r0-r3 only) ---- */

    /* icm_transfer(r0=slave_addr) -> r0 = ISR value */
    icm_transfer:
        movw r1, #0x2ff;
        str r1, [r8, #{ISR}];
        str r0, [r8, #{ADDRESS}];
        movw r2, #4096;
    icm_transfer_wait:
        ldr r0, [r8, #{ISR}];
        tst.w r0, #{(NACK | DONE)};
        bne icm_transfer_done;
        subs r2, r2, #1;
        bne icm_transfer_wait;
        movs r0, #{NACK};
    icm_transfer_done:
        bx lr;

    /* icm_select_reg(r0=reg): CTRL=0x42, DATA=reg, transfer(0x68) */
    icm_select_reg:
        movs r1, #0x42;
        str r1, [r8, #{CTRL}];
        str r0, [r8, #{DATA}];
        movs r0, #0x68;
        b icm_transfer;

    /* icm_configure(r0=reg, r1=val): CTRL=0x42, DATA=reg, DATA=val, transfer(0x68) */
    icm_configure:
        push {{r3, lr}};
        mov r3, r0;
        movs r2, #0x42;
        str r2, [r8, #{CTRL}];
        str r3, [r8, #{DATA}];
        str r1, [r8, #{DATA}];
        movs r0, #0x68;
        bl icm_transfer;
        pop {{r3, pc}};

    /* icm_read_bytes(r0=buf, r1=count): CTRL=3, TRANSFER_SIZE=count, transfer, poll RX_VALID, read DATA */
    icm_read_bytes:
        push {{r4-r6, lr}};
        mov r4, r0;
        mov r5, r1;
        movs r2, #3;
        str r2, [r8, #{CTRL}];
        str r5, [r8, #{TRANSFER_SIZE}];
        movs r0, #0x68;
        bl icm_transfer;
        tst.w r0, #{NACK};
        bne icm_read_failed;
        mov r0, r4;
        mov r1, r5;
    icm_read_loop:
        movw r6, #4096;
    icm_wait_byte:
        ldr r2, [r8, #{STATUS}];
        tst.w r2, #{RX_VALID};
        bne icm_byte_ready;
        subs r6, r6, #1;
        bne icm_wait_byte;
        b icm_read_failed;
    icm_byte_ready:
        ldr r3, [r8, #{DATA}];
        strb r3, [r0], #1;
        subs r1, r1, #1;
        bne icm_read_loop;
        mov r0, r5;
        pop {{r4-r6, pc}};
    icm_read_failed:
        movs r0, #0;
        pop {{r4-r6, pc}};
    """


def install_gyro_card(
    plan: Plan,
    cfg: ZfcLoaderConfig | None = None,
    *,
    sample_count: int = SAMPLE_COUNT,
    clocked: bool = False,
) -> int:
    """Install the timestamped 6-axis IMU sampler into a WLCP card Plan."""
    if not plan.card:
        raise ValueError("install_gyro_card requires a card=True WLCP Plan")
    if cfg is None:
        cfg = ZfcLoaderConfig()
    cfg.require_full_symbols()
    record_size = CLOCKED_SIZE if clocked else RECORD_SIZE
    limit = 0xffff // record_size
    if not 1 <= sample_count <= limit:
        raise ValueError(f"sample_count must be between 1 and {limit}")
    path = GYRO_BIN_PATH.replace(".BIN", ".TS6") if clocked else GYRO_BIN_PATH

    gyro_path_addr = plan.alloc(path.encode("ascii") + b"\x00", name="gyro_bin_path")

    entry_addr = plan.address
    code = assemble(
        _gyro_card_source(
            cfg,
            gyro_path_addr=gyro_path_addr,
            sample_count=sample_count,
            clocked=clocked,
        ),
        entry_addr,
    )
    allocated = plan.alloc(code, is_code=True, thumb=True, name="gyro_card_init")
    assert allocated == entry_addr
    plan.on_load(entry_addr)
    plan.features["gyro_card"] = {
        "entry": hex(entry_addr),
        "size": len(code),
        "icm_base": hex(ICM_BASE),
        "sample_count": sample_count,
        "record_size": record_size,
        "total_bytes": sample_count * record_size,
        "gyro_path": path,
    }
    return entry_addr
