"""Private QEMU copies only. No hooks, no DMA or actual camera buffer writes."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile

from photo_kernel import build_kernel, ROOT
from verify_photo_worker_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                     _create_mbr_fat32_image, display_session, wait_for_autonomous_load,
                                     known_lut, verify_menus)
from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import ZfcLoaderConfig, build_card_patch
from zfc_prism.loader.photo_lut import READY, OPEN_FAILED, install_photo_worker
from zfc_prism.loader.photo_samples import decode_grid
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sample():
    data = (ROOT/"outputs/phase3/camera-baseline/observer-v5-7909/JP5_01.BIN").read_bytes()
    assert digest(data) == "664e11549c40b1af60231d1db6775a0c3930c9d9e4f6f13f3a964dbc10f4521d"
    pairs = decode_grid(data)["sample"]["grid"]
    return bytes(b for k in (0,2) for pair in pairs for b in pair[k:k+2])


def exercise(guest, entry, grade, source):
    cfg = ZfcLoaderConfig()
    raw = int(guest.input(cfg.pool_alloc, [2048, 0])["registers"]["r0"], 16)
    assert raw
    start = (raw+63) & ~63
    desc, params, job, src, dst = (start+n for n in (0, 256, 448, 512, 1024))
    read = guest.remote.memory

    def put(addr, data):
        assert guest.remote.command(f"M{addr:x},{len(data):x}:"+data.hex()) == "OK"

    def apply():
        return int(guest.input(entry, [job])["registers"]["r0"], 16)

    try:
        put(start, bytes(512))
        put(desc, struct.pack("<BxHH6x4I", 1, 24, 8, 24, 24, src, src+192))
        put(src, source)
        put(dst-64, b"!"*512)
        guest.input(0x10216532, [desc, params])
        before = read(start, 1536)
        assert struct.unpack_from("<4I", before, 256+0x70) == (src, src+192, 24, 24)
        for addr, size in ((src,384), (dst,383), (dst+1,384), (params,384)):
            put(job, struct.pack("<6I", params, addr, size, 192, 192, 0))
            saved = read(start, 1536)
            assert apply() == 0 and read(start, 1536) == saved
        put(job, struct.pack("<6I", params, dst, 384, 192, 192, 0))
        expected = bytearray(read(start, 1536))
        active = grade != "missing"
        assert apply() == int(active)
        post = read(start, 1536)
        if active:
            struct.pack_into("<2I", expected, 256+0x70, dst, dst+192)
            struct.pack_into("<I", expected, 448+20, 1)
            expected[1024:1408] = post[1024:1408]
        assert post == expected
        assert apply() == 0 and read(start, 1536) == post
        result = post[1024:1408] if active else source
        changed = sum(a != b for a,b in zip(source,result,strict=True))
        assert changed == (347 if grade == "nonlinear" else 0)
        return dict(changed=changed, output_sha256=digest(result), source_sha256=digest(source),
                    unchanged_source=post[512:896] == source, published=active)
    finally:
        guest.input(cfg.pool_free, [raw])


def main():
    source = sample()
    out = Path(tempfile.mkdtemp(prefix="photo-stage-", dir=QEMU/".local"))
    print(out, flush=True)
    kernel, offset = build_kernel(out, stage=True)
    stock = (QEMU/".local/firmware/eg1985_018100.bi").read_bytes()
    assert digest(RESIDENT.read_bytes()) == RESIDENT_SHA

    def feature(plan):
        install_photo_worker(plan, kernel, offset)

    blob, _ = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob)
    assert not patch.edits
    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        assert bytes(plan.tail) == relocate(patch.tail, patch.relocs, base-LINK_BASE)
        for address, n, thumb, _ in plan.code_spans:
            disassemble(bytes(plan.tail[address-base:address-base+n]), address, thumb=thumb)
    (out/"offline.wlcp").write_bytes(blob)
    report = dict(scope="Explicit QEMU calls on private JP5 pairs, no hooks or DMA",
                  bytes=len(blob), sha256=digest(blob), kernel_sha256=digest(kernel), cases={})
    for grade in ("identity", "nonlinear", "missing"):
        disk = out/(grade+".img")
        _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
        if grade != "missing":
            Fat32Disk(disk).mkdir_and_write("ZFC","LUT.BIN",known_lut(grade))
        guest = display_session.Session(str(out.relative_to(QEMU/".local")/grade), firmware_image=RESIDENT,
                                        sd_image=disk, sd_snapshot=False, fresh=True,
                                        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,
                                                    "Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
        try:
            guest.run_to(INIT_SLEEP_PC)
            _,base = wait_for_autonomous_load(guest,ZfcLoaderConfig(),label=grade)
            shift = base-LINK_BASE
            status = int.from_bytes(guest.remote.memory(plan.features["photo_table"]["status"]+shift,4),"little")
            assert status == (OPEN_FAILED if grade == "missing" else READY)
            case = exercise(guest, plan.features["photo_worker"]["entry"]+shift, grade, source)
        finally:
            guest.close()
        log = (guest.out/"devices.log").read_text(errors="replace")
        alerts = {key: log.count(key) for key in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT")}
        assert not any(alerts.values())
        fs = Fat32Disk(disk)
        assert fs.read_file("ZFC","WL.LOG") == b"S=01\r\n" and fs.read_file("ZFC","WL.PAT") == blob
        report["cases"][grade] = dict(**case, alerts=alerts, wl_log="S=01")
        print(grade,case,flush=True)
    verify_menus(out,blob)
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report["sha256"])


if __name__ == "__main__":
    main()
