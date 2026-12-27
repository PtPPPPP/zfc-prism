# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""L3 QEMU cold-boot verification for standalone Nikon Z fc C 1.81 Live Photo WL.PAT.

Runs three cold boots against QEMU_TELEMETRY (offline emulation, camera_verified: false):
  1. clean:   no LPV.BIN -> WL.LOG S=01, all 9 hook sites match, state aligned, mode=0.
  2. restore: valid LPV.BIN (mode=2) -> WL-LPV task started (installed=2), mode=2.
  3. corrupt: bad checksum LPV.BIN -> falls back safely to mode=0, installed=0.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import struct
import tempfile

from build_m13 import QEMU_TELEMETRY as DEFAULT_QEMU_TELEMETRY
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
        assert read(state + fields["pre_mode_ptr"]) == 0
        patched = 0
        for e in unpack_wlcp(blob).edits:
            if e.address in SITES:
                want = relocate(e.replacement, e.relocs, base - LINK_BASE)
                got = s.remote.memory(e.address, len(e.expected))
                assert got == want, (name, hex(e.address), got.hex(), want.hex())
                patched += 1
        assert patched == len(SITES), (name, patched, len(SITES))
        # Confirm exported lp_status / lp_icon match idle state.
        status_rc = int(s.input(base + info["offsets"]["lp_status"], [state])["registers"]["r0"], 16)
        icon_rc = int(s.input(base + info["offsets"]["lp_icon"], [state])["registers"]["r0"], 16)
        assert (status_rc, icon_rc) == ((1, 1) if exp_mode else (0, 0)), (name, status_rc, icon_rc)
    finally:
        s.close()

    dev = (s.out / "devices.log").read_text(errors="replace")
    unmodeled = dev.count("Z30_LAB_UNMODELED")
    copy_reject = dev.count("Z30_COPY_REJECT")
    assert unmodeled == 0 and copy_reject == 0, (name, unmodeled, copy_reject)
    wl_log = Fat32Disk(disk).read_file("ZFC", "WL.LOG")
    assert wl_log.startswith(b"S=01\r\n"), (name, wl_log)
    return dict(
        name=name,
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
    )


def main() -> None:
    firmware_image = DEFAULT_QEMU_TELEMETRY if DEFAULT_QEMU_TELEMETRY.exists() else FALLBACK_RESIDENT
    assert firmware_image.exists(), f"Missing QEMU firmware image: {firmware_image}"
    info = json.loads((OUT / "static.json").read_text(encoding="utf-8"))
    blob = (OUT / "WL.PAT").read_bytes()
    with tempfile.TemporaryDirectory(prefix="lp-qemu-", dir=QEMU / ".local") as tmp:
        work = Path(tmp)
        # 1. Clean SD (no LPV.BIN)
        d_clean = work / "clean.img"
        _create_mbr_fat32_image(d_clean, "ZFC", "WL.PAT", blob)
        c1 = _boot(work, d_clean, "clean", blob, info, firmware_image=firmware_image, exp_mode=0, exp_inst=0)
        # 2. Pre-seeded valid LPV.BIN (mode=2)
        d_restore = work / "restore.img"
        _create_mbr_fat32_image(d_restore, "ZFC", "WL.PAT", blob)
        Fat32Disk(d_restore).mkdir_and_write("ZFC", "LPV.BIN", _cfg_bytes(2))
        c2 = _boot(work, d_restore, "restore", blob, info, firmware_image=firmware_image, exp_mode=2, exp_inst=2)
        # 3. Pre-seeded corrupt checksum LPV.BIN
        d_corrupt = work / "corrupt.img"
        _create_mbr_fat32_image(d_corrupt, "ZFC", "WL.PAT", blob)
        Fat32Disk(d_corrupt).mkdir_and_write("ZFC", "LPV.BIN", _cfg_bytes(2, corrupt=True))
        c3 = _boot(work, d_corrupt, "corrupt", blob, info, firmware_image=firmware_image, exp_mode=0, exp_inst=0)

    result = dict(
        passed=True,
        camera_verified=False,
        bytes=len(blob),
        sha256=info["sha256"],
        scenarios=[c1, c2, c3],
    )
    (OUT / "qemu.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
