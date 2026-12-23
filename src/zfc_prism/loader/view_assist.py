"""Z fc C 1.81 live-view entry points, using the camera's native renderers."""
import struct

from ..assembly import assemble, constant, invoke, jump

SITES = {
    0x102D2AD8: "127e0830c968062a",      # EXIF PixelXDimension
    0x102D2AF6: "127e0830c968062a05d0",  # EXIF PixelYDimension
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

    scratch = plan.alloc(bytes(8192 + 63), name="view_scratch")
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
