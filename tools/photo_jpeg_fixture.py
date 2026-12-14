"""Software JPEG stand-in for the opt-in QEMU image input snapshot.

The guest submits its own register block. FFmpeg compresses the modeled
planes and the test calls the stock file service on a disposable FAT image.
"""
import hashlib
import subprocess

from zfc_prism.loader.card_loader import ZfcLoaderConfig


def planar_422(nv16, width, height):
    samples = width * height
    if width % 2 or len(nv16) != 2 * samples:
        raise ValueError("Expected an even-width NV16 frame with no row padding")
    return nv16[:samples] + nv16[samples::2] + nv16[samples+1::2]


def encode(nv16, width, height):
    return subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pixel_format", "yuvj422p",
        "-video_size", f"{width}x{height}", "-i", "pipe:0", "-frames:v", "1",
        "-c:v", "mjpeg", "-pix_fmt", "yuvj422p", "-q:v", "1", "-threads", "1",
        "-f", "image2pipe", "pipe:1",
    ], input=planar_422(nv16, width, height))


def decode(blob):
    return subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-f", "mjpeg", "-i", "pipe:0",
        "-frames:v", "1", "-pix_fmt", "yuvj422p", "-threads", "1", "-f", "rawvideo", "pipe:1",
    ], input=blob)


def write_virtual_jpeg(guest, data):
    """Write to the current test image via a handle owned by the firmware."""
    cfg = ZfcLoaderConfig()

    def call(fn, *args):
        return int(guest.input(fn, list(args))["registers"]["r0"], 16)

    name = b"A:\\ZFC\\CHECK.JPG\0"
    handle = call(cfg.pool_alloc, 64 + len(data), 0)
    assert handle and len(name) <= 20
    try:
        buf = bytes(44) + name.ljust(20, b"\0") + data
        for start in range(0, len(buf), 512):
            part = buf[start:start+512]
            assert guest.remote.command(f"M{handle+start:x},{len(part):x}:" + part.hex()) == "OK"
        call(cfg.fs_set_path, handle, handle+44)
        assert call(cfg.fs_open, handle, 0x301, 0) == cfg.fs_success
        fd = int.from_bytes(guest.remote.memory(handle+8, 4), "little")
        try:
            call(cfg.fd_write, fd, handle+64, len(data), handle+40)
            assert int.from_bytes(guest.remote.memory(handle+40, 4), "little") == len(data)
        finally:
            call(cfg.fd_close, fd)
    finally:
        call(cfg.pool_free, handle)


def submit(guest, context, params, y_addr, c_addr, ys, cs, width, height, result):
    """Drive both stock routines, then compare the snapshot with the expected active rows."""
    guest.input(0x1019EB94, [context, params])
    path = guest.graphics / "jpeg-input-0.nv16"
    assert not path.exists()
    guest.input(0x1019EDCA, [context])
    nv16 = path.read_bytes()
    expected = b"".join(result[base + i*stride:base + i*stride + width]
                        for base, stride in ((0, ys), (c_addr-y_addr, cs)) for i in range(height))
    assert nv16 == expected
    blob = encode(nv16, width, height)
    write_virtual_jpeg(guest, blob)
    return dict(input_sha256=hashlib.sha256(nv16).hexdigest(),
                jpeg_sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))


def check_readback(guest, disk, case):
    blob = disk.read_file("ZFC", "CHECK.JPG")
    assert blob and hashlib.sha256(blob).hexdigest() == case["jpeg"]["jpeg_sha256"]
    assert blob[:2] == b"\xff\xd8" and blob[-2:] == b"\xff\xd9"
    nv16 = (guest.graphics / "jpeg-input-0.nv16").read_bytes()
    reference = planar_422(nv16, case["width"], case["height"])
    decoded = decode(blob)
    errors = [abs(a-b) for a,b in zip(reference, decoded, strict=True)]
    assert max(errors) <= 5
    (guest.out / "CHECK.JPG").write_bytes(blob)
    case["jpeg"].update(max_decode_error=max(errors), decoded_bytes=len(decoded))
    return decoded
