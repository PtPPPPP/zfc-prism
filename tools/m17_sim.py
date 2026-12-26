# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Synthetic C 1.81 single-file requests shared by Unicorn and QEMU."""
import io
import struct

from PIL import Image

POOL, UNIT, SLOT = 0xC1DBC4E0, 0x34C800, 0xC18895C0
FILLER, TABLE = 0xC2890588, 0xC265D1E4
EPOCH, MEDIA = 7, 0x1234

CAP = 0xc18aa5d8
CALLBACK46 = 0xc23a5c04 + 4*0x46


def words(*values):
    return struct.pack(f"<{len(values)}I", *values)


def request(write, r, number, large=False):
    # A valid COM segment straddles header, bank 0, firmware filler and header 1.
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (number*20, 80, 30)).save(buf, "JPEG")
    body = buf.getvalue()[2:]
    if large:
        body = (b"\xff\xfe\xff\xfe" + bytes(65532))*17 + body
    header = b"\xff\xd8\xff\xfe\x00\x0a"
    jpeg = header + bytes([number])*4 + bytes(4) + body
    owner, info, banks, h, node, detail = [r+x for x in (0x4800, 0x5000, 0x8000, 0x8100, 0x8200, 0x8300)]
    ident, lease = number << 5, r+0x8500
    write(r+12, words(owner))
    write(r+0x7c, words(1))
    write(owner+0x320, words(1, lease))
    write(owner+0x3a4, words(info))
    write(info+0x220, b"\x03")
    write(info+0x261c, f"20261226{number:04d}".encode("ascii"))
    write(info+0x2650, bytes([0x10 + (number & 7)]))
    write(info+0x33c, bytes([2]))
    write(r+0xb0, words(ident, 0, info, banks, h, 0, len(jpeg), 0, len(body), 0, 0, 8))
    write(h, words(r+0x9000, 0, len(header), 0, 0, 0, 0, 0, 0))
    write(banks, words(node, 0, 0, node+16, 0, detail))
    write(node, words(0, 0, r+0x9100, 6, 0, 0, r+0xa000, len(body)+2))
    write(r+0x9000, header)
    write(r+0x9100, b"\xff\xd8" + bytes([number])*4)
    write(r+0xa000, b"\xff\xd8" + body)
    write(r+0x8400, words(EPOCH, r, owner, info, ident, lease, 100+number*60))
    return jpeg
