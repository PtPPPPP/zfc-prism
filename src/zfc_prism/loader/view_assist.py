"""Z fc C 1.81 live-view entry points, using the camera's native renderers."""
import struct

from ..assembly import assemble, constant, invoke, jump

SITES = {
    0x102D2AD8: "127e0830c968062a",      # EXIF PixelXDimension
    0x102D2AF6: "127e0830c968062a05d0",  # EXIF PixelYDimension
    0x102B0850: "e8680068b0f90210b0f90460",  # playback file index main width/height
    0x102B0454: "b6f900105046c8f010f9b6f902105046c8f010f9",  # normal still-photo File Index writer
    0x102D3934: "03f0b9fa0321226901ebc000",  # MakerNote 0x0016 CropArea JPEG size
    0x103AE39A: "feb5054600681c460e46",  # final centred photo destination fit
    0x1033FBEE: "b0f90010b0f90200c901",  # wide main dimensions before UXTB
    0x1033FA90: "e168b1f99803b1f99a13",  # DCF thumbnail fit, after file/flag checks
    0x10342E32: "bcf1020f40f200160bd0",  # grid scale (aligned input -> 384-wide)
    0x103477AA: "022c40f2401140f20010",  # grid consumer, same active dimensions
    0x1033FB00: "30b5bab1052940f28022",      # Playback preview size lookup (standard)
    0x1033FB80: "10b5dab1052940f28022",      # Playback preview size lookup (extended)
    0x1033F85A: "696b049bb1f99c63b34204d1",  # Playback JPEG SOF0 validator
    0x1034448C: "119834f01df9c11e40f2e010",  # Playback small-preview buffer geometry #1
    0x10344A48: "069833f03ffe024640f2e010",  # Playback decoder buffer geometry #2
    0x1032402E: "f74810b50178002061b1",      # LiveView OSD commit (LCD & EVF)
    0x10329B22: "00200190029003903b20",          # mm label updater
    0x101765D4: "04460bf0ff00ecf72afe",          # effective highlight pattern
    0x101766FE: "074611980024c0b2ecf794fd",      # highlight availability
    0x1044739E: "1a49b9f1000f4ff00006c0b2",      # highlight request
    0x10447F4C: "8d4810b5002490f89201022812d1",  # histogram producer
    0x1036DA14: "d54c90f89201022803d1",          # histogram widget
    0x10323556: "2de9ff5fdff848900646134d",      # histogram renderer
}


def resume(addr):
    return constant("r12", addr | 1) + " bx r12;"


def install_view(plan, state, funcs):
    def hook(site, name, asm):
        at = plan.address
        data = bytes.fromhex(SITES[site])
        plan.alloc(assemble(asm, at), name="view_"+name, thumb=True, is_code=True)
        plan.edit(site, jump(site, at, len(data)), "view_"+name,
                  expected=data, is_code=True, thumb=True)

    for offset, filename in ((0, "VIEWCFG.BIN"), (4, "VIEWLOG.BIN")):
        ptr = plan.alloc(("A:\\ZFC\\" + filename).encode("ascii") + bytes(1))
        plan.put(state+offset, struct.pack("<I", ptr))

    # Aligned scopes, four surface records, then a cache-aligned VEW2 export.
    scratch = plan.alloc(bytes(8192 + 63 + 64 + 128), name="view_scratch")
    plan.put(state + 68, struct.pack("<I", scratch))

    crop_buf = plan.alloc(bytes(256), name="view_crop_buf")
    plan.put(state + 104, struct.pack("<I", crop_buf))
    thumb_buf = plan.alloc(bytes(38400 + 63), name="view_thumb_nv16")
    plan.put(state + 112, struct.pack("<I", thumb_buf))
    for site, name, shift in ((0x102D2AD8, "width", "uxth r1,r0;"),
                              (0x102D2AF6, "height", "lsrs r1,r0,#16;")):
        hook(site, "exif_"+name, f"""
            push {{r4,lr}}; add.w r4,r0,#8;
            {constant('r0',state)} {invoke(funcs['view_exif_size'])}
            {shift} strh r1,[r4]; mov r0,r4; pop {{r4,pc}};
        """)

    # Sync Playback file index dimensions (drives Playback info "%dx%d" and thumbnail fit box).
    hook(0x102B0850, "file_index", f"""
        ldr r0,[r5,#0xc]; ldr r0,[r0];
        ldrh r1,[r0,#2]; ldrh r6,[r0,#4];
        orr.w r1,r1,r6,lsl #16;
        push {{r0,r2,r3,r4,r12,lr}};
        {constant('r0',state)} {invoke(funcs['view_main_size'])}
        sxth r1,r0; asrs r6,r0,#16;
        pop {{r0,r2,r3,r4,r12,lr}};
        {resume(0x102B085C)}
    """)

    # Sync MakerNote 0x0016 CropArea (w, h) for JPEG entries (BYTE(r4) == 0).
    hook(0x102D3934, "mn16", f"""
        push {{r0-r3,r12,lr}};
        ldrb r2,[r4]; cmp r2,#0; bne mn16_skip;
        ldr r1,[r3];
        {constant('r0',state)} {invoke(funcs['view_main_size'])}
        ldr r3,[sp,#12]; str r0,[r3];
    mn16_skip:
        pop {{r0-r3,r12,lr}};
        push {{r4,lr}};
        {invoke(0x102D6EAA)}
        pop {{r4,lr}};
        movs r1,#3; ldr r2,[r4,#0x10];
        add.w r0,r1,r0,lsl #3;
        {resume(0x102D3940)}
    """)

    # Normal still-photo File Index writer (0x102B0454).
    hook(0x102B0454, "still_index", f"""
        ldrh r1,[r6]; ldrh r2,[r6,#2];
        orr.w r1,r1,r2,lsl #16;
        ldrb r2,[r4]; cmp r2,#0; bne si_stock;
        push {{r0,r2,r3,r4,r12,lr}};
        {constant('r0',state)} {invoke(funcs['view_main_size'])}
        mov r1,r0;
        pop {{r0,r2,r3,r4,r12,lr}};
    si_stock:
        push {{r1,r4,r12,lr}};
        sxth r1,r1; mov r0,sl;
        {invoke(0x1037867E)}
        ldr r1,[sp]; asrs r1,r1,#16; mov r0,sl;
        {invoke(0x10378688)}
        pop {{r1,r4,r12,lr}};
        {resume(0x102B0468)}
    """)

    # Both wrappers 103ae41c/41e tail-call this function. On success
    # reproduce 103ae3e2..ea (r0 = packed extent; r1-r3 restored).
    hook(0x103AE39A, "pb_fit", f"""
        push {{r0-r3,r12,lr}};
        mov r1,sp; movw r2,#0x101;
        {constant("r0",state)} {invoke(funcs["view_pb_small_dim"])}
        cmp r0,#0; beq stock;
        add sp,#4; pop {{r1-r3,r12,pc}};
    stock:
        pop {{r0-r3,r12,lr}};
        push {{r1-r7,lr}}; mov r5,r0; ldr r0,[r0]; mov r4,r3; mov r6,r1;
        {resume(0x103AE3A4)}
    """)

    # One C whitelist for all L/M/S main shapes. No file service here.
    # Return packed grid dimensions for M15 wide files, zero for native.
    wide = f"""
        movw r2,#0x100;
        {constant("r0",state)} {invoke(funcs["view_pb_small_dim"])}
        cmp r0,#0;
    """
    hook(0x1033FBEE, "pb_class", f"""
        push {{r0-r3,r12,lr}};
        ldrh r1,[r0]; ldrh r2,[r0,#2]; orr.w r1,r1,r2,lsl #16;
        {wide}
        pop {{r0-r3,r12,lr}}; beq stock;
        movs r0,#1; bx lr;
    stock:
        ldrsh.w r1,[r0]; ldrsh.w r0,[r0,#2]; lsls r1,r1,#7;
        {resume(0x1033FBF8)}
    """)

    # Both 1033fd02 and 1033ff46 select the 160x120 DCF path (r5=1).
    # Reuse the stock exact fit instead of the five fixed thumbnail shapes.
    hook(0x1033FA90, "pb_thumb_fit", f"""
        ldr r1,[r4,#12]; ldrsh.w r0,[r1,#0x398]; ldrsh.w r1,[r1,#0x39a];
        push {{r0-r3,r12,lr}};
        orr.w r1,r0,r1,lsl #16;
        {wide}
        pop {{r0-r3,r12,lr}}; beq stock;
        {resume(0x1033FAF4)}
    stock:
        {resume(0x1033FA9A)}
    """)

    # 10343112 and 1034311e form a producer/consumer pair. The original
    # class-1 intermediate is 384x216. Keep the pitch, fit both active heights.
    hook(0x10342E32, "pb_grid_scale", f"""
        push {{r0-r3,r12,lr}};
        orr.w r1,r0,r4,lsl #16;
        {wide}
        beq stock;
        str r0,[sp,#12]; lsrs r0,r0,#16; mov r6,r0;
        pop {{r0-r3,r12,lr}};
        {resume(0x10342E66)}
    stock:
        pop {{r0-r3,r12,lr}};
        cmp.w r12,#2; movw r6,#256; beq five_four;
        {constant("r7",0x10342E3D)} bx r7;
    five_four:
        {resume(0x10342E54)}
    """)
    hook(0x103477AA, "pb_grid_read", f"""
        cmp r4,#1; bne stock;
        ldrh r0,[r7]; cmp.w r0,#384; bne stock;
        ldrh r0,[r7,#2]; cmp r0,#216; bhi stock;
        movw r2,#384;
        {resume(0x103477C6)}
    stock:
        cmp r4,#2; movw r1,#320; movw r0,#256;
        {resume(0x103477B4)}
    """)

    # Playback preview size lookups (standard 0x1033FB00 & extended 0x1033FB80).
    for site, name, callers, regs, zero, ext in (
        (0x1033FB00, "pb_prev_std", (0x1033FEB9, 0x103464BF, 0x103464F7), "r4,r5,lr", 0x1033FB34, False),
        (0x1033FB80, "pb_prev_ext", (0x1033FE3B, 0x10346415, 0x10346455), "r4,lr", 0x1033FBBC, True),
    ):
        chk = "".join(f"{constant('r5', c)} cmp lr,r5; beq ok;" for c in callers)
        area_arg = "movs r2,#0xff;" if ext else "mov r2,r1;"
        hook(site, name, f"""
            push {{r0-r3,r5,lr}};
            {chk} b stock;
        ok:
            mov r3,r2; {area_arg} mov r1,r4;
            {constant('r0',state)} {invoke(funcs['view_pb_preview'])}
            cmp r0,#0; beq stock;
            ldr r1,[sp]; strh r0,[r1]; lsrs r0,r0,#16; strh r0,[r1,#2];
            pop {{r0-r3,r5,pc}};
        stock:
            pop {{r0-r3,r5,lr}};
            push {{{regs}}};
            cmp r2,#0; beq is_zero;
            cmp r1,#5; movw r2,#0x280;
            {resume(site + 10)}
        is_zero:
            {resume(zero)}
        """)

    # Playback JPEG SOF0 validator (0x1033F85A).
    hook(0x1033F85A, "pb_sof", f"""
        ldr r1,[r5,#0x34]; ldr r3,[sp,#0x10];
        ldrsh.w r6,[r1,#0x39c]; cmp r3,r6; bne try_m15;
        ldrsh.w r3,[r1,#0x39e]; ldr r1,[sp,#0x14];
        cmp r1,r3; beq accept;
    try_m15:
        ldr r1,[r5,#0x34]; ldr r2,[sp,#0x10]; ldr r3,[sp,#0x14];
        push {{r0,r4,r12,lr}};
        {constant('r0',state)} {invoke(funcs['view_pb_sof_match'])}
        cmp r0,#0;
        pop {{r0,r4,r12,lr}};
        bne accept;
        {resume(0x1033F870)}
    accept:
        {resume(0x1033F874)}
    """)

    # Playback small-preview buffer geometry #1 (0x1034448C).
    hook(0x1034448C, "pb_buf1", f"""
        ldr r1,[sp,#0x44];
        push {{r1,r4,r12,lr}};
        mov r0,r1; {invoke(0x103786CC)}
        mov r4,r0; mov r2,r0; ldr r1,[sp];
        {constant('r0',state)} {invoke(funcs['view_pb_small_dim'])}
        cmp r0,#0; beq stock;
        uxth r1,r0; lsrs r2,r0,#16;
        adds r3,r1,#15; bic r3,r3,#15;
        adds r0,r2,#7; bic r0,r0,#7;
        add sp,#4; pop {{r4,r12,lr}};
        strh.w r3,[sp,#0x0e]; strh.w r3,[sp,#0x10];
        strh.w r3,[sp,#0x12]; strh.w r0,[sp,#0x14];
        strh.w r1,[sp,#0x16]; strh.w r2,[sp,#0x18];
        {resume(0x10344508)}
    stock:
        subs r1,r4,#3; movw r0,#0x1e0;
        add sp,#4; pop {{r4,r12,lr}};
        {resume(0x10344498)}
    """)

    # Playback decoder buffer geometry #2 (0x10344A48).
    hook(0x10344A48, "pb_buf2", f"""
        ldr r1,[sp,#0x18];
        push {{r1,r4,r12,lr}};
        mov r0,r1; {invoke(0x103786CC)}
        mov r4,r0; mov r2,r0; ldr r1,[sp];
        {constant('r0',state)} {invoke(funcs['view_pb_small_dim'])}
        cmp r0,#0;
        ite ne; movne r2,#0; moveq r2,r4;
        movw r0,#0x1e0;
        add sp,#4; pop {{r4,r12,lr}};
        {resume(0x10344A54)}
    """)

    # Wrap LiveView synchronous OSD commit on LCD & EVF (replaces dead 0x1032A56C).
    tick = ""
    if "capture_tick" in funcs:
        from .capture_options import STATE_OFFSET
        tick = constant("r0", state - 896 + STATE_OFFSET) + invoke(funcs["capture_tick"])
    if "precapture" in plan.features:
        pre = plan.features["precapture"]
        tick += constant("r0", pre["state"]) + invoke(pre["pc_icon"])
    if "batch3" in plan.features:
        b = plan.features["batch3"]
        tick += constant("r0", b["state"]) + invoke(b["b3_overlay"])
    if "live_photo" in plan.features:
        lp_f = plan.features["live_photo"]
        tick += constant("r0", lp_f["state"]) + invoke(lp_f["functions"]["lp_osd"])
    hook(0x1032402E, "osd_commit", f"""
        push {{r4,lr}};
        bl inner;
        push {{r0,r1}};
        {constant('r0',state)} {invoke(funcs['view_mask_overlay'])}
        {tick}
        pop {{r0,r1}};
        pop {{r4,pc}};
    inner:
        push {{r4,lr}};
        {constant('r0',0xC1825B01)}
        ldrb r1,[r0]; movs r0,#0;
        cmp r1,#0; beq lcd_path;
        {resume(0x10324038)}
    lcd_path:
        {resume(0x10324052)}
    """)

    m9_info = plan.features.get("m9")
    if m9_info and "post_bind_ptr" in m9_info:
        plan.put(m9_info["post_bind_ptr"], struct.pack("<I", funcs["view_crop_jpeg"] | 1))
        plan.put(m9_info["post_bind_arg"], struct.pack("<I", state))

    hook(0x10323556, "hist_draw", f"""
        push {{r0-r3,r12,lr}};
        mov r1,r0; {constant('r0',state)}
        {invoke(funcs['view_scope_render'])}
        cmp r0,#0; bne handled;
        pop {{r0-r3,r12,lr}};
        push.w {{r0-r12,lr}};
        {constant('r9',0x107439d0)}
        mov r6,r0;
        {constant('r5',0xc1825b01)}
        {resume(0x10323562)}
    handled:
        pop {{r0-r3,r12,lr}};
        movs r0,#1;
        bx lr;
    """)

    hook(0x10329B22, "mm", f"""
        movs r0,#0; str r0,[sp,#4]; str r0,[sp,#8]; str r0,[sp,#12];
        push {{r0-r3,r12,lr}}; mov r1,r4; {constant('r0',state)}
        {invoke(funcs['view_focal'])} pop {{r0-r3,r12,lr}};
        movs r0,#59; {resume(0x10329B2C)}
    """)

    # r5 selects photo/movie. Rejoin before the native peaking, busy and mode
    # checks. The pattern callback owns the word at original sp+0x3c.
    for site, name, original, yes, no in (
        (0x101765D4, "pattern", "mov r4,r0; uxtb.w r0,r11;", 0x101765E0, 0x10176608),
        (0x101766FE, "available", "mov r7,r0; ldr r0,[sp,#68]; movs r4,#0; uxtb r0,r0;",
         0x1017670C, 0x10176734),
    ):
        store = "str r2,[sp,#0x54];" if name == "pattern" else ""
        hook(site, name, f"""
            {original} push {{r2,r12}}; {invoke(0x10163232)} pop {{r2,r12}};
            cmp r5,#0; bne native;
            push {{r0-r3,r12,lr}}; {constant('r1',state)}
            ldr r3,[r1,#48]; adds r3,#1; str r3,[r1,#48];
            ldr r2,[r1,#8]; cmp r2,#0; beq reject;
            movw r3,#0x2a1; tst r6,r3; bne reject;
            {store} pop {{r0-r3,r12,lr}};
        native: {resume(yes)}
        reject: pop {{r0-r3,r12,lr}}; {resume(no)}
        """)

    # High byte carries 1..8 only on our photo request. Keep the video
    # threshold in r8 otherwise. The displaced comparison feeds the next BEQ.
    hook(0x1044739E, "threshold", f"""
        ubfx r1,r0,#8,#8; cmp r1,#1; blo stock; cmp r1,#8; bhi stock;
        sub.w r8,r1,#1;
    stock:
        {constant('r1',0xc1825afc)} mov.w r6,#0; uxtb r0,r0;
        cmp.w r9,#0; {resume(0x104473AA)}
    """)

    for site, name, original, yes, no in (
        (0x10447F4C, "hist", "push {r4,lr}; movs r4,#0;" + constant("r0",0xc2016c84),
         0x10447F5A, 0x10447F80),
        (0x1036DA14, "widget", constant("r4",0x107439d0), 0x1036DA1E, 0x1036DA26),
    ):
        hook(site, name, f"""
            {original} ldrb.w r0,[r0,#0x192];
            push {{r0-r3,r12,lr}}; mov r1,r0; {constant('r0',state)}
            {invoke(funcs['view_hist_allowed'])} cmp r0,#0;
            pop {{r0-r3,r12,lr}}; beq hidden;
            {resume(yes)}
        hidden: {resume(no)}
        """)
    plan.features["view"] = dict(state=state, **{k: a for k, a in funcs.items()
                                               if k.startswith("view_")})
