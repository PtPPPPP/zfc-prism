"""Cold boot the JPEG observer, supply synthetic surfaces and export through the native UI."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile

from photo_kernel import build_kernel
from verify_photo_worker_qemu import known_lut
from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                     _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from verify_wlcp_qemu import (LANGUAGES, PROP_SET_FN, PROP_GET_FN, PROP_LANGUAGE_ID, UI_LANG_SYNC_FN,
                              CLEAR_BLOCKER_FN, START_APP_FN, APPMENU_OBJ, NAV_SEQUENCE, MENU_KEY_FN,
                              KEY_LEFT, KEY_RIGHT)
from zfc_prism.loader.card_loader import ZfcLoaderConfig, build_card_patch
from zfc_prism.loader.photo_observer import (ER_BASE, EXIF_WIDTH, PREPARE, PREPARE_CO, PRODUCE,
                                            decode_observations, export_name, install_photo_observer)
from zfc_prism.platform.zfc_181 import BASE
from zfc_prism.verify.static_gate import verify_build


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def drive(guest, controls=None, *, extra_exif=False):
    """Host supplies surface addresses. Only the stock producer and parameter converter run."""
    cfg = ZfcLoaderConfig()
    size = 1024 if controls is None else 16384 + len(controls[0])
    buf = int(guest.input(cfg.pool_alloc, [size, 0])["registers"]["r0"], 16)
    assert buf
    rows, deltas = [], {}
    def put(addr, data):
        for i in range(0, len(data), 512):
            block = data[i:i+512]
            assert guest.remote.command(f"M{addr+i:x},{len(block):x}:" + block.hex()) == "OK"
    try:
        surface, work, other, resource, desc, params, plane0, plane1 = (
            buf + i for i in (0, 32, 80, 112, 144, 304, 512, 768))
        cases = [(1, 8, 4, 11, 12), (2, 16, 8, 24, 32)]
        if controls:
            # A private, standalone ARM reference is only present in this QEMU case.
            # It is not part of the SD module. Both grades see the same source.
            kernel, offset = controls
            put(buf+16384, kernel)
            cases = [cases[0], cases[0]]
        for index, (mode, width, height, s0, s1) in enumerate(cases):
            sample = bytearray(512)
            sample[0] = mode
            struct.pack_into("<HH", sample, 2, s0, s1)
            struct.pack_into("<HH", sample, 10, width, height)
            struct.pack_into("<II", sample, 20, plane0, plane1)
            struct.pack_into("<II", sample, 32, surface, other)
            pixels = bytes((i * 37 + mode) % 256 for i in range(512))
            put(buf, sample)
            if controls:
                grade = ("identity", "nonlinear")[index]
                table = known_lut(grade)
                put(buf+1024, table)
                put(buf+480, struct.pack("<8I", plane0, plane1, 256, 256, width, height, s0, s1))
                raw = bytearray([0xAB] * 512)
                for y in range(height):
                    for x in range(width):
                        raw[y*s0+x] = 60 + y*20 + x*6
                        raw[256+y*s1+x] = 160 + 2*y if x % 2 == 0 else 98 + x
                put(plane0, raw)
                rc = guest.input(buf+16384+offset, [buf+1024, len(table), buf+480])
                assert int(rc["registers"]["r0"], 16) == 1
                pixels = guest.remote.memory(plane0, 512)
                active = {base+y*s+x for base, s in ((0, s0), (256, s1))
                          for y in range(height) for x in range(width)}
                changed = {i for i, val in enumerate(pixels) if val != raw[i]}
                assert changed == (set() if grade == "identity" else active)
                deltas[grade] = len(changed)
            else:
                put(plane0, pixels)
            guest.input(PRODUCE, [work, resource, desc])
            before = guest.remote.memory(desc, 160)
            guest.input(PREPARE, [desc, params])
            assert guest.remote.memory(desc, 160) == before
            assert guest.remote.memory(plane0, 512) == pixels
            native = guest.remote.memory(params, 176)
            assert native[0x14] == mode
            assert struct.unpack_from("<HH", native, 0x16) == (width, height)
            assert struct.unpack_from("<4I", native, 0x68) == (plane0, plane1, s0, s1)
            put(params, bytes(184))
            guest.input(PREPARE_CO, [desc, params])
            co = guest.remote.memory(params, 184)
            assert co[0x18] == mode
            assert struct.unpack_from("<HH", co, 0x1A) == (width, height)
            assert struct.unpack_from("<4I", co, 0x70) == (plane0, plane1, s0, s1)
            assert guest.remote.memory(desc, 160) == before and guest.remote.memory(plane0, 512) == pixels
            for source in ("surface", "prepare", "prepare_co"):
                rows.append(dict(source=source, descriptor=desc, mode=mode, width=width, height=height,
                                 stride0=s0, stride1=s1, plane0=plane0, plane1=plane1))
            # Exercise the independent metadata path with a synthetic object table.
            put(work+12, struct.pack("<I", other))
            put(other, struct.pack("<I", desc))
            put(resource+24, bytes(1))
            guest.input(EXIF_WIDTH, [surface, work, resource])
            assert guest.remote.memory(surface+8, 2) == struct.pack("<H", width)
            rows.append(dict(source="exif_width", descriptor=desc, selector=0, width=width))
            assert guest.remote.memory(plane0, 512) == pixels
        if extra_exif:
            # An extra metadata event distinguishes the re-entry test.
            guest.input(EXIF_WIDTH, [surface, work, resource])
            rows.append(rows[-1].copy())
    finally:
        guest.input(cfg.pool_free, [buf])
    return rows, deltas


def run(out, blob, lang, lang_id, *, empty=False, controls=None, revisit=False, probe=None):
    """Use the same native menu and disk checks for JP4 and the JP5 pixel probe."""
    er_base = probe.ER_BASE if probe else ER_BASE
    filename = probe.export_name if probe else export_name
    stimulus = probe.stimulus if probe else drive
    mask = 8 if probe else 15
    label = "revisit" if revisit else "empty" if empty else "lut_control" if controls else lang
    disk = out / f"{label}.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    empty_header = probe.EMPTY if probe else struct.pack("<4sIII", b"JPO4", 40, 0, 0)
    if not (empty or revisit):
        Fat32Disk(disk).mkdir_and_write("ZFC", filename(0), empty_header)
    if controls:
        Fat32Disk(disk).mkdir_and_write("ZFC", filename(1 if probe else 8), empty_header)
    guest = display_session.Session(f"{out.name}/{label}", firmware_image=RESIDENT,
                                    sd_image=disk, sd_snapshot=False, fresh=True,
                                    device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA,
                                                "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"})
    try:
        guest.run_to(INIT_SLEEP_PC)
        _, base = wait_for_autonomous_load(guest, ZfcLoaderConfig(), label=label)
        expected, deltas = ([], {}) if empty or revisit else stimulus(guest, controls)
        guest.input(PROP_SET_FN, [PROP_LANGUAGE_ID, lang_id])
        assert int(guest.input(PROP_GET_FN, [PROP_LANGUAGE_ID])["registers"]["r0"], 16) == lang_id
        guest.input(UI_LANG_SYNC_FN, [])
        guest.input(CLEAR_BLOCKER_FN, [])
        guest.run_for(1.0)
        guest.input(START_APP_FN, [APPMENU_OBJ, 1])
        guest.run_for(3.0)
        for name, event in NAV_SEQUENCE:
            guest.input(MENU_KEY_FN, [event])
            guest.run_for(0.8)
            guest.frame(name)
        if revisit:
            initial = int.from_bytes(guest.remote.memory(ZfcLoaderConfig().page0_record+32, 4), "little")
            assert initial == er_base + 0x900, hex(initial)
            shutil.copyfile(guest.out / "open_fw_version.png", out / "before.png")
            guest.input(MENU_KEY_FN, [KEY_LEFT])
            guest.run_for(1.0)
            guest.frame("leave_version")
            expected, deltas = stimulus(guest, extra_exif=True)
            guest.input(MENU_KEY_FN, [KEY_RIGHT])
            guest.run_for(1.0)
            guest.frame("open_fw_version")
        png = out / f"{label}.png"
        shutil.copyfile(guest.out / "open_fw_version.png", png)
        er = int.from_bytes(guest.remote.memory(ZfcLoaderConfig().page0_record+32, 4), "little")
        assert er == er_base + (0 if empty else mask << 16) + 0x900 + len(expected), hex(er)
    finally:
        guest.close()
    log = (guest.out / "devices.log").read_text(errors="replace")
    alerts = {k: log.count(k) for k in ("Z30_LAB_UNMODELED", "Z30_COPY_REJECT")}
    assert not any(alerts.values()), alerts
    fs = Fat32Disk(disk)
    assert fs.read_file("ZFC", "WL.PAT") == blob
    assert fs.read_file("ZFC", "WL.LOG") == b"S=01\r\n"
    assert fs.read_file("ZFC", filename(0)) == empty_header
    if revisit:
        (out / label / filename(0)).write_bytes(empty_header)
    name = filename(len(expected))
    data = fs.read_file("ZFC", name)
    report = dict(language=lang, base=hex(base), wl_log="S=01", alerts=alerts, er=f"{er:08X}",
                  standalone_lut_changed_bytes=deltas, observer_changed_bytes=0,
                  menu_sha256=digest(png.read_bytes()), records=[])
    assert data, f"Missing export on {label}"
    (out / label / name).write_bytes(data)
    if probe:
        exported = probe.decode_grid(data)
        rows = [exported["sample"]] if exported["sample"] else []
    else:
        exported = decode_observations(data)
        rows = exported["records"]
        assert exported["version"] == "JPO4"
    assert not exported["lost"] and len(rows) == len(expected)
    if empty:
        assert len(data) == 16
    for row, ref in zip(rows, expected, strict=True):
        assert row["time_us"] > 0 and {k: row[k] for k in ref} == ref
    report.update(records=rows, export_sha256=digest(data), export_bytes=len(data))
    print(label, len(expected), "records, menu OK", flush=True)
    return report


def main():
    out = Path(tempfile.mkdtemp(prefix="photo-observer-", dir=QEMU / ".local"))
    print(out, flush=True)
    stock = (QEMU / ".local/firmware/eg1985_018100.bi").read_bytes()
    blob, patch = build_card_patch(stock, features=[install_photo_observer])
    resident = RESIDENT.read_bytes()
    assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed
    for edit in patch.edits:
        start = edit.address - BASE
        assert resident[start:start + len(edit.expected)] == edit.expected
    (out / "observer.wlcp").write_bytes(blob)
    revisit = run(out, blob, *LANGUAGES[1], revisit=True)
    control = run(out, blob, *LANGUAGES[0], controls=build_kernel(out))
    cases = [run(out, blob, *language) for language in LANGUAGES]
    assert len({case["menu_sha256"] for case in cases}) == 3
    empty = run(out, blob, *LANGUAGES[0], empty=True)
    summary = dict(scope="synthetic parameter conversion and stock UI, no shutter or JPEG DMA",
                   sha256=digest(blob), bytes=len(blob), resident_sha256=RESIDENT_SHA,
                   qemu_sha256=digest((QEMU/".build/build/qemu-system-arm").read_bytes()),
                   cases=cases, empty=empty, control=control, revisit=revisit)
    path = out / "summary.json"
    path.write_text(json.dumps(summary, indent=2) + "\n")
    print(path, digest(path.read_bytes()))


if __name__ == "__main__":
    main()
