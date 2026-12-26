# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Adobe crop on the original Z fc DX plane, following the shared grain writer."""
from ..assembly import constant, invoke

AREA_KEY, DX = 0x403, 0
CRS = "http://ns.adobe.com/camera-raw-settings/1.0/"
SIZES = ((5568, 2048), (5568, 2368), (5568, 3120), (3712, 3712))


def crop_box(size):
    width, height = 5568, 3712
    jpeg_w, jpeg_h = size
    left = (width - jpeg_w) / 2 / width
    top = (height - jpeg_h) / 2 / height
    return left, top, 1 - left, 1 - top


def crop_xml(profile):
    left, top, right, bottom = crop_box(profile)
    values = (('HasCrop', 'True'), ('CropTop', f'{top:.6f}'), ('CropLeft', f'{left:.6f}'),
              ('CropBottom', f'{bottom:.6f}'), ('CropRight', f'{right:.6f}'),
              ('CropAngle', '0'), ('CropConstrainToWarp', '0'))
    body = ''.join(f'<crs:{k}>{v}</crs:{k}>' for k, v in values)
    text = f'<rdf:Description rdf:about="" xmlns:crs="{CRS}">{body}</rdf:Description>'
    assert '%' not in text  # used directly as the append format string
    return text


def after_close(plan, mask):
    # Allocate the strings before the caller takes the hook address.
    xml = [crop_xml(size).encode("ascii") + bytes(1) for size in SIZES]
    table = plan.alloc(b"".join(plan.alloc(x).to_bytes(4, "little") +
                                len(x).to_bytes(4, "little") for x in xml))
    return f"""
        ldr r0,[r7,#8]; cmp r0,#0; bne crop_out;
        {constant('r0',mask)} ldr r0,[r0]; subs r0,#1; cmp r0,#3; bhi crop_out;
        {constant('r1',table)} add r1,r1,r0,lsl #3;
        ldr r2,[r1,#4]; ldr r3,[r7,#4]; cmp r3,r2; blo crop_out;
        push {{r1,lr}};
        movw r0,#{AREA_KEY}; {invoke(0x1045d964)}
        pop {{r1,lr}}; cmp r0,#{DX}; bne crop_out;
        ldr r1,[r1]; mov r0,r7; {invoke(0x101b8088)}
    crop_out:
    """
