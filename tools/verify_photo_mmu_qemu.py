"""Read the simulated CPU's active translation state after a JP5 cold boot."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import xml.etree.ElementTree as ET

from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                    _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.photo_samples import PLANE_BYTES
from zfc_prism.platform.zfc_181 import BASE

JP5 = Path(__file__).resolve().parents[1] / "outputs/phase3/photo-observer-v5/card/ZFC/WL.PAT"
SOURCE, COPY = 0x10030000, 0xC2A44000
FIRST = 0xF6BAE800


def xml(remote, name):
    data = ""
    while True:
        part = remote.command(f"qXfer:features:read:{name}:{len(data):x},600")
        if not part or part[0] not in ("m", "l"):
            raise ValueError(f"Unavailable register description {name}")
        data += part[1:]
        if part[0] == "l":
            return data


def registers(remote):
    # QEMU's top-level description uses xi:include without a namespace.
    # Negotiate XML packets but only parse the standalone system feature.
    assert "system-registers.xml" in xml(remote, "target.xml")
    result = {}
    for reg in ET.fromstring(xml(remote, "system-registers.xml")).iter("reg"):
        name = reg.get("name").upper()
        if name.startswith(("SCTLR", "TTBR", "TTBCR", "DACR", "PRRR", "NMRR")):
            num = int(reg.get("regnum"), 0)
            raw = bytes.fromhex(remote.command(f"p{num:x}"))
            assert len(raw)*8 == int(reg.get("bitsize"))
            key = name if name not in result else f"{name}_{num}"
            result[key] = hex(int.from_bytes(raw, "little"))
    return result


def pool_capacity(guest, runtime, stride, height):
    # The stock free routine walks two 20-byte records. Never request storage
    # in a pool that is smaller than one image, and never write to the result.
    cfg = ZfcLoaderConfig()
    gap = (stride*height + 2047) & ~2047
    required = gap*2 + 2047
    rows = []
    for index in (0, 1):
        row = guest.remote.memory(0xC1F8AE18+index*20, 20)
        handle, length, start = struct.unpack_from("<III", row)
        info = dict(index=index, handle=hex(handle), start=hex(start), bytes=length,
                    stride=stride, plane_gap=gap, requested=required, attempted=False, allocated=False)
        rows.append(info)
        if not handle or not start or length < required:
            continue
        info["attempted"] = True
        addr = int(guest.input(cfg.pool_alloc, [required, index])["registers"]["r0"], 16)
        if not addr:
            continue
        assert start <= addr <= start + length - required
        try:
            aligned = (addr+2047) & ~2047
            indices = range(aligned>>20, ((aligned+2*gap-1)>>20)+1)
            attrs = {struct.unpack_from("<I", runtime, 4*i)[0] & 0xfffff for i in indices}
            info.update(allocated=True, aligned=hex(aligned), sections=len(indices),
                        attrs=[hex(a) for a in sorted(attrs)])
        finally:
            guest.input(cfg.pool_free, [addr])
    return rows


def main():
    stock = (QEMU / ".local/firmware/eg1985_018100.bi").read_bytes()
    assert hashlib.sha256(RESIDENT.read_bytes()).hexdigest() == RESIDENT_SHA
    blob = JP5.read_bytes()
    assert hashlib.sha256(blob).hexdigest() == "2473c99ba768bf9a59b828d994ecef2bce7b1a47ed7016fdcb0feecb849ed827"
    out = Path(tempfile.mkdtemp(prefix="photo-mmu-", dir=QEMU / ".local"))
    print(out, flush=True)
    disk = out / "boot.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    guest = display_session.Session(str(out.relative_to(QEMU/".local")/"boot"), firmware_image=RESIDENT,
                                    sd_image=disk, sd_snapshot=False, fresh=True,
                                    device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA,
                                                "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"})
    try:
        guest.run_to(INIT_SLEEP_PC)
        wait_for_autonomous_load(guest, ZfcLoaderConfig(), label="JP5")
        runtime = guest.remote.memory(COPY, 16384)
        # M has not been observed on-camera. Check both candidate strides.
        cases = {"5568x3712": (5568,3712), "4176x2784-packed": (4176,2784),
                 "4176x2784-padded": (4224,2784), "1620x1080": (1664,1080),
                 "640x424": (640,424), "160x120": (160,120)}
        pools = {label: pool_capacity(guest, runtime, stride, h)
                 for label,(stride,h) in cases.items()}
        for label, rows in pools.items():
            print(label, rows[0]["requested"], [(r["attempted"],r["allocated"]) for r in rows])
        regs = registers(guest.remote)
        print(regs, flush=True)
    finally:
        guest.close()
    log = (guest.out/"devices.log").read_text(errors="replace")
    alerts = {key: log.count(key) for key in ("Z30_LAB_UNMODELED", "Z30_COPY_REJECT")}
    assert not any(alerts.values())
    fs = Fat32Disk(disk)
    assert fs.read_file("ZFC", "WL.LOG") == b"S=01\r\n"
    assert fs.read_file("ZFC", "WL.PAT") == blob
    rom = stock[SOURCE-BASE:SOURCE-BASE+16384]
    sections = list(range(FIRST>>20, ((FIRST+2*PLANE_BYTES-1)>>20)+1))
    entries = struct.unpack("<4096I", runtime)
    changes = [hex(i) for i,(a,b) in enumerate(zip(entries, struct.unpack("<4096I", rom))) if a!=b]
    print("changed entries", len(changes), changes[:8], "image", hex(entries[sections[0]]))
    # The simulated secure translation bank is enabled and the other bank is off.
    assert int(regs["TTBR0_S"], 16) & ~0x3fff == COPY and int(regs["TTBCR_S"], 16) == 0
    assert int(regs["SCTLR_EL1_S"], 16) & 0x10000005 == 5  # TRE clear, C and M set
    assert int(regs["SCTLR_EL1"], 16) & 1 == 0
    assert int(regs["DACR_S"], 16) >> 2 & 3 == 1
    assert all(entries[i] == (i << 20) | 0x14422 for i in sections)
    assert all(rom[4*i:4*i+4] == runtime[4*i:4*i+4] for i in sections)
    assert entries[0xc2b] == 0xc2b14426
    report = dict(scope="QEMU cold boot, stopped CPU, no hardware capture",
                  sha256=hashlib.sha256(blob).hexdigest(), registers=regs, alerts=alerts,
                  source=hex(SOURCE), copy=hex(COPY), changed_sections=changes,
                  pools=pools, section_count=len(sections), pool_entry=hex(entries[0xc2b]),
                  image_sections={hex(i): hex(entries[i]) for i in sections},
                  table_sha256=hashlib.sha256(runtime).hexdigest(), wl_log="S=01")
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    main()
