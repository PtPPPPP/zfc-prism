"""Layer 3 QEMU cold-boot regression for G1 (recording-lifecycle 6-axis ICM-42605 Gyroflow card)."""
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch

from build_gyro_rec import OUT, build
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
from zfc_prism.loader.gyro_rec import RECORD_BYTES
from zfc_prism.wlcp import LINK_BASE

ROOT = Path(__file__).resolve().parents[1]

SAMPLE_TRACE6 = [
    (0, 0, 8192, 0, 0, 0),
    (0, 0, 8192, 0, 0, 0),
    (0, 0, 8192, 0, 0, 0),
    (0, 0, 8192, 0, 0, 0),
    (-120, 2048, 8000, 1024, 0, 0),
    (2048, -150, 7950, 0, -2048, 0),
    (0, 0, 8192, 0, 0, 3072),
    (512, -512, 8100, -500, 750, -1000),
    (0, 0, 8192, 128, -256, 512),
    (0, 0, 8192, -128, 256, -512),
    (100, 200, 8180, 320, 640, 960),
    (0, 0, 8192, 0, 0, 0),
]


def run_scenario(out: Path, blob: bytes, plan, trace_file: Path, label: str, lang_spec, *, record: bool):
    lang, lang_id = lang_spec
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)

    cfg = ZfcLoaderConfig()
    s = display_session.Session(
        f"{out.name}/{label}",
        firmware_image=RESIDENT,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={
            "Z30_PATCHED_EG_SHA256": RESIDENT_SHA,
            "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1",
        },
    )
    try:
        s.run_to(INIT_SLEEP_PC, seconds=90)
        cell, base = wait_for_autonomous_load(s, cfg, label=label, max_polls=80)
        assert cell == 1
        m = {
            k: (v + base - LINK_BASE if isinstance(v, int) and v >= LINK_BASE else v)
            for k, v in plan.features["gyro_rec"].items()
        }
        mem = s.remote.memory

        def word(a):
            return int.from_bytes(mem(a, 4), "little")

        stamps = []
        if record:
            res_start = s.input(m["gyro_rec_start"], [m["arena"]], observe=[cfg.fd_write])
            assert int(res_start["registers"]["r0"], 16) == 1
            assert not res_start["observations"]

            for _ in SAMPLE_TRACE6:
                res_s = s.input(m["gyro_rec_sample"], [m["arena"], 0, 1024, 1000], observe=[cfg.fd_write])
                assert int(res_s["registers"]["r0"], 16) == 1
                assert not res_s["observations"]

            res_stop = s.input(m["gyro_rec_stop"], [m["arena"]], observe=[cfg.fd_write])
            assert int(res_stop["registers"]["r0"], 16) == len(SAMPLE_TRACE6)
            assert not res_stop["observations"]
            assert word(m["arena"] + 20) == len(SAMPLE_TRACE6)  # sample_count
            assert word(m["arena"] + 24) == 0  # flushed_count still 0 prior to Version Page

        # Navigate Firmware Version page in UI -> triggers gyro_rec_export via 0x104D030C
        trace = []

        def ui_capture(remote, r):
            pc = int(r["r15"], 16)
            args = [int(r[f"r{k}"], 16) for k in range(3)]
            if pc == cfg.fd_write and args[1] in (m["ring"], m["text"]):
                trace.append(["write", *args[1:]])
            if pc == m["gyro_rec_export"]:
                trace.append(["export", args[0]])
            return {}

        diag = dict(observe=[m["gyro_rec_export"], cfg.fd_write], capture=ui_capture)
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

        er = word(cfg.page0_record + 32)
        expected_er = 0x4731100C if record else 0x47310000
        assert er == expected_er, f"{er:#x} != {expected_er:#x}"

        png = s.frame(f"g1-{label}")
        s.input(MENU_KEY_FN, [KEY_LEFT])
        s.run_for(1)
        assert s.frame(f"g1-{label}-leave").read_bytes() != png.read_bytes()
    finally:
        s.close()

    fs = Fat32Disk(disk)
    assert fs.read_file("ZFC", "WL.PAT") == blob
    wl_log = fs.read_file("ZFC", "WL.LOG")
    ts6 = fs.read_file("ZFC", "GYRO.TS6")
    inf = fs.read_file("ZFC", "GYRO.INF")

    jsonl_samples = 0
    ts6_sha = None
    if not record:
        assert wl_log == b"S=01\r\n"
        assert ts6 is None and inf is None
    else:
        assert ts6 is not None and len(ts6) == len(SAMPLE_TRACE6) * RECORD_BYTES
        assert inf == b"G1 V1 N=0000000C D=00000000 C=00000000 E=00000000\r\n"
        assert wl_log == b"S=01\r\nG1 N=0000000C D=00000000 C=00000000 E=00000000\r\n"
        stamps = [struct.unpack_from("<Q", ts6, i * RECORD_BYTES)[0] for i in range(len(SAMPLE_TRACE6))]
        assert stamps[0] > 0 and all(a < b for a, b in zip(stamps, stamps[1:])), stamps
        axes = [struct.unpack_from(">6h", ts6, i * RECORD_BYTES + 8) for i in range(len(SAMPLE_TRACE6))]
        assert axes == SAMPLE_TRACE6, axes
        ts6_sha = sha256(ts6).hexdigest()

        ts6_out = out / f"{label}.TS6"
        jsonl_out = out / f"{label}.jsonl"
        ts6_out.write_bytes(ts6)
        subprocess.run(
            [sys.executable, str(ROOT / "tools/gyro_to_jsonl.py"), str(ts6_out), str(jsonl_out),
             "--frame-rate", "30", "--frames", "4"],
            check=True,
        )
        rows = [json.loads(line) for line in jsonl_out.read_text().splitlines()]
        assert len(rows) == 4
        jsonl_samples = sum(len(row["frame"]["imu"]) for row in rows)
        assert jsonl_samples == len(SAMPLE_TRACE6)

    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    return dict(
        label=label,
        lang=lang,
        er=hex(er),
        record=record,
        timestamps_us=stamps,
        ts6_bytes=len(ts6) if ts6 is not None else 0,
        ts6_sha256=ts6_sha,
        jsonl_samples=jsonl_samples,
        copy_reject=0,
        unmodeled=0,
    )


def main():
    blob, plan, _, build_info = build()
    out = Path(tempfile.mkdtemp(prefix="g1-qemu-", dir=QEMU / ".local"))
    trace_file = out / "trace6.bin"
    trace_file.write_bytes(b"".join(struct.pack(">6h", *row) for row in SAMPLE_TRACE6))

    with patch.dict(os.environ, ZFC_ICM42605_TRACE6=str(trace_file), ZFC_ICM42605_BUS="1"):
        os.environ.pop("ZFC_ICM42605_TRACE", None)
        r_idle = run_scenario(out, blob, plan, trace_file, "idle", LANGUAGES[0], record=False)
        r_rec = run_scenario(out, blob, plan, trace_file, "recording-lifecycle", LANGUAGES[1], record=True)
    summary = dict(
        input="synthetic six-axis counts via ZFC_ICM42605_TRACE6 (bus 1, 0x2C019000)",
        timebase="QEMU CNTPCT / 48 (us via 0x101D6708)",
        wlcp_bytes=len(blob),
        wlcp_sha256=build_info["sha256"],
        resident_sha256=RESIDENT_SHA,
        scenarios=[r_idle, r_rec],
    )
    (OUT / "qemu.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
