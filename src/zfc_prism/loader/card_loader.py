"""Source-only ARM Thumb-2 WLCP v2 card-loader & resident installer for Nikon Z fc C 1.81."""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..assembly import assemble, branch_jump, constant, invoke, jump
from ..plan import Plan
from ..wlcp import CHECK_BASES, LINK_BASE, CardEdit, CardPatch, find_relocs, pack_wlcp, unpack_wlcp

DEFAULT_RESIDENT_ID = 0x5A464301  # 'ZFC\x01'
DEFAULT_START_TICKS = 2  # 2 x 1000 ms InitTask ticks after SD slot 0 mount flag != 0
MAX_PATCH_BODY = 0x200000
# Strict 8.3 path required by Nikon Z fc C 1.81 FAT32 driver (0x102c63d4 rejects non-8.3 names like WL.PATCH with 0x80001001).
PATCH_PATH = "A:\\ZFC\\WL.PAT"
LOG_PATH = "A:\\ZFC\\WL.LOG"

# InitTask unconditional 1 Hz sleep loop: mov r0, r4 (1000 ms); bl 0x10217026; b 0x100531bc
INITTASK_SLEEP_SITE = 0x100531BC
EXPECTED_INITTASK_SLEEP_BYTES = bytes.fromhex("2046c3f132fffbe7")
SLEEP_MS_FN = 0x10217026
# SD slot 0 (A:) mount FS-type byte set at 0x102a9234 (0=unmounted, 1..4=FAT12/FAT16/FAT32/exFAT)
SD_MOUNT_FLAG = 0xC180FFE4

# Retained for reference/tests: displaced 10-byte IMU polling window
IMU_PATCH_SITE = 0x10219840
EXPECTED_IMU_PATCH_BYTES = b"\x20\x30" + bytes.fromhex("fff76bfc0128b5d1")


@dataclass(frozen=True)
class FirmwareBannerConfig:
    """Verified Z fc C 1.81 Setup -> Firmware version page banner anchors."""

    page_builder: int = 0x104D030C
    site: int = 0x104D047E
    expected_site_bytes: bytes = bytes.fromhex("062c4ddbed4e4ff00005")
    small: int = 0x104D051E
    large: int = 0x104D0488
    large_table: int = 0x10756D78
    widget: int = 0x1044C1D4
    set_text: int = 0x1044CEC2
    bind: int = 0x1044C68A
    align: int = 0x1044C6A6
    show: int = 0x1044C674


@dataclass(frozen=True)
class ZfcLoaderConfig:
    # Memory & DRAM alias windows (verified at 0x10215624)
    code_lo: int = 0x10020000
    code_hi: int = 0x10700000
    dram_alias: int = 0xCC400000 - 0x10000000
    ram_lo: int = 0xC1800000
    ram_hi: int = 0xC7A00000
    # InitTask 1 Hz main idle loop hook & SD mount flag (verified live in zfc-qemu)
    inittask_site: int | None = INITTASK_SLEEP_SITE
    sleep_ms: int | None = SLEEP_MS_FN
    sd_mount_flag: int | None = SD_MOUNT_FLAG
    # IMU task hook anchors (verified via static disassembly; kept for compatibility/diagnostics)
    imu_site: int | None = 0x10219842
    accel_read: int | None = 0x1021911C
    imu_success: int | None = 0x1021984A
    imu_failure: int | None = 0x102197B6
    # Memory primitives
    memset_zero: int | None = 0x1019890C  # Thumb, 2-arg (dst, len)
    memcpy_arm: int | None = 0x101989BC   # ARM, 3-arg (dst, src, len)
    # SD card file I/O primitives
    fs_success: int = 0x04370080
    fs_set_path: int | None = 0x103370AE
    fs_open: int | None = 0x103370B2
    fs_close: int | None = 0x1033713E
    fs_read: int | None = 0x10337224
    fd_close: int | None = 0x102C63FE
    fd_write: int | None = 0x102C647A
    # Pool allocator (table 0xC1F8AE18 -> ARM 0x10036150)
    pool_alloc: int | None = 0x1020DA74
    pool_free: int | None = 0x1020DA86
    # Cross-core SMP IPI (ARM mode)
    smp_registry: int | None = 0xC2A2EC10
    cpu_count: int | None = 0xC18EBAFC      # Verified == 2 in zfc-qemu (TKerPrNum @ 0x10037D90)
    ipi_slot: int | None = 0xC2A126D8       # Table base 0xC2A126D4 + SGI1*4
    ipi_handler: int | None = 0x100527A8
    ipi_lock: int | None = 0x10051978
    ipi_unlock: int | None = 0x100519A0
    ipi_call: int | None = 0x100519B0
    ipi_wait_done: int | None = 0x10051A54
    # Page-0 record & optional cold-boot readiness flag
    page0_record: int | None = 0xC18365F8   # Verified runtime quiescence in zfc-qemu
    cell_addr: int | None = 0xC1836604      # page0_record + 0x0C
    ui_service_phase: int | None = None     # Optional fast-start gate; locate in zfc-qemu
    # Verified across Capstone, Unicorn, and 3-language zfc-qemu verify_wlcp_qemu.py
    # (A:\ZFC\WL.PAT -> WL.LOG == S=01\r\n, [C] 1.81 + [WL] PRISM).
    qemu_verified: bool = True

    def require_full_symbols(self) -> None:
        required = (
            "inittask_site",
            "sleep_ms",
            "sd_mount_flag",
            "imu_site",
            "accel_read",
            "imu_success",
            "imu_failure",
            "memset_zero",
            "memcpy_arm",
            "fs_set_path",
            "fs_open",
            "fs_close",
            "fs_read",
            "fd_close",
            "fd_write",
            "pool_alloc",
            "pool_free",
            "smp_registry",
            "cpu_count",
            "ipi_slot",
            "ipi_handler",
            "ipi_lock",
            "ipi_unlock",
            "ipi_call",
            "ipi_wait_done",
            "page0_record",
            "cell_addr",
        )
        missing = [name for name in required if getattr(self, name) is None]
        if missing:
            raise ValueError(
                "Cannot build resident flashable EG loader until Z fc C 1.81 symbols "
                f"are verified and populated: {', '.join(missing)}"
            )

    def require_flash_ready(self) -> None:
        """Refuse producing a flashable resident EG until symbols & QEMU regression are verified."""
        self.require_full_symbols()
        if not self.qemu_verified:
            raise ValueError(
                "Refusing flashable resident EG: zfc-qemu Setup -> Firmware version "
                "multi-language regression has not been marked qemu_verified=True yet."
            )


def crc32_table_bytes() -> bytes:
    """Generate the 256-entry reflected CRC-32 lookup table (poly 0xEDB88320)."""
    words: list[int] = []
    for i in range(256):
        val = i
        for _ in range(8):
            val = (val >> 1) ^ 0xEDB88320 if (val & 1) else (val >> 1)
        words.append(val)
    return struct.pack("<256I", *words)


def core_sources(cfg: ZfcLoaderConfig, *, table_addr: int) -> dict[str, str]:
    """Return source-only Thumb-2 assembly routines for WLCP v2 core validation/relocation."""
    c = constant
    return {
        "crc32": f"""
            push {{r4-r6, lr}};
            mvn r2, #0;
            {c('r4', table_addr)}
        byte:
            cmp r1, #0;
            beq done;
            ldrb r3, [r0], #1;
            eors r3, r3, r2;
            uxtb r3, r3;
            lsrs r2, r2, #8;
            ldr r3, [r4, r3, lsl #2];
            eors r2, r2, r3;
            subs r1, #1;
            b byte;
        done:
            mvn r0, r2;
            pop {{r4-r6, pc}};
        """,
        "check_relocs": """
            push {r4, lr};
        loop:
            cmp r1, #0;
            beq good;
            ldr r3, [r0], #4;
            lsrs r4, r3, #28;
            cmp r4, #1;
            bhi bad;
            bic r3, r3, #0xF0000000;
            tst r3, #1;
            bne bad;
            adds r3, #4;
            cmp r3, r2;
            bhi bad;
            subs r1, #1;
            b loop;
        good:
            movs r0, #1;
            pop {r4, pc};
        bad:
            movs r0, #0;
            pop {r4, pc};
        """,
        "target": f"""
            adds r2, r0, r1;
            bcs bad;
            {c('r3', cfg.code_lo)}
            cmp r0, r3;
            blo ram;
            {c('r3', cfg.code_hi)}
            cmp r2, r3;
            bhi ram;
            {c('r3', cfg.dram_alias)}
            add r0, r0, r3;
            bx lr;
        ram:
            {c('r3', cfg.ram_lo)}
            cmp r0, r3;
            blo bad;
            {c('r3', cfg.ram_hi)}
            cmp r2, r3;
            bhi bad;
            bx lr;
        bad:
            movs r0, #0;
            bx lr;
        """,
        "sections": """
            push {r4-r10, lr};
            mov r4, r0;
            mov r5, r1;
            mov r6, r2;
            movs r0, #0;
            movs r1, #8;
            mov r2, r6;
        clear:
            str r0, [r2], #4;
            subs r1, #1;
            bne clear;
            add r0, r4, #8;
            cmp r0, r5;
            bhi bad;
            ldrh r0, [r4];
            cmp r0, #1;
            bne bad;
            ldr r1, [r4, #4];
            tst r1, #3;
            bne bad;
            add r0, r4, #8;
            adds r0, r0, r1;
            bcs bad;
            cmp r0, r5;
            bhi bad;
            str r1, [r6];
            mov r4, r0;
        loop:
            cmp r4, r5;
            beq good;
            add r0, r4, #8;
            cmp r0, r5;
            bhi bad;
            ldrh r7, [r4];
            ldrh r8, [r4, #2];
            ldr r9, [r4, #4];
            tst r9, #3;
            bne bad;
            add r0, r4, #8;
            adds r10, r0, r9;
            bcs bad;
            cmp r10, r5;
            bhi bad;
            cmp r7, #2;
            bne not_relocs;
            str r0, [r6, #4];
            lsrs r2, r9, #2;
            str r2, [r6, #8];
            b next;
        not_relocs:
            cmp r7, #3;
            bne not_edits;
            cmp r9, #4;
            blo bad;
            ldr r2, [r0];
            str r2, [r6, #16];
            adds r2, r0, #4;
            str r2, [r6, #12];
            str r10, [r6, #20];
            b next;
        not_edits:
            cmp r7, #4;
            bne unknown;
            str r0, [r6, #24];
            lsrs r2, r9, #2;
            str r2, [r6, #28];
            b next;
        unknown:
            cmp r7, #1;
            beq bad;
            tst r8, #1;
            bne newer;
        next:
            mov r4, r10;
            b loop;
        good:
            movs r0, #0;
            pop {r4-r10, pc};
        bad:
            movs r0, #8;
            pop {r4-r10, pc};
        newer:
            movs r0, #13;
            pop {r4-r10, pc};
        """,
        "apply_relocs": """
            push {r4-r7, lr};
        rloop:
            cmp r2, #0;
            beq rdone;
            ldr r4, [r1], #4;
            lsrs r5, r4, #28;
            bic r4, r4, #0xF0000000;
            add r4, r0, r4;
            cmp r5, #0;
            bne do_movt;
            ldr r6, [r4];
            add r6, r6, r3;
            str r6, [r4];
            b rnext;
        do_movt:
            ldrh r5, [r4];
            ldrh r6, [r4, #2];
            and r7, r5, #0xF;
            lsl r7, r7, #12;
            ubfx r12, r5, #10, #1;
            orr r7, r7, r12, lsl #11;
            ubfx r12, r6, #12, #3;
            orr r7, r7, r12, lsl #8;
            and r12, r6, #0xFF;
            orr r7, r7, r12;
            lsr r12, r3, #16;
            add r7, r7, r12;
            uxth r7, r7;
            bic r5, r5, #0xF;
            bic r5, r5, #0x0400;
            ubfx r12, r7, #12, #4;
            orr r5, r5, r12;
            ubfx r12, r7, #11, #1;
            orr r5, r5, r12, lsl #10;
            bic r6, r6, #0xFF;
            bic r6, r6, #0x7000;
            ubfx r12, r7, #8, #3;
            orr r6, r6, r12, lsl #12;
            and r12, r7, #0xFF;
            orr r6, r6, r12;
            strh r5, [r4];
            strh r6, [r4, #2];
        rnext:
            subs r2, #1;
            b rloop;
        rdone:
            pop {r4-r7, pc};
        """,
    }


def _emit_core_primitives(
    buf: bytearray,
    base_addr: int,
    cfg: ZfcLoaderConfig,
) -> tuple[dict[str, int], list[tuple[int, int, bool, str]]]:
    """Emit CRC-32 table + core Thumb-2 primitives into `buf`, returning symbols and code spans."""
    table_addr = base_addr + len(buf)
    buf.extend(crc32_table_bytes())
    symbols: dict[str, int] = {"crc32_table": table_addr}
    spans: list[tuple[int, int, bool, str]] = []

    srcs = core_sources(cfg, table_addr=table_addr)
    for name in ("crc32", "check_relocs", "target", "sections", "apply_relocs"):
        while len(buf) % 4 != 0:
            buf.extend(b"\x00\xbf")
        fn_addr = base_addr + len(buf)
        code = assemble(srcs[name], fn_addr)
        buf.extend(code)
        symbols[name] = fn_addr
        spans.append((fn_addr, len(code), True, name))
    return symbols, spans


def assemble_core_primitives(
    base_addr: int,
    cfg: ZfcLoaderConfig | None = None,
) -> tuple[bytes, dict[str, int]]:
    """Assemble WLCP v2 core primitives + CRC-32 table into a contiguous Thumb-2 blob."""
    cfg = cfg or ZfcLoaderConfig()
    if base_addr % 4 != 0:
        raise ValueError("base_addr must be 4-byte aligned")

    buf = bytearray()
    symbols, _ = _emit_core_primitives(buf, base_addr, cfg)
    while len(buf) % 4 != 0:
        buf.extend(b"\x00\xbf")
    return bytes(buf), symbols


def _helper_sources() -> dict[str, str]:
    """Return standalone Thumb-2 / ARM helper sources (check_init, call_init, sync, peer_park)."""
    return {
        # int check_init(const uint32_t *init_ptr, uint32_t init_cnt, uint32_t tail_size) -> 1/0
        "check_init": """
            push {r4, lr};
        ciloop:
            cmp r1, #0;
            beq cigood;
            ldr r3, [r0], #4;
            tst r3, #1;
            bne cibad;
            cmp r3, r2;
            bhs cibad;
            subs r1, #1;
            b ciloop;
        cigood:
            movs r0, #1;
            pop {r4, pc};
        cibad:
            movs r0, #0;
            pop {r4, pc};
        """,
        # void call_init(uint32_t tail_base, const uint32_t *init_ptr, uint32_t init_cnt)
        "call_init": """
            push {r4-r6, lr};
            mov r4, r0;
            mov r5, r1;
            mov r6, r2;
        clloop:
            cmp r6, #0;
            beq cldone;
            ldr r1, [r5], #4;
            adds r1, r4, r1;
            orr r1, r1, #1;
            mov r0, r4;
            blx r1;
            subs r6, #1;
            b clloop;
        cldone:
            pop {r4-r6, pc};
        """,
        # void sync(uint32_t addr, uint32_t size)
        "sync": """
            add r1, r0, r1;
            bic r0, r0, #31;
        sloop:
            cmp r0, r1;
            bhs sdone;
            mcr p15, #0, r0, c7, c10, #1;
            adds r0, #32;
            b sloop;
        sdone:
            dsb sy;
            movs r3, #0;
            mcr p15, #0, r3, c7, c5, #0;
            mcr p15, #0, r3, c7, c5, #6;
            dsb sy;
            isb sy;
            bx lr;
        """,
        # ARM-mode IPI handler target on Core 1: void peer_park(volatile uint32_t *flag)
        "peer_park": """
            mov r1, #1;
            str r1, [r0];
            dmb sy;
        pwait:
            wfe;
            ldr r2, [r0];
            tst r2, #2;
            beq pwait;
            mov r3, #0;
            mcr p15, #0, r3, c7, c5, #0;
            mcr p15, #0, r3, c7, c5, #6;
            dsb sy;
            isb sy;
            mov r1, #4;
            str r1, [r0];
            dmb sy;
            bx lr;
        """,
    }


def _validate_source(symbols: dict[str, int]) -> str:
    """Return Thumb-2 source for validate(buf, size, resident_id, sec_out[8]) -> status."""
    c = constant
    return f"""
        push {{r4-r10, lr}};
        mov r4, r0;
        mov r5, r1;
        mov r6, r2;
        mov r7, r3;
        cmp r5, #24;
        blo vbad_hdr;
        ldr r0, [r4];
        {c('r1', 0x50434C57)}
        cmp r0, r1;
        bne vbad_hdr;
        ldr r0, [r4, #4];
        cmp r0, #2;
        bne vbad_hdr;
        ldr r0, [r4, #8];
        cmp r0, r6;
        bne vbad_hdr;
        ldr r0, [r4, #12];
        movw r1, #0xFFFF;
        tst r0, r1;
        bne vbad_hdr;
        ldr r8, [r4, #16];
        adds r0, r8, #24;
        bcs vbad_hdr;
        cmp r0, r5;
        bne vbad_hdr;
        add r0, r4, #24;
        mov r1, r8;
        {invoke(symbols['crc32'], thumb=True)}
        ldr r1, [r4, #20];
        cmp r0, r1;
        bne vbad_crc;
        add r0, r4, #24;
        add r1, r4, r5;
        mov r2, r7;
        {invoke(symbols['sections'], thumb=True)}
        cmp r0, #0;
        beq vsec_ok;
        cmp r0, #13;
        beq vbad_req;
        movs r0, #6;
        pop {{r4-r10, pc}};
    vsec_ok:
        ldr r0, [r7, #4];
        ldr r1, [r7, #8];
        ldr r2, [r7];
        {invoke(symbols['check_relocs'], thumb=True)}
        cmp r0, #1;
        bne vbad_rel;
        ldr r0, [r7, #24];
        ldr r1, [r7, #28];
        ldr r2, [r7];
        {invoke(symbols['check_init'], thumb=True)}
        cmp r0, #1;
        bne vbad_ini;
        ldr r4, [r7, #12];
        ldr r5, [r7, #16];
        ldr r6, [r7, #20];
    vedit_loop:
        cmp r5, #0;
        beq vedit_done;
        add r0, r4, #12;
        cmp r0, r6;
        bhi vbad_edt;
        ldr r8, [r4];
        ldr r9, [r4, #4];
        ldr r10, [r4, #8];
        cmp r9, #0;
        beq vbad_edt;
        adds r0, r9, r9;
        bcs vbad_edt;
        add r0, r0, r10, lsl #2;
        bcs vbad_edt;
        add r1, r4, #12;
        adds r0, r1, r0;
        bcs vbad_edt;
        cmp r0, r6;
        bhi vbad_edt;
        mov r0, r8;
        mov r1, r9;
        {invoke(symbols['target'], thumb=True)}
        cmp r0, #0;
        beq vbad_edt;
        add r0, r4, #12;
        adds r0, r0, r9;
        adds r0, r0, r9;
        mov r1, r10;
        mov r2, r9;
        {invoke(symbols['check_relocs'], thumb=True)}
        cmp r0, #1;
        bne vbad_edt;
        add r0, r4, #12;
        mov r1, r8;
        mov r2, r9;
    vcmp_bytes:
        cmp r2, #0;
        beq vcmp_ok;
        ldrb r3, [r0], #1;
        ldrb r12, [r1], #1;
        cmp r3, r12;
        bne vbad_edt;
        subs r2, #1;
        b vcmp_bytes;
    vcmp_ok:
        add r4, r4, #12;
        adds r4, r4, r9;
        adds r4, r4, r9;
        add r4, r4, r10, lsl #2;
        subs r5, #1;
        b vedit_loop;
    vedit_done:
        sub r0, r6, r4;
        cmp r0, #3;
        bhi vbad_edt;
        movs r0, #0;
        pop {{r4-r10, pc}};
    vbad_hdr:
        movs r0, #4;
        pop {{r4-r10, pc}};
    vbad_crc:
        movs r0, #5;
        pop {{r4-r10, pc}};
    vbad_rel:
        movs r0, #7;
        pop {{r4-r10, pc}};
    vbad_edt:
        movs r0, #8;
        pop {{r4-r10, pc}};
    vbad_ini:
        movs r0, #9;
        pop {{r4-r10, pc}};
    vbad_req:
        movs r0, #12;
        pop {{r4-r10, pc}};
    """


def _apply_edits_source(cfg: ZfcLoaderConfig, symbols: dict[str, int]) -> str:
    """Return Thumb-2 source for apply_edits(edits_ptr, edit_cnt, delta) -> status."""
    assert cfg.page0_record is not None and cfg.cpu_count is not None
    assert cfg.smp_registry is not None and cfg.ipi_slot is not None and cfg.ipi_handler is not None
    assert cfg.ipi_lock is not None and cfg.ipi_unlock is not None
    assert cfg.ipi_call is not None and cfg.ipi_wait_done is not None
    c = constant
    peer_flag_addr = cfg.page0_record + 0x18
    return f"""
        push {{r4-r11, lr}};
        mov r4, r0;
        mov r5, r1;
        mov r6, r2;
        {c('r0', cfg.cpu_count)}
        ldr r7, [r0];
        cmp r7, #1;
        blo esmp_bad;
        cmp r7, #4;
        bhi esmp_bad;
        cmp r7, #1;
        beq eno_smp;
        {c('r0', cfg.smp_registry)}
        ldr r0, [r0];
        cmp r0, #1;
        bne esmp_bad;
        {c('r0', cfg.ipi_slot)}
        ldr r0, [r0];
        {c('r1', cfg.ipi_handler)}
        cmp r0, r1;
        bne esmp_bad;
        {invoke(cfg.ipi_lock, thumb=False)}
        {c('r0', peer_flag_addr)}
        movs r1, #0;
        str r1, [r0];
        dmb sy;
        {c('r0', symbols['peer_park'])}
        {c('r1', peer_flag_addr)}
        movs r2, #0;
        movs r3, #0;
        {invoke(cfg.ipi_call, thumb=False)}
        {c('r0', peer_flag_addr)}
    ewait_park:
        ldr r1, [r0];
        tst r1, #1;
        beq ewait_park;
    eno_smp:
    eloop:
        cmp r5, #0;
        beq edone;
        ldr r8, [r4];
        ldr r9, [r4, #4];
        ldr r10, [r4, #8];
        mov r0, r8;
        mov r1, r9;
        {invoke(symbols['target'], thumb=True)}
        mov r11, r0;
        add r0, r4, #12;
        adds r0, r0, r9;
        mov r1, r11;
        mov r2, r9;
    ecopy:
        cmp r2, #0;
        beq ecopy_done;
        ldrb r3, [r0], #1;
        strb r3, [r1], #1;
        subs r2, #1;
        b ecopy;
    ecopy_done:
        cmp r10, #0;
        beq erel_skip;
        mov r0, r11;
        add r1, r4, #12;
        adds r1, r1, r9;
        adds r1, r1, r9;
        mov r2, r10;
        mov r3, r6;
        {invoke(symbols['apply_relocs'], thumb=True)}
    erel_skip:
        mov r0, r11;
        mov r1, r9;
        {invoke(symbols['sync'], thumb=True)}
        mov r0, r8;
        mov r1, r9;
        {invoke(symbols['sync'], thumb=True)}
        add r4, r4, #12;
        adds r4, r4, r9;
        adds r4, r4, r9;
        add r4, r4, r10, lsl #2;
        subs r5, #1;
        b eloop;
    edone:
        cmp r7, #1;
        beq eret_ok;
        {c('r0', peer_flag_addr)}
        movs r1, #2;
        str r1, [r0];
        dsb sy;
        sev;
        {invoke(cfg.ipi_wait_done, thumb=False)}
        {invoke(cfg.ipi_unlock, thumb=False)}
    eret_ok:
        movs r0, #0;
        pop {{r4-r11, pc}};
    esmp_bad:
        movs r0, #11;
        pop {{r4-r11, pc}};
    """


def _write_log_source(cfg: ZfcLoaderConfig, symbols: dict[str, int]) -> str:
    """Return Thumb-2 source for write_log(status_byte) -> void."""
    assert cfg.memset_zero is not None and cfg.fs_set_path is not None
    assert cfg.fs_open is not None and cfg.fd_write is not None and cfg.fd_close is not None
    c = constant
    return f"""
        push {{r4, r5, lr}};
        sub sp, #56;
        mov r4, r0;
        mov r0, sp;
        movs r1, #40;
        {invoke(cfg.memset_zero, thumb=True)}
        movs r0, #0x53;
        strb r0, [sp, #40];
        movs r0, #0x3D;
        strb r0, [sp, #41];
        lsrs r0, r4, #4;
        and r0, r0, #0xF;
        cmp r0, #10;
        blo hi_digit;
        adds r0, #7;
    hi_digit:
        adds r0, #0x30;
        strb r0, [sp, #42];
        and r0, r4, #0xF;
        cmp r0, #10;
        blo lo_digit;
        adds r0, #7;
    lo_digit:
        adds r0, #0x30;
        strb r0, [sp, #43];
        movs r0, #0x0D;
        strb r0, [sp, #44];
        movs r0, #0x0A;
        strb r0, [sp, #45];
        movs r0, #0;
        str r0, [sp, #48];
        mov r0, sp;
        {c('r1', symbols['log_path'])}
        {invoke(cfg.fs_set_path, thumb=True)}
        mov r0, sp;
        movw r1, #0x301;
        movs r2, #0;
        {invoke(cfg.fs_open, thumb=True)}
        {c('r1', cfg.fs_success)}
        cmp r0, r1;
        bne wdone;
        ldr r0, [sp, #8];
        add r1, sp, #40;
        movs r2, #6;
        add r3, sp, #48;
        {invoke(cfg.fd_write, thumb=True)}
        ldr r0, [sp, #8];
        {invoke(cfg.fd_close, thumb=True)}
    wdone:
        add sp, #56;
        pop {{r4, r5, pc}};
    """


def _load_source(cfg: ZfcLoaderConfig, symbols: dict[str, int], *, resident_id: int) -> str:
    """Return Thumb-2 source for load() -> status (1=OK, 2..12=error)."""
    assert cfg.page0_record is not None and cfg.memset_zero is not None and cfg.memcpy_arm is not None
    assert cfg.fs_set_path is not None and cfg.fs_open is not None
    assert cfg.fs_read is not None and cfg.fs_close is not None
    assert cfg.pool_alloc is not None and cfg.pool_free is not None
    c = constant
    # Stack frame (104 bytes): sp+0..40 = h, sp+40..72 = sec_out[8], sp+72..96 = hdr(24B), sp+96..100 = got
    return f"""
        push {{r4-r10, lr}};
        sub sp, #104;
        {c('r4', cfg.page0_record)}
        mov r0, sp;
        movs r1, #40;
        {invoke(cfg.memset_zero, thumb=True)}
        mov r0, sp;
        {c('r1', symbols['patch_path'])}
        {invoke(cfg.fs_set_path, thumb=True)}
        mov r0, sp;
        movs r1, #0;
        movs r2, #0;
        {invoke(cfg.fs_open, thumb=True)}
        str r0, [r4, #0x20];
        {c('r1', cfg.fs_success)}
        cmp r0, r1;
        beq l_open_ok;
        movs r0, #2;
        b l_exit;
    l_open_ok:
        mov r0, sp;
        add r1, sp, #72;
        movs r2, #24;
        add r3, sp, #96;
        {invoke(cfg.fs_read, thumb=True)}
        str r0, [r4, #0x20];
        {c('r1', cfg.fs_success)}
        cmp r0, r1;
        bne l_hdr_read_err;
        ldr r0, [sp, #96];
        cmp r0, #24;
        beq l_hdr_read_ok;
    l_hdr_read_err:
        mov r0, sp;
        {invoke(cfg.fs_close, thumb=True)}
        movs r0, #3;
        b l_exit;
    l_hdr_read_ok:
        ldr r0, [sp, #72];
        {c('r1', 0x50434C57)}
        cmp r0, r1;
        bne l_hdr_bad;
        ldr r0, [sp, #76];
        cmp r0, #2;
        bne l_hdr_bad;
        ldr r0, [sp, #80];
        {c('r1', resident_id)}
        cmp r0, r1;
        bne l_hdr_bad;
        ldr r0, [sp, #84];
        movw r1, #0xFFFF;
        tst r0, r1;
        bne l_hdr_bad;
        ldr r6, [sp, #88];
        cmp r6, #0;
        beq l_hdr_bad;
        {c('r1', MAX_PATCH_BODY)}
        cmp r6, r1;
        bls l_hdr_valid;
    l_hdr_bad:
        mov r0, sp;
        {invoke(cfg.fs_close, thumb=True)}
        movs r0, #4;
        b l_exit;
    l_hdr_valid:
        adds r0, r6, #24;
        movs r1, #0;
        {invoke(cfg.pool_alloc, thumb=True)}
        mov r5, r0;
        cmp r5, #0;
        bne l_raw_ok;
        mov r0, sp;
        {invoke(cfg.fs_close, thumb=True)}
        movs r0, #10;
        b l_exit;
    l_raw_ok:
        str r5, [r4, #0x10];
        adds r0, r6, #24;
        str r0, [r4, #0x24];
        mov r0, r5;
        add r1, sp, #72;
        movs r2, #24;
        {invoke(cfg.memcpy_arm, thumb=False)}
        adds r7, r5, #24;
        mov r8, r6;
    l_read_loop:
        cmp r8, #0;
        beq l_read_done;
        mov r0, sp;
        mov r1, r7;
        mov r2, r8;
        add r3, sp, #96;
        {invoke(cfg.fs_read, thumb=True)}
        str r0, [r4, #0x20];
        {c('r1', cfg.fs_success)}
        cmp r0, r1;
        bne l_body_read_err;
        ldr r0, [sp, #96];
        cmp r0, #0;
        beq l_body_read_err;
        cmp r0, r8;
        bhi l_body_read_err;
        add r7, r7, r0;
        sub r8, r8, r0;
        b l_read_loop;
    l_body_read_err:
        mov r0, sp;
        {invoke(cfg.fs_close, thumb=True)}
        mov r0, r5;
        {invoke(cfg.pool_free, thumb=True)}
        movs r0, #3;
        b l_exit;
    l_read_done:
        mov r0, sp;
        {invoke(cfg.fs_close, thumb=True)}
        mov r0, r5;
        adds r1, r6, #24;
        {c('r2', resident_id)}
        add r3, sp, #40;
        {invoke(symbols['validate'], thumb=True)}
        cmp r0, #0;
        beq l_val_ok;
        mov r7, r0;
        mov r0, r5;
        {invoke(cfg.pool_free, thumb=True)}
        mov r0, r7;
        b l_exit;
    l_val_ok:
        ldr r0, [sp, #40];
        add r0, r0, #0x10000;
        movs r1, #0;
        {invoke(cfg.pool_alloc, thumb=True)}
        mov r7, r0;
        cmp r7, #0;
        bne l_tail_alloc_ok;
        mov r0, r5;
        {invoke(cfg.pool_free, thumb=True)}
        movs r0, #10;
        b l_exit;
    l_tail_alloc_ok:
        movw r0, #0xFFFF;
        adds r0, r7, r0;
        bic r8, r0, #0xFF;
        bic r8, r8, #0xFF00;
        mov r0, r8;
        adds r1, r5, #32;
        ldr r2, [sp, #40];
        {invoke(cfg.memcpy_arm, thumb=False)}
        ldr r0, [r5, #12];
        sub r9, r8, r0;
        mov r0, r8;
        ldr r1, [sp, #44];
        ldr r2, [sp, #48];
        mov r3, r9;
        {invoke(symbols['apply_relocs'], thumb=True)}
        mov r0, r8;
        ldr r1, [sp, #40];
        {invoke(symbols['sync'], thumb=True)}
        ldr r0, [sp, #52];
        ldr r1, [sp, #56];
        mov r2, r9;
        {invoke(symbols['apply_edits'], thumb=True)}
        cmp r0, #0;
        beq l_edits_ok;
        mov r10, r0;
        mov r0, r7;
        {invoke(cfg.pool_free, thumb=True)}
        mov r0, r5;
        {invoke(cfg.pool_free, thumb=True)}
        mov r0, r10;
        b l_exit;
    l_edits_ok:
        str r8, [r4, #0x08];
        ldr r0, [sp, #56];
        str r0, [r4, #0x14];
        ldr r0, [sp, #68];
        strh r0, [r4, #0x28];
        mov r0, r8;
        ldr r1, [sp, #64];
        ldr r2, [sp, #68];
        {invoke(symbols['call_init'], thumb=True)}
        mov r0, r5;
        {invoke(cfg.pool_free, thumb=True)}
        movs r0, #1;
    l_exit:
        add sp, #104;
        pop {{r4-r10, pc}};
    """


def _run_once_source(cfg: ZfcLoaderConfig, symbols: dict[str, int]) -> str:
    """Return Thumb-2 source for one-shot run_once() -> status."""
    assert cfg.page0_record is not None
    c = constant
    return f"""
        push {{r4-r5, lr}};
        {c('r4', cfg.page0_record)}
        ldr r0, [r4, #0x04];
        cmp r0, #0;
        beq do_run;
        ldr r0, [r4, #0x0C];
        pop {{r4-r5, pc}};
    do_run:
        movs r0, #1;
        str r0, [r4, #0x04];
        {invoke(symbols['load'], thumb=True)}
        mov r5, r0;
        str r5, [r4, #0x0C];
        mov r0, r5;
        {invoke(symbols['write_log'], thumb=True)}
        movs r0, #2;
        str r0, [r4, #0x04];
        mov r0, r5;
        pop {{r4-r5, pc}};
    """


def _stub_source(cfg: ZfcLoaderConfig, symbols: dict[str, int], *, start_ticks: int) -> str:
    """Return Thumb-2 InitTask 1 Hz stub that waits for SD slot 0 mount, loads WL.PAT, and resumes loop."""
    assert cfg.page0_record is not None and cfg.inittask_site is not None
    assert cfg.sleep_ms is not None and cfg.sd_mount_flag is not None
    c = constant
    phase_gate = ""
    if cfg.ui_service_phase is not None:
        phase_gate = f"""
            {c('r1', cfg.ui_service_phase)}
            ldr r1, [r1];
            cmp r1, #0;
            beq stub_resume;
        """
    return f"""
        mov r0, r4;
        {invoke(cfg.sleep_ms, thumb=True)}
        push {{r0-r5, r12, lr}};
        {c('r5', cfg.page0_record)}
        ldrb r1, [r5, #0x2B];
        adds r1, #1;
        strb r1, [r5, #0x2B];
        ldr r1, [r5, #0x04];
        cmp r1, #0;
        bne stub_resume;
        {c('r1', cfg.sd_mount_flag)}
        ldrb r1, [r1];
        cmp r1, #0;
        beq stub_resume;
        {phase_gate}
        ldr r1, [r5, #0x00];
        adds r1, #1;
        str r1, [r5, #0x00];
        {c('r2', start_ticks)}
        cmp r1, r2;
        blo stub_resume;
        movs r1, #1;
        str r1, [r5, #0x04];
        {invoke(symbols['load'], thumb=True)}
        cmp r0, #2;
        bne stub_latch;
        ldr r2, [r5, #0x1C];
        adds r2, #1;
        str r2, [r5, #0x1C];
        cmp r2, #3;
        bhs stub_latch;
        movs r2, #0;
        str r2, [r5, #0x04];
        b stub_resume;
    stub_latch:
        str r0, [r5, #0x0C];
        {invoke(symbols['write_log'], thumb=True)}
        movs r1, #2;
        str r1, [r5, #0x04];
    stub_resume:
        pop {{r0-r5, r12, lr}};
        {c('r12', cfg.inittask_site | 1)}
        bx r12;
    """


def _append_aligned_cstr(buf: bytearray, base_addr: int, text: str) -> int:
    while len(buf) % 4 != 0:
        buf.append(0)
    addr = base_addr + len(buf)
    buf.extend(text.encode("ascii") + b"\x00")
    return addr


def _append_code(
    buf: bytearray,
    base_addr: int,
    name: str,
    source: str,
    symbols: dict[str, int],
    spans: list[tuple[int, int, bool, str]],
    *,
    arm: bool = False,
) -> None:
    pad = (-len(buf)) % 4
    if pad:
        buf.extend(b"\x00\xbf" * (pad // 2) + bytes(pad % 2))
    fn_addr = base_addr + len(buf)
    code = assemble(source, fn_addr, arm=arm)
    buf.extend(code)
    symbols[name] = fn_addr
    spans.append((fn_addr, len(code), not arm, name))


def assemble_full_loader(
    base_addr: int,
    cfg: ZfcLoaderConfig | None = None,
    *,
    resident_id: int = DEFAULT_RESIDENT_ID,
    start_ticks: int = DEFAULT_START_TICKS,
) -> tuple[bytes, dict[str, int], list[tuple[int, int, bool, str]]]:
    """Assemble the complete WLCP v2 resident card loader into a relocatable-free image tail."""
    cfg = cfg or ZfcLoaderConfig()
    cfg.require_full_symbols()
    if base_addr % 4 != 0:
        raise ValueError("base_addr must be 4-byte aligned")

    buf = bytearray()
    symbols, spans = _emit_core_primitives(buf, base_addr, cfg)
    symbols["patch_path"] = _append_aligned_cstr(buf, base_addr, PATCH_PATH)
    symbols["log_path"] = _append_aligned_cstr(buf, base_addr, LOG_PATH)

    helpers = _helper_sources()
    _append_code(buf, base_addr, "check_init", helpers["check_init"], symbols, spans)
    _append_code(buf, base_addr, "call_init", helpers["call_init"], symbols, spans)
    _append_code(buf, base_addr, "sync", helpers["sync"], symbols, spans)
    _append_code(buf, base_addr, "peer_park", helpers["peer_park"], symbols, spans, arm=True)

    _append_code(buf, base_addr, "validate", _validate_source(symbols), symbols, spans)
    _append_code(buf, base_addr, "apply_edits", _apply_edits_source(cfg, symbols), symbols, spans)
    _append_code(buf, base_addr, "write_log", _write_log_source(cfg, symbols), symbols, spans)
    _append_code(buf, base_addr, "load", _load_source(cfg, symbols, resident_id=resident_id), symbols, spans)
    _append_code(buf, base_addr, "run_once", _run_once_source(cfg, symbols), symbols, spans)
    _append_code(buf, base_addr, "stub", _stub_source(cfg, symbols, start_ticks=start_ticks), symbols, spans)

    while len(buf) % 4 != 0:
        buf.extend(b"\x00\xbf")
    return bytes(buf), symbols, spans


def install_resident_loader(
    plan: Plan,
    cfg: ZfcLoaderConfig | None = None,
    *,
    resident_id: int = DEFAULT_RESIDENT_ID,
    start_ticks: int = DEFAULT_START_TICKS,
    allow_unverified: bool = False,
    telemetry_banner: bool = False,
) -> dict[str, int]:
    """Install the full WLCP v2 resident card loader into `plan` and hook `INITTASK_SLEEP_SITE`."""
    cfg = cfg or ZfcLoaderConfig()
    if allow_unverified:
        cfg.require_full_symbols()
    else:
        cfg.require_flash_ready()

    base_addr = plan.address
    blob, symbols, spans = assemble_full_loader(
        base_addr,
        cfg,
        resident_id=resident_id,
        start_ticks=start_ticks,
    )
    alloc_addr = plan.alloc(blob, is_code=False, name="wlcp_resident_loader")
    assert alloc_addr == base_addr
    plan.code_spans.extend(spans)
    plan.resident.update(symbols)

    assert cfg.inittask_site is not None and cfg.sd_mount_flag is not None
    plan.edit(
        cfg.inittask_site,
        branch_jump(cfg.inittask_site, symbols["stub"], length=len(EXPECTED_INITTASK_SLEEP_BYTES), thumb=True),
        "wlcp_inittask_hook",
        expected=EXPECTED_INITTASK_SLEEP_BYTES,
        is_code=True,
        thumb=True,
    )
    plan.features["wlcp_loader"] = {
        "resident_id": hex(resident_id),
        "base_addr": hex(base_addr),
        "size": len(blob),
        "hook_site": hex(cfg.inittask_site),
        "sd_mount_flag": hex(cfg.sd_mount_flag),
        "start_ticks": start_ticks,
        "stub": hex(symbols["stub"]),
        "run_once": hex(symbols["run_once"]),
    }
    if telemetry_banner:
        from .firmware_banner import install_resident_telemetry_banner

        banner_syms = install_resident_telemetry_banner(plan, loader_cfg=cfg)
        plan.features["resident_telemetry_banner"] = {
            k: hex(v) for k, v in banner_syms.items()
        }
        symbols.update({f"telemetry_{k}": v for k, v in banner_syms.items()})
    return symbols


def build_card_patch(
    source: bytes,
    *,
    resident_id: int = DEFAULT_RESIDENT_ID,
    features: Sequence[Callable[[Plan], None]],
    strict: bool = True,
) -> tuple[bytes, CardPatch]:
    """Build a relocatable WLCP v2 patch by linking `features` at CHECK_BASES[0] and CHECK_BASES[1]."""
    delta = CHECK_BASES[1] - CHECK_BASES[0]
    plans: list[Plan] = []
    for base in CHECK_BASES:
        p = Plan(source, tail_base=base, card=True, strict=strict)
        for fn in features:
            fn(p)
        plans.append(p)

    p0, p1 = plans
    tail0 = bytes(p0.tail)
    tail1 = bytes(p1.tail)
    tail_relocs = find_relocs(tail0, tail1, delta, where="tail")

    if len(p0.edits) != len(p1.edits):
        raise ValueError("Feature edit counts differ across relocation link bases")
    card_edits: list[CardEdit] = []
    for e0, e1 in zip(p0.edits, p1.edits):
        if e0.offset != e1.offset or e0.expected != e1.expected:
            raise ValueError(f"Edit '{e0.name}' differs in offset or expected bytes across bases")
        va = p0.image.base + e0.offset
        erel = find_relocs(e0.replacement, e1.replacement, delta, where=f"edit:{e0.name}")
        card_edits.append(
            CardEdit(
                address=va,
                expected=e0.expected,
                replacement=e0.replacement,
                relocs=erel,
                name=e0.name,
            )
        )

    if len(p0.ram_edits) != len(p1.ram_edits):
        raise ValueError("Feature ram_edit counts differ across relocation link bases")
    for (a0, exp0, rep0, n0), (a1, exp1, rep1, _) in zip(p0.ram_edits, p1.ram_edits):
        if a0 != a1 or exp0 != exp1:
            raise ValueError(f"RAM edit '{n0}' differs across bases")
        erel = find_relocs(rep0, rep1, delta, where=f"ram_edit:{n0}")
        card_edits.append(CardEdit(address=a0, expected=exp0, replacement=rep0, relocs=erel, name=n0))

    if len(p0.init_functions) != len(p1.init_functions):
        raise ValueError("Feature init function counts differ across bases")
    init_offsets: list[int] = []
    for f0, f1 in zip(p0.init_functions, p1.init_functions):
        off0 = f0 - CHECK_BASES[0]
        off1 = f1 - CHECK_BASES[1]
        if off0 != off1:
            raise ValueError("Init function offset differs across bases")
        init_offsets.append(off0)

    # Pack re-linked at standard LINK_BASE (0x20000000) so relative delta stays exact
    p_link = Plan(source, tail_base=LINK_BASE, card=True, strict=strict)
    for fn in features:
        fn(p_link)
    link_edits: list[CardEdit] = []
    for ce, el in zip(card_edits, p_link.edits + [
        type("RamE", (), {"replacement": rep})() for _, _, rep, _ in p_link.ram_edits
    ]):
        link_edits.append(
            CardEdit(
                address=ce.address,
                expected=ce.expected,
                replacement=el.replacement,
                relocs=ce.relocs,
                name=ce.name,
            )
        )

    patch = CardPatch(
        resident_id=resident_id,
        tail=bytes(p_link.tail),
        relocs=tail_relocs,
        edits=link_edits,
        init=init_offsets,
        link_base=LINK_BASE,
    )
    blob = pack_wlcp(patch)
    # Round-trip structural validation before returning
    unpack_wlcp(blob, expected_resident_id=resident_id)
    return blob, patch
