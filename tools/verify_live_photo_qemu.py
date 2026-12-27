# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""L3 QEMU cold-boot verification for standalone and full-combo Live Photo WL.PAT.

Runs four cold boots against QEMU_TELEMETRY (offline emulation, camera_verified: false):
  1. clean:   standalone, no LPV.BIN -> WL.LOG S=01, 9 hooks match, mode=0.
  2. restore: standalone, valid LPV.BIN (mode=2) -> WL-LPV task started (installed=2), mode=2.
  3. corrupt: standalone, bad checksum LPV.BIN -> falls back safely to mode=0, installed=0.
  4. full:    all-in-one combo (with-full) -> Chinese UI CAP_PAGE Row 7, Off->Probe->On,
              strict 0 missing glyphs, LPV.BIN persisted, M17 mutex blocks toggle while ON
              and allows toggle once Live Photo is OFF.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import tempfile

from build_m13 import QEMU_TELEMETRY as DEFAULT_QEMU_TELEMETRY
from verify_m16_qemu import _check_no_missing_glyphs_strict, ui
from verify_photo_table_qemu import (
    INIT_SLEEP_PC,
    QEMU,
    RESIDENT_SHA,
    Fat32Disk,
    _create_mbr_fat32_image,
    display_session,
    wait_for_autonomous_load,
)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.live_photo import CFG_MAGIC, SITES
from zfc_prism.wlcp import LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase4/live-photo"
FALLBACK_RESIDENT = ROOT / "outputs/resident/EG198581.BIN"


def _cfg_bytes(mode: int, *, corrupt: bool = False) -> bytes:
    chk = (~(CFG_MAGIC + mode)) & 0xFFFFFFFF
    if corrupt:
        chk ^= 0x12345678
    return struct.pack("<8I", CFG_MAGIC, mode, 0, 0, 0, 0, 0, chk)


def _boot(
    work: Path,
    disk: Path,
    name: str,
    blob: bytes,
    info: dict,
    *,
    firmware_image: Path,
    exp_mode: int,
    exp_inst: int,
    combo: bool = False,
) -> dict:
    assert sha256(blob).hexdigest() == info["sha256"]
    s = display_session.Session(
        f"{work.name}/{name}",
        firmware_image=firmware_image,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={
            "Z30_PATCHED_EG_SHA256": RESIDENT_SHA,
            "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1",
        },
    )
    screenshots: list[str] = []
    try:
        s.run_to(INIT_SLEEP_PC, seconds=90)
        _, base = wait_for_autonomous_load(s, ZfcLoaderConfig(), label=name, max_polls=80)
        read = lambda addr, n=4: int.from_bytes(s.remote.memory(addr, n), "little")
        state = base + info["offsets"]["state"]
        fields = info["fields"]
        assert state % 64 == 0, hex(state)
        assert read(state + fields["magic"]) == CFG_MAGIC
        mode = read(state + fields["mode"])
        installed = read(state + fields["installed"])
        assert mode == exp_mode, (name, mode, exp_mode)
        assert installed == exp_inst, (name, installed, exp_inst)
        assert read(state + fields["step"]) == 0
        assert read(state + fields["armed"]) == 0

        if combo:
            pre_state = base + info["offsets"]["pre_state"]
            assert read(state + fields["pre_mode_ptr"]) == pre_state
            exp_sites = set(SITES) - {0x100A6F10}
        else:
            assert read(state + fields["pre_mode_ptr"]) == 0
            exp_sites = set(SITES)

        patched = 0
        for e in unpack_wlcp(blob).edits:
            if e.address in exp_sites:
                want = relocate(e.replacement, e.relocs, base - LINK_BASE)
                got = s.remote.memory(e.address, len(e.expected))
                assert got == want, (name, hex(e.address), got.hex(), want.hex())
                patched += 1
        assert patched == len(exp_sites), (name, patched, len(exp_sites))

        status_rc = int(s.input(base + info["offsets"]["lp_status"], [state])["registers"]["r0"], 16)
        icon_rc = int(s.input(base + info["offsets"]["lp_icon"], [state])["registers"]["r0"], 16)
        assert (status_rc, icon_rc) == ((1, 1) if exp_mode else (0, 0)), (name, status_rc, icon_rc)

        if combo:
            # Verify FS_RAW create-without-truncation against the actual C 1.81
            # file task on this disposable QEMU SD image, including FD zero.
            def native(fn, *args):
                return int(s.input(fn, list(args))["registers"]["r0"], 16)

            path = base + info["offsets"]["probe_path"]
            scratch = state + fields["cfg"]
            fd = native(0x102C63D4, path, 0x101, 0x20)
            assert fd < 0x80000000
            assert native(0x102C647A, fd, path, 8, scratch) == 0 and read(scratch) == 8
            assert native(0x102C63FE, fd) == 0
            assert native(0x102C63D4, path, 0x101, 0x20) == 0x80000002
            fd = native(0x102C63D4, path, 0, 0x20)
            assert fd < 0x80000000
            assert native(0x102C644A, fd, scratch, 8, scratch+32) == 0 and read(scratch+32) == 8
            assert s.remote.memory(scratch, 8) == s.remote.memory(path, 8)
            assert native(0x102C63FE, fd) == 0
            out_dir = OUT / "with-full"
            def snap(label: str) -> None:
                frame = Path(s.frame(label))
                dest = out_dir / frame.name
                shutil.copyfile(frame, dest)
                _check_no_missing_glyphs_strict(dest)
                screenshots.append(frame.name)

            s.input(ui.PROP_SET_FN, [ui.PROP_LANGUAGE_ID, 26])
            s.input(ui.UI_LANG_SYNC_FN, [])
            s.input(ui.CLEAR_BLOCKER_FN, [])
            s.run_for(1)
            s.input(ui.START_APP_FN, [ui.APPMENU_OBJ, 1])
            s.run_for(2)
            ui.press_key(s, ui.KEY_LEFT)
            for _ in range(10):
                if read(0xC1836624 + 22, 2) + read(0xC1836624 + 24, 2) == 7:
                    break
                ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)
            # ROOT_PAGE: Row 5 is 拍摄选项 (CAP_PAGE, 966); Row 6 is 预拍摄 (M17).
            for _ in range(5):
                ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)
            snap("lp-cap-off")
            # Scroll to Row 7 (实况照片) and cycle Off -> Probe -> On.
            for _ in range(7):
                ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)
            assert read(state + fields["mode"]) == 1
            ui.press_key(s, ui.KEY_RIGHT)
            assert read(state + fields["mode"]) == 2
            assert read(state + fields["installed"]) == 2
            snap("lp-cap-on")
            # Back to ROOT_PAGE Row 6 (M17): blocked while Live Photo ON.
            ui.press_key(s, ui.KEY_LEFT)
            ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)
            assert read(pre_state) == 0, "M17 should be blocked while Live Photo is ON"
            # Return to CAP_PAGE Row 7, turn Live Photo OFF.
            ui.press_key(s, ui.KEY_UP)
            ui.press_key(s, ui.KEY_RIGHT)
            for _ in range(7):
                ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)
            assert read(state + fields["mode"]) == 0
            # Back to ROOT_PAGE Row 6 (M17): allowed once Live Photo OFF.
            ui.press_key(s, ui.KEY_LEFT)
            ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)
            assert read(pre_state) == 1, "M17 should cycle to 1 once Live Photo is OFF"
            # Turn Live Photo back ON so LPV.BIN on disk verifies persistence.
            ui.press_key(s, ui.KEY_RIGHT)  # M17 -> 2
            ui.press_key(s, ui.KEY_RIGHT)  # M17 -> 3
            ui.press_key(s, ui.KEY_RIGHT)  # M17 -> 0
            assert read(pre_state) == 0
            ui.press_key(s, ui.KEY_UP)
            ui.press_key(s, ui.KEY_RIGHT)
            for _ in range(7):
                ui.press_key(s, ui.KEY_DOWN)
            ui.press_key(s, ui.KEY_RIGHT)  # 0 -> 1
            ui.press_key(s, ui.KEY_RIGHT)  # 1 -> 2
            assert read(state + fields["mode"]) == 2
            mode = 2
            installed = read(state + fields["installed"])
    finally:
        s.close()

    dev = (s.out / "devices.log").read_text(errors="replace")
    unmodeled = dev.count("Z30_LAB_UNMODELED")
    copy_reject = dev.count("Z30_COPY_REJECT")
    assert unmodeled == 0 and copy_reject == 0, (name, unmodeled, copy_reject)
    fs = Fat32Disk(disk)
    wl_log = fs.read_file("ZFC", "WL.LOG")
    assert wl_log.startswith(b"S=01\r\n"), (name, wl_log)
    if combo:
        lpv = fs.read_file("ZFC", "LPV.BIN")
        assert lpv == _cfg_bytes(2), (name, lpv.hex())
    return dict(
        name=name,
        bytes=len(blob),
        sha256=info["sha256"],
        base=hex(base),
        state=hex(state),
        patched_sites=patched,
        mode=mode,
        installed=installed,
        status=status_rc,
        icon=icon_rc,
        wl_log="S=01",
        unmodeled=unmodeled,
        copy_reject=copy_reject,
        **(dict(screenshots=screenshots, m17_mutex_verified=True) if combo else {}),
    )


def main() -> None:
    firmware_image = DEFAULT_QEMU_TELEMETRY if DEFAULT_QEMU_TELEMETRY.exists() else FALLBACK_RESIDENT
    assert firmware_image.exists(), f"Missing QEMU firmware image: {firmware_image}"
    info = json.loads((OUT / "static.json").read_text(encoding="utf-8"))
    blob = (OUT / "WL.PAT").read_bytes()
    full_info = json.loads((OUT / "with-full/static.json").read_text(encoding="utf-8"))
    full_blob = (OUT / "with-full/WL.PAT").read_bytes()
    with tempfile.TemporaryDirectory(prefix="lp-qemu-", dir=QEMU / ".local") as tmp:
        work = Path(tmp)
        d_clean = work / "clean.img"
        _create_mbr_fat32_image(d_clean, "ZFC", "WL.PAT", blob)
        c1 = _boot(work, d_clean, "clean", blob, info, firmware_image=firmware_image, exp_mode=0, exp_inst=0)
        d_restore = work / "restore.img"
        _create_mbr_fat32_image(d_restore, "ZFC", "WL.PAT", blob)
        Fat32Disk(d_restore).mkdir_and_write("ZFC", "LPV.BIN", _cfg_bytes(2))
        c2 = _boot(work, d_restore, "restore", blob, info, firmware_image=firmware_image, exp_mode=2, exp_inst=2)
        d_corrupt = work / "corrupt.img"
        _create_mbr_fat32_image(d_corrupt, "ZFC", "WL.PAT", blob)
        Fat32Disk(d_corrupt).mkdir_and_write("ZFC", "LPV.BIN", _cfg_bytes(2, corrupt=True))
        c3 = _boot(work, d_corrupt, "corrupt", blob, info, firmware_image=firmware_image, exp_mode=0, exp_inst=0)
        d_full = work / "full.img"
        _create_mbr_fat32_image(d_full, "ZFC", "WL.PAT", full_blob)
        c4 = _boot(
            work, d_full, "full", full_blob, full_info,
            firmware_image=firmware_image, exp_mode=0, exp_inst=0, combo=True,
        )

    result = dict(
        passed=True,
        camera_verified=False,
        bytes=len(blob),
        sha256=info["sha256"],
        combo_bytes=len(full_blob),
        combo_sha256=full_info["sha256"],
        scenarios=[c1, c2, c3, c4],
    )
    (OUT / "qemu.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
