"""Read-only static reconnaissance for Nikon Z fc C 1.81 EG firmware.

Validates known Z fc anchors, checks scatter & NOR-in-DRAM mirror layout,
documents the dual-source IMU driver (GPIO 0x77 -> ICM-42605 @ 0x68 vs 0x1D accel),
and records key strings/anchors for WLCP card-loader, PTP, and photo-lut porting.
"""

from __future__ import annotations

import struct

from ..assembly import disassemble
from ..loader.card_loader import FirmwareBannerConfig, ZfcLoaderConfig
from ..platform.zfc_181 import BASE, FIRMWARE, MODEL, StockImage, sha256

KNOWN_ANCHORS = {
    "zebra_gate_a": 0x101765DA,
    "zebra_gate_b": 0x10176706,
    "memcpy_arm": 0x10198A48,
    "orientation_getter": 0x10218AD6,
    "imu_accel_read": 0x1021911C,
    "imu_init": 0x1021959C,
    "imu_hook_site": 0x10219842,
    "imu_chip_getter": 0x101D286A,
    "video_engine_gate": 0x1029E088,
    "slowmo_limit_ms": 0x102A0470,
    "mode_index_mapper": 0x103543DC,
    "mode_table": 0x10717144,
    "tkhd_matrix_copy": 0x102EC628,
    "fw_version_page_c94": 0x104E05F8,
    "isp_gamma_writer": 0x1011D68C,
    "isp_curve257_writer": 0x1011DAD8,
    "isp_hue36_writer": 0x1011DF14,
    "ptp_service_table": 0x116E2674,
}

EXPECTED_IMU_HOOK_BYTES = bytes.fromhex("fff76bfc0128b5d1")

STRING_NEEDLES = (
    b"PICCON",
    b"NP3",
    b"CUSTOMPC",
    b"LVIIP",
    b"LVMIPU",
    b"IMPIIP",
    b"IMPMIPU",
    b"IMPTM",
    b"ICM",
    b"42605",
    b"GYRO",
    b"SAPP",
    b"BootLoader",
)


def _find_occurrences(data: bytes, needle: bytes, limit: int = 16) -> list[str]:
    out: list[str] = []
    pos = 0
    while len(out) < limit:
        idx = data.find(needle, pos)
        if idx < 0:
            break
        out.append(hex(BASE + idx))
        pos = idx + 1
    return out


def _probe_imu_region(img: StockImage) -> dict:
    """Inspect dual-source IMU driver around 0x1021911C..0x10219C00."""
    hook_raw = img.read(KNOWN_ANCHORS["imu_hook_site"], 8)
    hook_disasm = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(hook_raw, KNOWN_ANCHORS["imu_hook_site"], thumb=True)
    ]

    # Disassemble GPIO 0x77 -> [0xC1807DDC] assignment in 0x10219BC0..0x10219BD4
    gpio_disasm = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(img.read(0x10219BC0, 0x14), 0x10219BC0, thumb=True)
    ]

    # Include the read length and I2C submission so the sampled channels can be identified.
    branch_disasm = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(img.read(0x10219140, 0x42), 0x10219140, thumb=True)
    ]

    getter_disasm = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(
            img.read(KNOWN_ANCHORS["orientation_getter"], 24),
            KNOWN_ANCHORS["orientation_getter"],
            thumb=True,
        )
    ]
    memcpy_disasm = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(
            img.read(KNOWN_ANCHORS["memcpy_arm"], 16),
            KNOWN_ANCHORS["memcpy_arm"],
            thumb=False,
        )
    ]

    return {
        "imu_hook_site": {
            "address": hex(KNOWN_ANCHORS["imu_hook_site"]),
            "stock_hex": hook_raw.hex(),
            "matches_expected": hook_raw == EXPECTED_IMU_HOOK_BYTES,
            "disasm": hook_disasm,
        },
        "imu_dual_source": {
            "selector_ram_va": "0xc1807ddc",
            "selector_gpio_arg": "0x77",
            "gpio_selector_disasm": gpio_disasm,
            "i2c_branch_disasm": branch_disasm,
            "branch_1": "ICM-42605 6-axis IMU (I2C 0x68, ACCEL_DATA 0x1F, BANK 0x76, ACCEL_CONFIG0 0x50, PWR_MGMT0 0x4E)",
            "branch_0": "3-axis 12-bit accelerometer (I2C 0x1D)",
            "hardware_status": "Batch-dependent via logical GPIO 0x77; read [0xC1807DDC] on physical body to confirm.",
        },
        "orientation_getter_disasm": getter_disasm,
        "memcpy_arm_disasm": memcpy_disasm,
    }


def _probe_mode_table(img: StockImage) -> list[dict]:
    base = KNOWN_ANCHORS["mode_table"]
    rows: list[dict] = []
    for idx in range(30):
        raw = img.read(base + idx * 0x1C, 0x1C)
        w, h, num, den, rsv, hi_lo, max_bps, avg_bps = struct.unpack("<HHIIIIII", raw)
        rows.append(
            {
                "rec": idx,
                "width": w,
                "height": h,
                "fps_num": num,
                "fps_den": den,
                "mask_lo": hi_lo & 0xFFFF,
                "hi_field": hi_lo >> 16,
                "max_mbps": round(max_bps / 1_000_000, 2),
                "avg_mbps": round(avg_bps / 1_000_000, 2),
            }
        )
    return rows


def _probe_wlcp_symbols(img: StockImage) -> dict:
    """Verify all statically located Z fc C 1.81 WLCP v2 & firmware-banner symbols."""
    cfg = ZfcLoaderConfig()
    fb = FirmwareBannerConfig()

    checks = {
        "fs_set_path": img.read(cfg.fs_set_path, 4) == bytes.fromhex("01607047"),  # type: ignore[arg-type]
        "fs_open_loads_success": img.words(0x1033729C, 1)[0] == 0x04370089,
        "fs_close_calls_fd_close": any(
            i.mnemonic == "bl" and i.op_str == f"#{cfg.fd_close:#x}"
            for i in disassemble(img.read(cfg.fs_close, 12), cfg.fs_close, thumb=True)  # type: ignore[arg-type]
        ),
        "fs_read_thumb_prologue": img.read(cfg.fs_read, 2) == bytes.fromhex("10b5"),  # type: ignore[arg-type]
        "fd_write_thumb_prologue": img.read(cfg.fd_write, 2) == bytes.fromhex("f0b5"),  # type: ignore[arg-type]
        "pool_alloc_table": (
            img.read(cfg.pool_alloc, 4) == bytes.fromhex("0a460146")  # type: ignore[arg-type]
            and img.words(0x1020DB34, 1)[0] == 0xC1F8AE18
        ),
        "pool_free_thumb": img.read(cfg.pool_free, 4) == bytes.fromhex("2b490022"),  # type: ignore[arg-type]
        "memset_zero_thumb": img.read(cfg.memset_zero, 4) == bytes.fromhex("4ff00002"),  # type: ignore[arg-type]
        "memcpy_arm": img.read(cfg.memcpy_arm, 4) == bytes.fromhex("030052e3"),  # type: ignore[arg-type]
        "smp_registry_literal": img.words(0x10051BA8, 1)[0] == cfg.smp_registry,
        "smp_ipi_handler_literal": img.words(0x10051BD8, 1)[0] == cfg.ipi_handler,
        "smp_ipi_table_literal": img.words(0x10051BDC, 1)[0] == (cfg.ipi_slot - 4),  # type: ignore[operator]
        "cpu_count_literal": img.words(0x10037D90, 1)[0] == cfg.cpu_count,
        "page0_all_zero_44b": all(w == 0 for w in img.words(cfg.page0_record, 11)),  # type: ignore[arg-type]
        "page394_setup_entry": img.words(0xC183A9B0, 1)[0] == 0x018A0002,
        "fw_banner_site": img.read(fb.site, len(fb.expected_site_bytes)) == fb.expected_site_bytes,
        "fw_banner_large_table": img.words(0x104D0838, 1)[0] == fb.large_table,
    }

    return {
        "all_verified": all(checks.values()),
        "checks": checks,
        "loader_symbols": {
            "imu_site": hex(cfg.imu_site),  # type: ignore[arg-type]
            "accel_read": hex(cfg.accel_read),  # type: ignore[arg-type]
            "imu_success": hex(cfg.imu_success),  # type: ignore[arg-type]
            "imu_failure": hex(cfg.imu_failure),  # type: ignore[arg-type]
            "memset_zero": hex(cfg.memset_zero),  # type: ignore[arg-type]
            "memcpy_arm": hex(cfg.memcpy_arm),  # type: ignore[arg-type]
            "fs_set_path": hex(cfg.fs_set_path),  # type: ignore[arg-type]
            "fs_open": hex(cfg.fs_open),  # type: ignore[arg-type]
            "fs_close": hex(cfg.fs_close),  # type: ignore[arg-type]
            "fs_read": hex(cfg.fs_read),  # type: ignore[arg-type]
            "fd_close": hex(cfg.fd_close),  # type: ignore[arg-type]
            "fd_write": hex(cfg.fd_write),  # type: ignore[arg-type]
            "pool_alloc": hex(cfg.pool_alloc),  # type: ignore[arg-type]
            "pool_free": hex(cfg.pool_free),  # type: ignore[arg-type]
            "smp_registry": hex(cfg.smp_registry),  # type: ignore[arg-type]
            "cpu_count_candidate": hex(cfg.cpu_count),  # type: ignore[arg-type]
            "ipi_slot": hex(cfg.ipi_slot),  # type: ignore[arg-type]
            "ipi_handler": hex(cfg.ipi_handler),  # type: ignore[arg-type]
            "ipi_lock": hex(cfg.ipi_lock),  # type: ignore[arg-type]
            "ipi_unlock": hex(cfg.ipi_unlock),  # type: ignore[arg-type]
            "ipi_call": hex(cfg.ipi_call),  # type: ignore[arg-type]
            "ipi_wait_done": hex(cfg.ipi_wait_done),  # type: ignore[arg-type]
            "page0_record": hex(cfg.page0_record),  # type: ignore[arg-type]
            "cell_addr": hex(cfg.cell_addr),  # type: ignore[arg-type]
            "ui_service_phase": None,
        },
        "firmware_banner": {
            "page_builder": hex(fb.page_builder),
            "site": hex(fb.site),
            "small": hex(fb.small),
            "large": hex(fb.large),
            "large_table": hex(fb.large_table),
            "widget": hex(fb.widget),
            "set_text": hex(fb.set_text),
            "bind": hex(fb.bind),
            "align": hex(fb.align),
            "show": hex(fb.show),
        },
    }


def run_recon(eg_bytes: bytes, *, strict: bool = True) -> dict:
    """Execute read-only static reconnaissance on an extracted Z fc EG module."""
    img = StockImage(eg_bytes, strict=strict)
    payload = img.data[:-2]

    strings = {
        needle.decode("ascii", "replace"): _find_occurrences(payload, needle)
        for needle in STRING_NEEDLES
    }

    slowmo_ms = struct.unpack_from("<I", img.read(KNOWN_ANCHORS["slowmo_limit_ms"], 4))[0]
    zebra_a = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(
            img.read(KNOWN_ANCHORS["zebra_gate_a"], 12), KNOWN_ANCHORS["zebra_gate_a"], thumb=True
        )
    ]
    zebra_b = [
        f"{i.address:#x}: {i.mnemonic} {i.op_str}"
        for i in disassemble(
            img.read(KNOWN_ANCHORS["zebra_gate_b"], 12), KNOWN_ANCHORS["zebra_gate_b"], thumb=True
        )
    ]

    dram_words = img.words(0x10215624, 3)
    dram_mirror = {
        "table_va": "0x10215624",
        "ram_base": hex(dram_words[0]),
        "nor_dram_alias": hex(dram_words[1]),
        "nor_dram_end": hex(dram_words[2]),
        "matches_expeed6_7mb_mirror": dram_words == (0xC1800000, 0xCC400000, 0xCCB00000),
    }

    ptp_words = img.words(KNOWN_ANCHORS["ptp_service_table"], 15)
    ptp_table = {
        "table_va": hex(KNOWN_ANCHORS["ptp_service_table"]),
        "opcodes_found": [hex(ptp_words[0]), hex(ptp_words[7]), hex(ptp_words[14])],
        "matches_94fd_94fe_94ff": (ptp_words[0], ptp_words[7], ptp_words[14]) == (0x94FD, 0x94FE, 0x94FF),
    }

    isp_lut_writers = {
        "gamma_0x20383900": hex(KNOWN_ANCHORS["isp_gamma_writer"]),
        "curve257_0x20385134": hex(KNOWN_ANCHORS["isp_curve257_writer"]),
        "hue36_0x20381F90": hex(KNOWN_ANCHORS["isp_hue36_writer"]),
        "fw_version_page_c94": hex(KNOWN_ANCHORS["fw_version_page_c94"]),
    }

    return {
        "model": MODEL,
        "firmware": FIRMWARE,
        "eg_size": len(img.data),
        "eg_sha256": sha256(img.data),
        "scatter": (
            None
            if img.scatter is None
            else {
                "source": hex(img.scatter.source),
                "destination": hex(img.scatter.destination),
                "length": hex(img.scatter.length),
                "entry": hex(img.scatter.entry),
            }
        ),
        "dram_mirror": dram_mirror,
        "anchors": {
            "slowmo_limit_ms": slowmo_ms,
            "zebra_gate_a": zebra_a,
            "zebra_gate_b": zebra_b,
        },
        "imu_probe": _probe_imu_region(img),
        "wlcp_symbols": _probe_wlcp_symbols(img),
        "ptp_service_table": ptp_table,
        "isp_lut_writers": isp_lut_writers,
        "mode_table_sample": _probe_mode_table(img)[:10],
        "string_hits": strings,
    }
