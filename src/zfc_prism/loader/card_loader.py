"""Source-only ARM Thumb-2 WLCP v2 card-loader core primitives for Nikon Z fc.

All firmware-specific native hook/FS/pool/IPI addresses in `ZfcLoaderConfig` default
to `None` until independently verified on Z fc C 1.81 via `zfc-prism recon`.
Core pure primitives (`crc32`, `sections`, `check_relocs`, `target`, `apply_relocs`)
are 100% source-assembled via Keystone and directly executable in Unicorn.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from ..assembly import assemble, constant


@dataclass(frozen=True)
class ZfcLoaderConfig:
    code_lo: int = 0x10020000
    code_hi: int = 0x10700000
    dram_alias: int = 0xCC400000 - 0x10000000
    ram_lo: int = 0xC1800000
    ram_hi: int = 0xC7A00000
    # Verified Z fc C 1.81 IMU task hook anchors (from read-only recon):
    imu_site: int | None = 0x10219842
    accel_read: int | None = 0x1021911C
    imu_success: int | None = 0x1021984A
    imu_failure: int | None = 0x102197B6
    # Remaining firmware-specific symbols still requiring full C 1.81 verification:
    cell_addr: int | None = None
    fs_set_path: int | None = None
    fs_open: int | None = None
    fs_read: int | None = None
    fs_close: int | None = None
    pool_alloc: int | None = None
    pool_free: int | None = None

    def require_full_symbols(self) -> None:
        missing = [
            name
            for name in (
                "imu_site",
                "accel_read",
                "imu_success",
                "imu_failure",
                "cell_addr",
                "fs_set_path",
                "fs_open",
                "fs_read",
                "fs_close",
                "pool_alloc",
                "pool_free",
            )
            if getattr(self, name) is None
        ]
        if missing:
            raise ValueError(
                "Cannot build resident flashable EG loader until Z fc C 1.81 symbols "
                f"are verified and populated: {', '.join(missing)}"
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
        # uint32_t crc32(const uint8_t *data, uint32_t len)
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
        # int check_relocs(const uint32_t *relocs, uint32_t count, uint32_t limit) -> 1 or 0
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
        # uint32_t target(uint32_t address, uint32_t size) -> writable alias/RAM addr or 0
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
        # uint32_t sections(const uint8_t *body, const uint8_t *end, uint32_t out[8])
        # out[0..7] = tail_size, relocs_ptr, reloc_cnt, edits_ptr, edit_cnt, edits_end, init_ptr, init_cnt
        # returns 0 (ok), 8 (bad structure), 13 (unknown REQUIRED section)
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
        # void apply_relocs(uint8_t *base, const uint32_t *relocs, uint32_t count, int32_t delta)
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


def assemble_core_primitives(
    base_addr: int,
    cfg: ZfcLoaderConfig | None = None,
) -> tuple[bytes, dict[str, int]]:
    """Assemble WLCP v2 core primitives + CRC-32 table into a contiguous Thumb-2 blob."""
    cfg = cfg or ZfcLoaderConfig()
    if base_addr % 4 != 0:
        raise ValueError("base_addr must be 4-byte aligned")

    buf = bytearray()
    table_addr = base_addr
    buf.extend(crc32_table_bytes())

    srcs = core_sources(cfg, table_addr=table_addr)
    symbols: dict[str, int] = {"crc32_table": table_addr}
    for name in ("crc32", "check_relocs", "target", "sections", "apply_relocs"):
        while len(buf) % 4 != 0:
            buf.extend(b"\x00\xbf")
        fn_addr = base_addr + len(buf)
        code = assemble(srcs[name], fn_addr)
        buf.extend(code)
        symbols[name] = fn_addr

    while len(buf) % 4 != 0:
        buf.extend(b"\x00\xbf")
    return bytes(buf), symbols
