"""Cold-boot the SD table reader on private FAT images. This does not test JPEG encoding."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from zfc_prism.loader.card_loader import ZfcLoaderConfig, build_card_patch
from zfc_prism.loader.photo_lut import LUT_BYTES, OPEN_FAILED, READY, WRONG_LENGTH, install_photo_table
from zfc_prism.plan import Plan
from zfc_prism.wlcp import LINK_BASE, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
QEMU = ROOT.parent / "zfc-qemu"
sys.path.insert(0, str(QEMU / "tests"))
from verify_wlcp_qemu import Fat32Disk, INIT_SLEEP_PC, _create_mbr_fat32_image, display_session, wait_for_autonomous_load

RESIDENT = ROOT / "outputs/resident/EG198581.BIN"
RESIDENT_SHA = "4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7"


def main():
    stock = (QEMU / ".local/firmware/eg1985_018100.bi").read_bytes()
    blob, patch = build_card_patch(stock, features=[install_photo_table])
    assert not unpack_wlcp(blob, expected_resident_id=patch.resident_id).edits
    plan = Plan(stock, tail_base=LINK_BASE, card=True)
    install_photo_table(plan)
    fields = plan.features["photo_table"]
    assert hashlib.sha256(RESIDENT.read_bytes()).hexdigest() == RESIDENT_SHA
    out = Path(tempfile.mkdtemp(prefix="photo-table-", dir=QEMU / ".local"))
    (out / "reader.wlcp").write_bytes(blob)
    data = bytes((i * 29 + i // 251) & 255 for i in range(LUT_BYTES))
    report = dict(bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(), jpeg_hook=False, cases={})
    for label, contents, expected in (("exact", data, READY), ("short", data[:-1], WRONG_LENGTH),
                                      ("long", data+b"!", WRONG_LENGTH), ("missing", None, OPEN_FAILED)):
        image = out / (label + ".img")
        _create_mbr_fat32_image(image, "ZFC", "WL.PAT", blob)
        if contents is not None:
            Fat32Disk(image).mkdir_and_write("ZFC", "LUT.BIN", contents)
        guest = display_session.Session(str(out.relative_to(QEMU / ".local") / label), firmware_image=RESIDENT,
                                        sd_image=image, sd_snapshot=False, fresh=True,
                                        device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA,
                                                    "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"})
        try:
            guest.run_to(INIT_SLEEP_PC)
            _, base = wait_for_autonomous_load(guest, ZfcLoaderConfig(), label=label)
            status = int.from_bytes(guest.remote.memory(base + fields["status"] - LINK_BASE, 4), "little")
            assert status == expected, (label, status, expected)
            if status == READY:
                assert guest.remote.memory(base + fields["table"] - LINK_BASE, LUT_BYTES) == data
        finally:
            guest.close()
        disk = Fat32Disk(image)
        assert disk.read_file("ZFC", "WL.LOG") == b"S=01\r\n"
        assert disk.read_file("ZFC", "WL.PAT") == blob
        assert disk.read_file("ZFC", "LUT.BIN") == contents
        log = (guest.out / "devices.log").read_text(errors="replace")
        counts = {s: log.count(s) for s in ("Z30_LAB_UNMODELED", "Z30_COPY_REJECT")}
        assert not any(counts.values()), counts
        report["cases"][label] = dict(status=status, alerts=counts, wl_log="S=01", table_bytes_compared=LUT_BYTES if status == READY else 0)
    path = out / "summary.json"
    path.write_text(json.dumps(report, indent=2)+"\n")
    print(path)


if __name__ == "__main__":
    main()
