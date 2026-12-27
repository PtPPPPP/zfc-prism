"""One M15.2 cold boot with 6-row Chinese menu, glyph check, VEW2 persistence & VIEWLOG export."""
from hashlib import sha256
import json
import struct
import tempfile
from pathlib import Path
import numpy as np

from build_m15 import ROOT, OUT
import verify_m13_qemu as ui


def _check_no_missing_glyphs(path: Path) -> None:
    """Detect solid tofu boxes (bright on dark rows, dark on yellow selected rows)."""
    from PIL import Image
    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB"))
    roi = rgb[68:410, 80:695]
    gray = roi.mean(axis=2)
    h, w = gray.shape

    def _has_isolated_box(mask):
        squares = np.lib.stride_tricks.sliding_window_view(mask, (10, 10)).all(axis=(-2, -1))
        ys, xs = np.where(squares)
        hits = 0
        for y, x in zip(ys, xs):
            if (y > 2 and not mask[y - 3:y - 1, x:x + 10].all()) and (
                y + 13 < h and not mask[y + 11:y + 13, x:x + 10].all()
            ):
                hits += 1
        return hits

    # Bright white tofu on dark unselected rows
    white_hits = _has_isolated_box(gray > 210)
    # Dark solid tofu on yellow/amber selected row (exclude dark rows outside highlight)
    yellow = (roi[:, :, 0] > 180) & (roi[:, :, 1] > 140) & (roi[:, :, 2] < 80)
    dark_on_yellow = np.zeros_like(gray, dtype=bool)
    for y in range(h):
        if yellow[y].sum() > 200:
            dark_on_yellow[y] = gray[y] < 60
    dark_hits = _has_isolated_box(dark_on_yellow)
    assert white_hits == 0 and dark_hits == 0, (
        f"Detected missing-glyph boxes in {path}: white={white_hits}, dark={dark_hits}"
    )


def main():
    blob = (OUT / "WL.PAT").read_bytes()
    info = json.loads((OUT / "static.json").read_text())
    assert sha256(blob).hexdigest() == info["sha256"]
    work = Path(tempfile.mkdtemp(prefix="m15-", dir=ROOT.parent / "zfc-qemu/.local"))
    disk = work / "boot.img"
    ui._create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
    fs = ui.Fat32Disk(disk)
    fs.mkdir_and_write("ZFC", "LUTCFG.BIN", ui.pack_lut_cfg(0, 0))
    s = ui.display_session.Session(
        work.name + "/view",
        firmware_image=ui.RESIDENT,
        sd_image=disk,
        sd_snapshot=False,
        fresh=True,
        icount_shift=6,
        device_env={
            "Z30_PATCHED_EG_SHA256": ui.RESIDENT_SHA,
            "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1",
        },
    )
    frames = []

    def frame(name):
        p = Path(s.frame(name))
        frames.append(str(p))
        return p

    def key(event):
        ui.press_key(s, event, wait=0.6)

    def read(addr, n=4):
        return int.from_bytes(s.remote.memory(addr, n), "little")

    try:
        s.run_to(ui.INIT_SLEEP_PC, seconds=90)
        cell, base = ui.wait_for_autonomous_load(s, ui.ZfcLoaderConfig(), label="m15", max_polls=80)
        assert cell == 1
        menu = base + info["offsets"]["menu_box"]
        fn = {k: base + v for k, v in info["view"].items()}
        state = fn["state"]
        assert read(menu) == 1 and read(state + 12) == 12
        assert read(state + 60) == 1 and read(state + 64) == 0 and read(state + 68) != 0
        s.input(fn["view_focal"], [state, 505])
        assert read(state + 44) == 505
        s.input(ui.PROP_SET_FN, [ui.PROP_LANGUAGE_ID, 26])
        s.input(ui.UI_LANG_SYNC_FN, [])
        s.input(ui.CLEAR_BLOCKER_FN, [])
        s.run_for(1)
        s.input(ui.START_APP_FN, [ui.APPMENU_OBJ, 1])
        s.run_for(2)
        key(ui.KEY_LEFT)
        for _ in range(10):
            if read(0xc1836624 + 22, 2) + read(0xc1836624 + 24, 2) == 7:
                break
            key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        frame("root")
        for _ in range(3):
            key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        p_view = frame("view")
        assert read(menu + 834, 2) == 963 and read(menu + 844)
        _check_no_missing_glyphs(p_view)
        # Cycle rows 1..5: pattern=1, level=2(235), hist=2(All), scope=2(Waveform), mask=1(XPAN)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 1: pattern=1
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 2: level=2 (235)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 3: hist=2 (All)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 4: scope=2 (Waveform / 波形图)
        p_s2 = frame("scope2")
        _check_no_missing_glyphs(p_s2)
        key(ui.KEY_RIGHT)  # row 4: scope=3 (Parade / 分量)
        p_s3 = frame("scope3")
        _check_no_missing_glyphs(p_s3)
        key(ui.KEY_RIGHT)  # row 4: scope=4 (False Color / 伪色)
        p_s4 = frame("scope4")
        _check_no_missing_glyphs(p_s4)
        key(ui.KEY_RIGHT)  # row 4: scope=0 (Stock)
        key(ui.KEY_RIGHT)  # row 4: scope=1 (RGB)
        key(ui.KEY_RIGHT)  # row 4: scope=2 (Waveform)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)  # row 5: mask=1 (XPAN)
        p_settings = frame("settings")
        _check_no_missing_glyphs(p_settings)
        assert read(state + 8) == 0x301 and read(state + 12) == 15
        assert read(state + 60) == 2 and read(state + 64) == 1
        assert read(0xc182a3f0) == 0xfff and read(state + 32) == 1
        # Simulated JPEG metadata in idle DCF scratch. Drive the two installed
        # EXIF entry points, including the stock descriptor indirection.
        block = read(state + 112)
        payload = bytearray(320)
        payload[24] = 1
        struct.pack_into("<HH", payload, 26, 5568, 3712)
        struct.pack_into("<IIII", payload, 112, 0x8a600000, 0x8ba00000, 5568, 5568)
        struct.pack_into("<I", payload, 192+12, block+256)
        payload[224+24] = 1
        struct.pack_into("<I", payload, 256, block+272)
        struct.pack_into("<HH", payload, 272+2, 5568, 3712)
        assert s.remote.command(f"M{block:x},{len(payload):x}:" + payload.hex()) == "OK"
        s.input(fn["view_crop_jpeg"], [state, block])
        for site, expected in ((0x102d2ad8, 5568), (0x102d2af6, 2048)):
            s.input(site, [block+288, block+192, block+224])
            assert read(block+296, 2) == expected
        # Exercise the loaded edits with synthetic file records in the idle
        # thumbnail workspace. No native gallery navigation or JPEG engine.
        obj, entry, desc, box = block+512, block+576, block+640, block+1664

        def write(addr, data):
            assert s.remote.command(f"M{addr:x},{len(data):x}:" + data.hex()) == "OK"

        write(obj, struct.pack("<4I", 1, 0, 0, desc))
        write(entry+22, b"\x03")
        fits = []
        for mw, mh, sw, sh, cls, tw, th, dw, dh in (
                (5568, 2048, 640, 224, 1, 160, 58, 720, 265),
                (5568, 2368, 640, 272, 1, 160, 68, 720, 306),
                (5568, 3120, 640, 352, 1, 160, 90, 720, 403),
                (3712, 3712, 416, 416, 4, 120, 120, 480, 480)):
            write(desc+0x398, struct.pack("<4H", mw, mh, sw, sh))
            ret = s.input(0x1033fbee, [desc+0x398])
            assert int(ret["registers"]["r0"], 16) == cls
            write(box, struct.pack("<4H", 0, 0, 720, 480))
            s.input(0x103ae41c, [box, desc, 0, 0])
            assert read(box+4) == dw | (dh << 16)
            assert read(box) == (720-dw)//2 | (((480-dh)//2) << 16)
            s.input(0x1033fa7c, [obj, entry, 1])
            assert read(desc+0x39c) == tw | (th << 16)
            fits.append(dict(main=[mw, mh], lcd=[dw, dh], thumbnail=[tw, th]))
        # Go back to root -> row 0 (Status) to trigger VIEWLOG.BIN export
        key(ui.KEY_LEFT)
        for _ in range(3):
            key(ui.KEY_UP)
        key(ui.KEY_RIGHT)
        frame("status")
        # Verify real GUI pool handle (if allocated) translates via 0x1021553E without fault
        gui_handle = read(0xc1823d9c + 4)
        if gui_handle:
            s.input(0x1021553e, [gui_handle])
    finally:
        s.close()

    fs = ui.Fat32Disk(disk)
    assert fs.read_file("ZFC", "WL.LOG").startswith(b"S=01\r\n")
    cfg = struct.unpack("<4I", fs.read_file("ZFC", "VIEWCFG.BIN"))
    assert cfg[0] == 0x32574556
    assert cfg[1] == (1 | (2 << 8) | (1 << 16))  # focal=1, scope=2(Waveform), mask=1(XPAN)
    assert cfg[2] == (1 | (2 << 8) | (2 << 16))  # pattern=1, level=2, hist=2
    assert cfg[3] == (0xa55a5aa5 ^ cfg[1] ^ (((cfg[2] << 7) | (cfg[2] >> 25)) & 0xffffffff))
    vlog_raw = fs.read_file("ZFC", "VIEWLOG.BIN")
    assert len(vlog_raw) == 96
    vlog = struct.unpack("<24I", vlog_raw)
    assert vlog[0] == 0x32574556 and vlog[2] == 505 and vlog[7] == 15
    assert vlog[19] == (5568 | (2048 << 16)) and vlog[20] >= 2
    assert vlog[21:24] == (5568 | (3712 << 16), 5568 | (2048 << 16), 1)
    dev = (s.out / "devices.log").read_text(errors="replace")
    assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
    result = dict(
        passed=True,
        camera_verified=False,
        sha256=info["sha256"],
        bytes=len(blob),
        scenarios=[
            dict(
                boot="S=01",
                page=963,
                rows=6,
                frames=frames,
                simulated_mm10=505,
                simulated_playback_fits=fits,
                simulated_exif=[5568, 2048],
                zebra=1,
                threshold=235,
                histogram_mask=15,
                scope=2,
                mask=1,
                viewlog_bytes=len(vlog_raw),
                unmodeled=0,
                copy_reject=0,
            )
        ],
    )
    (OUT / "qemu.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
