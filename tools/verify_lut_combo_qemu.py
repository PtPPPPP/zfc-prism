"""Layer 3 QEMU cold-boot regression for unified M9 + LV1 combo card module."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import tempfile
import types

from build_lut_combo import OUT, build
import fit_liveview_lut as fl
import nv65_table
import read_m9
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
    LANGUAGES,
    MENU_KEY_FN,
    NAV_SEQUENCE,
    PROP_GET_FN,
    PROP_LANGUAGE_ID,
    PROP_SET_FN,
    START_APP_FN,
    UI_LANG_SYNC_FN,
)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.lv_lut import LVREF_BYTES
from zfc_prism.loader.m9 import LUT65_BYTES, WIRE_SIZE
from zfc_prism.wlcp import LINK_BASE

GAP = 20668416
W, H, S = 4176, 2784, 4224


def words(*args):
    return struct.pack(f"<{len(args)}I", *args)


def long_trace():
    fn = display_session.call
    code = fn.__code__
    if 256 in code.co_consts:
        code = code.replace(co_consts=tuple(5000 if v == 256 else v for v in code.co_consts))
        g = types.FunctionType(code, fn.__globals__, fn.__name__, fn.__defaults__)
        g.__kwdefaults__ = fn.__kwdefaults__
        display_session.call = g


def make_warm_cube(path: Path) -> Path:
    n = 33
    lines = ['TITLE "QEMU Combo Warm 33"', f"LUT_3D_SIZE {n}", ""]
    for b in range(n):
        bf = b / (n - 1)
        for g in range(n):
            gf = g / (n - 1)
            for r in range(n):
                rf = r / (n - 1)
                ro = min(1.0, max(0.0, 0.90 * rf + 0.08 * gf + 0.06))
                go = min(1.0, max(0.0, 0.95 * gf + 0.03 * (1.0 - bf)))
                bo = min(1.0, max(0.0, 0.84 * bf + 0.06 * gf))
                lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    path.write_text("\n".join(lines) + "\n")
    return path


def run_scenario(out: Path, blob: bytes, plan, label: str, lang_spec, lut65: bytes, lvlut: bytes | None):
    long_trace()
    lang, lang_id = lang_spec
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fd = Fat32Disk(disk)
    fd.mkdir_and_write("ZFC", "LUT65.BIN", lut65)
    if lvlut is not None:
        fd.mkdir_and_write("ZFC", "LVLUT.BIN", lvlut)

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
        combo = plan.features["lut_combo"]
        m9 = {k: v + base - LINK_BASE for k, v in combo["m9"].items()}
        lv = {k: v + base - LINK_BASE for k, v in combo["lv_lut"].items()}
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        def put(a, b):
            assert s.remote.command(f"M{a:x},{len(b):x}:" + b.hex()) == "OK"

        assert mem(m9["lut"], LUT65_BYTES) == lut65

        # 1) Exercise liveview LVIIP hook 0x100AA71A via real 0x100AA6E8
        lv_raw = int(s.input(cfg.pool_alloc, [0x10000, 0])["registers"]["r0"], 16)
        assert lv_raw
        hl_params = lv_raw
        lut_payload = lv_raw + 0x1000
        aux_buf = lv_raw + 0x9000
        put(hl_params, bytes(0xD400))
        stock_gamma = bytes((i * 19 + 5) & 0xFF for i in range(412))
        stock_tone = bytes((i * 41 + 17) & 0xFF for i in range(516))
        stock_hue = bytes((i * 73 + 29) & 0xFF for i in range(36))
        put(lut_payload + 0x0798, stock_gamma)
        put(lut_payload + 0x195C, stock_tone)
        put(lut_payload + 0x2F70, stock_hue)
        put(lut_payload + 0x39E9, b"\x01")
        put(lut_payload + 0x3A01, b"\x01")
        put(lut_payload + 0x39D9, b"\x01")
        put(hl_params + 0x360, struct.pack("<II", lut_payload, aux_buf))

        lv_struct = 0xC236C298
        saved_flag4 = word(lv_struct + 4)
        saved_flag100 = word(lv_struct + 0x100)
        put(lv_struct + 4, words(1))
        put(lv_struct + 0x100, words(0))
        lv_desc = []

        def lv_capture(remote, r):
            if int(r["r15"], 16) == 0x100C9C8E:
                desc = int(r["r0"], 16)
                g_ptrs, t_ptrs, h_ptr = word(desc + 0x5C), word(desc + 0x78), word(desc + 0xA8)
                lv_desc.append(dict(gamma0=word(g_ptrs), tone0=word(t_ptrs), hue0=word(h_ptr)))
                regs = bytearray.fromhex(remote.command("g"))
                struct.pack_into("<I", regs, 0, 0)
                struct.pack_into("<I", regs, 60, int(r["r14"], 16))
                assert remote.command("G" + regs.hex()) == "OK"
            return {}

        s.input(0x100AA6E8, [0, hl_params], observe=[0x100C9C8E], capture=lv_capture)
        put(lv_struct + 4, words(saved_flag4))
        put(lv_struct + 0x100, words(saved_flag100))
        s.input(cfg.pool_free, [lv_raw])
        assert len(lv_desc) == 1
        if lvlut is not None:
            assert lv_desc[0] == dict(gamma0=lv["lut"] + 64, tone0=lv["lut"] + 2536, hue0=lv["lut"] + 4600)
        else:
            assert lv_desc[0] == dict(gamma0=lut_payload + 0x0798, tone0=lut_payload + 0x195C, hue0=lut_payload + 0x2F70)

        # 2) Exercise 2 M still shots (evt=1 and evt=3) + 1 preview
        raw = int(s.input(cfg.pool_alloc, [1024, 0])["registers"]["r0"], 16)
        desc, ctx, table = raw + 128, raw + 400, raw + 600
        pool = 0xC1DA4960
        src_pool = pool + 0x2F70
        orig = mem(0xC1809064, 32)
        src1 = int(s.input(0x10126776, [src_pool, 0])["registers"]["r0"], 16)
        src2 = int(s.input(0x10126776, [src_pool, 0])["registers"]["r0"], 16)
        y1, y2 = word(src1), word(src2)
        assert (y1, y2) == (0xF6BAE800, 0xF931A800)
        put(y1, bytes((i * 17) & 255 for i in range(S * 8)))
        put(y1 + GAP, bytes((128 + ((i * 11) & 63)) for i in range(S * 8)))
        put(y2, bytes((32 + (i * 23)) & 255 for i in range(S * 8)))
        put(y2 + GAP, bytes((96 + ((i * 7) & 63)) for i in range(S * 8)))
        put(0xC1809064, words(0, ctx, table) + bytes(20))
        put(table, words(0, 0, 0x10054DB3))

        clock = 2**32 - 10000
        for w, h, pitch, gap, src, evt_flags in (
            (W, H, S, GAP, y1, 1),
            (640, 424, 640, 271360, 0xCEA00000, 1),
            (W, H, S, GAP, y2, 3),
        ):
            buf = struct.pack("<BxHH6x4I", 1, w, h, pitch, pitch, src, src + gap)
            put(desc, buf + bytes(224 - len(buf)))
            put(raw, bytes(12) + words(0x1021640B, 0x42181801, desc, 0))
            bound = []

            def m9_capture(remote, r):
                nonlocal clock
                pc = int(r["r15"], 16)
                a, b, c, d = (int(r[f"r{k}"], 16) for k in range(4))
                if pc == m9["lb2_stamp"]:
                    tag = int(r["r4"], 16)
                    clock += {8: 75, 9: 580, 10: 3000, 11: 570, 12: 10}.get(tag, 4)
                    put(int(r["r13"], 16), struct.pack("<Q", clock))
                    return {}
                rc = 1
                if pc == 0x1019F274:
                    bound.append(list(struct.unpack("<II", mem(b + 112, 8))))
                if pc == 0x1011AB98:
                    put(c, words(evt_flags))
                    put(desc + 64, b"\x00")
                    put(desc + 72, words(3_200_000))
                    clock += 29358
                regs = bytearray.fromhex(remote.command("g"))
                struct.pack_into("<I", regs, 0, rc)
                struct.pack_into("<I", regs, 60, 0x10054DB4)
                assert remote.command("G" + regs.hex()) == "OK"
                return {}

            s.input(m9["m9_start"], [m9["arena"], raw], observe=[m9["lb2_stamp"]], capture=m9_capture)
            res = s.input(
                0x10216314,
                [raw],
                seconds=200,
                observe=[
                    m9["lb2_stamp"],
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
                capture=m9_capture,
            )
            assert not res["observation_limit_reached"]
            if w == W:
                assert len(bound) == 1 and bound[0][0] in (0xEF56A800, 0xF1CD6800, 0xF4442800) and bound[0][1] == bound[0][0] + GAP
            else:
                assert bound == [[src, src + gap]]

        put(0xC1809064, orig)
        s.input(0x10126782, [src_pool, src2])
        s.input(0x10126782, [src_pool, src1])
        s.input(cfg.pool_free, [raw])
        assert word(pool + 28) == 3 and word(src_pool + 28) == 3

        # 3) Shared Firmware Version page in UI -> writes BOTH M9.BIN + LVREF.BIN + WL.LOG (M91)
        trace = []

        def ui_capture(remote, r):
            pc = int(r["r15"], 16)
            args = [int(r[f"r{k}"], 16) for k in range(3)]
            if pc == 0x1002C1E4 and args[0] in (m9["wire"], lv["ref_wire"]):
                trace.append(["clean", *args[:2]])
            if pc == cfg.fd_write and args[1] in (m9["wire"], lv["ref_wire"]):
                trace.append(["write", *args[1:]])
            return {}

        diag = dict(observe=[0x1002C1E4, cfg.fd_write], capture=ui_capture)
        s.input(PROP_SET_FN, [PROP_LANGUAGE_ID, lang_id])
        s.input(UI_LANG_SYNC_FN, [])
        s.input(CLEAR_BLOCKER_FN, [])
        s.run_for(1)
        s.input(START_APP_FN, [APPMENU_OBJ, 1])
        s.run_for(3)
        for name, event in NAV_SEQUENCE:
            s.input(MENU_KEY_FN, [event], **diag)
            if name != "open_fw_version":
                s.run_for(0.8)
        if not trace:
            s.run_to(0x104D0316, seconds=40, **diag)
        s.run_for(1)

        er = int.from_bytes(mem(cfg.page0_record + 32, 4), "little")
        expected_er = 0x434C1102 if lvlut is not None else 0x434C1202
        assert er == expected_er, f"{er:#x} != {expected_er:#x}"
        expected_wire = mem(m9["wire"], WIRE_SIZE)
        expected_ref = mem(lv["ref_wire"], LVREF_BYTES)
        png = s.frame(f"combo-{label}")
        s.input(MENU_KEY_FN, [KEY_LEFT])
        s.run_for(1)
        assert s.frame(f"combo-{label}-leave").read_bytes() != png.read_bytes()
    finally:
        s.close()

    fs = Fat32Disk(disk)
    m9_bin = fs.read_file("ZFC", "M9.BIN")
    ref_bin = fs.read_file("ZFC", "LVREF.BIN")
    wl_log = fs.read_file("ZFC", "WL.LOG")
    assert m9_bin == expected_wire and ref_bin == expected_ref
    assert fs.read_file("ZFC", "WL.PAT") == blob
    parsed = read_m9.parse_bin(m9_bin, table=lut65)
    log_info = read_m9.verify_log_line(wl_log, parsed)
    assert parsed["header"]["published_m"] == 2
    assert parsed["lut_check"]["table_hash_match"] is True
    assert parsed["lut_check"]["sample_mismatches"] == 0
    ref_info = fl.inspect_ref(ref_bin)
    assert ref_info["header"]["ref_captured"] == 7
    assert ref_bin[64 : 64 + 412] == bytes((i * 19 + 5) & 0xFF for i in range(412))

    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    return dict(
        label=label,
        lang=lang,
        er=hex(er),
        published_m=parsed["header"]["published_m"],
        sample_mismatches=parsed["lut_check"]["sample_mismatches"],
        lv_ref_captured=ref_info["header"]["ref_captured"],
        wl_log=log_info["line"],
        copy_reject=0,
        unmodeled=0,
    )


def main():
    blob, plan, _ = build()
    out = Path(tempfile.mkdtemp(prefix="combo-qemu-", dir=QEMU / ".local"))
    cube = make_warm_cube(out / "warm33.cube")
    lut65 = nv65_table.pack_cube(cube)
    lvlut, _ = fl.fit_cube_to_lvlut(cube)
    r1 = run_scenario(out, blob, plan, "photo-plus-lvref", LANGUAGES[0], lut65, None)
    r2 = run_scenario(out, blob, plan, "full-combo", LANGUAGES[2], lut65, lvlut)
    summary = dict(wlcp_sha256=sha256(blob).hexdigest(), scenarios=[r1, r2])
    (OUT / "qemu.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
