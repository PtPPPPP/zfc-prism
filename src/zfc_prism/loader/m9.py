"""C 1.81 multi-shot M-size NV65 photo LUT loaded from A:\\ZFC\\LUT65.BIN."""
from ..assembly import assemble, constant, invoke
from .card_loader import ZfcLoaderConfig
from .photo_observer import PAGE, _entry

START, JOB, BIND, DONE = 0x102163BC, 0x10216346, 0x102162CE, 0x1021611E
SITES = [START, JOB, BIND, DONE, PAGE]
LUT65_BYTES = 512 + 65 * 65 * 65 * 4
WIRE_OFFSET = 72192
READBACK_OFFSET = 76288
TEXT_OFFSET = 80384
ARENA = 81408
WIRE_SIZE = 4096
ADAPTIVE_BYTES = 1920 * 1024


def install(
    plan,
    kernel,
    symbols,
    offsets=None,
    *,
    install_page: bool = True,
    install_boot: bool = True,
    clear_flag_addr: int | None = None,
    dynamic_lut: bool = False,
):
    arena_size = (offsets or {}).get("arena", ARENA)
    wire_offset = (offsets or {}).get("wire", WIRE_OFFSET)
    readback_offset = (offsets or {}).get("readback", READBACK_OFFSET)
    text_offset = (offsets or {}).get("text", TEXT_OFFSET)
    ml = "ml_worker" in symbols
    if ("ml_row" in symbols) != ml or (ml and "nv65_cached_pairs" not in symbols):
        raise ValueError("Incomplete M10 kernel")
    if ml:
        arena_size += 1536
    arena = plan.alloc(bytes(arena_size), name="m9_arena")
    adaptive = "nv65_cached_pairs" in symbols
    lut_alloc_bytes = (ADAPTIVE_BYTES if adaptive else LUT65_BYTES + 512) + 64
    if dynamic_lut:
        lut_ptr = plan.alloc(bytes(4), name="m9_lut_ptr")
        lut = 0
    else:
        lut_ptr = None
        lut = plan.alloc(bytes(ADAPTIVE_BYTES if adaptive else LUT65_BYTES + 512), name="m9_lut")
    lut_path = plan.alloc(b"A:\\ZFC\\LUT65.BIN\0", name="m9_lut_path")
    path = plan.alloc(b"A:\\ZFC\\M9.BIN\0", name="m9_path")
    log = plan.alloc(b"A:\\ZFC\\WL.LOG\0", name="m9_log")
    post_bind_ptr = plan.alloc(bytes(4), name="m9_post_bind_ptr")
    post_bind_arg = plan.alloc(bytes(4), name="m9_post_bind_arg")
    cpu = plan.alloc(kernel, name="m9_cpu", thumb=True, is_code=True)
    m = {
        k: cpu + symbols[k]
        for k in ("m9_init", "m9_call", "m9_bind", "m9_start", "m9_done", "m9_export", "lb2_stamp", "nv65_pairs")
    }
    if adaptive:
        for key in ("m9_prepare_rows", "nv65_cached_pairs"):
            m[key] = cpu + symbols[key]
    from .fn_recipe import PHOTO
    for key in (*PHOTO, "m16_set_fx", "m16_fx_crd_hook", "m16_fx_latch_shot"):
        if key in symbols:
            m[key] = cpu + symbols[key]
    if "batch3" in plan.features and "m16_fx_grain_row" in symbols:
        for key in ("m16_fx_grain_row", "m16_fx_lut_blend_row"):
            m[key] = cpu + symbols[key]
    plan.features["m9"] = m
    m.update(
        arena=arena,
        lut=lut,
        lut_path=lut_path,
        m9_path=path,
        m9_log=log,
        wire=arena + wire_offset,
        readback=arena + readback_offset,
        text=arena + text_offset,
        post_bind_ptr=post_bind_ptr,
        post_bind_arg=post_bind_arg,
    )
    if dynamic_lut:
        m["lut_ptr"] = lut_ptr
        m["lut_alloc_bytes"] = lut_alloc_bytes

    callback = ""
    if ml:
        worker = plan.address
        body = assemble(f"push {{r4,lr}}; {constant('r0', arena)} "
                        f"{invoke(cpu+symbols['ml_worker'])} pop {{r4,pc}};", worker)
        plan.alloc(body, is_code=True, thumb=True, name="ml_callback")
        callback = constant("r3", worker | 1)
        m.update(ml_worker=cpu+symbols["ml_worker"], ml_state=arena+ARENA)
    if install_boot:
        boot_entry = plan.address
        boot_code = assemble(
            f"""
            push {{r4, lr}};
            {constant('r0', arena)}
            {constant('r1', lut)}
            {constant('r2', lut_path)}
            {callback}
            {invoke(m['m9_init'])}
            pop {{r4, pc}};
            """,
            boot_entry,
        )
        plan.alloc(boot_code, is_code=True, thumb=True, name="m9_boot")
        plan.on_load(boot_entry)
        m["m9_boot"] = boot_entry
    elif ml:
        m["ml_cb"] = worker | 1

    def hook(name, pc, expected, src):
        a = plan.address
        body = assemble(src, a)
        orig = assemble(expected, pc)
        assert len(orig) == 10
        plan.alloc(body, name=name, thumb=True, is_code=True)
        from ..assembly import jump

        plan.edit(pc, jump(pc, a, length=10), name, expected=orig, is_code=True, thumb=True)

    def call(fn):
        return constant("r0", arena) + invoke(m[fn])

    def go(pc):
        return constant("r12", pc | 1) + " bx r12;"

    hook(
        "m9_enqueue",
        START,
        "movs r0,#1; strb r0,[r6]; mov r0,r7; bl 0x1021639a;",
        f"""
        movs r0,#1; strb r0,[r6]; mov r1,r7;
        {call('m9_start')} mov r0,r7;
        {invoke(0x1021639a)} {go(START + 10)}
        """,
    )
    clear_open = ""
    if clear_flag_addr is not None:
        clear_open = f"{constant('r0', clear_flag_addr)} movs r3, #0; str r3, [r0];"
    lut_load = f"{constant('r3', lut_ptr)} ldr r3, [r3];" if dynamic_lut else constant("r3", lut)
    hook(
        "m9_job",
        JOB,
        "mov r0,r5; bl 0x10216206; cbz r0,done; mov r4,r6; done:",
        f"""
        {clear_open}
        mov r2,r1; mov r1,r5; {lut_load}
        {call('m9_call')} cbz r0,notify; mov r4,r6;
    notify:
        {go(JOB + 10)}
        """,
    )
    hook(
        "m9_config",
        BIND,
        "ldr r0,[r4,#4]; add r1,sp,#64; bl 0x1019f274; ldr r0,[pc,#0x188];",
        f"""
        mov r1,r7; add r2,sp,#64;
        {call('m9_bind')} add r1,sp,#64;
        {constant('r3', post_bind_ptr)} ldr r3,[r3];
        cbz r3,no_post_bind;
        {constant('r0', post_bind_arg)} ldr r0,[r0];
        blx r3; mov r1,r0;
    no_post_bind:
        ldr r0,[r4,#4];
        {invoke(0x1019f274)} {constant('r0', 0xc1d80308)} {go(BIND + 10)}
        """,
    )
    hook(
        "m9_event",
        DONE,
        "ldr r0,[sp,#4]; lsls r0,r0,#31; beq 0x102161a4; ldr.w r0,[r9,#24];",
        f"""
        push.w {{r0-r3,r12,lr}}; ldr r1,[sp,#44]; ldr r2,[sp,#28];
        {call('m9_done')} pop.w {{r0-r3,r12,lr}};
        ldr r0,[sp,#4]; lsls r0,r0,#31; bne completed;
        {go(0x102161a4)}
    completed:
        ldr.w r0,[r9,#24]; {go(DONE + 10)}
        """,
    )
    if install_page:
        _entry(
            plan,
            PAGE,
            "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",
            f"""
            push.w {{r0-r12,lr}};
            {constant('r1', path)} {constant('r2', log)}
            {call('m9_export')}
            {constant('r1', ZfcLoaderConfig().page0_record + 32)} str r0,[r1];
            pop.w {{r0-r12,lr}};
            """,
            "m9_page",
        )
