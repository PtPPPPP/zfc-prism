"""Layer 3 QEMU cold-boot regression for M11 (multi-slot selector + M10 dual-core L/M + LV1 liveview)."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT / "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

from build_m11 import OUT, build
import fit_liveview_lut as fl
import nv65_table
import read_m9
from verify_lut_combo_qemu import long_trace, words
from verify_photo_table_qemu import (
    Fat32Disk,
    INIT_SLEEP_PC,
    QEMU,
    RESIDENT,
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
    LANGUAGES,
    MENU_KEY_FN,
    NAV_SEQUENCE,
    PROP_LANGUAGE_ID,
    PROP_SET_FN,
    START_APP_FN,
    UI_LANG_SYNC_FN,
)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.lv_lut import LVREF_BYTES
from zfc_prism.loader.m9 import LUT65_BYTES, WIRE_SIZE
from zfc_prism.presets import (
    PRESET_LABELS_ZH,
    generate_preset_cube_array,
    pack_lut_cfg,
    pack_lut_names,
    unpack_lut_cfg,
    unpack_m11_klog,
    write_cube,
)
from zfc_prism.wlcp import LINK_BASE

KEY_RELEASE = 0x249
EV_REDRAW = 0x1FE
EV_SYS_216 = 0x216
EV_SYS_181 = 0x181
KEY_MENU = 0x24F
KEY_DOWN = 0x254
KEY_OK_CENTER = 0x25B
DIAL_UP = 0x26D
DIAL_DOWN = 0x26E
GAP = 20668416
LW, LH, LP = 5568, 3712, 5568


def check_label(path):
    """Check pixels too: C 1.81 renders missing characters as solid boxes."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as frame:
        ink = np.asarray(frame.convert("L"))[146:188, 380:565] > 200
    assert ink.sum() > 300, f"blank LT label in {path}"
    squares = np.lib.stride_tricks.sliding_window_view(ink, (12, 12))
    assert not squares.all(axis=(-2, -1)).any(), f"missing LT glyph in {path}"
    return path


def press_key(s, ev: int, *, wait: float = 0.0):
    s.input(MENU_KEY_FN, [ev])
    s.input(MENU_KEY_FN, [KEY_RELEASE])
    if wait > 0:
        s.run_for(wait)


def _make_presets(out: Path, count: int = 3):
    names, luts, lvls = [], [], []
    for i in range(count):
        name, title, arr = generate_preset_cube_array(i)
        cpath = write_cube(out / f"preset_{i+1:02d}.cube", title, arr)
        names.append(PRESET_LABELS_ZH[i])
        luts.append(nv65_table.pack_cube(cpath))
        lvl, _ = fl.fit_cube_to_lvlut(cpath, version=2, cmat_flags=9)
        lvls.append(lvl)
    return names, luts, lvls


def run_interactive_scenario(out: Path, blob: bytes, plan, lang_spec, names, luts, lvls):
    long_trace()
    lang, lang_id = lang_spec
    label = f"m11-{lang}"
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fd = Fat32Disk(disk)
    for i, (lut, lvl) in enumerate(zip(luts, lvls), 1):
        fd.mkdir_and_write("ZFC", f"LUT{i:02d}.BIN", lut)
        fd.mkdir_and_write("ZFC", f"LVL{i:02d}.BIN", lvl)
    fd.mkdir_and_write("ZFC", "LUTNAM.BIN", pack_lut_names(names))
    slot = 7 if lang == "zh_hans" else 1
    fd.mkdir_and_write("ZFC", "LUTCFG.BIN", pack_lut_cfg(slot, 1))

    cfg = ZfcLoaderConfig()
    s = display_session.Session(
        f"{out.name}/{label}",
        firmware_image=RESIDENT,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA, "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"},
    )
    try:
        s.run_to(INIT_SLEEP_PC, seconds=90)
        cell, base = wait_for_autonomous_load(s, cfg, label=label, max_polls=80)
        assert cell == 1
        m11 = plan.features["m11"]
        m9 = {k: v + base - LINK_BASE for k, v in m11["m9"].items()}
        lv = {k: v + base - LINK_BASE for k, v in m11["lv_lut"].items()}
        sel = {k: v + base - LINK_BASE for k, v in m11["sel"].items()}
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        def put(a, b):
            assert s.remote.command(f"M{a:x},{len(b):x}:" + b.hex()) == "OK"

        def display_str():
            raw = mem(sel["arena"] + 80, 32)
            if raw[1] == 0:
                return raw.decode("utf-16le", errors="replace").split(chr(0), 1)[0]
            return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")

        def er():
            return word(cfg.page0_record + 32)

        # Boot with the selected card slot, including a monochrome cold boot.
        assert mem(m9["lut"], LUT65_BYTES) == luts[slot-1]
        assert word(lv["arena"]) == 1
        assert display_str() == f"{slot:02} {names[slot-1]} [LV]"

        # Open Firmware Version page
        s.input(PROP_SET_FN, [PROP_LANGUAGE_ID, lang_id])
        s.input(UI_LANG_SYNC_FN, [])
        s.input(CLEAR_BLOCKER_FN, [])
        s.run_for(1)
        s.input(START_APP_FN, [APPMENU_OBJ, 1])
        s.run_for(3)
        for name, event in NAV_SEQUENCE:
            s.input(MENU_KEY_FN, [event])
            if name != "open_fw_version":
                s.run_for(0.8)
        s.run_for(1)

        assert er() == 0x434C0300 | (slot << 12), f"{er():#x}"
        if slot == 7:
            check_label(s.frame(f"{label}-boot7"))
            for _ in range(3):   # 07 -> 08 -> OFF -> 01
                press_key(s, KEY_DOWN, wait=0.4)
        # Real-hardware caller 0x103C708A immediately emits KEY_RELEASE (0x249) and background events.
        for noise_ev in (KEY_RELEASE, EV_REDRAW, EV_SYS_216, EV_SYS_181):
            s.input(MENU_KEY_FN, [noise_ev])
        assert word(sel["arena"] + 16) == 1, "page_open cleared prematurely by non-exit event"
        assert word(sel["arena"] + 76) == 0x0258, f"unexpected page_id {word(sel['arena'] + 76):#x}"
        assert display_str() == "01 晴日暖光 [LV]", display_str()
        p_s1 = check_label(s.frame(f"{label}-slot1")).read_bytes()

        # DOWN + release -> Slot 2
        press_key(s, KEY_DOWN, wait=0.8)
        assert display_str() == "02 琥珀负片 [LV]", display_str()
        assert mem(m9["lut"], LUT65_BYTES) == luts[1]
        assert er() == 0x434C2300, f"{er():#x}"
        p_s2 = check_label(s.frame(f"{label}-slot2")).read_bytes()
        assert p_s2 != p_s1, "LCD did not visually repaint on KEY_DOWN"

        # RIGHT + release -> toggle LV OFF
        press_key(s, KEY_RIGHT, wait=0.8)
        assert display_str() == "02 琥珀负片 [--]", display_str()
        assert word(lv["arena"]) == 2
        assert er() == 0x434C2100, f"{er():#x}"
        p_lvoff = check_label(s.frame(f"{label}-slot2-lvoff")).read_bytes()
        assert p_lvoff != p_s2, "LCD did not visually repaint on KEY_RIGHT"

        # OK_CENTER (0x25B) + release -> toggle LV ON
        press_key(s, KEY_OK_CENTER, wait=0.5)
        assert display_str() == "02 琥珀负片 [LV]", display_str()
        assert word(lv["arena"]) == 1
        assert er() == 0x434C2300, f"{er():#x}"

        # DIAL_DOWN (0x26E) -> Slot 3, DIAL_UP (0x26D) -> Slot 2
        press_key(s, DIAL_DOWN, wait=0.5)
        assert display_str() == "03 柔光人像 [LV]", display_str()
        press_key(s, DIAL_UP, wait=0.5)
        assert display_str() == "02 琥珀负片 [LV]", display_str()

        # UP -> Slot 1, UP -> Slot 0 (OFF), DOWN -> Slot 1
        press_key(s, KEY_UP, wait=0.5)
        assert display_str() == "01 晴日暖光 [LV]", display_str()
        press_key(s, KEY_UP, wait=0.5)
        assert display_str() == "00 OFF (STOCK)", display_str()
        assert word(m9["arena"] + 176) == 2 and word(lv["arena"]) == 2
        assert er() == 0x434C0000, f"{er():#x}"
        press_key(s, KEY_DOWN, wait=0.5)
        assert display_str() == "01 晴日暖光 [LV]", display_str()
        assert er() == 0x434C1300, f"{er():#x}"
        assert mem(m9["lut"], LUT65_BYTES) == luts[0]

        if slot == 7:
            for current in range(2, 9):
                press_key(s, KEY_DOWN, wait=0.4)
                assert display_str() == f"{current:02} {names[current-1]} [LV]"
                check_label(s.frame(f"{label}-preset{current}"))
            press_key(s, KEY_UP, wait=0.4)
            assert mem(m9["lut"], LUT65_BYTES) == luts[6]
        if lang == "en":
            # Exercise the 8117 candidate table in both main and preview jobs.
            for _ in range(4):
                press_key(s, KEY_DOWN, wait=0.4)
            slot = 5
            assert mem(m9["lut"], LUT65_BYTES) == luts[4]
        # LEFT -> exits Firmware Version page cleanly and clears page_open
        press_key(s, KEY_LEFT, wait=0.8)
        assert word(sel["arena"] + 16) == 0

        # Pressing DOWN after exiting must pass through without changing active slot
        press_key(s, KEY_DOWN, wait=0.5)
        assert word(sel["arena"] + 16) == 0
        assert display_str() == f"{slot:02} {names[slot-1]} [LV]", display_str()
        assert word(sel["arena"] + 4) == slot
        # Restore Setup Menu cursor back onto Firmware Version before re-opening at end
        press_key(s, KEY_UP, wait=0.5)

        # Liveview hook check on Slot 1 (also populate [hl_params + 0x35C] for LVR2 CMAT capture)
        lv_raw = int(s.input(cfg.pool_alloc, [0x10000, 0])["registers"]["r0"], 16)
        hl_params, lut_payload, aux_buf, cmat_obj = lv_raw, lv_raw + 0x1000, lv_raw + 0x9000, lv_raw + 0xD800
        put(hl_params, bytes(0xE800))
        stock_cmat = bytearray(176)
        struct.pack_into("<9h", stock_cmat, 0x00, 1004, 13, 7, 5, 1024, -5, 2, 16, 1006)
        put(cmat_obj + 0x2B8, bytes(stock_cmat))
        stock_gamma = bytes((i * 19 + 5) & 0xFF for i in range(412))
        put(lut_payload + 0x0798, stock_gamma)
        put(lut_payload + 0x195C, bytes((i * 41 + 17) & 0xFF for i in range(516)))
        put(lut_payload + 0x2F70, fl.STOCK_CHROMA33_REF)
        put(lut_payload + 0x39E9, b"\x01")
        put(lut_payload + 0x3A01, b"\x01")
        put(lut_payload + 0x39D9, b"\x01")
        put(hl_params + 0x35C, struct.pack("<III", cmat_obj, lut_payload, aux_buf))
        lv_struct = 0xC236C298
        sf4, sf100 = word(lv_struct + 4), word(lv_struct + 0x100)
        put(lv_struct + 4, words(1))
        put(lv_struct + 0x100, words(0))
        lv_desc = []

        def lv_capture(remote, r):
            if int(r["r15"], 16) == 0x100C9C8E:
                d = int(r["r0"], 16)
                lv_desc.append(dict(gamma0=word(word(d + 0x5C))))
                regs = bytearray.fromhex(remote.command("g"))
                struct.pack_into("<I", regs, 0, 0)
                struct.pack_into("<I", regs, 60, int(r["r14"], 16))
                assert remote.command("G" + regs.hex()) == "OK"
            return {}

        s.input(0x100AA6E8, [0, hl_params], observe=[0x100C9C8E], capture=lv_capture)
        put(lv_struct + 4, words(sf4))
        put(lv_struct + 0x100, words(sf100))
        s.input(cfg.pool_free, [lv_raw])
        assert lv_desc == [dict(gamma0=lv["lut"] + 64)]

        # Two burst L-size (5568x3712) shots: Pool 8 -> Pool 16 with pri (0,40)/(0,0)
        raw = int(s.input(cfg.pool_alloc, [1024, 0])["registers"]["r0"], 16)
        desc, ctx, table = raw + 128, raw + 400, raw + 600
        pool8, pool9 = 0xC1DA4960, 0xC1DA4960 + 0x2F70

        def pool_counts():
            # Pool 16 is variable-size. Count full L frames via the allocator,
            # as in verify_m9_qemu, instead of treating it as a fixed-slot pool.
            spare = s.input(0x100CC318, [16, 0x276C000])["registers"]["r0"]
            return word(pool8 + 28), word(pool9 + 28), int(spare, 16)

        before = pool_counts()
        assert before == (3, 3, 6), before
        orig = mem(0xC1809064, 32)
        src1 = int(s.input(0x10126776, [pool9, 0])["registers"]["r0"], 16)
        src2 = int(s.input(0x10126776, [pool9, 0])["registers"]["r0"], 16)
        y1, y2 = word(src1), word(src2)
        put(y1, bytes((i * 17) & 255 for i in range(LP * 8)))
        put(y1 + GAP, bytes(128 + ((i * 11) & 63) for i in range(LP * 8)))
        put(y2, bytes((32 + i * 23) & 255 for i in range(LP * 8)))
        put(y2 + GAP, bytes(96 + ((i * 7) & 63) for i in range(LP * 8)))
        put(0xC1809064, words(0, ctx, table) + bytes(20))
        put(table, words(0, 0, 0x10054DB3))

        # Only the second shot sees pressure on Pool 8.
        clock = 2**32 - 10000
        pri_calls = []
        preview_checks = []
        bound = []
        for idx, src in enumerate((y1, y2)):
            if idx == 1:
                p8_held = int(s.input(0x10126776, [pool8, 0])["registers"]["r0"], 16)
                p8_held2 = int(s.input(0x10126776, [pool8, 0])["registers"]["r0"], 16)
                assert p8_held and p8_held2 and word(pool8 + 28) == 1
            buf = struct.pack("<BxHH6x4I", 1, LW, LH, LP, LP, src, src + GAP)
            put(desc, buf + bytes(224 - len(buf)))
            put(raw, bytes(12) + words(0x1021640B, 0x42181801, desc, 0))

            def m9_cap(remote, r):
                nonlocal clock
                pc = int(r["r15"], 16)
                if pc == m9["lb2_stamp"]:
                    tag = int(r["r4"], 16)
                    clock += {8: 75, 9: 580, 10: 3000, 11: 570, 12: 10}.get(tag, 4)
                    put(int(r["r13"], 16), struct.pack("<Q", clock))
                    return {}
                if pc == 0x10035E48:
                    pri_calls.append((int(r["r0"], 16), int(r["r1"], 16)))
                    return {}
                if pc == 0x1019F274:
                    bound.append(struct.unpack("<II", mem(int(r["r1"], 16) + 112, 8)))
                if pc == 0x1011AB98:
                    put(int(r["r2"], 16), words(1))
                    put(desc + 64, b"\x00")
                    put(desc + 72, words(5_900_000))
                    clock += 50000
                regs = bytearray.fromhex(remote.command("g"))
                struct.pack_into("<I", regs, 0, 1)
                struct.pack_into("<I", regs, 60, 0x10054DB4)
                assert remote.command("G" + regs.hex()) == "OK"
                return {}

            def encode():
                bound.clear()
                s.input(m9["m9_start"], [m9["arena"], raw], observe=[m9["lb2_stamp"]], capture=m9_cap)
                res = s.input(
                    0x10216314,
                    [raw],
                    seconds=200,
                    observe=[
                        m9["lb2_stamp"],
                        0x10035E48,
                        0x1019F13A,
                        0x1019F238,
                        0x1011AB88,
                        0x10054DB2,
                        0x1019F274,
                        0x1019F4D4,
                        0x1011AB98,
                        0x1019F1AA,
                        0x1011AB80,
                    ],
                    capture=m9_cap,
                )
                assert not res["observation_limit_reached"]
                assert bound
            encode()
            if idx == 1 and slot == 5:
                src_pair = mem(src, 2) + mem(src+GAP, 2)
                expected_main = struct.pack("<I", read_m9.eval_nv65_pair(luts[4], int.from_bytes(src_pair, "little")))
                assert expected_main != src_pair
                for yout, cout in bound:
                    assert mem(yout, 2) + mem(cout, 2) == expected_main
            if idx == 1:
                # Replay the measured pitches, gaps and both preview banks.
                # Test actual bytes at the codec boundary, including the last
                # active pair. The QEMU codec completion itself is simulated.
                delta = 0x49B600 if slot == 7 else 0
                for pw, ph, stride, sy, gap in (
                    (1620, 1080, 1664, 0xCEA84800, 1810432),
                    (640, 424, 640, 0xCEA00000, 271360),
                    (160, 120, 160, 0xCEDF8800, 19200),
                ):
                    sy += delta
                    uv = sy + gap
                    last = (ph-1)*stride + pw-2
                    offsets = (0, stride*(ph//2)+4, last)
                    for off in offsets:
                        put(sy + off, bytes([82, 151]))
                        put(uv + off, bytes([64, 188]))
                    buf = struct.pack("<BxHH6x4I", 1, pw, ph, stride, stride, sy, uv)
                    put(desc, buf + bytes(224 - len(buf)))
                    put(raw, bytes(12) + words(0x1021640B, 0x42181801, desc, 0))
                    encode()
                    if slot == 5:
                        # Fresh queue job with the same stock planes. Check
                        # both codec submissions against one LUT application.
                        first = bound.copy()
                        encode()
                        bound.extend(first)
                    expected = struct.pack("<I", read_m9.eval_nv65_pair(luts[slot-1], 0xBC409752))
                    assert expected != bytes([82,151,64,188])
                    if slot == 7:
                        assert expected[2:] == bytes([128,128])
                    for yout, cout in bound:
                        assert yout != sy and cout == yout + gap, bound
                        for off in offsets:
                            assert mem(yout+off,2)+mem(cout+off,2) == expected
                            assert mem(sy+off,2)+mem(uv+off,2) == bytes([82,151,64,188])
                    preview_checks.append(dict(size=[pw,ph], slot=slot, y_y_cb_cr=list(expected)))
            if idx == 1:
                assert word(pool8 + 28) == 1
                s.input(0x10126782, [pool8, p8_held2])
                s.input(0x10126782, [pool8, p8_held])
            assert word(pool8 + 28) == 3

        put(0xC1809064, orig)
        s.input(0x10126782, [pool9, src2])
        s.input(0x10126782, [pool9, src1])
        s.input(cfg.pool_free, [raw])
        after = pool_counts()
        assert after == before, (before, after)
        assert pri_calls == [(0, 40), (0, 0)] * (2 + len(preview_checks) * (2 if slot == 5 else 1)), pri_calls

        # Re-open Firmware Version page to export M9.BIN + LVREF.BIN + WL.LOG + M11K.BIN
        press_key(s, KEY_RIGHT, wait=1.0)
        final_er = er()
        assert final_er == 0x434C0302 | (slot << 12), f"{final_er:#x}"
        expected_wire = mem(m9["wire"], WIRE_SIZE)
        expected_ref = mem(lv["ref_wire"], LVREF_BYTES)
        png_final = s.frame(f"{label}-final")
    finally:
        s.close()

    fs = Fat32Disk(disk)
    m9_bin = fs.read_file("ZFC", "M9.BIN")
    ref_bin = fs.read_file("ZFC", "LVREF.BIN")
    wl_log = fs.read_file("ZFC", "WL.LOG")
    cfg_bin = fs.read_file("ZFC", "LUTCFG.BIN")
    klog_bin = fs.read_file("ZFC", "M11K.BIN")
    assert m9_bin == expected_wire and ref_bin == expected_ref
    assert unpack_lut_cfg(cfg_bin) == {"active_slot": slot, "lv_enable": 1}
    klog = unpack_m11_klog(klog_bin)
    assert klog["page_id"] == 0x0258
    kactions = [(e["code"], e["action"]) for e in klog["events"]]
    for expected in (
        (KEY_RELEASE, "PASS_OPEN_OTHER"),
        (EV_REDRAW, "PASS_OPEN_OTHER"),
        (EV_SYS_216, "PASS_OPEN_OTHER"),
        (EV_SYS_181, "PASS_OPEN_OTHER"),
        (KEY_DOWN, "SLOT_SWITCH"),
        (DIAL_DOWN, "SLOT_SWITCH"),
        (DIAL_UP, "SLOT_SWITCH"),
        (KEY_RIGHT, "LV_TOGGLE"),
        (KEY_OK_CENTER, "LV_TOGGLE"),
        (KEY_LEFT, "PASS_EXIT_KEY"),
    ):
        assert expected in kactions, f"missing {expected} in {kactions}"
    parsed = read_m9.parse_bin(m9_bin, table=luts[slot-1])
    log_info = read_m9.verify_log_line(wl_log, parsed)
    assert parsed["header"]["published_m"] == 2
    assert [sh["ml"]["pool"] for sh in parsed["shots"]] == [8, 16]
    assert parsed["lut_check"]["sample_mismatches"] == 0
    for check in preview_checks:
        pw, ph = check["size"]
        rec = parsed["previews"][f"{pw}x{ph}"]
        assert rec["status"] == 1 and rec["ownership"] == 2 and rec["rows"] == ph, rec
        assert rec["submits"] == rec["completions"] > 0
        assert parsed["shots"][-1]["preview_status"][f"{pw}x{ph}"] == (
            "重新排队后已发布" if slot == 5 else "已发布"
        )
    ref_info = fl.inspect_ref(ref_bin)
    assert ref_info["header"]["version"] == 2
    assert ref_info["header"]["ref_captured"] == 15
    assert ref_info["cmat_seen"] >= 1
    assert ref_info["cmat_applied"] >= 1
    assert "0x54" in ref_info["desc_seen_offsets"]

    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    return dict(
        label=label,
        er=hex(final_er),
        png_final=str(png_final),
        preview_checks=preview_checks,
        published_m=2,
        pools=[8, 16],
        pool_counts_before=before,
        pool_counts_after=after,
        sample_mismatches=0,
        lv_ref_captured=ref_info["header"]["ref_captured"],
        lv_cmat_seen=ref_info["cmat_seen"],
        lv_cmat_applied=ref_info["cmat_applied"],
        wl_log=log_info["line"],
        pri_calls=pri_calls,
        m11k_events=klog["total_events"],
        m11k_page_id=hex(klog["page_id"]),
        copy_reject=0,
        unmodeled=0,
    )


def run_off_scenario(out: Path, blob: bytes, plan, names, luts, lvls):
    label = "m11-slot0-off"
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fd = Fat32Disk(disk)
    fd.mkdir_and_write("ZFC", "LUT01.BIN", luts[0])
    fd.mkdir_and_write("ZFC", "LVL01.BIN", lvls[0])
    fd.mkdir_and_write("ZFC", "LUTNAM.BIN", pack_lut_names(names[:1]))
    fd.mkdir_and_write("ZFC", "LUTCFG.BIN", pack_lut_cfg(0, 1))

    cfg = ZfcLoaderConfig()
    s = display_session.Session(
        f"{out.name}/{label}",
        firmware_image=RESIDENT,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA, "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"},
    )
    try:
        s.run_to(INIT_SLEEP_PC, seconds=90)
        cell, base = wait_for_autonomous_load(s, cfg, label=label, max_polls=80)
        assert cell == 1
        m11 = plan.features["m11"]
        m9 = {k: v + base - LINK_BASE for k, v in m11["m9"].items()}
        lv = {k: v + base - LINK_BASE for k, v in m11["lv_lut"].items()}
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        assert word(m9["arena"] + 176) == 2 and word(lv["arena"]) == 2
        er = word(cfg.page0_record + 32)
        assert er == 0x434C0000, f"{er:#x}"
    finally:
        s.close()
    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    return dict(label=label, er=hex(er), copy_reject=0, unmodeled=0)


def main():
    blob, plan, _ = build()
    out = Path(tempfile.mkdtemp(prefix="m11-qemu-", dir=QEMU / ".local"))
    names, luts, lvls = _make_presets(out, count=8)
    scenarios = [run_interactive_scenario(out, blob, plan, lang, names, luts, lvls)
                 for lang in LANGUAGES]
    scenarios.append(run_off_scenario(out, blob, plan, names, luts, lvls))
    summary = dict(wlcp_sha256=sha256(blob).hexdigest(), scenarios=scenarios)
    (OUT / "qemu.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
