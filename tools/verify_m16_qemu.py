"""M16 Batch 2 cold-boot QEMU L3 regression:
- Verifies boot-allocated 196 KiB soft_scratch, grain_data, stamp_table, and NP3 B01.YF4 scan
- Opens 8th tab -> 照片色彩 (5 rows): cycles Strength (75%), selects Cloud NP3 B01 (locks PC=1)
- Opens 8th tab -> 照片效果 (7 rows): cycles Soft Focus, Soft Level, Grain, Level, NEF, Stamp, Style
- Checks zero missing CJK glyph boxes on every screen
- Verifies FXCFG.BIN persistence, WL.LOG == S=01, Z30_LAB_UNMODELED == 0, Z30_COPY_REJECT == 0
"""
from hashlib import sha256
import json
from pathlib import Path
import struct
import tempfile

from build_m16 import OUT, ROOT
import numpy as np
import verify_m13_qemu as ui
from zfc_prism.host.np3_yf4 import pack_direct_isp_yf4


def _check_no_missing_glyphs_strict(path: Path) -> None:
    """Detect solid tofu boxes AND Nikon's circle-square missing-glyph marker across title + rows."""
    from PIL import Image
    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB"))
    roi = rgb[0:410, 68:695]
    gray = roi.mean(axis=2)
    h, w = gray.shape

    def _has_isolated_box(mask):
        squares = np.lib.stride_tricks.sliding_window_view(mask, (10, 10)).all(axis=(-2, -1))
        ys, xs = np.where(squares)
        hits = 0
        for y, x in zip(ys, xs):
            top = mask[max(0, y - 24) : max(0, y - 16), x : x + 10]
            bot = mask[min(h, y + 26) : min(h, y + 34), x : x + 10]
            left = mask[y : y + 10, max(0, x - 24) : max(0, x - 16)]
            right = mask[y : y + 10, min(w, x + 26) : min(w, x + 34)]
            if (
                top.size and not top.all()
                and bot.size and not bot.all()
                and left.size and not left.all()
                and right.size and not right.all()
            ):
                hits += 1
        return hits

    white_hits = _has_isolated_box(gray > 210)
    yellow = (roi[:, :, 0] > 180) & (roi[:, :, 1] > 140) & (roi[:, :, 2] < 80)
    dark_on_yellow = np.zeros_like(gray, dtype=bool)
    for y in range(h):
        if yellow[y].sum() > 200:
            dark_on_yellow[y] = gray[y] < 60
    dark_hits = _has_isolated_box(dark_on_yellow)
    assert white_hits == 0 and dark_hits == 0, (
        f"Detected missing-glyph boxes in {path}: white={white_hits}, dark={dark_hits}"
    )


def _fx_cfg_sum(words):
    h = 0
    for i in range(15):
        h = ((h * 33) ^ words[i]) & 0xFFFFFFFF
    return h


def _write_nested(fs, parent: str, child: str, filename: str, payload: bytes) -> None:
    p = fs._find_entry(fs.root_clus, parent)
    assert p is not None, f"missing parent dir {parent}"
    p_clus = (struct.unpack_from("<H", p[2], 20)[0] << 16) | struct.unpack_from("<H", p[2], 26)[0]
    found = fs._find_entry(p_clus, child)
    if found is None:
        dir_c = fs._alloc_cluster()
        dot = bytearray(32)
        dot[0:11] = b".          "
        dot[11] = 0x10
        struct.pack_into("<HH", dot, 20, dir_c >> 16, 0)
        struct.pack_into("<H", dot, 26, dir_c & 0xFFFF)
        dotdot = bytearray(32)
        dotdot[0:11] = b"..         "
        dotdot[11] = 0x10
        struct.pack_into("<HH", dotdot, 20, p_clus >> 16, 0)
        struct.pack_into("<H", dotdot, 26, p_clus & 0xFFFF)
        base = fs._clus_off(dir_c)
        fs.data[base : base + 32] = dot
        fs.data[base + 32 : base + 64] = dotdot
        dent = bytearray(32)
        dent[0:11] = child.upper().ljust(11).encode("ascii")
        dent[11] = 0x10
        struct.pack_into("<H", dent, 20, dir_c >> 16)
        struct.pack_into("<H", dent, 26, dir_c & 0xFFFF)
        fs._add_dir_entries(p_clus, [bytes(dent)])
    else:
        dir_c = (struct.unpack_from("<H", found[2], 20)[0] << 16) | struct.unpack_from("<H", found[2], 26)[0]
    first_c = fs.write_chain(payload)
    stem, _, ext = filename.partition(".")
    fent = bytearray(32)
    fent[0:11] = (stem.upper().ljust(8) + ext.upper().ljust(3)).encode("ascii")
    fent[11] = 0x20
    struct.pack_into("<H", fent, 20, first_c >> 16)
    struct.pack_into("<H", fent, 26, first_c & 0xFFFF)
    struct.pack_into("<I", fent, 28, len(payload))
    fs._add_dir_entries(dir_c, [bytes(fent)])
    fs.path.write_bytes(fs.data)


def main(out=OUT, *, capture=None):
    blob = (out / "WL.PAT").read_bytes()
    info = json.loads((out / "static.json").read_text())
    assert sha256(blob).hexdigest() == info["sha256"]

    work = Path(tempfile.mkdtemp(prefix=out.name+"-", dir=ROOT.parent / "zfc-qemu/.local"))
    disk = work / "boot.img"
    ui._create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fs = ui.Fat32Disk(disk)
    if hasattr(capture, "prepare"):
        capture.prepare(fs)
    else:
        fs.mkdir_and_write("ZFC", "LUTCFG.BIN", ui.pack_lut_cfg(0, 0))
    np3_blob = pack_direct_isp_yf4(
        "FilmNP3",
        cmat_q10=(1152, 0, 0, 0, 1024, 0, 0, 0, 896),
        y2c_q10=(1280, 1280, 1280, 1280, 1280),
    )
    _write_nested(fs, "ZFC", "NP3", "B01.YF4", np3_blob)

    s = ui.display_session.Session(
        work.name + "/fx",
        firmware_image=ui.RESIDENT,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={
            "Z30_PATCHED_EG_SHA256": ui.RESIDENT_SHA,
            "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1",
        },
    )
    frames = []

    def frame(name):
        p = Path(s.frame(name))
        frames.append(str(p))
        return p

    def key(event):
        ui.press_key(s, event, wait=0.6)

    def read(addr, n=4):
        return int.from_bytes(s.remote.memory(addr, n), "little")

    try:
        s.run_to(ui.INIT_SLEEP_PC, seconds=90)
        cell, base = ui.wait_for_autonomous_load(s, ui.ZfcLoaderConfig(), label=out.name, max_polls=80)
        assert cell == 1
        menu = base + info["offsets"]["menu_box"]
        fx_state = base + info["fx"]["fx_state"]
        np3_box = base + info["fx"]["np3_box"]
        assert read(menu) == 1
        assert read(fx_state + 48) != 0, "grain_data null"
        assert read(fx_state + 52) != 0, "stamp_table null"
        assert read(fx_state + 56) != 0, "soft_scratch POOL_ALLOC failed"
        assert read(np3_box + 0) == 1, "np3 not scanned"
        assert read(np3_box + 4) == 1, f"expected 1 NP3 preset, got {read(np3_box + 4)}"

        s.input(ui.PROP_SET_FN, [ui.PROP_LANGUAGE_ID, 26])
        s.input(ui.UI_LANG_SYNC_FN, [])
        s.input(ui.CLEAR_BLOCKER_FN, [])
        s.run_for(1)
        s.input(ui.START_APP_FN, [ui.APPMENU_OBJ, 1])
        s.run_for(2)
        key(ui.KEY_LEFT)
        for _ in range(10):
            if read(0xC1836624 + 22, 2) + read(0xC1836624 + 24, 2) == 7:
                break
            key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        p_root = frame("root")
        _check_no_missing_glyphs_strict(p_root)

        # Row 1: Photo LUT (5 rows in M16)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        p_lut = frame("lut")
        _check_no_missing_glyphs_strict(p_lut)
        if hasattr(capture, "check_recipe"):
            capture.check_recipe(s, base, info, read, key)
        # Row 1 on Photo LUT: Strength -> 75% (1)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        assert read(fx_state + 8) == 1
        # Row 3 on Photo LUT: Cloud NP3 picker (page 965)
        key(ui.KEY_DOWN)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        p_np3 = frame("np3")
        _check_no_missing_glyphs_strict(p_np3)
        np3_page = menu + 1280
        print(
            f"[NP3 open] cur={read(np3_page+22,2)} top={read(np3_page+24,2)} "
            f"cnt={read(menu+1352)} s0={read(menu+1356)} s1={read(menu+1360)} "
            f"meta0_rows={read(read(menu+1324)+20):#x} meta1_rows={read(read(menu+1328)+20):#x} "
            f"geom_vis={read(read(menu+1348))} slot={read(np3_box+8)} gen={read(np3_box+16)}",
            flush=True,
        )
        # Select B01 (row 1)
        key(ui.KEY_DOWN)
        print(
            f"[NP3 down] cur={read(np3_page+22,2)} top={read(np3_page+24,2)}",
            flush=True,
        )
        key(ui.KEY_RIGHT)
        print(
            f"[NP3 select] slot={read(np3_box+8)} gen={read(np3_box+16)} "
            f"fx_np3={read(fx_state+40)} pc={s.input(0x1045D964, [0x0526])['registers']['r0']}",
            flush=True,
        )
        assert read(np3_box + 8) == 1, f"expected np3_box->slot==1, got {read(np3_box + 8)}"
        assert read(fx_state + 40) == 1, f"expected fx_state->np3_slot==1, got {read(fx_state + 40)}"
        pc_after = int(s.input(0x1045D964, [0x0526])["registers"]["r0"], 16)
        assert pc_after == 1, f"expected Picture Control locked to Standard(1), got {pc_after}"

        # Return to Root -> Row 4: Photo FX (page 964, 7 rows)
        key(ui.KEY_LEFT)
        key(ui.KEY_DOWN)
        key(ui.KEY_DOWN)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        p_fx0 = frame("fx0")
        _check_no_missing_glyphs_strict(p_fx0)
        # Cycle all 7 rows:
        key(ui.KEY_RIGHT)  # row 0: soft_style = 1 (White Mist)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 1: soft_level = 2 (Strong)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 2: grain_style = 1 (FUJI400)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 3: grain_strength = 4
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 4: grain_nef = 1 (ON)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 5: stamp_mode = 1 ('YY MM DD)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 6: stamp_style = 1 (Red)
        p_fx1 = frame("fx1")
        _check_no_missing_glyphs_strict(p_fx1)
        assert read(fx_state + 12) == 1
        assert read(fx_state + 16) == 2
        assert read(fx_state + 20) == 1
        assert read(fx_state + 24) == 4
        assert read(fx_state + 28) == 1
        assert read(fx_state + 32) == 1
        assert read(fx_state + 36) == 1

        if capture:
            capture.exercise(s, info, base, read, key, frame)
        # Back to Root -> Status page
        key(ui.KEY_LEFT)
        for _ in range(4):
            key(ui.KEY_UP)
        key(ui.KEY_RIGHT)
        p_status = frame("status")
        _check_no_missing_glyphs_strict(p_status)
    finally:
        s.close()

    fs = ui.Fat32Disk(disk)
    assert fs.read_file("ZFC", "WL.LOG").startswith(b"S=01\r\n")
    cfg_raw = fs.read_file("ZFC", "FXCFG.BIN")
    assert len(cfg_raw) == 64
    w = struct.unpack("<16I", cfg_raw)
    assert w[0] == 0x31435846 and w[1] == 1 and w[15] == _fx_cfg_sum(w)
    assert w[2:11] == (1, 1, 2, 1, 4, 1, 1, 1, 1), f"Unexpected FXCFG words: {w[2:11]}"

    dev = (s.out / "devices.log").read_text(errors="replace")
    unmodeled = dev.count("Z30_LAB_UNMODELED")
    copy_rej = dev.count("Z30_COPY_REJECT")
    assert unmodeled == 0 and copy_rej == 0, f"unmodeled={unmodeled} copy_reject={copy_rej}"

    summary = {
        "passed": True,
        "bytes": len(blob),
        "sha256": info["sha256"],
        "fxcfg_words": list(w[2:11]),
        "frames": frames,
        "unmodeled": unmodeled,
        "copy_reject": copy_rej,
        "scenarios": [
            {"name": "cold_boot_np3_scan_and_alloc", "passed": True},
            {"name": "zh_menu_glyphs_and_fxcfg_persist", "passed": True},
        ],
    }
    if capture:
        summary.update(capture.verify(fs))
        summary["scenarios"].extend([
            {"name": "capture_menu_and_movie_records", "passed": True},
            {"name": "capture_cold_restore", "passed": summary["cold_restore"]},
        ])
    if summary.get("fn_strip_tested"):
        summary["scenarios"].extend([
            {"name": "menu_assignment_missing_and_corrupt_tables", "passed": True},
            {"name": "injected_state9_dials_cancel_hold_and_submit", "passed": True},
            {"name": "fn_restore_with_simulated_property_and_stock_override", "passed": True},
        ])
    (out / "qemu.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
