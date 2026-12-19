"""Layer 3 QEMU cold-boot regression for M9 (multi-shot + SD LUT65.BIN + Firmware Version export)."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import tempfile
import types

from build_m9 import OUT, ROOT, build
from nv65_table import pack_cube, cube17, pack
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


def make_test_cube(path: Path) -> bytes:
    n = 33
    lines = ["TITLE \"QEMU Warm 33\"", f"LUT_3D_SIZE {n}", ""]
    for b in range(n):
        bf = b / (n - 1)
        for g in range(n):
            gf = g / (n - 1)
            for r in range(n):
                rf = r / (n - 1)
                ro = min(1.0, max(0.0, 0.90 * rf + 0.10 * gf + 0.05))
                go = min(1.0, max(0.0, 0.94 * gf + 0.04 * (1.0 - bf)))
                bo = min(1.0, max(0.0, 0.85 * bf + 0.08 * gf))
                lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    path.write_text("\n".join(lines) + "\n")
    return pack_cube(path)


def run_scenario(out: Path, blob: bytes, plan, label: str, lang_spec, lut_bytes: bytes | None):
    long_trace()
    lang, lang_id = lang_spec
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    if lut_bytes is not None:
        Fat32Disk(disk).mkdir_and_write("ZFC", "LUT65.BIN", lut_bytes)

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
        m = {k: v + base - LINK_BASE for k, v in plan.features["m9"].items()}
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        def put(a, b):
            assert s.remote.command(f"M{a:x},{len(b):x}:" + b.hex()) == "OK"

        if lut_bytes is not None:
            assert mem(m["lut"], LUT65_BYTES) == lut_bytes

        raw = int(s.input(cfg.pool_alloc, [1024, 0])["registers"]["r0"], 16)
        assert raw
        desc, ctx, table = raw + 128, raw + 400, raw + 600
        pool = 0xC1DA4960
        src_pool = pool + 0x2F70
        orig = mem(0xC1809064, 32)
        assert word(pool + 28) == 3 and word(src_pool + 28) == 3

        src1 = int(s.input(0x10126776, [src_pool, 0])["registers"]["r0"], 16)
        src2 = int(s.input(0x10126776, [src_pool, 0])["registers"]["r0"], 16)
        y1 = word(src1)
        y2 = word(src2)
        assert (y1, y2) == (0xF6BAE800, 0xF931A800)
        put(y1, bytes((i * 17) & 255 for i in range(S * 8)))
        put(y1 + GAP, bytes((128 + ((i * 11) & 63)) for i in range(S * 8)))
        put(y2, bytes((32 + (i * 23)) & 255 for i in range(S * 8)))
        put(y2 + GAP, bytes((96 + ((i * 7) & 63)) for i in range(S * 8)))
        ml = "ml_state" in m
        w_main,h_main,stride = (5568,3712,5568) if ml and label not in ("identity", "m-cube") else (W,H,S)
        adaptive = "nv65_cached_pairs" in m
        if adaptive:
            # Seed the actual survey locations, including different palettes on back-to-back shots.
            for src, chroma in ((y1, bytes([128, 128])), (y2, bytes([110, 116]))):
                step = h_main // 16 if ml else 96
                for row in range(step//2, h_main, step):
                    put(src + GAP + row * stride, chroma * (w_main // 2))
                put(src, bytes(range(64, 192)))
                put(src + GAP, chroma * 64)
        put(0xC1809064, words(0, ctx, table) + bytes(20))
        put(table, words(0, 0, 0x10054DB3))

        clock = 2**32 - 10000
        if lut_bytes is not None:
            shots = [(w_main, h_main, stride, GAP, y1, 1), (640, 424, 640, 271360, 0xCEA00000, 1), (w_main, h_main, stride, GAP, y2, 3)]
        else:
            shots = [(w_main, h_main, stride, GAP, y1, 1)]

        shot_results = []
        def pool_call(fn, *args):
            return int(s.input(fn, list(args))["registers"]["r0"], 16)
        for w, h, pitch, gap, src, evt_flags in shots:
            pressure = ml and src == y2
            if pressure:
                spare_before = pool_call(0x100cc318, 16, 0x276c000)
                held = [pool_call(0x10126776, pool, 0) for _ in range(2)]
                assert all(held) and word(pool+28) == 1
            buf = struct.pack("<BxHH6x4I", 1, w, h, pitch, pitch, src, src + gap)
            put(desc, buf + bytes(224 - len(buf)))
            put(raw, bytes(12) + words(0x1021640B, 0x42181801, desc, 0))
            bound = []
            pri_calls = []

            def capture(remote, r):
                nonlocal clock
                pc = int(r["r15"], 16)
                a, b, c, d = (int(r[f"r{k}"], 16) for k in range(4))
                if pc == 0x10035E48:
                    pri_calls.append((a, b))
                    return {}
                if pc == m["lb2_stamp"]:
                    tag = int(r["r4"], 16)
                    clock += {8: 75, 9: 580, 10: 3000, 11: 570, 12: 10}.get(tag, 4)
                    put(int(r["r13"], 16), struct.pack("<Q", clock))
                    return {}
                rc = 1
                if pc == 0x1019F274:
                    bound.append(list(struct.unpack("<II", mem(b + 112, 8))))
                    assert word(b + 120) == word(b + 124) == pitch
                if pc == 0x1011AB98:
                    assert b == 5 and d == 1000
                    put(c, words(evt_flags))
                    put(desc + 64, b"\x00")
                    put(desc + 72, words(3_200_000))
                    clock += 29358
                regs = bytearray.fromhex(remote.command("g"))
                struct.pack_into("<I", regs, 0, rc)
                struct.pack_into("<I", regs, 60, 0x10054DB4)
                assert remote.command("G" + regs.hex()) == "OK"
                return {}

            s.input(m["m9_start"], [m["arena"], raw], observe=[m["lb2_stamp"]], capture=capture)
            res = s.input(
                0x10216314,
                [raw],
                seconds=200,
                observe=[
                    m["lb2_stamp"],
                    *([0x10035E48] if ml else []),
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
                capture=capture,
            )
            assert not res["observation_limit_reached"]
            if pressure:
                assert word(pool+28) == 1
                assert pool_call(0x100cc318,16,0x276c000) == spare_before
                for handle in reversed(held):
                    pool_call(0x10126782, pool, handle)
            assert word(pool + 28) == 3
            if lut_bytes is not None and w == w_main:
                assert len(bound)==1 and bound[0][1]==bound[0][0]+GAP, bound
                if pressure:
                    assert 0xd4e00000 <= bound[0][0] <= 0xe55e8000 - 2*GAP
                else:
                    assert bound[0][0] in (0xEF56A800, 0xF1CD6800, 0xF4442800)
                same = mem(bound[0][0], 128) == mem(src, 128)
                assert same == (label in ("identity","l-identity"))
                if adaptive:
                    key = 0x8080 if src == y1 else 0x746e
                    idx = m["lut"] + 0x110000
                    assert int.from_bytes(mem(idx + key * 2, 2), "little") == 1216
                    if src == y2:
                        assert mem(idx + 0x8080 * 2, 2) == bytes(2)
                    if same:
                        assert mem(bound[0][1], 128) == mem(src + GAP, 128)
            else:
                assert bound == [[src, src + gap]], bound
            if ml:
                if lut_bytes is not None and w == w_main:
                    assert pri_calls == [(0, 40), (0, 0)], pri_calls
                    assert word(m["ml_state"] + 140) == 40
                    assert word(m["ml_state"] + 16) == 40
                else:
                    assert pri_calls == [], pri_calls
            shot_results.append(dict(w=w, h=h, bound=bound[0], evt_flags=evt_flags, pri_calls=pri_calls))

        put(0xC1809064, orig)
        s.input(0x10126782, [src_pool, src2])
        s.input(0x10126782, [src_pool, src1])
        s.input(cfg.pool_free, [raw])
        assert word(pool + 28) == 3 and word(src_pool + 28) == 3

        trace = []

        def ui_capture(remote, r):
            pc = int(r["r15"], 16)
            args = [int(r[f"r{k}"], 16) for k in range(3)]
            if pc == 0x1002C1E4 and args[0] in (m["wire"], m["text"]):
                trace.append(["clean", *args[:2]])
            if pc == cfg.fd_write and args[1] in (m["wire"], m["text"]):
                trace.append(["write", *args[1:]])
            return {}

        diag = dict(observe=[0x1002C1E4, cfg.fd_write], capture=ui_capture)
        s.input(PROP_SET_FN, [PROP_LANGUAGE_ID, lang_id])
        assert int(s.input(PROP_GET_FN, [PROP_LANGUAGE_ID])["registers"]["r0"], 16) == lang_id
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
        png = s.frame(f"m9-{label}")
        er = int.from_bytes(mem(cfg.page0_record + 32, 4), "little")
        expected_er = 0x4D391002 if lut_bytes is not None else 0x4D392000
        assert er == expected_er, f"{er:#x} != {expected_er:#x}"
        expected_wire = mem(m["wire"], WIRE_SIZE)
        assert int.from_bytes(mem(cfg.cell_addr, 4), "little") == 1
        s.input(MENU_KEY_FN, [KEY_LEFT])
        s.run_for(1)
        assert s.frame(f"m9-{label}-leave").read_bytes() != png.read_bytes()
    finally:
        s.close()

    fs = Fat32Disk(disk)
    m9_bin = fs.read_file("ZFC", "M9.BIN")
    wl_log = fs.read_file("ZFC", "WL.LOG")
    assert m9_bin == expected_wire
    assert fs.read_file("ZFC", "WL.PAT") == blob
    parsed = read_m9.parse_bin(m9_bin, table=lut_bytes)
    log_info = read_m9.verify_log_line(wl_log, parsed)
    if lut_bytes is not None:
        assert parsed["header"]["lut_status"] == 1
        assert parsed["header"]["published_m"] == 2
        assert parsed["lut_check"]["table_hash_match"] is True
        assert parsed["lut_check"]["sample_mismatches"] == 0
        if ml:
            detail = [sh["ml"] for sh in parsed["shots"]]
            assert [d["pool"] for d in detail] == [8,16], detail
            assert all(d["height"] == h_main and d["width"] == w_main for d in detail)
            assert all(d["helper_rows"] > 0 and d["caller_rows"] > 0 for d in detail), detail
            print(label, detail, flush=True)
    else:
        assert parsed["header"]["lut_status"] == 2
        assert parsed["header"]["published_m"] == 0
        assert parsed["header"]["skipped_no_lut"] == 1

    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    return dict(
        label=label,
        lang=lang,
        er=hex(er),
        screen_sha256=sha256(png.read_bytes()).hexdigest(),
        shots=shot_results,
        records=parsed["shots"],
        header=parsed["header"],
        lut_check=parsed["lut_check"],
        wl_log=log_info["line"],
        m9_bin_sha256=sha256(m9_bin).hexdigest(),
        copy_reject=0,
        unmodeled=0,
    )


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adaptive", action="store_true")
    parser.add_argument("--m10", action="store_true")
    args = parser.parse_args()
    folder = OUT.with_name("m10") if args.m10 else OUT.with_name("m9-adaptive") if args.adaptive else OUT
    blob, plan, _ = build(folder, adaptive=args.adaptive, ml=args.m10)
    out = Path(tempfile.mkdtemp(prefix="m9-qemu-", dir=QEMU / ".local"))
    lut_bytes = make_test_cube(out / "test_warm33.cube")
    r_missing = run_scenario(out, blob, plan, "no-lut", LANGUAGES[0], None)
    r_multi = run_scenario(out, blob, plan, "multi-cube", LANGUAGES[1], lut_bytes)
    summary = dict(wlcp_sha256=sha256(blob).hexdigest(), scenarios=[r_missing, r_multi])
    if args.adaptive or args.m10:
        ident = pack(cube17("identity"))
        summary["scenarios"].append(run_scenario(out, blob, plan, "identity", LANGUAGES[2], ident))
        assert len({r["screen_sha256"] for r in summary["scenarios"]}) == 3
        if args.m10:
            summary["scenarios"].append(run_scenario(out, blob, plan, "m-cube", LANGUAGES[0], lut_bytes))
            summary["scenarios"].append(run_scenario(out, blob, plan, "l-identity", LANGUAGES[2], ident))
    (folder / "qemu.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    if args.m10:
        (folder / "qemu-complete.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        readback = []
        table_map = {
            "no-lut": None,
            "multi-cube": lut_bytes,
            "identity": ident,
            "m-cube": lut_bytes,
            "l-identity": ident,
        }
        for sc in summary["scenarios"]:
            label = sc["label"]
            img = out / f"{label}.img"
            fs = Fat32Disk(img)
            wl_log = fs.read_file("ZFC", "WL.LOG")
            m9_bin = fs.read_file("ZFC", "M9.BIN")
            tbl = table_map[label]
            rep = read_m9.parse_bin(m9_bin, table=tbl)
            read_m9.verify_log_line(wl_log, rep)
            readback.append(
                dict(
                    scenario=label,
                    input_sha256=sha256(fs.read_file("ZFC", "WL.PAT")).hexdigest(),
                    table_sha256=sha256(fs.read_file("ZFC", "LUT65.BIN")).hexdigest() if tbl is not None else None,
                    wl_log_bytes=len(wl_log),
                    status=wl_log[:6].decode("ascii"),
                    source=f"../{img.relative_to(ROOT.parent)}",
                    report=rep,
                )
            )
        (folder / "readback.json").write_text(json.dumps(readback, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
