"""JP5: use a synthetic grid and stock parameter conversion in private QEMU RAM."""
import json
from pathlib import Path
import struct
import sys
import tempfile

from verify_photo_observer_qemu import (QEMU, RESIDENT, RESIDENT_SHA, LANGUAGES, build_kernel,
                                        build_card_patch, digest, drive, run, verify_build)
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.photo_observer import PREPARE_CO
from zfc_prism.loader.photo_samples import (EMPTY, ER_BASE, WIDTH, HEIGHT, PLANE_BYTES, POINTS,
                                           decode_grid, install_photo_samples)
from zfc_prism.platform.zfc_181 import BASE


def export_name(count):
    return f"JP5_{count:02X}.BIN"


def stimulus(guest, controls=None, *, extra_exif=False):
    """No camera buffer is present. Provide only synthetic values at the sampled offsets."""
    deltas = {}
    if controls:
        _, deltas = drive(guest, controls)
    cfg = ZfcLoaderConfig()
    desc = int(guest.input(cfg.pool_alloc, [512, 0])["registers"]["r0"], 16)
    assert desc
    try:
        y = 0xF6BAE800
        c = y + PLANE_BYTES
        params = desc+192

        def put(addr, buf):
            assert guest.remote.command(f"M{addr:x},{len(buf):x}:" + buf.hex()) == "OK"

        def prepare(width):
            data = struct.pack("<BBHH6x4I", 1, 0, width, HEIGHT, WIDTH, WIDTH, y, c) + bytes(132)
            put(desc, data)
            put(params, bytes(184))
            guest.input(PREPARE_CO, [desc, params])
            assert guest.remote.memory(desc, len(data)) == data
            native = guest.remote.memory(params, 184)
            assert struct.unpack_from("<HH", native, 0x1a) == (width, HEIGHT)
            assert struct.unpack_from("<4I", native, 0x70) == (y, c, WIDTH, WIDTH)

        prepare(WIDTH-2)
        grid, saved = [], {}
        for i, (x, row) in enumerate(POINTS):
            values = tuple((i * step + k) % 256 for step, k in ((3, 11), (5, 22), (7, 33), (11, 44)))
            grid.append(values)
            for address, part in ((y, values[:2]), (c, values[2:])):
                position = address + WIDTH * row + x - 2
                saved[position] = bytes([211, 133, *part, 55, 217])
                put(position, saved[position])
        prepare(WIDTH)
        if extra_exif:
            prepare(WIDTH)  # later submissions cannot replace the first observation
        assert all(guest.remote.memory(pos, len(raw)) == raw for pos, raw in saved.items())
        return [dict(descriptor=desc, plane0=y, plane1=c, grid=grid)], deltas
    finally:
        guest.input(cfg.pool_free, [desc])


def main():
    out = Path(tempfile.mkdtemp(prefix="jp5-grid-", dir=QEMU/".local"))
    print(out, flush=True)
    stock = (QEMU/".local/firmware/eg1985_018100.bi").read_bytes()
    blob, patch = build_card_patch(stock, features=[install_photo_samples])
    resident = RESIDENT.read_bytes()
    assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed
    for edit in patch.edits:
        start = edit.address - BASE
        assert resident[start:start+len(edit.expected)] == edit.expected
    (out/"grid.wlcp").write_bytes(blob)
    probe = sys.modules[__name__]
    revisit = run(out, blob, *LANGUAGES[1], revisit=True, probe=probe)
    control = run(out, blob, *LANGUAGES[0], controls=build_kernel(out), probe=probe)
    cases = [run(out, blob, *language, probe=probe) for language in LANGUAGES]
    assert len({case["menu_sha256"] for case in cases}) == 3
    empty = run(out, blob, *LANGUAGES[0], empty=True, probe=probe)
    report = dict(scope="synthetic grid, stock IMPJPGCO conversion, no sensor or DMA",
                  bytes=len(blob), sha256=digest(blob), resident_sha256=RESIDENT_SHA,
                  qemu_sha256=digest((QEMU/".build/build/qemu-system-arm").read_bytes()),
                  cases=cases, empty=empty, control=control, revisit=revisit)
    path = out/"summary.json"
    path.write_text(json.dumps(report, indent=2)+"\n")
    print(path, digest(path.read_bytes()))


if __name__ == "__main__":
    main()
