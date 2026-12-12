"""Firmware version page banner module for Nikon Z fc C 1.81."""

from __future__ import annotations

from ..assembly import assemble, branch_jump, constant, invoke, jump
from ..plan import Plan
from .card_loader import FirmwareBannerConfig, ZfcLoaderConfig


def _cstr(text: str, name: str) -> bytes:
    raw = text.encode("ascii")
    if not raw or b"\x00" in raw or len(raw) > 48:
        raise ValueError(f"{name} must be 1..48 non-NUL ASCII characters")
    return raw + b"\x00"


def _emit_row_widget(
    *,
    is_value: bool,
    text_addr: int | None,
    cfg: FirmwareBannerConfig,
    skip_label: str,
    slot_sp_offset: int = 0x74,
    text_sp_offset: int | None = None,
) -> str:
    """Emit Thumb-2 code for one banner widget (label or value) with bounds + null guard."""
    if is_value:
        load_id = "add.w r2, r8, r4, lsl #2; ldrh r0, [r2, #2];"
        text_style = 0
        align_r2 = 1
        align_sp = 0
    else:
        load_id = "ldrh.w r0, [r8, r4, lsl #2];"
        text_style = 2
        align_r2 = 0
        align_sp = 1

    if text_sp_offset is not None:
        load_text = f"add r0, sp, #{text_sp_offset};"
    else:
        assert text_addr is not None
        load_text = constant("r0", text_addr)

    return f"""
        {load_id}
        ldr.w r1, [sb, #0xc];
        {invoke(cfg.widget, thumb=True)}
        cmp r0, #0;
        beq {skip_label};
        mov r5, r0;
        {load_text}
        ldrh r1, [sp, #{slot_sp_offset}];
        movs r2, #{text_style};
        {invoke(cfg.set_text, thumb=True)}
        ldrh r1, [sp, #{slot_sp_offset}];
        adds r2, r1, #1;
        strh r2, [sp, #{slot_sp_offset}];
        mov r0, r5;
        {invoke(cfg.bind, thumb=True)}
        movs r0, #{align_sp};
        str r0, [sp];
        mov r0, r5;
        movs r1, #0;
        movs r2, #{align_r2};
        movs r3, #0;
        {invoke(cfg.align, thumb=True)}
        mov r0, r5;
        movs r1, #1;
        {invoke(cfg.show, thumb=True)}
    {skip_label}:
    """


def banner_hook_source(
    *,
    label_addr: int,
    value_addr: int,
    cfg: FirmwareBannerConfig,
) -> str:
    """Return Thumb-2 assembly source for the Setup -> Firmware version banner hook."""
    c = constant
    label_code = _emit_row_widget(is_value=False, text_addr=label_addr, cfg=cfg, skip_label="skip_label")
    value_code = _emit_row_widget(is_value=True, text_addr=value_addr, cfg=cfg, skip_label="skip_value")
    return f"""
        push {{r0-r3, r5-r7, lr}};
        sub sp, #8;
        cmp r4, #7;
        bhs skip_banner;
        {label_code}
        {value_code}
        adds r4, #1;
    skip_banner:
        add sp, #8;
        pop {{r0-r3, r5-r7, lr}};
        cmp r4, #6;
        blt use_small;
        {c('r6', cfg.large_table)}
        movs r5, #0;
        cmp r4, #6;
        {c('r12', cfg.large | 1)}
        bx r12;
    use_small:
        {c('r12', cfg.small | 1)}
        bx r12;
    """


def install_firmware_banner(
    plan: Plan,
    *,
    label: str = "WL",
    value: str = "PRISM",
    cfg: FirmwareBannerConfig | None = None,
) -> dict[str, int]:
    """Allocate banner strings + Thumb-2 hook into `plan` and patch `cfg.site`."""
    cfg = cfg or FirmwareBannerConfig()
    label_addr = plan.alloc(_cstr(label, "label"), name="fw_banner_label")
    value_addr = plan.alloc(_cstr(value, "value"), name="fw_banner_value")

    hook_addr = plan.address
    src = banner_hook_source(label_addr=label_addr, value_addr=value_addr, cfg=cfg)
    code = assemble(src, hook_addr)
    alloc_addr = plan.alloc(code, is_code=True, thumb=True, name="firmware_banner_hook")
    assert alloc_addr == hook_addr

    plan.edit(
        cfg.site,
        jump(cfg.site, hook_addr, length=10, thumb=True),
        "firmware_banner_hook",
        expected=cfg.expected_site_bytes,
        is_code=True,
        thumb=True,
    )
    return {
        "label_addr": label_addr,
        "value_addr": value_addr,
        "hook_addr": hook_addr,
    }


TELEMETRY_WL_LABEL = b"WL\x00"
TELEMETRY_ER_LABEL = b"ER\x00"
TELEMETRY_ROW1_TEMPLATE = b"B00 F0 S0 C00\x00"
TELEMETRY_ROW2_TEMPLATE = b"00000000 P0 T0\x00"


def resident_telemetry_banner_source(
    *,
    wl_label_addr: int,
    er_label_addr: int,
    row1_tmpl_addr: int,
    row2_tmpl_addr: int,
    loader_cfg: ZfcLoaderConfig,
    cfg: FirmwareBannerConfig,
) -> str:
    """Return Thumb-2 assembly source for the resident live-telemetry Firmware version banner."""
    assert loader_cfg.page0_record is not None and loader_cfg.sd_mount_flag is not None
    c = constant
    row1_label = _emit_row_widget(
        is_value=False,
        text_addr=wl_label_addr,
        cfg=cfg,
        skip_label="skip_r1_label",
        slot_sp_offset=0x94,
    )
    row1_value = _emit_row_widget(
        is_value=True,
        text_addr=None,
        cfg=cfg,
        skip_label="skip_r1_value",
        slot_sp_offset=0x94,
        text_sp_offset=8,
    )
    row2_label = _emit_row_widget(
        is_value=False,
        text_addr=er_label_addr,
        cfg=cfg,
        skip_label="skip_r2_label",
        slot_sp_offset=0x94,
    )
    row2_value = _emit_row_widget(
        is_value=True,
        text_addr=None,
        cfg=cfg,
        skip_label="skip_r2_value",
        slot_sp_offset=0x94,
        text_sp_offset=24,
    )
    return f"""
        push {{r0-r3, r5-r7, lr}};
        sub sp, #40;

        {c('r0', row1_tmpl_addr)}
        add r1, sp, #8;
        movs r2, #{len(TELEMETRY_ROW1_TEMPLATE)};
    copy_r1:
        ldrb r3, [r0], #1;
        strb r3, [r1], #1;
        subs r2, #1;
        bne copy_r1;

        {c('r0', row2_tmpl_addr)}
        add r1, sp, #24;
        movs r2, #{len(TELEMETRY_ROW2_TEMPLATE)};
    copy_r2:
        ldrb r3, [r0], #1;
        strb r3, [r1], #1;
        subs r2, #1;
        bne copy_r2;

        {c('r7', loader_cfg.page0_record)}
        add r6, sp, #8;
        ldrb r0, [r7, #0x2B];
        adds r1, r6, #1;
        movs r2, #2;
        bl fmt_hex;

        {c('r0', loader_cfg.sd_mount_flag)}
        ldrb r0, [r0];
        adds r1, r6, #5;
        movs r2, #1;
        bl fmt_hex;

        ldr r0, [r7, #0x04];
        adds r1, r6, #8;
        movs r2, #1;
        bl fmt_hex;

        ldr r0, [r7, #0x0C];
        adds r1, r6, #11;
        movs r2, #2;
        bl fmt_hex;

        add r6, sp, #24;
        ldr r0, [r7, #0x20];
        mov r1, r6;
        movs r2, #8;
        bl fmt_hex;

        ldr r0, [r7, #0x18];
        adds r1, r6, #10;
        movs r2, #1;
        bl fmt_hex;

        ldr r0, [r7, #0x00];
        adds r1, r6, #13;
        movs r2, #1;
        bl fmt_hex;

        cmp r4, #7;
        bhs skip_row1;
        {row1_label}
        {row1_value}
        adds r4, #1;
    skip_row1:
        cmp r4, #7;
        bhs skip_row2;
        {row2_label}
        {row2_value}
        adds r4, #1;
    skip_row2:
        add sp, #40;
        pop {{r0-r3, r5-r7, lr}};
        cmp r4, #6;
        blt use_small;
        {c('r6', cfg.large_table)}
        movs r5, #0;
        cmp r4, #6;
        {c('r12', cfg.large | 1)}
        bx r12;
    use_small:
        {c('r12', cfg.small | 1)}
        bx r12;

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


def install_resident_telemetry_banner(
    plan: Plan,
    *,
    loader_cfg: ZfcLoaderConfig | None = None,
    cfg: FirmwareBannerConfig | None = None,
) -> dict[str, int]:
    """Allocate resident live-telemetry banner strings + Thumb-2 hook and patch `cfg.site`."""
    if plan.card:
        raise ValueError("install_resident_telemetry_banner is only valid for resident builds (card=False)")
    loader_cfg = loader_cfg or ZfcLoaderConfig()
    loader_cfg.require_full_symbols()
    cfg = cfg or FirmwareBannerConfig()

    wl_label_addr = plan.alloc(TELEMETRY_WL_LABEL, name="telemetry_wl_label")
    er_label_addr = plan.alloc(TELEMETRY_ER_LABEL, name="telemetry_er_label")
    row1_tmpl_addr = plan.alloc(TELEMETRY_ROW1_TEMPLATE, name="telemetry_row1_tmpl")
    row2_tmpl_addr = plan.alloc(TELEMETRY_ROW2_TEMPLATE, name="telemetry_row2_tmpl")

    hook_addr = plan.address
    src = resident_telemetry_banner_source(
        wl_label_addr=wl_label_addr,
        er_label_addr=er_label_addr,
        row1_tmpl_addr=row1_tmpl_addr,
        row2_tmpl_addr=row2_tmpl_addr,
        loader_cfg=loader_cfg,
        cfg=cfg,
    )
    code = assemble(src, hook_addr)
    alloc_addr = plan.alloc(code, is_code=True, thumb=True, name="resident_telemetry_banner_hook")
    assert alloc_addr == hook_addr

    plan.edit(
        cfg.site,
        branch_jump(cfg.site, hook_addr, length=10, thumb=True),
        "resident_telemetry_banner_hook",
        expected=cfg.expected_site_bytes,
        is_code=True,
        thumb=True,
    )
    return {
        "wl_label_addr": wl_label_addr,
        "er_label_addr": er_label_addr,
        "row1_tmpl_addr": row1_tmpl_addr,
        "row2_tmpl_addr": row2_tmpl_addr,
        "hook_addr": hook_addr,
    }


FW_C_LABEL_ADDR = 0x104D0844


def minimal_cave_probe_source(*, cfg: FirmwareBannerConfig) -> str:
    """Return minimal passthrough Thumb-2 trampoline at cfg.site with zero side effects."""
    c = constant
    return f"""
        cmp r4, #6;
        blt use_small;
        {c('r6', cfg.large_table)}
        movs r5, #0;
        cmp r4, #6;
        {c('r12', cfg.large | 1)}
        bx r12;
    use_small:
        {c('r12', cfg.small | 1)}
        bx r12;
    """


def install_minimal_cave_probe(
    plan: Plan,
    *,
    marker_char: str = "Z",
    cfg: FirmwareBannerConfig | None = None,
) -> dict[str, int]:
    """Install a 2-in-1 hardware diagnostic probe: 'C'->marker edit + pure cave passthrough."""
    if plan.card:
        raise ValueError("install_minimal_cave_probe is only valid for resident builds (card=False)")
    if len(marker_char) != 1 or not (0x20 <= ord(marker_char) < 0x7F) or marker_char == "C":
        raise ValueError("marker_char must be a single printable ASCII character other than 'C'")
    cfg = cfg or FirmwareBannerConfig()

    plan.edit(
        FW_C_LABEL_ADDR,
        marker_char.encode("ascii"),
        "fw_probe_c_marker",
        expected=b"C",
        is_code=False,
    )

    hook_addr = plan.address
    code = assemble(minimal_cave_probe_source(cfg=cfg), hook_addr)
    alloc_addr = plan.alloc(code, is_code=True, thumb=True, name="minimal_cave_probe_hook")
    assert alloc_addr == hook_addr

    plan.edit(
        cfg.site,
        branch_jump(cfg.site, hook_addr, length=10, thumb=True),
        "minimal_cave_probe_branch",
        expected=cfg.expected_site_bytes,
        is_code=True,
        thumb=True,
    )
    plan.features["minimal_cave_probe"] = {
        "marker_addr": hex(FW_C_LABEL_ADDR),
        "marker_char": marker_char,
        "hook_addr": hex(hook_addr),
        "hook_size": len(code),
    }
    return {
        "marker_addr": FW_C_LABEL_ADDR,
        "hook_addr": hook_addr,
        "hook_size": len(code),
    }
