"""Layer 3 QEMU cold-boot regression for M13 (slimmed WL.PAT + native Extension Menu + 8th tab + direct row)."""

from __future__ import annotations

import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT / "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

from build_m13 import OUT, build
import fit_liveview_lut as fl
import nv65_table
import read_m9
from verify_lut_combo_qemu import long_trace
from verify_photo_table_qemu import (
    Fat32Disk,
    INIT_SLEEP_PC,
    RESIDENT_SHA,
    _create_mbr_fat32_image,
    display_session,
    wait_for_autonomous_load,
)
from verify_wlcp_qemu import (
    APPMENU_OBJ,
    CLEAR_BLOCKER_FN,
    KEY_LEFT,
    KEY_RIGHT,
    KEY_UP,
    MENU_KEY_FN,
    PROP_LANGUAGE_ID,
    PROP_SET_FN,
    START_APP_FN,
    UI_LANG_SYNC_FN,
)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.m9 import LUT65_BYTES
from zfc_prism.loader.menu_layout import (
    PHOTO_LUT_PAGE,
    PRESET_PAGE,
    ROOT_PAGE,
    STATUS_PAGE,
)
from zfc_prism.presets import (
    PRESET_LABELS_ZH,
    generate_preset_cube_array,
    pack_lut_cfg,
    pack_lut_names,
    unpack_lut_cfg,
    write_cube,
)
from zfc_prism.wlcp import LINK_BASE

KEY_RELEASE = 0x249
KEY_MENU = 0x24F
KEY_DOWN = 0x254
KEY_OK_CENTER = 0x25B
PROP_GET_FN = 0x1045D964
RESIDENT = ROOT / "outputs/resident/EG198581.BIN"


def press_key(s, ev: int, *, wait: float = 0.6):
    try:
        s.input(MENU_KEY_FN, [ev])
        s.input(MENU_KEY_FN, [KEY_RELEASE])
    except Exception:
        try:
            plen = int.from_bytes(s.remote.memory(0xC18004E0, 4), "little")
            pmsg = s.remote.memory(0xC1CCB8DC, min(max(plen, 0), 512))
            print(f"[PANIC len={plen}] {pmsg!r}", flush=True)
        except Exception as pe:
            print(f"[PANIC read failed] {pe}", flush=True)
        raise
    if wait > 0:
        s.run_for(wait)


def _make_presets(out: Path, count: int = 8):
    names, luts, lvls = [], [], []
    for i in range(count):
        name, title, arr = generate_preset_cube_array(i)
        cpath = write_cube(out / f"preset_{i+1:02d}.cube", title, arr)
        names.append(PRESET_LABELS_ZH[i])
        luts.append(nv65_table.pack_cube(cpath))
        lvl, _ = fl.fit_cube_to_lvlut(cpath, version=2, cmat_flags=9)
        lvls.append(lvl)
    return names, luts, lvls


def run_scenario(out: Path, blob: bytes, plan, lang: str, lang_id: int, names, luts, lvls):
    long_trace()
    label = f"m13-{lang}"
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fd = Fat32Disk(disk)
    for i, (lut, lvl) in enumerate(zip(luts, lvls), 1):
        fd.mkdir_and_write("ZFC", f"LUT{i:02d}.BIN", lut)
        fd.mkdir_and_write("ZFC", f"LVL{i:02d}.BIN", lvl)
    fd.mkdir_and_write("ZFC", "LUTNAM.BIN", pack_lut_names(names))
    fd.mkdir_and_write("ZFC", "LUTCFG.BIN", pack_lut_cfg(1, 1))

    cfg = ZfcLoaderConfig()
    import shutil
    stale_dir = ROOT.parent / "zfc-qemu/.local" / out.name / label
    if stale_dir.exists():
        shutil.rmtree(stale_dir)
    s = display_session.Session(
        f"{out.name}/{label}",
        firmware_image=RESIDENT,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA, "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"},
    )
    frames = []
    try:
        s.run_to(INIT_SLEEP_PC, seconds=90)
        cell, base = wait_for_autonomous_load(s, cfg, label=label, max_polls=80)
        assert cell == 1, f"WL.PAT load failed: cell={cell}"
        m13 = plan.features["m13"]
        delta = base - LINK_BASE
        m11_arena = m13["m11_arena"] + delta
        m9_arena = m13["m9"]["arena"] + delta
        m9_lut_ptr = m13["m9"]["lut_ptr"] + delta
        lv_arena = m13["lv_lut"]["arena"] + delta
        menu_box = m13["menu"]["menu_box"] + delta
        last_ext_cell = m13["menu"]["tab"]["last_ext_cell"] + delta
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        # 1) Verify dynamic m9_lut allocated cleanly from POOL_ALLOC and holds LUT01.BIN
        lut_addr = word(m9_lut_ptr)
        assert lut_addr != 0, "POOL_ALLOC failed for dynamic m9_lut!"
        assert (lut_addr & 63) == 0, f"m9_lut not 64B aligned: {lut_addr:#x}"
        assert mem(lut_addr, LUT65_BYTES) == luts[0], "Dynamic m9_lut contents mismatch LUT01.BIN"
        assert word(lv_arena) == 1, "LV1 table not ready at boot"
        assert word(menu_box) == 1, "Menu box not ready at boot"
        assert word(menu_box + 84) == len(luts) + 1, f"Unexpected picker_count: {word(menu_box + 84)}"
        # Verify every reserved text slot has a non-NULL buffer pointer in 0xC2013598
        for slot in (*range(250, 268), 270, 276, 277, 278):
            ptr = word(0xC2013598 + slot * 12 + 4)
            assert ptr != 0, f"Text slot {slot} buffer pointer is NULL!"

        # 2) Open MENU in selected language
        s.input(PROP_SET_FN, [PROP_LANGUAGE_ID, lang_id])
        s.input(UI_LANG_SYNC_FN, [])
        s.input(CLEAR_BLOCKER_FN, [])
        s.run_for(1)
        s.input(START_APP_FN, [APPMENU_OBJ, 1])
        s.run_for(2.0)
        print(f"[{label}] after START_APP: tab_bar={word(0xC1836624+20):#x} cur={int.from_bytes(mem(0xC1836624+22,2),'little')}+{int.from_bytes(mem(0xC1836624+24,2),'little')} tab_meta_rows={word(0xC187597C+20):#x}", flush=True)
        frames.append(str(s.frame(f"{label}-start")))

        # Navigate from My Menu tab (row 6) to left rail (one LEFT), then DOWN to the 8th tab (row 7) -> Extension Root!
        press_key(s, KEY_LEFT, wait=0.5)
        print(f"[{label}] after LEFT: tab cur={int.from_bytes(mem(0xC1836624+22,2),'little')}+{int.from_bytes(mem(0xC1836624+24,2),'little')}", flush=True)
        cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
        steps = 0
        while cur_tab < 7 and steps < 10:
            print(f"[{label}] pressing DOWN from tab={cur_tab}", flush=True)
            press_key(s, KEY_DOWN, wait=0.5)
            cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
            steps += 1
        assert cur_tab == 7, f"Failed to reach tab 7, stuck at {cur_tab}"
        press_key(s, KEY_RIGHT, wait=1.0)
        frames.append(str(s.frame(f"{label}-root")))

        # Check top page is ROOT_PAGE (955)
        root_top = word(menu_box + 240)
        assert (root_top >> 16) == ROOT_PAGE

        # Enter Status (row 0)
        press_key(s, KEY_RIGHT, wait=1.0)
        frames.append(str(s.frame(f"{label}-status")))
        assert word(menu_box + 88) == 1, "Status open should export logs"

        # Back to Root, DOWN to Photo LUT (row 1), enter Photo LUT
        press_key(s, KEY_LEFT, wait=0.6)
        press_key(s, KEY_DOWN, wait=0.5)
        press_key(s, KEY_RIGHT, wait=1.0)
        frames.append(str(s.frame(f"{label}-photolut")))

        # Enter Preset picker (row 0)
        press_key(s, KEY_RIGHT, wait=1.0)
        frames.append(str(s.frame(f"{label}-picker")))

        # Select next slot (slot 1 -> slot 2)
        press_key(s, KEY_DOWN, wait=0.5)
        press_key(s, KEY_OK_CENTER, wait=1.0)
        assert word(m11_arena + 4) == 2, f"Expected active_slot=2, got {word(m11_arena + 4)}"
        active_lut_mem = mem(lut_addr, LUT65_BYTES)
        assert active_lut_mem == luts[1], "Dynamic m9_lut did not switch to LUT02.BIN"
        # M10 dynamic-LUT functional sanity check: evaluate a non-trivial YCbCr pair against guest RAM LUT
        sample_pair = 0xBC409752
        expected_pair = read_m9.eval_nv65_pair(active_lut_mem, sample_pair)
        assert expected_pair == read_m9.eval_nv65_pair(luts[1], sample_pair)
        assert expected_pair != sample_pair, "LUT02.BIN sample pair unexpectedly identity"
        assert word(lv_arena) == 1, "Expected LV1 ready before toggle"

        # Toggle Liveview OFF (row 1 on Photo LUT)
        press_key(s, KEY_DOWN, wait=0.5)
        press_key(s, KEY_OK_CENTER, wait=0.9)
        assert word(m11_arena + 8) == 0, "Expected lv_enable=0 after toggle"
        frames.append(str(s.frame(f"{label}-photolut-lvoff")))

        # While APPMENU is open: verify Photo Shooting Menu Direct Row (row 34)!
        press_key(s, KEY_LEFT, wait=0.5)  # back to ROOT_PAGE
        press_key(s, KEY_LEFT, wait=0.4)  # back to TAB_BAR
        cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
        steps = 0
        while cur_tab > 1 and steps < 12:
            press_key(s, KEY_UP, wait=0.4)
            cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
            steps += 1
        assert cur_tab == 1, f"Failed to reach Photo Shooting tab 1, stuck at {cur_tab}"
        press_key(s, KEY_RIGHT, wait=0.8)
        press_key(s, KEY_UP, wait=0.6)
        frames.append(str(s.frame(f"{label}-photo-direct-row")))
        press_key(s, KEY_RIGHT, wait=0.9)
        top_after_direct = int(s.input(0x104584D2, [])["registers"]["r0"], 16)
        assert top_after_direct == menu_box + 288, f"Expected PHOTO_LUT_PAGE ({menu_box + 288:#x}), got {top_after_direct:#x}"
        frames.append(str(s.frame(f"{label}-direct-opened-lut")))

        # Check Firmware Version stays clean (no LT row, no key hijack)
        press_key(s, KEY_LEFT, wait=0.6)  # back to Photo Shooting
        press_key(s, KEY_LEFT, wait=0.5)  # back to tab bar
        cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
        steps = 0
        while cur_tab < 4 and steps < 12:
            press_key(s, KEY_DOWN, wait=0.4)
            cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
            steps += 1
        assert cur_tab == 4, f"Failed to reach Setup tab 4, stuck at {cur_tab}"
        press_key(s, KEY_RIGHT, wait=0.6)
        press_key(s, KEY_UP, wait=0.5)  # Firmware version is last row of Setup!
        press_key(s, KEY_RIGHT, wait=0.9)
        frames.append(str(s.frame(f"{label}-clean-fw")))

        # Return to tab 7 -> ROOT_PAGE, then exit MENU and verify 0x3D07 exit clamp == 4 (NEVER 7!)
        press_key(s, KEY_LEFT, wait=0.5)  # back to Setup
        press_key(s, KEY_LEFT, wait=0.4)  # back to tab bar
        cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
        steps = 0
        while cur_tab < 7 and steps < 12:
            press_key(s, KEY_DOWN, wait=0.4)
            cur_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
            steps += 1
        assert cur_tab == 7, f"Failed to return to Extension tab 7, stuck at {cur_tab}"
        press_key(s, KEY_RIGHT, wait=0.6)  # onto ROOT_PAGE
        press_key(s, KEY_MENU, wait=0.8)
        last_ext = int.from_bytes(mem(last_ext_cell, 2), "little")
        assert last_ext == 1, f"Expected last_ext_cell=1, got {last_ext}"
        stored_tab = int(s.input(PROP_GET_FN, [0x3D07])["registers"]["r0"], 16)
        assert stored_tab == 4, f"0x3D07 MUST be clamped to 4 (Setup), got {stored_tab}"

        # Verify TAB_RESTORE_SITE (0x10420894) runs stock restore (0x3D07=4) then tab_restore_after -> cur_tab=7, root cur=0
        s.input(0x10420894, [])
        restored_tab = int.from_bytes(mem(0xC1836624 + 22, 2), "little") + int.from_bytes(mem(0xC1836624 + 24, 2), "little")
        restored_root_cur = int.from_bytes(mem(menu_box + 240 + 22, 2), "little") + int.from_bytes(mem(menu_box + 240 + 24, 2), "little")
        assert restored_tab == 7, f"Expected TAB_RESTORE to remember tab 7, got {restored_tab}"
        assert restored_root_cur == 0, f"Expected ROOT_PAGE cur=0 after restore, got {restored_root_cur}"

        # Capture picker_count before closing QEMU session
        picker_count = word(menu_box + 84)
    finally:
        s.close()

    # Verify card files updated cleanly (re-open FAT32 image after s.close() flushes QEMU writes)
    fs = Fat32Disk(disk)
    wl_log = fs.read_file("ZFC", "WL.LOG")
    assert wl_log is not None and wl_log.startswith(b"S=01\r\n"), f"Unexpected WL.LOG: {wl_log!r}"
    cfg_val = unpack_lut_cfg(fs.read_file("ZFC", "LUTCFG.BIN"))
    assert cfg_val == {"active_slot": 2, "lv_enable": 0}, f"Unexpected LUTCFG.BIN: {cfg_val}"
    assert fs.read_file("ZFC", "M9.BIN") is not None
    assert fs.read_file("ZFC", "LVREF.BIN") is not None

    # Verify zero unmodeled/copy-reject events in devices.log
    dev_log = (ROOT.parent / "zfc-qemu/.local" / out.name / label / "devices.log").read_text(errors="replace")
    unmodeled = dev_log.count("Z30_LAB_UNMODELED")
    copy_reject = dev_log.count("Z30_COPY_REJECT")
    assert unmodeled == 0, f"Z30_LAB_UNMODELED={unmodeled}"
    assert copy_reject == 0, f"Z30_COPY_REJECT={copy_reject}"

    stats = dict(unmodeled=unmodeled, copy_reject=copy_reject)
    return dict(
        lang=lang,
        lut_addr=hex(lut_addr),
        m10_eval_pair=hex(expected_pair),
        picker_count=picker_count,
        active_slot=cfg_val["active_slot"],
        lv_enable=cfg_val["lv_enable"],
        stored_0x3d07=stored_tab,
        last_ext_cell=last_ext,
        restored_tab=restored_tab,
        restored_root_cur=restored_root_cur,
        frames=frames,
        stats=stats,
    )


def main():
    out = OUT / "qemu-work"
    out.mkdir(parents=True, exist_ok=True)
    blob, plan, _ = build(OUT)
    names, luts, lvls = _make_presets(out, count=8)
    scenarios = []
    for lang, lang_id in (("zh_hans", 26), ("en", 4)):
        scenarios.append(run_scenario(out, blob, plan, lang, lang_id, names, luts, lvls))
    report = dict(passed=True, scenarios=scenarios)
    (OUT / "qemu.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
