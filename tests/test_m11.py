"""Layer 2 unit & Unicorn tests for M11 presets, CLI multi-slot packing, and selector state machine."""
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np
import pytest
from unicorn import UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from zfc_prism.loader.lut_combo import compile_thumb_kernel
from zfc_prism.loader.m11 import (
    M11_ARENA,
    M11_SOURCES,
    M11K_BYTES,
    OFF_DISPLAY_TEXT,
    OFF_KLOG,
    OFF_PAGE_ID,
    OFF_PAGE_OPEN,
)
from zfc_prism.presets import (
    BUILTIN_PRESETS,
    LUTCFG_BYTES,
    LUTNAM_BYTES,
    generate_preset_cube_array,
    pack_lut_cfg,
    pack_lut_names,
    unpack_lut_cfg,
    unpack_lut_names,
    unpack_m11_klog,
    write_cube,
)

BASE = 0x20000000
M11_ARENA_ADDR = 0x20010000
M9_ARENA_ADDR = 0x20020000
M9_LUT_ADDR = 0x20040000
LV_ARENA_ADDR = 0x20180000
STACK_TOP = 0x201FFF00
STUB_DONE = 0x2000F000
ER_SLOT = 0xC18365F8 + 32
SD_FLAG = 0xC180FFE4
OK = 0x04370080

FAKE_M9_INIT = 0x10500100
FAKE_M9_EXPORT = 0x10500200
FAKE_LV_INIT = 0x10500300
FAKE_LV_EXPORT = 0x10500400

FAKE_FW_PAGE = 0xC183CD00
FAKE_OTHER_PAGE = 0xC183CD80

HOOK_ADDRS = {
    0x1019890C: "memset",
    0x103370AE: "fs_set_path",
    0x103370B2: "fs_open",
    0x10337224: "fs_read",
    0x102C63FE: "fd_close",
    0x102C647A: "fd_write",
    0x1002C20C: "cache_inv",
    0x1002C1E4: "cache_clean",
    0x1044CEC2: "set_text",
    0x1044CF1E: "set_wide",
    0x1044C68A: "bind",
    0x1044C674: "show",
    0x1044D7EE: "fill_rect",
    0x1044F270: "ui_draw_page",
    0x1044BF70: "ui_flush",
    0x104584D2: "get_top_page",
    FAKE_M9_INIT: "m9_init",
    FAKE_M9_EXPORT: "m9_export",
    FAKE_LV_INIT: "lv_init",
    FAKE_LV_EXPORT: "lv_export",
}


def _new_emu(files: dict[str, bytes]):
    from unicorn import UC_ARCH_ARM

    kernel, syms = compile_thumb_kernel(
        ROOT / "src/media",
        M11_SOURCES,
        "m11_init",
        ("m11_init", "m11_register_widget", "m11_page_open", "m11_on_key"),
    )
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x10000000, 0x00600000)
    uc.mem_map(BASE, 0x00200000)
    uc.mem_map(0xC1800000, 0x00040000)
    uc.mem_map(0xC2014000, 0x1000)
    uc.mem_write(BASE, kernel)
    uc.mem_write(SD_FLAG, b"\x03")
    uc.mem_write(FAKE_FW_PAGE, struct.pack("<HH", 2, 0x0258))
    uc.mem_write(FAKE_OTHER_PAGE, struct.pack("<HH", 2, 0x0100))

    # Populate pointer slots in m11_box
    struct_ptrs = {
        44: 0x10600001,
        48: FAKE_M9_INIT,
        52: FAKE_M9_EXPORT,
        56: FAKE_LV_INIT,
        60: FAKE_LV_EXPORT,
        64: BASE + 0x0E000,
        68: BASE + 0x0E020,
        72: BASE + 0x0E040,
    }
    for off, val in struct_ptrs.items():
        uc.mem_write(M11_ARENA_ADDR + off, struct.pack("<I", val))

    state = {
        "files": dict(files),
        "fds": {},
        "next_fd": 10,
        "m9_init": [],
        "lv_init": [],
        "widget_text": "",
        "widget_shows": [],
        "fills": [],
        "top_page": FAKE_FW_PAGE,
        "m9_export_er": 0x4D391002,
        "lv_export_er": 0x4C561001,
    }

    def read_cstr(addr: int) -> str:
        raw = bytes(uc.mem_read(addr, 64))
        return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")

    def hook(emu, addr, size, _):
        name = HOOK_ADDRS.get(addr)
        if not name:
            return
        r0 = emu.reg_read(UC_ARM_REG_R0)
        r1 = emu.reg_read(UC_ARM_REG_R1)
        r2 = emu.reg_read(UC_ARM_REG_R2)
        r3 = emu.reg_read(UC_ARM_REG_R3)
        lr = emu.reg_read(UC_ARM_REG_LR)
        ret = 0

        if name == "memset":
            emu.mem_write(r0, bytes(r1))
        elif name == "fs_set_path":
            emu.mem_write(r0, struct.pack("<I", r1))
        elif name == "fs_open":
            path_ptr = struct.unpack("<I", emu.mem_read(r0, 4))[0]
            path = read_cstr(path_ptr)
            if r1 == 0 and path not in state["files"]:
                ret = 0x80001001
            else:
                fd = state["next_fd"]
                state["next_fd"] += 1
                if r1 != 0:
                    state["files"][path] = b""
                state["fds"][fd] = [path, 0]
                emu.mem_write(r0 + 8, struct.pack("<I", fd))
                ret = OK
        elif name == "fs_read":
            fd = struct.unpack("<I", emu.mem_read(r0 + 8, 4))[0]
            path, pos = state["fds"][fd]
            data = state["files"][path][pos : pos + r2]
            emu.mem_write(r1, data)
            emu.mem_write(r3, struct.pack("<I", len(data)))
            state["fds"][fd][1] = pos + len(data)
            ret = OK
        elif name == "fd_write":
            path, pos = state["fds"][r0]
            data = bytes(emu.mem_read(r1, r2))
            buf = bytearray(state["files"][path])
            buf[pos : pos + r2] = data
            state["files"][path] = bytes(buf)
            state["fds"][r0][1] = pos + r2
            emu.mem_write(r3, struct.pack("<I", r2))
            ret = 0
        elif name == "fd_close":
            state["fds"].pop(r0, None)
            ret = 0
        elif name in ("cache_inv", "cache_clean"):
            ret = 0
        elif name == "set_wide":
            assert r2 == 59
            emu.mem_write(0xC2014758, bytes.fromhex("13246402"))
            state["widget_text"] = bytes(emu.mem_read(r0, 32)).decode("utf-16le").split(chr(0), 1)[0]
            ret = 0
        elif name == "set_text":
            state["widget_text"] = read_cstr(r0)
            ret = 0
        elif name == "bind":
            ret = 0
        elif name == "show":
            state["widget_shows"].append((r0, r1))
            ret = 0
        elif name == "fill_rect":
            state["fills"].append((r0, struct.unpack("<4h", emu.mem_read(r1, 8)), r2))
            ret = 0
        elif name == "ui_draw_page":
            ret = 0
        elif name == "ui_flush":
            ret = 0
        elif name == "get_top_page":
            ret = state["top_page"]
        elif name == "m9_init":
            path = None if r2 == 0 else read_cstr(r2)
            state["m9_init"].append(path)
            emu.mem_write(M9_ARENA_ADDR + 176, struct.pack("<I", 2 if path is None else 1))
        elif name == "lv_init":
            path = None if r1 == 0 else read_cstr(r1)
            state["lv_init"].append(path)
            emu.mem_write(LV_ARENA_ADDR + 0, struct.pack("<I", 2 if path is None else 1))
        elif name == "m9_export":
            ret = state["m9_export_er"]
        elif name == "lv_export":
            ret = state["lv_export_er"]

        emu.reg_write(UC_ARM_REG_R0, ret)
        emu.reg_write(UC_ARM_REG_PC, lr | 1)

    uc.hook_add(UC_HOOK_CODE, hook, 0x10000000, 0x105FFFFF)

    def call(fn_name: str, args: list[int]) -> int:
        saved = [uc.reg_read(UC_ARM_REG_R4 + i) for i in range(8)]
        for i in range(8):
            uc.reg_write(UC_ARM_REG_R4 + i, 0xA5000000 + i)
        sp = STACK_TOP
        if len(args) > 4:
            extra = args[4:]
            sp -= (len(extra) * 4 + 7) & ~7
            for idx, v in enumerate(extra):
                uc.mem_write(sp + idx * 4, struct.pack("<I", v))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, STUB_DONE | 1)
        for i, v in enumerate(args[:4]):
            uc.reg_write(UC_ARM_REG_R0 + i, v)
        uc.emu_start((BASE + syms[fn_name]) | 1, STUB_DONE)
        assert uc.reg_read(UC_ARM_REG_SP) == sp, f"SP imbalance in {fn_name}"
        for i in range(8):
            assert uc.reg_read(UC_ARM_REG_R4 + i) == 0xA5000000 + i, f"R{4+i} clobbered in {fn_name}"
            uc.reg_write(UC_ARM_REG_R4 + i, saved[i])
        return uc.reg_read(UC_ARM_REG_R0)

    def display() -> str:
        raw = bytes(uc.mem_read(M11_ARENA_ADDR + 80, 32))
        return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")

    def er() -> int:
        return struct.unpack("<I", uc.mem_read(ER_SLOT, 4))[0]

    return uc, state, call, display, er


def test_presets_and_metadata_roundtrip(tmp_path: Path):
    assert len(BUILTIN_PRESETS) == 8
    names = []
    seen_hashes = []
    for i in range(len(BUILTIN_PRESETS)):
        name, title, arr = generate_preset_cube_array(i, size=17)
        assert 1 <= len(name) <= 12
        assert arr.shape == (17, 17, 17, 3)
        assert np.all(arr >= 0.0) and np.all(arr <= 1.0)
        names.append(name)
        seen_hashes.append(arr.tobytes())
        cube_p = write_cube(tmp_path / f"p{i}.cube", title, arr)
        assert "LUT_3D_SIZE 17" in cube_p.read_text()
    assert len(set(seen_hashes)) == 8

    nam_blob = pack_lut_names(names)
    assert len(nam_blob) == LUTNAM_BYTES
    assert unpack_lut_names(nam_blob)[:8] == names

    cfg_blob = pack_lut_cfg(5, 0)
    assert len(cfg_blob) == LUTCFG_BYTES
    assert unpack_lut_cfg(cfg_blob) == {"active_slot": 5, "lv_enable": 0}
    with pytest.raises(ValueError):
        bad = bytearray(cfg_blob)
        bad[0] ^= 1
        unpack_lut_cfg(bytes(bad))


def test_m11_init_and_selector_key_machine():
    files = {
        "A:\\ZFC\\LUT01.BIN": b"L1",
        "A:\\ZFC\\LUT02.BIN": b"L2",
        "A:\\ZFC\\LUT03.BIN": b"L3",
        "A:\\ZFC\\LVL01.BIN": b"V1",
        "A:\\ZFC\\LVL02.BIN": b"V2",
        "A:\\ZFC\\LUTNAM.BIN": pack_lut_names(["WARM33", "CLASSIC NEG", "PORTRA 400"]),
        "A:\\ZFC\\LUTCFG.BIN": pack_lut_cfg(2, 1),
    }
    uc, st, call, display, er = _new_emu(files)
    call("m11_init", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR])
    assert st["m9_init"] == ["A:\\ZFC\\LUT02.BIN"]
    assert st["lv_init"] == ["A:\\ZFC\\LVL02.BIN"]
    assert display() == "02 CLASSIC NEG [LV]"
    assert er() == 0x434C2300

    # Key before page_open passes through
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x254]) == 0

    call("m11_page_open", [M11_ARENA_ADDR, M9_ARENA_ADDR, LV_ARENA_ADDR, FAKE_FW_PAGE])
    assert struct.unpack("<I", uc.mem_read(M11_ARENA_ADDR + OFF_PAGE_ID, 4))[0] == 0x0258
    call("m11_register_widget", [M11_ARENA_ADDR, 0x99880010, 5])

    # Release, redraw, and background events must pass through while keeping page_open == 1
    for ev in (0x249, 0x1FE, 0x216, 0x181, 0x24E):
        assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, ev]) == 0
        assert struct.unpack("<I", uc.mem_read(M11_ARENA_ADDR + OFF_PAGE_OPEN, 4))[0] == 1

    # DOWN -> slot 3 (no LVL03.BIN -> [NL])
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x254]) == 1
    assert display() == "03 PORTRA 400 [NL]"
    assert st["widget_text"] == "03 PORTRA 400 [NL]"
    assert st["widget_shows"] == [(0x99880010, 0), (0x99880010, 1)]
    assert st["fills"] == [(0, (320, 144, 720, 192), 0xff)]
    assert unpack_lut_cfg(st["files"]["A:\\ZFC\\LUTCFG.BIN"]) == {"active_slot": 3, "lv_enable": 1}

    # DOWN wraps -> 00 OFF (low byte preserves m9_export's published count = 0x02)
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x254]) == 1
    assert display() == "00 OFF (STOCK)"
    assert st["m9_init"][-1] is None and st["lv_init"][-1] is None
    assert er() == 0x434C0002

    # Real-RAM widget bounds: 4-row no-lens (148..184) and 5-row with-lens LF row (172..208)
    real_widget = 0xC183CE00
    uc.mem_write(real_widget + 0x10, struct.pack("<4H", 324, 148, 482, 184))
    call("m11_register_widget", [M11_ARENA_ADDR, real_widget, 5])
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x26D]) == 1
    assert display() == "03 PORTRA 400 [NL]"
    assert st["fills"][-1] == (0, (320, 146, 720, 188), 0xff)

    uc.mem_write(real_widget + 0x10, struct.pack("<4H", 324, 172, 482, 208))
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x253]) == 1
    assert display() == "02 CLASSIC NEG [LV]"
    assert st["fills"][-1] == (0, (320, 170, 720, 212), 0xff)

    # Restore synthetic widget for remaining checks
    call("m11_register_widget", [M11_ARENA_ADDR, 0x99880010, 5])
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x26E]) == 1
    assert display() == "03 PORTRA 400 [NL]"
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x26D]) == 1
    assert display() == "02 CLASSIC NEG [LV]"

    # RIGHT toggles LV off -> [--], OK_CENTER (0x25B) -> [LV], OK (0x27E) -> [--]
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x256]) == 1
    assert display() == "02 CLASSIC NEG [--]"
    assert st["lv_init"][-1] is None
    assert er() == 0x434C2102
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x25B]) == 1
    assert display() == "02 CLASSIC NEG [LV]"
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x27E]) == 1
    assert display() == "02 CLASSIC NEG [--]"

    # LEFT closes selector and passes key through
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x255]) == 0
    assert struct.unpack("<I", uc.mem_read(M11_ARENA_ADDR + OFF_PAGE_OPEN, 4))[0] == 0

    # MENU (0x24F) also closes selector and passes through
    call("m11_register_widget", [M11_ARENA_ADDR, 0x99880010, 5])
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x24F]) == 0
    assert struct.unpack("<I", uc.mem_read(M11_ARENA_ADDR + OFF_PAGE_OPEN, 4))[0] == 0

    # Non-LEFT page exit: top page changes while page_open == 1 -> auto-clear & pass through
    call("m11_register_widget", [M11_ARENA_ADDR, 0x99880010, 5])
    st["top_page"] = FAKE_OTHER_PAGE
    assert call("m11_on_key", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR, 0x254]) == 0
    assert struct.unpack("<I", uc.mem_read(M11_ARENA_ADDR + OFF_PAGE_OPEN, 4))[0] == 0
    assert display() == "02 CLASSIC NEG [--]"

    # Re-open Firmware Version page -> flushes valid M11K.BIN ring buffer
    st["top_page"] = FAKE_FW_PAGE
    call("m11_page_open", [M11_ARENA_ADDR, M9_ARENA_ADDR, LV_ARENA_ADDR, FAKE_FW_PAGE])
    klog_bytes = st["files"]["A:\\ZFC\\M11K.BIN"]
    assert len(klog_bytes) == M11K_BYTES
    assert klog_bytes == bytes(uc.mem_read(M11_ARENA_ADDR + OFF_KLOG, M11K_BYTES))
    klog = unpack_m11_klog(klog_bytes)
    assert klog["page_id"] == 0x0258
    assert klog["active_slot"] == 2 and klog["lv_enable"] == 0
    actions = [(e["code"], e["action"], e["reason"]) for e in klog["events"]]
    assert (0x249, "PASS_OPEN_OTHER", "NONE") in actions
    assert (0x1FE, "PASS_OPEN_OTHER", "NONE") in actions
    assert (0x254, "SLOT_SWITCH", "NONE") in actions
    assert (0x26D, "SLOT_SWITCH", "NONE") in actions
    assert (0x25B, "LV_TOGGLE", "NONE") in actions
    assert (0x255, "PASS_EXIT_KEY", "EXIT_KEY") in actions
    assert (0x24F, "PASS_EXIT_KEY", "EXIT_KEY") in actions
    assert (0x254, "AUTO_CLOSE_PAGE_LEFT", "PAGE_LEFT") in actions


def test_m11_legacy_and_corrupt_cfg_fallback():
    bad_cfg = bytearray(pack_lut_cfg(1, 1))
    bad_cfg[10] ^= 0xFF
    files = {
        "A:\\ZFC\\LUT65.BIN": b"LEG",
        "A:\\ZFC\\LVLUT.BIN": b"LVLEG",
        "A:\\ZFC\\LUTCFG.BIN": bytes(bad_cfg),
    }
    _, st, call, display, er = _new_emu(files)
    call("m11_init", [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR])
    assert st["m9_init"] == ["A:\\ZFC\\LUT65.BIN"]
    assert st["lv_init"] == ["A:\\ZFC\\LVLUT.BIN"]
    assert display() == "01 LUT65 [LV]"
    assert er() == 0x434C1300


def test_m11_cli_presets_build(tmp_path: Path):
    fw = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
    if not fw.exists():
        pytest.skip("local stock EG not present")
    out = tmp_path / "m11_card"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "zfc_prism",
            "build-lut-card",
            "--mode",
            "m11",
            "--presets",
            "--firmware",
            str(fw),
            "--out-dir",
            str(out),
        ],
        check=True,
        cwd=ROOT,
    )
    assert (out / "WL.PAT").exists()
    assert len((out / "WL.PAT").read_bytes()) - 24 <= 0x200000
    assert (out / "LUTNAM.BIN").stat().st_size == LUTNAM_BYTES
    from zfc_prism.presets import PRESET_LABELS_ZH
    assert unpack_lut_names((out / "LUTNAM.BIN").read_bytes())[:8] == list(PRESET_LABELS_ZH)
    assert (out / "LUTCFG.BIN").stat().st_size == LUTCFG_BYTES
    assert unpack_lut_cfg((out / "LUTCFG.BIN").read_bytes()) == {"active_slot": 1, "lv_enable": 1}
    for i in range(1, 9):
        assert (out / f"LUT{i:02d}.BIN").stat().st_size == 512 + 65 * 65 * 65 * 4
        assert (out / f"LVL{i:02d}.BIN").stat().st_size == 5120


def test_chinese_selector_font_and_ascii_fallback():
    files = {
        r"A:\ZFC\LUT01.BIN": b"L1",
        r"A:\ZFC\LVL01.BIN": b"V1",
        r"A:\ZFC\LUTNAM.BIN": pack_lut_names(["高反差黑白"]),
    }
    uc, st, call, _, _ = _new_emu(files)
    args = [M11_ARENA_ADDR, M9_ARENA_ADDR, M9_LUT_ADDR, LV_ARENA_ADDR]
    call("m11_init", args)
    call("m11_page_open", [M11_ARENA_ADDR, M9_ARENA_ADDR, LV_ARENA_ADDR, FAKE_FW_PAGE])
    call("m11_register_widget", [M11_ARENA_ADDR, 0x99880010, 5])
    for key, expected in ((0x256, "01 高反差黑白 [--]"), (0x253, "00 OFF (STOCK)"),
                          (0x254, "01 高反差黑白 [--]")):
        assert call("m11_on_key", [*args, key]) == 1
        assert st["widget_text"] == expected
    assert bytes(uc.mem_read(0xC2014758, 4)) == bytes.fromhex("02246402")
