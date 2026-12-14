"""Exercise an SD-loaded LUT on private NV16 planes described by a stock JPEG request."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile

from photo_kernel import build_kernel
from photo_jpeg_fixture import check_readback, submit
from verify_photo_table_qemu import (QEMU, RESIDENT, RESIDENT_SHA, Fat32Disk, INIT_SLEEP_PC,
                                    _create_mbr_fat32_image, display_session, wait_for_autonomous_load)
from verify_wlcp_qemu import LANGUAGES, run_wlcp_case
from zfc_prism.loader.card_loader import ZfcLoaderConfig, build_card_patch
from zfc_prism.loader.photo_lut import READY, OPEN_FAILED, install_photo_worker
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp


def known_lut(grade):
    def node(r, g, b):
        return (r, g, b) if grade == "identity" else (b, min(r,g), r)
    return bytes(round(v*255/16) for b in range(17) for g in range(17) for r in range(17)
                 for v in node(r,g,b))


def probe_frame(guest, worker, grade):
    cfg = ZfcLoaderConfig()
    addr = int(guest.input(cfg.pool_alloc, [1024, 0])["registers"]["r0"], 16)
    assert addr
    # Allocate all pointers in the same private fixture. The SD code sees only the explicit planes.
    try:
        surface, source, desc, params, other, resource = (addr+i for i in (0, 48, 96, 256, 464, 496))
        frame, yp, cp = addr+544, addr+608, addr+720
        original = bytearray([0xAB] * 1024)
        original[:608] = bytes(608)
        original[0] = 1
        width, height, ys, cs = 8, 4, 11, 12
        struct.pack_into("<HH", original, 2, ys, cs)
        struct.pack_into("<HH", original, 10, width, height)
        struct.pack_into("<II", original, 20, yp, cp)
        struct.pack_into("<III", original, 48, surface, other, 0)
        for y in range(height):
            for x in range(width):
                original[608+y*ys+x] = 60 + y*20 + x*6
                original[720+y*cs+x] = 160 + 2*y if x % 2 == 0 else 98 + x
        def put(pointer, data):
            assert guest.remote.command(f"M{pointer:x},{len(data):x}:"+bytes(data).hex()) == "OK"
        put(addr, original)
        guest.input(0x1009793C, [source, resource, desc])
        guest.input(0x10125888, [desc, params])
        native = guest.remote.memory(params, 176)
        w, h = struct.unpack_from("<HH", native, 0x16)
        y_addr, c_addr = struct.unpack_from("<II", native, 0x68)
        y_stride, c_stride = struct.unpack_from("<II", native, 0x70)
        assert (w,h,y_addr,c_addr,y_stride,c_stride) == (width,height,yp,cp,ys,cs)
        put(frame, struct.pack("<8I", y_addr, c_addr, (h-1)*ys+w, (h-1)*cs+w, w,h,y_stride,c_stride))
        rc = int(guest.input(worker, [frame])["registers"]["r0"], 16)
        assert rc == (0 if grade == "missing" else 1)
        result = guest.remote.memory(yp, 416)
        expected = bytearray(original[608:])
        if grade == "nonlinear":
            for y in range(h):
                for x in range(0,w,2):
                    ci = 112+y*cs+x
                    cb, cr = expected[ci]-128, expected[ci+1]-128
                    pair = []
                    for j in (0,1):
                        yi = y*ys+x+j
                        lum = expected[yi]
                        r,g,b = (min(255,max(0,v)) for v in
                                 (lum+1.402*cr, lum-.344136*cb-.714136*cr, lum+1.772*cb))
                        red,green,blue = b,min(r,g),r
                        lum = .299*red + .587*green + .114*blue
                        expected[yi] = round(lum)
                        pair.append((128+(blue-lum)/1.772,128+(red-lum)/1.402))
                    for j in (0,1):
                        expected[ci+j] = round((pair[0][j]+pair[1][j])/2)
        active = {y*ys+x for y in range(h) for x in range(w)} | {112+y*cs+x for y in range(h) for x in range(w)}
        err = max(abs(result[i]-expected[i]) for i in active)
        changed = sum(result[i]!=original[608+i] for i in active)
        assert all(result[i] == expected[i] for i in range(len(result)) if i not in active)
        assert (err <= 2 and changed > 0) if grade == "nonlinear" else (err == 0 and changed == 0)
        jpeg = submit(guest, addr+576, params, y_addr, c_addr, y_stride, c_stride, w, h, result)
        return dict(worker_rc=rc, changed_component_bytes=changed, max_component_error=err,
                    width=w, height=h, jpeg=jpeg)
    finally:
        guest.input(cfg.pool_free, [addr])


def verify_menus(work, blob):
    disk = work / "menu-base.img"
    _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    Fat32Disk(disk).mkdir_and_write("ZFC", "LUT.BIN", known_lut("nonlinear"))
    results = []
    for lang, language_id in LANGUAGES:
        result = run_wlcp_case(work, RESIDENT, RESIDENT_SHA, {}, disk, lang, language_id,
                               session_group=work.name, resident_banner=True)
        assert Fat32Disk(work / f"sdcard-{lang}.img").read_file("ZFC", "WL.PAT") == blob
        results.append(result)
    assert len({result["fw_version_sha256"] for result in results}) == len(LANGUAGES)
    report = dict(wlcp_sha256=hashlib.sha256(blob).hexdigest(), menus=results)
    path = work / "menus.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    return path


def main():
    out = Path(tempfile.mkdtemp(prefix="photo-worker-", dir=QEMU / ".local"))
    kernel, entry = build_kernel(out)
    def feature(plan):
        install_photo_worker(plan, kernel, entry)
    stock = (QEMU / ".local/firmware/eg1985_018100.bi").read_bytes()
    blob, patch = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=patch.resident_id)
    assert not patch.edits and len(patch.init)==1
    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        assert bytes(plan.tail)==relocate(patch.tail,patch.relocs,base-LINK_BASE)
    worker_offset = plan.features["photo_worker"]["entry"]-LINK_BASE
    (out/"worker.wlcp").write_bytes(blob)
    assert hashlib.sha256(RESIDENT.read_bytes()).hexdigest()==RESIDENT_SHA
    report = dict(bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(), native_jpeg_capture=False,
                  qemu_sha256=hashlib.sha256((QEMU/".build/build/qemu-system-arm").read_bytes()).hexdigest(),
                  jpeg_encoder="host FFmpeg MJPEG", guest_file_service=True,
                  input="synthetic full-range BT.601 NV16", activation="explicit fixture call", cases={})
    decoded = {}
    for grade in ("identity","nonlinear","missing"):
        disk = out/(grade+".img")
        _create_mbr_fat32_image(disk,"ZFC","WL.PAT",blob)
        if grade!="missing":
            Fat32Disk(disk).mkdir_and_write("ZFC","LUT.BIN",known_lut(grade))
        guest = display_session.Session(str(out.relative_to(QEMU/".local")/grade),firmware_image=RESIDENT,
                                        sd_image=disk,sd_snapshot=False,fresh=True,
                                        device_env={"Z30_PATCHED_EG_SHA256":RESIDENT_SHA,
                                                    "Z30_JPEG_INPUT_TEST":"1",
                                                    "Z30_SD_CMD12_TRAN_STATE_RESPONSE":"1"})
        try:
            guest.run_to(INIT_SLEEP_PC)
            _, base = wait_for_autonomous_load(guest,ZfcLoaderConfig(),label=grade)
            status = int.from_bytes(guest.remote.memory(base+plan.features["photo_table"]["status"]-LINK_BASE,4),"little")
            assert status == (OPEN_FAILED if grade=="missing" else READY)
            report["cases"][grade] = probe_frame(guest,base+worker_offset,grade)
        finally:
            guest.close()
        log = (guest.out/"devices.log").read_text(errors="replace")
        assert all(key not in log for key in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
        assert log.count("ZFC_JPEG_INPUT seq=") == 1 and "ZFC_JPEG_INPUT_REJECT" not in log
        fs=Fat32Disk(disk)
        assert fs.read_file("ZFC","WL.LOG")==b"S=01\r\n" and fs.read_file("ZFC","WL.PAT")==blob
        decoded[grade] = check_readback(guest, fs, report["cases"][grade])
    assert decoded["identity"] == decoded["missing"]
    cases = report["cases"]
    assert cases["identity"]["jpeg"]["jpeg_sha256"] == cases["missing"]["jpeg"]["jpeg_sha256"]
    delta = max(abs(a-b) for a,b in zip(decoded["identity"], decoded["nonlinear"], strict=True))
    assert delta > 10
    report["max_decoded_delta"] = delta
    verify_menus(out, blob)
    path=out/"summary.json"
    path.write_text(json.dumps(report,indent=2)+"\n")
    print(path)


if __name__ == "__main__":
    main()
