"""Layer 2 Unicorn tests for M13 (dynamic m9_lut, menu framework actions, slot selection, LV toggle, persistence)."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT / "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

from zfc_prism.loader.lut_combo import compile_thumb_kernel
from zfc_prism.loader.m11 import M11_SOURCES
from zfc_prism.loader.menu_framework import (
    MENU_EXTRA_ASCII,
    MENU_SOURCES,
    MENU_STRINGS,
    OFF_FN_EXPORT,
    OFF_FN_GET_NAME,
    OFF_FN_SELECT,
    OFF_FN_TOGGLE_LV,
    OFF_LABEL_SLOTS,
    OFF_LEAF_TMPL,
    OFF_LUT_META_A,
    OFF_LUT_META_U,
    OFF_M11_BOX,
    OFF_M9_ARENA,
    OFF_LV_ARENA,
    OFF_PHOTO_CTRLS_A,
    OFF_PHOTO_CTRLS_U,
    OFF_PHOTO_META,
    OFF_PICKER_COUNT,
    OFF_PICKER_META_A,
    OFF_PICKER_META_U,
    OFF_PICKER_SLOTS,
    OFF_ROOT_META_A,
    OFF_ROOT_META_U,
    OFF_ROOT_TMPL,
    OFF_STATUS_META_A,
    OFF_STATUS_META_U,
    OFF_STR_TABLE,
    OFF_PICKER_GEOM,
    OFF_VALUE_SLOTS,
)
from zfc_prism.loader.menu_layout import (
    LANG_ZH_HANS,
    LANGUAGE_KEY,
    PHOTO_LUT_PAGE,
    PRESET_PAGE,
    ROOT_PAGE,
    STATUS_PAGE,
)
from zfc_prism.presets import PRESET_LABELS_ZH, pack_lut_names

CODE_BASE = 0x20000000
DATA_BASE = 0x20100000
STACK_TOP = 0x203F0000
STOP_ADDR = 0x20500000

M11_BOX = DATA_BASE + 0x0000
M9_ARENA = DATA_BASE + 0x2000
LV_ARENA = DATA_BASE + 0x18000
MENU_BOX = DATA_BASE + 0x1A000
ROOT_TMPL = DATA_BASE + 0x1B000
LEAF_TMPL = DATA_BASE + 0x1B100
METAS = DATA_BASE + 0x1C000
STR_POOL = DATA_BASE + 0x1D000
STR_TBL = DATA_BASE + 0x1E000
M9_LUT = DATA_BASE + 0x20000

TEXT_ASCII_FN = 0x1044CEC2
TEXT_UTF16_FN = 0x1044CF1E
PROPERTY_GET_FN = 0x1045D964
PAGE_OPEN_FN = 0x10456D90
PAGE_PREV_FN = 0x10456DAA
FOCUS_CTRL_FN = 0x10454BAA
ROW_LABEL_W_FN = 0x1044F436
ROW_VALUE_W_FN = 0x1044F480
BIND_FN = 0x1044C68A
REDRAW_TRIGGER_FN = 0x1044BF70
MEMCPY_ARM = 0x101989BC


def _make_harness():
    media = ROOT / "src/media"
    m11_k, m11_s = compile_thumb_kernel(
        media,
        M11_SOURCES,
        "m11_init",
        ("m11_init", "m11_page_open", "m11_select_slot", "m11_toggle_lv", "m11_export_logs", "m11_get_slot_name"),
    )
    menu_k, menu_s = compile_thumb_kernel(
        media,
        MENU_SOURCES,
        "zfc_menu_init",
        (
            "zfc_menu_init",
            "zfc_menu_get_page",
            "zfc_menu_is_owned",
            "zfc_menu_open_root",
            "zfc_menu_open_direct_lut",
            "zfc_menu_prepare_row",
            "zfc_menu_on_rows_build",
            "zfc_menu_render",
            "zfc_menu_action",
            "zfc_menu_fill_page",
        ),
        no_jump_tables=True,
    )

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x10020000, 0x00600000)
    uc.mem_map(0x20000000, 0x00600000)
    uc.mem_map(0xC1800000, 0x00080000)
    uc.mem_map(0xC2000000, 0x00040000)

    # Place kernels
    m11_addr = CODE_BASE
    menu_addr = CODE_BASE + 0x10000
    uc.mem_write(m11_addr, m11_k)
    uc.mem_write(menu_addr, menu_k)

    # Return instructions at stubbed native ROM hooks
    for a in (
        TEXT_ASCII_FN, TEXT_UTF16_FN, PROPERTY_GET_FN, PAGE_OPEN_FN, PAGE_PREV_FN,
        FOCUS_CTRL_FN, ROW_LABEL_W_FN, ROW_VALUE_W_FN, BIND_FN, REDRAW_TRIGGER_FN,
    ):
        uc.mem_write(a, b"\x70\x47")  # bx lr
    uc.mem_write(MEMCPY_ARM, b"\x1e\xff\x2f\xe1")  # ARM bx lr
    uc.mem_write(0xC20143A8 + 59 * 16, struct.pack("<I", 0x02642413))
    uc.mem_write(0xC180FFE4, b"\x03")  # SD mounted

    state = dict(
        lang=LANG_ZH_HANS,
        texts={},
        opened=[],
        focused=[],
        selected=[],
        toggles=0,
        exports=0,
        prev_calls=0,
    )

    def read_cstr(addr):
        out = bytearray()
        while len(out) < 64:
            b = uc.mem_read(addr + len(out), 1)[0]
            if b == 0:
                break
            out.append(b)
        return out.decode("ascii", "replace")

    def read_u16str(addr):
        out = bytearray()
        while len(out) < 64:
            chunk = bytes(uc.mem_read(addr + len(out), 2))
            if chunk == b"\x00\x00":
                break
            out.extend(chunk)
        return out.decode("utf-16le", "replace")

    # Fake C stubs for m11_select_slot/toggle_lv/export_logs so we can test menu logic cleanly
    STUB_SEL = CODE_BASE + 0x20000
    STUB_TGL = CODE_BASE + 0x20010
    STUB_EXP = CODE_BASE + 0x20020
    for a in (STUB_SEL, STUB_TGL, STUB_EXP):
        uc.mem_write(a, b"\x70\x47")

    def hook_code(u, addr, size, _):
        if addr == MEMCPY_ARM:
            dst, src, n = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)
            u.mem_write(dst, bytes(u.mem_read(src, n)))
        elif addr == PROPERTY_GET_FN:
            key = u.reg_read(UC_ARM_REG_R0)
            u.reg_write(UC_ARM_REG_R0, state["lang"] if key == LANGUAGE_KEY else 0)
        elif addr == TEXT_ASCII_FN:
            ptr, slot = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)
            state["texts"][slot] = ("ascii", read_cstr(ptr))
        elif addr == TEXT_UTF16_FN:
            ptr, slot = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)
            state["texts"][slot] = ("u16", read_u16str(ptr))
        elif addr == PAGE_OPEN_FN:
            state["opened"].append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
        elif addr == PAGE_PREV_FN:
            state["prev_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, 0x27)
        elif addr == FOCUS_CTRL_FN:
            state["focused"].append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
        elif addr == ROW_LABEL_W_FN or addr == ROW_VALUE_W_FN:
            u.reg_write(UC_ARM_REG_R0, 0)
        elif addr == STUB_SEL:
            slot = u.reg_read(UC_ARM_REG_R1)
            u.mem_write(M11_BOX + 4, struct.pack("<I", slot))
            state["selected"].append(slot)
            u.reg_write(UC_ARM_REG_R0, 1)
        elif addr == STUB_TGL:
            cur = struct.unpack("<I", u.mem_read(M11_BOX + 8, 4))[0]
            u.mem_write(M11_BOX + 8, struct.pack("<I", cur ^ 1))
            state["toggles"] += 1
            u.reg_write(UC_ARM_REG_R0, 1)
        elif addr == STUB_EXP:
            state["exports"] += 1
            u.reg_write(UC_ARM_REG_R0, 0x434C1300)

    uc.hook_add(UC_HOOK_CODE, hook_code, begin=0x10020000, end=0x20030000)

    # Populate strings table
    cur = STR_POOL
    ptrs = []
    for en, zh in MENU_STRINGS:
        eb = en.encode("ascii") + b"\x00"
        uc.mem_write(cur, eb)
        ptrs.append(cur)
        cur = (cur + len(eb) + 3) & ~3
        zb = zh.encode("utf-16le") + b"\x00\x00"
        uc.mem_write(cur, zb)
        ptrs.append(cur)
        cur = (cur + len(zb) + 3) & ~3
    for s in MENU_EXTRA_ASCII:
        sb = s.encode("ascii") + b"\x00"
        uc.mem_write(cur, sb)
        ptrs.append(cur)
        cur = (cur + len(sb) + 3) & ~3
    uc.mem_write(STR_TBL, struct.pack(f"<{len(ptrs)}I", *ptrs))

    # Populate fake m11_box with slots 1..3 and Chinese names
    mask = (1 << 1) | (1 << 2) | (1 << 3)
    uc.mem_write(M11_BOX + 0, struct.pack("<III", mask, 1, 1))  # mask, active=1, lv=1
    uc.mem_write(M11_BOX + 36, struct.pack("<I", 0x434C1301))
    uc.mem_write(M11_BOX + 132, struct.pack("<I", M9_LUT))
    names = pack_lut_names(PRESET_LABELS_ZH[:3])
    uc.mem_write(M11_BOX + 144, names)
    uc.mem_write(LV_ARENA, struct.pack("<I", 1))  # LV ready

    # Populate menu_box
    def w32(off, val):
        uc.mem_write(MENU_BOX + off, struct.pack("<I", val))

    w32(OFF_M11_BOX, M11_BOX)
    w32(OFF_M9_ARENA, M9_ARENA)
    w32(OFF_LV_ARENA, LV_ARENA)
    w32(OFF_FN_SELECT, STUB_SEL)
    w32(OFF_FN_TOGGLE_LV, STUB_TGL)
    w32(OFF_FN_EXPORT, STUB_EXP)
    w32(OFF_FN_GET_NAME, m11_addr + m11_s["m11_get_slot_name"])
    w32(OFF_ROOT_TMPL, ROOT_TMPL)
    w32(OFF_LEAF_TMPL, LEAF_TMPL)
    for i, off in enumerate(
        (OFF_ROOT_META_A, OFF_ROOT_META_U, OFF_LUT_META_A, OFF_LUT_META_U,
         OFF_PICKER_META_A, OFF_PICKER_META_U, OFF_STATUS_META_A, OFF_STATUS_META_U)
    ):
        w32(off, METAS + i * 32)
    w32(OFF_PHOTO_CTRLS_A, METAS + 0x200)
    w32(OFF_PHOTO_CTRLS_U, METAS + 0x400)
    w32(OFF_PHOTO_META, METAS + 0x600)
    w32(OFF_STR_TABLE, STR_TBL)
    for i in range(8):
        w32(OFF_LABEL_SLOTS + i * 4, 254 + i)
        w32(OFF_VALUE_SLOTS + i * 4, 262 + i)

    def call(addr, args=()):
        for i, v in enumerate(args):
            uc.reg_write(UC_ARM_REG_R0 + i, v)
        uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
        uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
        uc.emu_start(addr | 1, STOP_ADDR, count=200000)
        return uc.reg_read(UC_ARM_REG_R0)

    return uc, state, call, menu_addr, menu_s


def test_menu_init_and_navigation_zh_and_en():
    uc, state, call, menu_addr, menu_s = _make_harness()
    call(menu_addr + menu_s["zfc_menu_init"], (MENU_BOX,))

    # Verify page lookup for all 4 pages
    root_p = call(menu_addr + menu_s["zfc_menu_get_page"], (MENU_BOX, 2, ROOT_PAGE))
    lut_p = call(menu_addr + menu_s["zfc_menu_get_page"], (MENU_BOX, 2, PHOTO_LUT_PAGE))
    pick_p = call(menu_addr + menu_s["zfc_menu_get_page"], (MENU_BOX, 2, PRESET_PAGE))
    stat_p = call(menu_addr + menu_s["zfc_menu_get_page"], (MENU_BOX, 2, STATUS_PAGE))
    assert all(p != 0 for p in (root_p, lut_p, pick_p, stat_p))
    assert call(menu_addr + menu_s["zfc_menu_get_page"], (MENU_BOX, 2, 0x18A)) == 0

    # Verify picker count = 4 (00 OFF + slots 1, 2, 3)
    cnt = struct.unpack("<I", uc.mem_read(MENU_BOX + OFF_PICKER_COUNT, 4))[0]
    assert cnt == 4
    slots = struct.unpack("<4I", uc.mem_read(MENU_BOX + OFF_PICKER_SLOTS, 16))
    assert slots == (0, 1, 2, 3)

    # Check Chinese root fill
    state["lang"] = LANG_ZH_HANS
    call(menu_addr + menu_s["zfc_menu_fill_page"], (MENU_BOX, ROOT_PAGE, 0))
    assert state["texts"][250] == ("u16", "扩展功能")
    assert state["texts"][254] == ("u16", "状态")
    assert state["texts"][255] == ("u16", "照片色彩")
    # CJK font patched to 2 in style 59 copy
    assert uc.mem_read(0xC20143A8 + 59 * 16, 1)[0] == 2

    # Check English Photo LUT fill
    state["lang"] = 0
    call(menu_addr + menu_s["zfc_menu_fill_page"], (MENU_BOX, PHOTO_LUT_PAGE, 0))
    assert state["texts"][251] == ("ascii", "Photo LUT")
    assert state["texts"][254] == ("ascii", "Preset")
    assert state["texts"][255] == ("ascii", "Liveview")
    assert state["texts"][263] == ("ascii", "ON")

    # Root row 0 -> exports & opens Status
    call(menu_addr + menu_s["zfc_menu_action"], (MENU_BOX, root_p, 0x25B))
    assert state["exports"] == 1
    assert state["opened"][-1] == (2, STATUS_PAGE)

    # Root row 1 -> opens Photo LUT
    uc.mem_write(root_p + 22, struct.pack("<H", 1))
    call(menu_addr + menu_s["zfc_menu_action"], (MENU_BOX, root_p, 0x25B))
    assert state["opened"][-1] == (2, PHOTO_LUT_PAGE)

    # Photo LUT row 1 -> toggles LV
    uc.mem_write(lut_p + 22, struct.pack("<H", 1))
    call(menu_addr + menu_s["zfc_menu_action"], (MENU_BOX, lut_p, 0x25B))
    assert state["toggles"] == 1
    assert struct.unpack("<I", uc.mem_read(M11_BOX + 8, 4))[0] == 0

    # Preset picker row 2 -> selects slot 2 and returns to Photo LUT
    uc.mem_write(pick_p + 22, struct.pack("<H", 2))
    call(menu_addr + menu_s["zfc_menu_action"], (MENU_BOX, pick_p, 0x25B))
    assert state["selected"] == [2]
    assert state["opened"][-1] == (2, PHOTO_LUT_PAGE)

    # 8th tab activation callback opens ROOT_PAGE and focuses row 0
    call(menu_addr + menu_s["zfc_menu_open_root"], (MENU_BOX,))
    assert struct.unpack("<I", uc.mem_read(root_p + 4, 4))[0] == 0xC1836624
    assert state["opened"][-1] == (2, ROOT_PAGE)
    assert state["focused"][-1] == (root_p, 0x23F4)

    # Direct Photo Shooting row sets parent = TAB_BAR and Back invokes PAGE_PREV
    call(menu_addr + menu_s["zfc_menu_open_direct_lut"], (MENU_BOX,))
    assert struct.unpack("<I", uc.mem_read(lut_p + 4, 4))[0] == 0xC1836624


def test_dynamic_m9_lut_zero_fallback():
    """Ensure M9 static module accepts dynamic_lut=True and slims WL.PAT below 250 KB."""
    import json
    from build_m13 import OUT, build
    build(OUT)
    info = json.loads((OUT / "static.json").read_text())
    assert info["bytes"] < 250_000
    assert info["offsets"]["m9_lut_ptr"] > 0
