# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
# See licenses/Wonder-Lantern.txt, licenses/Z30-MIT.txt and THIRD_PARTY_NOTICES.md.
"""C 1.81 SD-only capture options. All reads in hot hooks are from owned RAM."""
import struct

from ..assembly import assemble, constant as c, invoke, jump
from . import capture_af as af, capture_native as native

MODE_TABLE = 0x10717144
SLOW_MS = 300_000  # 5x playback fits inside the Z fc's 1,799 s normal duration.
PAGE_OFFSET = 1424
STATE_OFFSET = PAGE_OFFSET + 52
LABELS = (
    ("Capture options", "拍摄选项"), ("Video bitrate", "视频码率"),
    ("Slow motion", "慢动作时间"), ("Video rotation", "视频旋转"),
    ("NEF compression", "NEF压缩"), ("LCD red display", "LCD红光显示"),
    ("MTP fast list", "MTP文件加速"), ("AF frame colour", "对焦框颜色"),
    ("Standard", "标准"), ("Balanced", "均衡"), ("High quality", "高品质"),
    ("3 min", "3分"), ("5 min", "5分"), ("Compressed", "压缩"),
    ("Uncompressed", "不压缩"), ("Full 100%", "全屏100%"), ("Full 55%", "全屏55%"),
    ("Full 28%", "全屏28%"), ("Menu 100%", "菜单100%"), ("Menu 55%", "菜单55%"),
)

# Each window ends on an instruction boundary, including sites at 2 mod 4.
SITES = {
    0x103544C4: "38b50c466946fff787ff",
    0x102A041E: "8a681348012a16d00a69",
    0x102A02B2: "8868012812d092f84800",
    0x1029F560: "816859b9006948b9",
    native.CONFIGURE: native.CONFIGURE_PREFIX.hex(),
    native.VIDEO_MATRIX_COPY: native.VIDEO_COPY_PREFIX.hex(),
    native.BUILDER: native.EXPECTED_PREFIX.hex(),
    0x101E510C: "c1788af85a120179",
    0x101523CE: "90f8521280f82412d4f8a403",
    0x10152736: "95f8520286f8240095f85102",
    0x1015E672: "90f8521280f824120198",
    0x1014240E: "70b500250c46dcb00646",
    0x1039CD32: "924902eb420303ebc202",
    0x10299644: "2de9ff4f424a0d46",
}


def check_stock(image):
    for addr, data in (
        (native.MATRIX_ADDRESS, native.EXPECTED_MATRIX),
        (0x102EC5BA, bytes.fromhex("24220ba904f209105cf16fff")),
        (0x103543DC, bytes.fromhex("10b5047806224378")),
        (native.GET_ORIENTATION, native.ORIENTATION_PREFIX),
        (native.MEMCPY, bytes.fromhex("10402de9202052e2")),
        (native.HANDLE_TO_FILE, bytes.fromhex("7cb505461ef089fe")),
        (native.ACQUIRE_RECORD, bytes.fromhex("10b5044646f6e9fe")),
        (native.RELEASE_RECORD, bytes.fromhex("10b5040010d047f6")),
        (0x1059C9F8, struct.pack("<I", native.COUNT_ONLY - 0x7c)),
        (0x1039CF7C, struct.pack("<I", af.TABLE)),
        (0x10354508, struct.pack("<I", MODE_TABLE)),
        (0x102A0470, struct.pack("<I", 180000)),
        (0x1027F818, bytes.fromhex("2de9f74fdff8ec83")),
        (0x1027FC18, struct.pack("<I", 0xC1808170)),
        (0x10299754, struct.pack("<I", 0x20141000)),
    ):
        if image.read(addr, len(data)) != data:
            raise ValueError(f"Capture dependency mismatch at {addr:#x}")


def rate_profiles(image):
    # Only the eight high-quality rows change. Keep native timing, GOP and 720p rows.
    pairs = [image.read(MODE_TABLE + i*28 + 20, 8) for i in range(30)]
    profiles = bytearray()
    for uhd, fast, normal in (((168, 140), (84, 70), (48, 40)),
                              ((200, 168), (108, 90), (72, 60))):
        edited = pairs.copy()
        for i in range(0, 16, 2):
            before, after = ((144, 120), uhd) if i < 6 else (
                ((56, 48), fast) if i < 10 else ((28, 24), normal))
            if struct.unpack("<II", pairs[i]) != tuple(x*1000000 for x in before):
                raise ValueError(f"Unexpected stock bitrate row {i}")
            edited[i] = struct.pack("<II", *(x*1000000 for x in after))
        profiles.extend(b"".join(edited))
    return bytes(profiles)


def resume(addr):
    # Mid-function hooks can have a live ip and APSR.
    return f"push {{r3,r4}}; {c('r3', addr | 1)} str r3,[sp,#4]; pop {{r3,pc}};"


def install(plan, menu):
    check_stock(plan.image)
    box = menu["menu_box"]
    state = box + STATE_OFFSET
    path = plan.alloc(b"A:\\ZFC\\CAPCFG.BIN\0")
    wire = plan.alloc(bytes(128))
    plan.put(state + 8, struct.pack("<II", path, wire))
    rates = plan.alloc(rate_profiles(plan.image))
    table = plan.alloc(af.edited_table(plan.image.read(af.TABLE, 29*22)))
    matrices = plan.alloc(b"".join(native.POSE_MATRICES))
    result = dict(state=state, rates=rates, table=table, matrices=matrices)

    def hook(site, name, code):
        at = plan.address
        raw = assemble(code, at) if isinstance(code, str) else code
        plan.alloc(raw, name="capture_" + name, is_code=True)
        expected = bytes.fromhex(SITES[site])
        plan.edit(site, jump(site, at, len(expected)), "capture_" + name, expected, is_code=True)
        result[name] = at

    hook(0x103544C4, "bitrate", f"""
        push {{r3-r7,lr}}; mov r4,r1; mov r1,sp; {invoke(0x103543DC)}
        ldrb r5,[sp]; cmp r5,#29; bhi done;
        movs r2,#28; mul r0,r5,r2; {c('r1', MODE_TABLE)} add r1,r0;
        mov r0,r4; {invoke(native.MEMCPY, thumb=False)}
        {c('r1', state)} ldrb r6,[r1]; subs r6,#1; cmp r6,#1; bhi done;
        movs r0,#240; mul r0,r6,r0; {c('r1', rates)}
        add r1,r0; add r1,r1,r5,lsl #3;
        ldr r0,[r1]; ldr r2,[r1,#4]; str r0,[r4,#20]; str r2,[r4,#24];
        done: mov r0,r4; pop {{r3-r7,pc}};
    """)
    # Preserve the separate +0x10 special-mode restriction and media-type tests.
    enabled = f"{c('r0', state+1)} ldrb r0,[r0]; cmp r0,#1;"
    hook(0x102A041E, "duration", f"""
        ldr r2,[r1,#8]; cmp r2,#1; bne normal;
        ldr r2,[r1,#16]; cmp r2,#1; beq stock;
        {enabled} bne stock; {c('r0', SLOW_MS)} bx lr;
        stock: {c('r0', 180000)} bx lr;
        normal: {c('r0', 180000)} ldr r2,[r1,#16]; {resume(0x102A0428)}
    """)
    hook(0x102A02B2, "file_count", f"""
        ldr r0,[r1,#8]; cmp r0,#1; bne media;
        {enabled} beq media; movs r0,#1; {resume(0x102A02DE)}
        media: ldrb.w r0,[r2,#0x48]; {resume(0x102A02BC)}
    """)
    hook(0x1029F560, "large_file", f"""
        ldr r1,[r0,#8]; cbz r1,other;
        {c('r1', state+1)} ldrb r1,[r1]; cmp r1,#1; bne skip;
        other: ldr r0,[r0,#16]; cbnz r0,skip; {resume(0x1029F568)}
        skip: {resume(0x1029F57C)}
    """)
    hook(native.CONFIGURE, "orientation", native.configure_wrapper(plan.address, matrices, state+2))
    hook(native.VIDEO_MATRIX_COPY, "tkhd", native.copy_wrapper(plan.address))
    hook(native.BUILDER, "mtp", native.mtp_wrapper(plan.address, state+5))

    # The source record uses a different base than the shot object. The latter
    # uses 0x252 -> 0x224 on C 1.81, eight bytes earlier than on the Z30.
    for site, name, head, apply, tail in (
        (0x101E510C, "nef_source", "ldrb r1,[r0,#3];", "mov r1,r3;",
         "strb.w r1,[sl,#0x25a]; ldrb r1,[r0,#4];"),
        (0x101523CE, "nef_shot", "ldrb.w r1,[r0,#0x252];", "mov r1,r3;",
         "strb.w r1,[r0,#0x224]; ldr.w r0,[r4,#0x3a4];"),
        (0x10152736, "nef_request", "ldrb.w r0,[r5,#0x252];", "mov r0,r3;",
         "strb.w r0,[r6,#0x24]; ldrb.w r0,[r5,#0x251];"),
        (0x1015E672, "nef_alt", "ldrb.w r1,[r0,#0x252];", "mov r1,r3;",
         "strb.w r1,[r0,#0x224]; ldr r0,[sp,#4];"),
        (0x1014240E, "nef_snapshot", "", "cbz r1,stock; strb.w r3,[r1,#0x224];",
         "push {r4-r6,lr}; movs r5,#0; mov r4,r1; sub sp,#0x170; mov r6,r0;"),
    ):
        hook(site, name, f"""
            {head} push {{r2,r3}}; mrs r2,apsr;
            {c('r3', state+3)} ldrb r3,[r3]; cmp r3,#1; beq compressed;
            cmp r3,#2; bne stock; movs r3,#0; b put;
            compressed: movs r3,#2; put: {apply}
            stock: msr apsr_nzcvq,r2; pop {{r2,r3}}; {tail}
            {resume(site+len(SITES[site])//2)}
        """)
    hook(0x1039CD32, "af", f"""
        {c('r1', state+6)} ldrb r1,[r1]; cmp r1,#1;
        {c('r1', af.TABLE)} bne stock; {c('r1', table)}
        stock: add.w r3,r2,r2,lsl #1; add.w r2,r3,r2,lsl #3; cmp.w ip,#5;
        {resume(0x1039CD3C)}
    """)
    # Supply the fifth (blue) pointer on the native stack. The C helper makes
    # private 33-entry tables only for LCD full-screen modes.
    stock = plan.address
    plan.alloc(assemble(f"""
        push.w {{r0-r11,lr}}; {c('r2', 0x20141000)} mov r5,r1;
        {resume(0x1029964C)}
    """, stock), name="capture_gamma_stock", is_code=True)
    plan.put(state + 16, struct.pack("<I", stock | 1))
    hook(0x10299644, "gamma", f"""
        push {{r4,lr}}; sub sp,#8; ldr r4,[sp,#16]; str r4,[sp];
        {c('r4', state)} str r4,[sp,#4]; {invoke(menu['funcs']['capture_gamma'])}
        add sp,#8; pop {{r4,pc}};
    """)
    result["stock_gamma"] = stock
    plan.features["capture"] = result
