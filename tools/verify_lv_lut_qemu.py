"""Layer 3 QEMU cold-boot regression for LV1 (Liveview LVIIP/LVMIPU LUT redirector & ref dumper)."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import tempfile

from build_lv_lut import OUT, build
import fit_liveview_lut as fl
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
from zfc_prism.loader.lv_lut import LVREF_BYTES, LV_SITE
from zfc_prism.wlcp import LINK_BASE


def make_warm_cube(path: Path) -> Path:
    n = 33
    lines = ["TITLE \"QEMU LV Warm 33\"", f"LUT_3D_SIZE {n}", ""]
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


def run_scenario(out: Path, blob: bytes, plan, label: str, lang_spec, lvlut_bytes: bytes | None):
    lang, lang_id = lang_spec
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    if lvlut_bytes is not None:
        Fat32Disk(disk).mkdir_and_write("ZFC", "LVLUT.BIN", lvlut_bytes)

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
        m = {k: v + base - LINK_BASE for k, v in plan.features["lv_lut"].items()}
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        def put(a, b):
            assert s.remote.command(f"M{a:x},{len(b):x}:" + b.hex()) == "OK"

        # Allocate guest scratch area and invoke stock LV_SITE -> 0x100AADD6 -> lv_hook!
        raw = int(s.input(cfg.pool_alloc, [0x10000, 0])["registers"]["r0"], 16)
        assert raw
        hl_params = raw
        lut_payload = raw + 0x1000
        aux_buf = raw + 0x9000
        mipu_desc = raw + 0xD000
        staging_buf = raw + 0xD400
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

        # Execute real stock 0x100AA6E8 up through patched 0x100AA71A -> 0x100AADD6 -> lv_hook -> 0x100C9C8E,
        # observing mipu_desc at 0x100C9C8E before any unmodeled 0x2038xxxx MMIO write.
        lv_struct = 0xC236C298
        saved_flag4 = word(lv_struct + 4)
        saved_flag100 = word(lv_struct + 0x100)
        put(lv_struct + 4, struct.pack("<I", 1))
        put(lv_struct + 0x100, struct.pack("<I", 0))
        captured_desc = []

        def lv_capture(remote, r):
            pc = int(r["r15"], 16)
            if pc == 0x100C9C8E:
                desc = int(r["r0"], 16)
                g_ptrs = word(desc + 0x5C)
                t_ptrs = word(desc + 0x78)
                h_ptr = word(desc + 0xA8)
                captured_desc.append(
                    dict(
                        gamma0=word(g_ptrs),
                        tone0=word(t_ptrs),
                        hue0=word(h_ptr),
                    )
                )
                regs = bytearray.fromhex(remote.command("g"))
                struct.pack_into("<I", regs, 0, 0)
                struct.pack_into("<I", regs, 60, int(r["r14"], 16))
                assert remote.command("G" + regs.hex()) == "OK"
            return {}

        s.input(0x100AA6E8, [0, hl_params], observe=[0x100C9C8E], capture=lv_capture)
        put(lv_struct + 4, struct.pack("<I", saved_flag4))
        put(lv_struct + 0x100, struct.pack("<I", saved_flag100))
        s.input(cfg.pool_free, [raw])

        assert len(captured_desc) == 1, captured_desc
        if lvlut_bytes is not None:
            assert captured_desc[0]["gamma0"] == m["lut"] + 64
            assert captured_desc[0]["tone0"] == m["lut"] + 2536
            assert captured_desc[0]["hue0"] == m["lut"] + 4600
        else:
            assert captured_desc[0]["gamma0"] == lut_payload + 0x0798
            assert captured_desc[0]["tone0"] == lut_payload + 0x195C
            assert captured_desc[0]["hue0"] == lut_payload + 0x2F70

        # Navigate Firmware Version page in UI -> triggers lv_export (ER + LVREF.BIN + WL.LOG)
        trace = []

        def ui_capture(remote, r):
            pc = int(r["r15"], 16)
            args = [int(r[f"r{k}"], 16) for k in range(3)]
            if pc == 0x1002C1E4 and args[0] in (m["ref_wire"], m["text"]):
                trace.append(["clean", *args[:2]])
            if pc == cfg.fd_write and args[1] in (m["ref_wire"], m["text"]):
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

        er = int.from_bytes(mem(cfg.page0_record + 32, 4), "little")
        expected_er = 0x4C561001 if lvlut_bytes is not None else 0x4C562000
        assert er == expected_er, f"{er:#x} != {expected_er:#x}"
        expected_ref = mem(m["ref_wire"], LVREF_BYTES)
        png = s.frame(f"lv1-{label}")
        s.input(MENU_KEY_FN, [KEY_LEFT])
        s.run_for(1)
        assert s.frame(f"lv1-{label}-leave").read_bytes() != png.read_bytes()
    finally:
        s.close()

    fs = Fat32Disk(disk)
    ref_bin = fs.read_file("ZFC", "LVREF.BIN")
    wl_log = fs.read_file("ZFC", "WL.LOG")
    assert ref_bin == expected_ref
    assert fs.read_file("ZFC", "WL.PAT") == blob
    assert wl_log.startswith(b"S=01\r\nLV1 ")
    ref_info = fl.inspect_ref(ref_bin)
    assert ref_info["header"]["ref_captured"] == 7
    assert ref_bin[64 : 64 + 412] == bytes((i * 19 + 5) & 0xFF for i in range(412))
    assert ref_bin[476 : 476 + 516] == bytes((i * 41 + 17) & 0xFF for i in range(516))
    assert ref_bin[992 : 992 + 36] == bytes((i * 73 + 29) & 0xFF for i in range(36))

    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    return dict(
        label=label,
        lang=lang,
        er=hex(er),
        captured_desc=captured_desc[0],
        ref_header=ref_info["header"],
        lvref_sha256=sha256(ref_bin).hexdigest(),
        copy_reject=0,
        unmodeled=0,
    )


def main():
    blob, plan, _ = build()
    out = Path(tempfile.mkdtemp(prefix="lv1-qemu-", dir=QEMU / ".local"))
    lvlut_bytes, fit_metrics = fl.fit_cube_to_lvlut(make_warm_cube(out / "warm33.cube"))
    r_missing = run_scenario(out, blob, plan, "no-lvlut", LANGUAGES[0], None)
    r_active = run_scenario(out, blob, plan, "with-lvlut", LANGUAGES[1], lvlut_bytes)
    summary = dict(
        wlcp_sha256=sha256(blob).hexdigest(),
        lv_site=hex(LV_SITE),
        fit_metrics=fit_metrics,
        scenarios=[r_missing, r_active],
    )
    (OUT / "qemu.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
