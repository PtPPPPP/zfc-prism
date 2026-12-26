# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""C 1.81 portrait, native AF handoff and live timing. No EVF coordinate injection."""
from hashlib import sha256
import struct

from ..assembly import assemble, constant, invoke, jump
from ..platform.fonts import hans_codepoints, missing_hans_glyphs
from . import m9, view_assist
from .menu_framework import install_menu_framework
from .precapture import OSD

DETECT, SEARCH, DRIVE, TIMING = 0x101932CC, 0x10073986, 0x100F79B0, 0x10117794
SITES = {DETECT: "70b50d461446f022", SEARCH: "d9f81800012838d1fd4f",
         DRIVE: "2de9f04104464820", TIMING: "7cb50546a949a94c"}
LABELS = (("Focus and view", "对焦与显示"), ("Skin smoothing", "人脸平滑"),
          ("Low", "弱"), ("Medium", "中"), ("High", "强"), ("3D tracking", "3D 跟踪"),
          ("Focus limit", "对焦限位"), ("Set near", "设近限"), ("Set far", "设远限"),
          ("Clear", "清除"), ("Starlight", "星光视图"), ("No lens data", "未识别镜头"))
WINDOWS = {
    0x1208A894: (0x40, "57b1018230a83134847614fc421c6f3243d882050af6eb1b13ea5bc2d9fd8fe4"),  # scatter LCD bank +4000
    0x100719F0: (0x4, "6e386893c36cd4545ca56f45833c89815822b3c0786fda91382ea063a053a201"),  # AF object
    0x1007160E: (0xC, "6c2cec821ac9f275d045c4cababba5e536d39bcc493202d4649ecc4c1a9b09e9"),  # subject pointer subtraction
    0x100F7302: (0x2, "002cc17c58c5a7e85b14f24735fa880ee9c4f098bcc7acc82300db66f38fff91"),  # command tail
    0x100F6CB2: (0x4, "eaf0da40fe05b4ef52a4fec4d05f04c3449669d45ad668ad6d9d523d0d13df9d"),  # command return
    0x10078DEC: (0x8, "584ef4207d8e98802af3c24c48310709a3d17d27a047a2e5c93757a973308080"),  # AF state
    0x10077978: (0x8, "70fc64a259320d3f508efdc01c7aad0663b69dd9c5622fdd36e33777613dc915"),  # OK object and state
    0x10071D3E: (0x28, "e488d452a01fd412a5882554fcf5836b1877eb22b1a4da0166d56a43ea993e25"),  # detector caller
    0x101932CC: (0x30, "a4ff1a67a88fdb1e837d0952124091023163cfb7ead4b39f345f3440157642c7"),  # copy and sample
    0x101934CC: (0xC, "83a3d77d80ad63b4874228c651504528e08af32b4d65aa13183b7f0196e6ab48"),  # sample destinations
    0x10071612: (0x80, "934462e3ba85b111cd5e134f173022b7e55907efc3685377a3230bf895c3e92b"),  # AF base
    0x100735B0: (0x48, "bddd893e2228a1a82b1c9213abd93e6f560fc6e39c344f65d5d0436e80dedeae"),  # center and extent to rect
    0x100737AC: (0x256, "4e8b8588c6d7a17dca57e91cb903e8fe3955aca5987bcecfb5d6e68aa3cde181"),  # state dispatch, table walk, ID and state transition
    0x10073CAA: (0x280, "c3c698438a957f3815445ad796731707c5f6182b322678c8acb91ddb57abdca5"),  # touch, grid conversion, kind and stride
    0x10074164: (0x280, "44a18903824afda97795a4709923fa41aae1df6901c814a6056fdab7077f7c9e"),  # native 203/206 and loss
    0x1007445E: (0x54, "d9785475572dbc88c9419d09ec8917fc96550473b4fd3d305087034ebefe7a8c"),  # grid
    0x100775A2: (0xB0, "7a58f6a781983a35ae695f2c67ed2496d8e22e342a98b724dfbf652dc3e624b3"),  # start and reset
    0x10078ABC: (0xB0, "2740224ac329e55839b911acece8ce0e46bbc0b5432349c0a52574d31252f580"),  # reset, point test and grid
    0x10078DF4: (0x4, "dcb4b57e3e4ec2b573991c5dee28c6343ef6dff99907afc838ab2947b4ee8cb2"),  # subject base
    0x100AFD28: (0x44, "52ea349d0da12c2314ff950bdfe5b2d1bdcd836e75d431f1be19822ddd335f52"),  # table producer
    0x10236134: (0x80, "ff3ae30aad6696ce214aa2850ee5a3d45ac4189b34175d5918621612b1c2fb5f"),  # point and transform
    0x1042310C: (0x72, "47f6cb443756795105fa14e8c62f45c251592b5115cf21dbe7f66b5efdec83a5"),  # AF area and submode keys
    0x1048B35C: (0x56, "f2e25c65261ec2969394b995bd7412b51960c0265eda2d04501c73c1e9123b03"),  # photo submode
    0x1045D964: (0x30, "cb2526161a1765cb4cc1cbc1c6a8471f52a309e0d1fb9b5cc643954220ce0689"),  # getter
    0x1039CD32: (0x24E, "444ccf09d2effc426a3dcfb84546827a95d4bbe2bd165d1287c9a88c61f59106"),  # Batch 1 color and frame selector
    0x1072B78C: (0x27E, "a61a80b875c77e43398bdde0b375710f56a4af3ddcd7a4c423d50dcb18a5bfb4"),  # stock palette
    0x1046F500: (0x28, "0252d76ccb218e88eab61984c58b649190c8e7c2a958ef92fac52848730d7357"),  # frame rendering
    0x100F79B0: (0x6A, "3258fe25113dd6d77363410d15973f67f8a976ff63f1fcdfdcfd43e9f59f28a3"),  # command 48 pack
    0x100F7C88: (0x4, "9ae2d7adf7e05a2a0c93f05bc61766de2840a7ed48d8f9c07e01b929849440e2"),  # command counter
    0x100FB5DA: (0x20, "e80270a783f9c2b5f0eec7156977119e1dfb986a4d20011c52b5d90f992a7805"),  # drive dispatcher
    0x10146B6C: (0x10, "5e47d5e52483b8971e5498de9245fe893a0d73ad9e5c2b8e988760f48c14b462"),  # drive caller
    0x100FB858: (0x24, "0120ffda6b5842f4920fe43dfb3c145b798458fe3e19aa34ae00721636c808c7"),  # descriptor lookup
    0x100FBC3C: (0x4, "372118b971debf621a6935aba68c23340df18c745098da8755cb26a41278b66e"),  # descriptor base
    0x116D91A4: (0x18, "ba2ea815973df91b4b3e04fbd470ffe95799d79748fd7bef91fdc3df9e461fe5"),  # E6 descriptor
    0x1032402E: (0x50, "3177254ac9bc7cc20b44b1855fdfcd441728e9420989b2d3b8028da67372fece"),  # LCD and EVF commit
    0x1032440C: (0x10, "4474618fd9d8163ad163a650035e9125fbf19897feced4367e84a7ac16223586"),  # display selector
    0x1044B652: (0x104, "49293a9424dacbada5e89259e53e463270dac1352b4a8faf5edabbb68f823443"),  # geometry
    0x1044B9C4: (0x8, "f92a9a7a73a88b01c7bfe893c3fcb92be352ab1af1dd94615c654e7a54c0fe8f"),  # LCD handle base
    0x1044DDF2: (0x42, "1f08e035d01abd0e815a19e66ba0f8667158290805233985d8070e3d0b74555b"),  # LCD publish
    0x1044DFDC: (0xC, "fc6cf94091ea7f24d24844929f73831638dd10de54f190a5e893ad1937ab40a5"),  # plane base
    0x1021553E: (0x30, "41b226ac955802d56f2743d2a3aeeb72986d43d3adf7ddf8d6abb86fdbbeaea9"),  # plane pointer
    0x10297680: (0x2500, "5e22e4b728eaacd854631ef9c453912987a4d2743a84f25d8c4c29c1916bcc30"),  # M15 display controller and bank selection
    0x100EFC90: (0xC0, "4d55d5091f9efb8b839567a364c4c2b4492f2d000521d3c10aa762a485369128"),  # live message caller
    0x100EFF04: (0x4, "d002ee017556769afdbeb874b8ac7acea54da9b7f5f7fe89a17aecc3ddf702d0"),  # message base
    0x10117368: (0xC4, "c4345482f10435ac22d45344d47291f60bb25e0c73e713a46c9664adc78c8880"),  # type 9
    0x10117794: (0xC6, "512a4cdbeb457db0de078a0f446cf6e55af6e4f682538fa7d92bab2032b9ae70"),  # timing consumer
    0x10117A40: (0x4, "344f9fb457149261daade55463569005546de9a6938c30cbdcd540c170f7914a"),  # request
    0x1013DB6E: (0x180, "e4eacab6b5b2786d7d5a476e687c11745b08cfcf3755a939f19d32caaffbc832"),  # Tv limit
    0x101DC0D8: (0x30, "12208c7c7885189dc2c41c6522d91680d60878a7c4b8a5bee6dbcb819ceac2fd"),  # Tv unit
    0x101F27CE: (0x44, "a7c48f2bc18b85b980c5417317b07b9113893537a888874ad3af79e8b35b55ea"),  # SW0
    0x101F2B40: (0x4, "1ecb607074bf811dd7b1e322c38900eda1f438f093dba573c2ec3716a4ff1dbc"),  # SW0 base
    0x101F2D60: (0x28, "b6a916a29559308689b28b621938f6551d953b77c5926c858a465fa8f4a109e4"),  # key state
    0x102C7EB4: (0x4, "074fb06298e6d975b26792d80386e1d37e351830a54c77604b77d23827210993"),  # MOVFS holder
    0x102C8E9E: (0x24, "ab2fe47505cd3217366981029fc68e6d994e7c2d85d8742ecc2a48f8ab715b29"),  # MOVFS writer
    0x101D6708: (0x18, "339348a03d3ef8d859608f888f738f90e56b784721bca8724fabd7afba07fe34"),  # clock
    0x1002C1E4: (0x58, "9020d2374567c7030b44d74942b06bc87e2cd20eefa0b7a5b8a4d6721f3221d6"),  # ARM cache
    0x102C63D4: (0xDE, "ea36e6037ae66e6d5abc605ba67663f692a659926268465be659918aebf806ba"),  # raw FS
    0x10096F7E: (0x30, "5898c3a6df5c51dcf0503b160950ecfeb20b7ca91ff129fd9ec098e1f4577177"),  # encode
    0x101B806E: (0x32, "5c564c60ae101d1f373dd08475ea182102f8fd2a69a5685d0f6aa661867f2ab9"),  # CRD
    0x1021611E: (0x2B0, "c4456513f40eed21dbbfca2f941664bf29bb64607eb7107e29adf0a7c6bd28fa"),  # shared M9
}


def check(stock):
    for addr, (size, digest) in WINDOWS.items():
        off = addr-0x10020000
        assert sha256(stock[off:off+size]).hexdigest() == digest, hex(addr)
    missing = missing_hans_glyphs("".join(s for _, s in LABELS), hans_codepoints(stock))
    assert not missing, missing


def bind_rows(plan, fx):
    f = plan.features["batch3"]
    plan.put(fx+144, struct.pack("<3I", f["state"], f["b3_prepare"] | 1, f["b3_row"] | 1))
    f["fx_state"] = fx


def install(plan, kernel, symbols, standalone=None):
    plan.alloc(bytes(-plan.address % 64))
    state = plan.alloc(bytes(0x46000), name="b3_state")
    addr = plan.alloc(kernel, name="b3_cpu")
    f = {k: addr+v for k, v in symbols.items()}
    plan.features["batch3"] = f
    f["state"] = state
    ctx = constant("r0", state)

    def stub(name, body):
        dest = plan.alloc(assemble(body, plan.address), name="b3_"+name, is_code=True)
        f[name] = dest
        return dest

    def hook(pc, name, body):
        raw = bytes.fromhex(view_assist.SITES[pc] if pc == OSD else SITES[pc])
        plan.edit(pc, jump(pc, stub(name, body), len(raw)), "b3_"+name, expected=raw, is_code=True)

    cfg = plan.alloc(b"A:\\ZFC\\B3CFG.BIN\0")
    limits = plan.alloc(b"A:\\ZFC\\FLOCK.BIN\0")
    plan.on_load(stub("boot", f"""
        push {{r4,lr}}; {ctx} {constant('r1',cfg)} {constant('r2',limits)}
        {invoke(f['b3_init'])} pop {{r4,pc}};
    """))
    resume = view_assist.resume
    hook(DETECT, "detect", f"""
        push {{r0-r3,r12,lr}}; {ctx} {invoke(f['b3_latch'])} pop {{r0-r3,r12,lr}};
        push {{r4-r6,lr}}; mov r5,r1; mov r4,r2; movs r2,#0xf0; {resume(DETECT+8)}
    """)
    hook(SEARCH, "search", f"""
        push {{r0-r3,r12,lr}}; mov r1,r4; mov r2,r9; {ctx} {invoke(f['b3_search'])}
        cmp r0,#0; pop {{r0-r3,r12,lr}}; ldr.w r0,[r9,#24]; beq keep; movs r0,#1;
    keep:
        cmp r0,#1; bne miss; {constant('r7',0xc2597990)} {resume(SEARCH+10)}
    miss:
        {resume(0x10073a00)}
    """)
    hook(DRIVE, "drive", f"""
        push {{r0-r3,r12,lr}}; mov r1,r0; {ctx} {invoke(f['b3_drive'])}
        cmp r0,#0; pop {{r0-r3,r12,lr}}; beq send; movs r0,#0; bx lr;
    send:
        push.w {{r4-r8,lr}}; mov r4,r0; movs r0,#0x48; {resume(DRIVE+8)}
    """)
    hook(TIMING, "timing", f"""
        push {{r0-r6,lr}}; sub sp,#64; mov r2,lr; mov r1,r0; mov r3,sp;
        {ctx} {invoke(f['b3_star'])} cmp r0,#0; beq stock;
        mov r0,sp; bl replay; add sp,#72; pop {{r2-r6,pc}};
    stock:
        add sp,#64; pop {{r0-r6,lr}};
    replay:
        push {{r2-r6,lr}}; mov r5,r0; {constant('r1',0xc18e5a44)} mov r4,r1; {resume(TIMING+8)}
    """)
    if standalone:
        photo, ui = standalone
        m9.install(plan, *photo, install_page=False, install_boot=False, dynamic_lut=True)
        m = plan.features["m9"]
        fx = plan.alloc(bytes(320), name="b3_fx")
        bind_rows(plan, fx)
        plan.on_load(stub("photo", f"""
            push {{r4,lr}}; {constant('r4',m['arena'])} mov r0,r4; movs r1,#0; movs r2,#0;
            {constant('r3',m['ml_cb'])} {invoke(m['m9_init'])}
            mov r0,r4; {constant('r1',fx)} {invoke(m['m16_set_fx'])} pop {{r4,pc}};
        """))
        hook(OSD, "osd", f"""
            push {{r4,lr}}; bl inner; push {{r0,r1}};
            {ctx} {invoke(f['b3_overlay'])} pop {{r0,r1}}; pop {{r4,pc}};
        inner:
            {constant('r0',0xc1825b01)} push {{r4,lr}};
            ldrb r1,[r0]; movs r0,#0; cmp r1,#0; beq lcd;
            {resume(OSD+10)}
        lcd:
            {resume(0x10324052)}
        """)
        empty = plan.alloc(bytes(160))
        menu = install_menu_framework(plan, *ui, m11_arena=empty, m9_arena=m["arena"],
                                      lv_arena=empty, install_photo_direct=False,
                                      m11_funcs=dict.fromkeys(("m11_select_slot", "m11_toggle_lv",
                                                               "m11_export_logs", "m11_get_slot_name"), 0))
        plan.on_load(menu["menu_boot"])
