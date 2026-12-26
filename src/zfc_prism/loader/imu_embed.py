# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Z fc C 1.81 MOVFS poll and two WLCP hooks, adapted from imu_embedding.py."""

from ..assembly import assemble, constant, disassemble, invoke, jump

IMU_HOOK_SITE, FRAME_SITE = 0x10219842, 0x1015D40A
FIRST_FRAME_COPY = 0xC29014F0 + 0xC8
LIVE_FOCAL = 0xC2016C84 + 0x370
MOVFS_HOLDER = 0xC1810F14
# Both sites are 2 mod 4. Include the success LDR so each PC literal is aligned.
HOOKS = {IMU_HOOK_SITE: bytes.fromhex("fff76bfc0128b5d16068"),
         FRAME_SITE: bytes.fromhex("d4f844010078012808d1")}
WINDOWS = {
    0x102C8E9E: "284909688a68824206db00eb001001ebc00000f57c707047",
    0x1015D414: "20460ff3edfa04e0",
    0x1046C9F4: "1df6ceb9",
    0x10289FAC: "0128086158d1d5f8441141f25870",
    0x1028A10A: "42f64852c948d5f84411c8300ef798ec",  # copy 0x2d48 bytes
    0x102197EC: "65680df10c0a0df1100b05f5d475",
    0x10219836: "2868006afdf7f4fb60682030",  # [[root+4]+1a8]+20
    0x10329B14: "fe490078d1f87043",
    0x10329B42: "0a20b4fbf0f200fb1243cbb1f2a1",  # quotient/remainder by ten
    0x102C63D4: "70b5aab016460d460446a8216846d2f693fa05218df89c1004a901200090684681e87000fff772ffd6e7",
    0x102C63FE: "10b5aab00446a8216846d2f680fa0120009006216846",
    0x102C644A: "f0b5abb01c4615460e46a82107466846d2f657fa0120009008218df89c10079768460a96cde90b54fff735ff2bb0f0bd",
    0x102C647A: "f0b5abb01c4615460e46a82107466846d2f63ffa0120009009218df89c10079768460a96cde90b54fff71dffe6e7",
    0x102C64D6: "2de9f041aab01446a8211d4606466846dde93078d2f60ffa0b218df89c1010a90e97012000900796684681e83001fff7ecfe2ab0cde4",
    0x102C6520: "0d218df89c10684604950694",  # path, attr
    0x102C6548: "0e218df89c10cde913456846",  # two paths
    0x102C655A: "10b5aab00446a8216846d2f6d2f9012000900f218df89c1068460494",
    0x105939E0: "2022002123a032f5f5fc07003bd402226b46002132f558fd0022ddf800806b461146384632f550fd",
    0x10593A10: "6b4642460146384632f517fd",  # read is op8, op10 is seek32
    0x1033724E: "7cb50446dde90605cde90005a0688ff73bf9002804d0d5e90012",
    0x101311D4: "202240f2023195f1fbf8",
}


def check_stock(image):
    checks = {a: bytes.fromhex(s) for a, s in WINDOWS.items()}
    checks.update(HOOKS)
    checks[0x10329F18] = b"%d.%dmm\0%dmm\0"
    for address, expected in checks.items():
        if image.read(address, len(expected)) != expected:
            raise ValueError(f"C 1.81 instruction/data mismatch at {address:#x}")
    literals = {a: MOVFS_HOLDER for a in (0x102C7EB4, 0x102C82E0, 0x102C871C, 0x102C8DD0, 0x102C8F40)}
    literals.update({MOVFS_HOLDER: 0, 0x10289F94: 0xC18CA7E0, 0x1028A434: FIRST_FRAME_COPY - 0xC8,
                     0x10329F10: LIVE_FOCAL - 0x370})
    for address, value in literals.items():
        if image.words(address, 1) != (value,):
            raise ValueError(f"C 1.81 literal mismatch at {address:#x}")


def check_overlap(edits):
    if len(edits) != 68:
        raise ValueError("Expected all 68 Fn edits")
    for a, stock in HOOKS.items():
        for e in edits:
            if e.address < a + len(stock) and a < e.address + len(e.replacement):
                raise ValueError(f"Fn overlap at {e.address:#x}")


def audit(insns):
    for ins in insns:
        mnemonic, args = ins.mnemonic, ins.op_str
        if (mnemonic.startswith("v") or args.startswith(("p10,", "p11,"))
                or (mnemonic.startswith("bic") and args.startswith("sp,"))):
            raise ValueError(f"Forbidden instruction at {ins.address:#x}: {mnemonic} {args}")
    return len(insns)


def install(plan, kernel, symbols):
    check_stock(plan.image)
    # WLCP relocation preserves all low 16 bits. Keep DMA lines private.
    plan.alloc(bytes(-plan.address % 64))
    state = plan.alloc(bytes(65536), name="imu_state")
    cpu = plan.alloc(kernel, name="imu_text")
    entries = {k: cpu + offset for k, offset in symbols.items()}

    def stub(name, source):
        raw = assemble(source, plan.address)
        audit(disassemble(raw, plan.address))
        return plan.alloc(raw, is_code=True, name=name)

    context = constant("r0", state)
    boot = stub("imu_boot", f"""
        push {{r4,lr}}; {context} {invoke(entries['imu_init'])} pop {{r4,pc}};
    """)
    plan.on_load(boot)
    tick = stub("imu_poll", f"""
        push {{r4,lr}};
        {invoke(0x1021911C)}
        mov r4,r0; mov r1,r0; {context}
        {invoke(entries['imu_tick'])}
        mov r0,r4; pop.w {{r4,lr}};
        cmp r0,#1; bne failed;
        ldr r0,[r4,#4]; {constant('r12', 0x1021984D)} bx r12;
        failed: {constant('r12', 0x102197B7)} bx r12;
    """)
    frame = stub("imu_frame", f"""
        ldr.w r0,[r4,#0x144]; ldrb r0,[r0]; cmp r0,#1; bne done;
        mov r0,r4; {invoke(0x1046C9F4)}
        push {{r0-r3,r12,lr}};
        ldr.w r1,[r4,#0x144]; {context}
        {invoke(entries['imu_frame_hook'])}
        pop.w {{r0-r3,r12,lr}};
        done: {constant('r12', 0x1015D427)} bx r12;
    """)
    for site, target, name in ((IMU_HOOK_SITE, tick, "imu-task"), (FRAME_SITE, frame, "imu-frame")):
        raw = jump(site, target, len(HOOKS[site]))
        audit(disassemble(raw[:-4], site))
        plan.edit(site, raw, name, expected=HOOKS[site])
    plan.features["imu_embed"] = dict(state=state, boot=boot, tick=tick, frame=frame, **entries)
