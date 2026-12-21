"""C 1.81 M11: Multi-slot (00 OFF + 01..16) LUT selector + M10 dual-core L/M + LV1 liveview."""
from __future__ import annotations

from ..assembly import assemble, constant, invoke, jump
from . import lv_lut, m9
from .card_loader import FirmwareBannerConfig, ZfcLoaderConfig
from .photo_observer import PAGE, _entry

FW_ROW_SITE = 0x104D03E8
KEY_SITE = 0x103C6360
SITES = [*m9.SITES[:-1], lv_lut.LV_SITE, PAGE, FW_ROW_SITE, KEY_SITE]

M11_SOURCES = ("m11_sel.c", "dma640_clean.S")
M11_ARENA = 2048
M11K_BYTES = 1024
OFF_PAGE_OPEN = 16
OFF_ML_CB = 44
OFF_FN_M9_INIT = 48
OFF_FN_M9_EXPORT = 52
OFF_FN_LV_INIT = 56
OFF_FN_LV_EXPORT = 60
OFF_M9_PATH = 64
OFF_M9_LOG = 68
OFF_REF_PATH = 72
OFF_PAGE_ID = 76
OFF_DISPLAY_TEXT = 80
OFF_KLOG = 1024

EXPECTED_FW_ROW = bytes.fromhex("40f211108df7e3fab8b1")
EXPECTED_KEY_SITE = bytes.fromhex("2de9f041044692f0b4f8")
assert len(EXPECTED_FW_ROW) == 10 and len(EXPECTED_KEY_SITE) == 10


def install_m11(plan, m9_kernel, m9_symbols, lv_kernel, lv_symbols, m11_kernel, m11_symbols):
    """Install M11 (M10 + LV1 + 16-slot selector + Firmware Version row + key hook)."""
    m11_arena = plan.alloc(bytes(M11_ARENA), name="m11_arena")
    lt_label = plan.alloc(b"LT\x00", name="m11_lt_label")
    m11_cpu = plan.alloc(m11_kernel, name="m11_cpu", thumb=True, is_code=True)

    m9.install(
        plan,
        m9_kernel,
        m9_symbols,
        install_page=False,
        install_boot=False,
        clear_flag_addr=m11_arena + OFF_PAGE_OPEN,
    )
    lv_lut.install(
        plan,
        lv_kernel,
        lv_symbols,
        install_page=False,
        install_boot=False,
    )
    m9_m = plan.features["m9"]
    lv_m = plan.features["lv_lut"]

    sel = {
        k: m11_cpu + m11_symbols[k]
        for k in ("m11_init", "m11_register_widget", "m11_page_open", "m11_on_key")
    }
    sel["arena"] = m11_arena
    sel["lt_label"] = lt_label
    sel["display_text"] = m11_arena + OFF_DISPLAY_TEXT

    # 1) Boot initializer: wire pointers in m11_box and load active slot once.
    boot_addr = plan.address
    boot_code = assemble(
        f"""
        push {{r4, lr}};
        {constant('r4', m11_arena)}
        {constant('r0', m9_m['ml_cb'])}
        str r0, [r4, #{OFF_ML_CB}];
        {constant('r0', m9_m['m9_init'])}
        str r0, [r4, #{OFF_FN_M9_INIT}];
        {constant('r0', m9_m['m9_export'])}
        str r0, [r4, #{OFF_FN_M9_EXPORT}];
        {constant('r0', lv_m['lv_init'])}
        str r0, [r4, #{OFF_FN_LV_INIT}];
        {constant('r0', lv_m['lv_export'])}
        str r0, [r4, #{OFF_FN_LV_EXPORT}];
        {constant('r0', m9_m['m9_path'])}
        str r0, [r4, #{OFF_M9_PATH}];
        {constant('r0', m9_m['m9_log'])}
        str r0, [r4, #{OFF_M9_LOG}];
        {constant('r0', lv_m['ref_path'])}
        str r0, [r4, #{OFF_REF_PATH}];
        mov r0, r4;
        {constant('r1', m9_m['arena'])}
        {constant('r2', m9_m['lut'])}
        {constant('r3', lv_m['arena'])}
        {invoke(sel['m11_init'])}
        pop {{r4, pc}};
        """,
        boot_addr,
    )
    plan.alloc(boot_code, is_code=True, thumb=True, name="m11_boot")
    plan.on_load(boot_addr)
    sel["m11_boot"] = boot_addr

    # 2) Shared Firmware Version page entry: exports M9.BIN + LVREF.BIN + WL.LOG and updates ER.
    page_addr = plan.address
    _entry(
        plan,
        PAGE,
        "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",
        f"""
        push.w {{r0-r12,lr}};
        mov r3, r0;
        {constant('r0', m11_arena)}
        {constant('r1', m9_m['arena'])}
        {constant('r2', lv_m['arena'])}
        {invoke(sel['m11_page_open'])}
        pop.w {{r0-r12,lr}};
        """,
        "m11_page",
    )
    sel["page_entry"] = page_addr

    # 3) Firmware Version page row hook (0x104D03E8): inserts "LT" row above resident WL/ER rows.
    cfg = FirmwareBannerConfig()
    fw_row_addr = plan.address
    c = constant
    fw_row_code = assemble(
        f"""
        movw r0, #0x111;
        {invoke(0x1045d9b6)}
        cmp r0, #0;
        bne fw_row_alt;
        push {{r0-r3, r5-r7, lr}};
        sub sp, #8;
        cmp r4, #5;
        bhs skip_lt_row;

        ldrh.w r0, [r8, r4, lsl #2];
        ldr.w r1, [sb, #0xc];
        {invoke(cfg.widget, thumb=True)}
        cmp r0, #0;
        beq skip_lt_label;
        mov r5, r0;
        {c('r0', lt_label)}
        ldrh r1, [sp, #0x74];
        movs r2, #2;
        {invoke(cfg.set_text, thumb=True)}
        ldrh r1, [sp, #0x74];
        adds r2, r1, #1;
        strh r2, [sp, #0x74];
        mov r0, r5;
        {invoke(cfg.bind, thumb=True)}
        movs r0, #1;
        str r0, [sp];
        mov r0, r5;
        movs r1, #0;
        movs r2, #0;
        movs r3, #0;
        {invoke(cfg.align, thumb=True)}
        mov r0, r5;
        movs r1, #1;
        {invoke(cfg.show, thumb=True)}
    skip_lt_label:

        add.w r2, r8, r4, lsl #2;
        ldrh r0, [r2, #2];
        ldr.w r1, [sb, #0xc];
        {invoke(cfg.widget, thumb=True)}
        cmp r0, #0;
        beq skip_lt_value;
        mov r5, r0;
        ldrh r6, [sp, #0x74];
        {c('r0', m11_arena + OFF_DISPLAY_TEXT)}
        mov r1, r6;
        movs r2, #0;
        ldrb r3, [r0, #1];
        cbnz r3, lt_ascii;
        movs r2, #59;
        {invoke(0x1044cf1e, thumb=True)}
        movs r3, #3;
        str r3, [r5, #12];
        b lt_bind;
    lt_ascii:
        {invoke(cfg.set_text, thumb=True)}
        movs r3, #2;
        str r3, [r5, #12];
    lt_bind:
        adds r2, r6, #1;
        strh r2, [sp, #0x74];
        mov r0, r5;
        mov r1, r6;
        {invoke(cfg.bind, thumb=True)}
        movs r0, #0;
        str r0, [sp];
        mov r0, r5;
        movs r1, #0;
        movs r2, #1;
        movs r3, #0;
        {invoke(cfg.align, thumb=True)}
        mov r0, r5;
        movs r1, #1;
        {invoke(cfg.show, thumb=True)}
        {c('r0', m11_arena)}
        mov r1, r5;
        mov r2, r6;
        {invoke(sel['m11_register_widget'])}
    skip_lt_value:
        adds r4, #1;
    skip_lt_row:
        add sp, #8;
        pop {{r0-r3, r5-r7, lr}};
        {c('r12', 0x104D0422 | 1)}
        bx r12;
    fw_row_alt:
        {c('r12', 0x104D03F2 | 1)}
        bx r12;
        """,
        fw_row_addr,
    )
    plan.alloc(fw_row_code, is_code=True, thumb=True, name="m11_fw_row")
    plan.edit(
        FW_ROW_SITE,
        jump(FW_ROW_SITE, fw_row_addr, length=10, thumb=True),
        "m11_fw_row",
        expected=EXPECTED_FW_ROW,
        is_code=True,
        thumb=True,
    )
    sel["fw_row_hook"] = fw_row_addr

    # 4) Global UI key hook (0x103C6360): intercept UP/DOWN/RIGHT/OK only while FW page is open.
    key_addr = plan.address
    key_code = assemble(
        f"""
        push.w {{r0-r3, r12, lr}};
        sub sp, #8;
        str r0, [sp];
        {c('r0', m11_arena)}
        {c('r1', m9_m['arena'])}
        {c('r2', m9_m['lut'])}
        {c('r3', lv_m['arena'])}
        {invoke(sel['m11_on_key'])}
        add sp, #8;
        cmp r0, #0;
        beq pass_key;
        pop.w {{r0-r3, r12, lr}};
        movs r0, #0;
        bx lr;
    pass_key:
        pop.w {{r0-r3, r12, lr}};
        push.w {{r4-r8, lr}};
        mov r4, r0;
        {invoke(0x104584D2)}
        {c('r12', (KEY_SITE + 10) | 1)}
        bx r12;
        """,
        key_addr,
    )
    plan.alloc(key_code, is_code=True, thumb=True, name="m11_key_hook")
    plan.edit(
        KEY_SITE,
        jump(KEY_SITE, key_addr, length=10, thumb=True),
        "m11_key_hook",
        expected=EXPECTED_KEY_SITE,
        is_code=True,
        thumb=True,
    )
    sel["key_hook"] = key_addr

    plan.features["m11"] = dict(m9=m9_m, lv_lut=lv_m, sel=sel)
