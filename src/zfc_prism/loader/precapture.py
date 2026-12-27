# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""WLCP v2 pre-release observers and single-owner JPEG task interposers."""
from hashlib import sha256

from ..assembly import assemble, constant, invoke, jump
from ..platform.fonts import hans_codepoints, missing_hans_glyphs
from . import sdk_entry_copy, view_assist
from .menu_framework import install_menu_framework

LABELS = (("Pre-release", "预拍摄"), ("Off", "关闭"), ("Measure", "仅测量"),
          ("Pre 3", "预拍 3 张"), ("Pre 5", "预拍 5 张"))
KEYS, INPUT, ENTER, LEAVE, SAVE = 0x101F27D8, 0x10209F88, 0x100A6EB6, 0x100A6F10, 0x1009FCB4
OSD = 0x1032402E
SITES = {KEYS: "a4f5c6762a68301d", INPUT: "2de9fc47684a0e46",
         ENTER: "ff4d2146fd486a699047", LEAVE: "e74821466a69401c9047", SAVE: "0020394605f13002"}
# Range digests cover complete routines, literal pools and configuration data.
WINDOWS = {
    0x10209B48: (0x7C, "5aa0cc16e196048d5326fdf39495fdb8d8fa10ebd8f8d520691d8f3b4dc4e08f"),  # native stop
    0x1020B3D2: (0x18, "f5ae670e400a20df8b3af7d25600c61a6d5ef6c8757faa2754c9a154403a546f"),  # SDK stop
    0x1020C2B0: (0x88, "8009d2d0fe934c44238f8d80569b5fb5c3362424debc113f88fc85c214807d1f"),  # stage setters
    0x1020C5FC: (0x8A, "fd488c0822b23e0a4ee94bcc463fb7826c3c2366fd0366d0af90379ec0b69019"),  # terminal and callback 46
    0x100A764A: (0x60, "30064d8f18dc5ec5dd64bcd3d77a131c692785479357a0e02358e24c47419952"),  # owner +324 allocation
    0x1009F9A6: (0x12, "99b748a9391fc9016a354ca7764d04143b2a5ee8c50302f973059697d6a26cd7"),  # info +e7
    0x100A118E: (0x12, "513434eb7ecf228a2cb6452a3fb8ea78f7f877c5859dfd249411e259db973474"),  # info +220
    0x10141516: (0x4A, "c3129b8c0264b8fa6640041fedeee383b0b83305971b50a2db682759005534f6"),  # format == 3
    0x102B0844: (0x78, "ef982cb1935bd68be93d3d1b92d97c4a6279d1563a986097109e33e944bb423b"),  # dimensions and info +33c
    0x10493562: (0x24, "48568106f8b7cff63a6ec5d39545d3b7599dffe6b31ff684c9bb66633d885791"),  # DX / square / wide property dispatch
    0x1153B648: (0x70, "994829a8be4f9b3fd8794a337d82f18e91b644290838ee59804e740d86445b41"),  # area controls
    0x1153C7AC: (0x54, "3b65df6eb44c0937b14fb09db6c92a263266128f5024afbe821f4e6268aa463d"),  # white balance controls
    0x10197DDC: (0xC, "2433fef260a0488bf7bab034f91b0bc955a2c558eca9ff7aa9bbb53c57a0e3c2"),  # M14 silent attribute wrapper
    0x1015B6A4: (0xC, "f9a865583832888afe1c04f3da8bb8aacbade66b5a4b36b7329a6f0b30a8d608"),  # release drive
    0x10065B04: (0xC, "0b36e95302f84d7297dfa0d3994da104385c45e2e80c3b63cec4a544e4af3ef2"),  # destination
    0x1020A7A8: (0x70, "14cad2589668cf4704275845779e6d8c4776c4920688c6ebc3f7c5895d7f7a21"),  # drive and settings
    0x10063AE4: (0xC, "4fc50e439e872dfb91e0f03fd4efbe3b7082da908ac1725c933182c8e55ceba3"),  # attribute 182b
    0x101F2B40: (0x4, "1ecb607074bf811dd7b1e322c38900eda1f438f093dba573c2ec3716a4ff1dbc"),  # key bank
    0x100633B8: (0x4, "c0cce95ec7b0e1ac9721533489ef2caf70f1c4e94101cf5e0626d6aeca273e0a"),  # AF field base
    0x10061348: (0x4, "d7f1723474f4aecf1f964e6990a9a2ffaae2015944ef20b59ccea40a82818d06"),  # callback vector
    0x101B7AA8: (0x38, "94a42841f984a0c5c82766974cdcfc7eb167da61d0d0f52ee24f736d0cb3c8b0"),  # bounded append
    0x1002C1E4: (0x58, "9020d2374567c7030b44d74942b06bc87e2cd20eefa0b7a5b8a4d6721f3221d6"),  # ARM cache
    0x10060F40: (0x38, "27b02e21db5b579e8c8386a99a019821af64dae7a32e586c8bb387452be56f03"),  # callback slots
    0x1006310E: (0xE, "124d0d4a9dd4f5c7b26582f53ccf75887d8bbb78639ad5e6a42683612368e9dd"),  # AF getters
    0x1009FC44: (0xC8, "794a2698c9cc72bb49e5fbfbc1e7b3c9f3b292f19fb44f3ff8af5a295a4d2684"),  # single file
    0x100A6EB6: (0x406, "771349874db07ca14abe8103b2c3f1200a1e95625182cf7abe42401eca8dd3cb"),  # file task
    0x100CC078: (0x574, "61be58117c9346c72cb8267cc1389778808e35a69e669e7022d770573b02e13e"),  # pool manager
    0x1013FC92: (0x18E, "93085ac3ed5cd9950af8e39d4d28fa207d61cb7ef339c80038dad3a6d9cb6427"),  # pool selection
    0x101459B4: (0xA, "8012ac98b3d772e50db9370e8665392a210db4eafb2e2d0dc30d70bac069a193"),  # stock work
    0x101875D2: (0x1A, "f00d4acf20999418b6b22f731f97d1f95f36658d4a6c96fc8a4c2edeef09d69a"),  # attribute
    0x10198112: (0xA, "9b5b8e4cbda23eae6cdbaf138f459cc08d878390d3e127701e2376d306db047a"),  # media
    0x1019890C: (0x28C, "699d09ac56cd2dbdaa7e9841260a6cb24c6796caef30469726ae3f6b7c140771"),  # memory, event and task wrappers
    0x101A22C4: (0x27C, "9087b80c39b3f1f49ae13077d2209bc2653aaf9748763bbd0cb50ecde7074745"),  # variable blocks
    0x101B806E: (0x176, "5ce93b3f049681b7fe813e5ac7b2704cc64d380c22465bb5a08d34e4fa371435"),  # CRD writer
    0x101D6708: (0x18, "339348a03d3ef8d859608f888f738f90e56b784721bca8724fabd7afba07fe34"),  # timer
    0x101F27D8: (0x1A, "558b15a6d3b80e155f94f41fefa5ff3066fd18b0ab72cb33ef100f1eb1f0840a"),  # SW0
    0x101F2CEC: (0x84, "84244de649ae070dde54846137d19de3388b1eef95f64747d6db1e8fbc43a986"),  # snapshot
    0x10209E96: (0x46A, "c52bab460889725ea4efb8e278e988904cbdf99f6a775d219f93b5dd44ab4e6f"),  # count and terminal events
    0x1020C338: (0x2C0, "b23a8ab561618a0651dfb94fdd46d285250d823b306719ce1d91dafbbe0fd755"),  # capture state
    0x10216F52: (0xD8, "4efd782ec8cc156a2d1741461538f61171491f97a567fc64794a12fe8a315393"),  # task create and start
    0x102AE7CC: (0x20, "f2b8caeb9e8714ab577f311998a82f2f48f458300b5449e7eff4385fbf266064"),  # drive
    0x102B07F4: (0x50, "95c1c3c1ec1e6a4612244f0068b0725d5f4d6890ee8f6c69616d0d383c0ff64b"),  # index
    0x102B485C: (0x8A8, "ec71eed4e8ad5232d9df501c37985a6a4511b7aef29992067c42c3a51d7d405d"),  # segments, filler and DCF finalizer
    0x102C63D4: (0xC0, "db4ba17e9bcb210af9fa07fa894d8040dfda53d583dcf9723a39f42e79483de1"),  # config IO
    0x1033747E: (0x1E, "29a1154eb1f8147bf5442b5b0b152092e67ba7f24e22b17340161fa8f3e623cc"),  # drive and format
    0x1033CF50: (0x18, "1f6a7bced3a7850daae03a5daa483cdfb270cc24478a6a8c4a59d9dcda070534"),  # save dispatch
    0x103622C6: (0xB0, "c00a29c434eda47373e9ecfba29ce83fc06df56535c8de87794a5aba252110a0"),  # media check
    0x10459B00: (0x4F0, "f33a0eaf7749e451dece6859b7de382b80a398e85434c5735404261d31691c19"),  # DCF
    0x104936FA: (0x2C6, "5a81458da6d8ce4f977be887dd458151a43fd5ab49fdd525cad0af1245813c17"),  # auto WB, excluded
    0x11687014: (0x4, "fb06679d51cb2e715f332e452622e152d6a5fb6cb0eda7f7b5d8216b67c650e8"),  # pool 16 pointer
    0x11687764: (0x18, "78f65c035e26aa4cf0c1c9f1435642ee5a7d36f8a0d1d9871a4827fe5021c6c4"),  # pool 16 descriptor
}


def check(stock):
    for start, (length, digest) in WINDOWS.items():
        off = start - 0x10020000
        if sha256(stock[off:off+length]).hexdigest() != digest:
            raise ValueError(f"C 1.81 window changed at {start:#x}")
    # Resolve English labels from C 1.81 rather than assuming the Z30 key.
    def word(va):
        off = va - 0x10020000
        return int.from_bytes(stock[off:off+4], "little")

    for row, item, label in ((0x1153B648, 0x1556, "DX"), (0x1153B680, 0x173C, "1:1"),
                             (0x1153B69C, 0x17AD, "16:9"), (0x1153C7AC, 0x1561, "Keep white")):
        assert word(row + 24) == item
        index = 0x10FAAE3C + word(row)*4
        start = 0x10FACD00 - 0x10020000
        text = stock[start+word(index):start+word(index+4)].decode("utf-16le")
        assert text.startswith(label)
    assert not missing_hans_glyphs("".join(s for _, s in LABELS), hans_codepoints(stock))


def install(plan, kernel, symbols, standalone=None):
    plan.alloc(bytes(-plan.address % 64))
    state = plan.alloc(bytes(16384), name="pre_state")
    cpu = plan.alloc(kernel, name="pre_kernel")
    f = {name: cpu + offset for name, offset in symbols.items()}
    plan.features["precapture"] = f
    f["state"] = state
    path = plan.alloc(b"A:\\ZFC\\PRECFG.BIN\0")
    ctx = constant("r0", state)

    def stub(name, asm):
        addr = plan.alloc(assemble(asm, plan.address), is_code=True, name="pre_" + name)
        f[name] = addr
        return addr

    def hook(site, name, asm):
        raw = bytes.fromhex(view_assist.SITES[site] if site == OSD else SITES[site])
        dest = stub(name, asm)
        plan.edit(site, jump(site, dest, len(raw)), "pre_" + name, expected=raw, is_code=True)

    f["sdk"] = sdk_entry_copy.add(plan) & ~1
    complete = stub("complete", f"""
        mov r1,r0; {ctx} {constant('r12',f['pc_complete']|1)} bx r12;
    """)
    plan.on_load(stub("boot", f"""
        push {{r4,lr}}; {ctx} {constant('r1',path)}
        {constant('r2',f['sdk']|1)} {constant('r3',complete|1)}
        {invoke(f['pc_init'])} pop {{r4,pc}};
    """))
    hook(KEYS, "keys", f"""
        sub.w r6,r4,#0x18c; ldr r2,[r5]; adds r0,r6,#4;
        push {{r0-r3,r12,lr}}; ldr r1,[r4]; {ctx} {invoke(f['pc_keys'])}
        pop {{r0-r3,r12,lr}}; adds r0,r6,#4; {constant('r12',KEYS+9)} bx r12;
    """)
    orig = stub("listener", f"""
        push.w {{r2-r10,lr}}; {constant('r2',0x0410007f)} mov r6,r1;
        {constant('r12',INPUT+9)} bx r12;
    """)
    hook(INPUT, "input", f"""
        mov r2,r1; mov r1,r0; {ctx} {constant('r3',orig|1)}
        {constant('r12',f['pc_input']|1)} bx r12;
    """)
    hook(ENTER, "enter", f"""
        {ctx} mov r1,r4; {invoke(f['pc_enter'])}
        {constant('r5',0xc18895a0)} mov r1,r4; {constant('r0',0x041a0030)}
        ldr r2,[r5,#0x14]; {constant('lr',ENTER+11)} bx r2;
    """)
    lp_f = plan.features.get("live_photo")
    lp_leave = (
        f"{constant('r0', lp_f['state'])} mov r1,r4; {invoke(lp_f['functions']['lp_photo'])}"
        if lp_f else ""
    )
    hook(LEAVE, "leave", f"""
        {lp_leave}
        {ctx} mov r1,r4; {invoke(f['pc_leave'])}
        push {{r0,r1}}; mov r1,r4; {constant('r0',0x041a0031)}
        ldr r2,[r5,#0x14]; blx r2; pop {{r1,r2}};
        {ctx} {invoke(f['pc_ack'])} {constant('lr',LEAVE+11)} bx lr;
    """)
    hook(SAVE, "save", f"""
        {ctx} mov r1,r4; mov r2,r7; add r3,r5,#0x30; {invoke(f['pc_intercept'])}
        cmp r0,#1; bne original;
        movs r0,#0; {constant('lr',SAVE+13)} bx lr;
    original:
        movs r0,#0; mov r1,r7; add.w r2,r5,#0x30;
        {constant('r12',SAVE+9)} bx r12;
    """)
    if standalone:
        hook(OSD, "osd", f"""
            push {{r4,lr}}; bl inner; push {{r0,r1}};
            {ctx} {invoke(f['pc_icon'])} pop {{r0,r1}}; pop {{r4,pc}};
        inner:
            push {{r4,lr}}; {constant('r0',0xc1825b01)}
            ldrb r1,[r0]; movs r0,#0; cmp r1,#0; beq lcd;
            {view_assist.resume(OSD+10)}
        lcd:
            {view_assist.resume(0x10324052)}
        """)
        empty = plan.alloc(bytes(160))
        menu = install_menu_framework(plan, *standalone, m11_arena=empty, m9_arena=empty,
                                      lv_arena=empty, install_photo_direct=False,
                                      m11_funcs=dict.fromkeys(("m11_select_slot", "m11_toggle_lv",
                                                               "m11_export_logs", "m11_get_slot_name"), 0))
        plan.on_load(menu["menu_boot"])
