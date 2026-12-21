"""C 1.81 Liveview LVIIP/LVMIPU parameter redirector & stock table dumper (LV1)."""
from ..assembly import assemble, constant, invoke, jump
from .card_loader import ZfcLoaderConfig
from .photo_observer import PAGE, _entry

LV_SITE = 0x100AA71A
SITES = [LV_SITE, PAGE]
LVLUT_BYTES = 5120
LVREF_BYTES = 4096
GAMMA_BYTES = 412
TONE_BYTES = 516
HUE_BYTES = 36
CMAT_BLOCK_BYTES = 176
TONE17_BYTES = 68
T88_BYTES = 516
ARENA = 16384
REF_WIRE_OFFSET = 7680
READBACK_OFFSET = 11776
TEXT_OFFSET = 15872
LUT_OFFSET = 2048


def install(plan, kernel, symbols, *, install_page: bool = True, install_boot: bool = True):
    arena = plan.alloc(bytes(ARENA), name="lv_arena")
    lut_path = plan.alloc(b"A:\\ZFC\\LVLUT.BIN\0", name="lv_lut_path")
    ref_path = plan.alloc(b"A:\\ZFC\\LVREF.BIN\0", name="lv_ref_path")
    log_path = plan.alloc(b"A:\\ZFC\\WL.LOG\0", name="lv_log_path")
    cpu = plan.alloc(kernel, name="lv_cpu", thumb=True, is_code=True)
    m = {k: cpu + symbols[k] for k in ("lv_init", "lv_hook", "lv_export", "dma_clean")}
    plan.features["lv_lut"] = m
    m.update(
        arena=arena,
        lut=arena + LUT_OFFSET,
        lut_path=lut_path,
        ref_path=ref_path,
        log_path=log_path,
        ref_wire=arena + REF_WIRE_OFFSET,
        readback=arena + READBACK_OFFSET,
        text=arena + TEXT_OFFSET,
    )

    if install_boot:
        boot_entry = plan.address
        boot_code = assemble(
            f"""
            push {{r4, lr}};
            {constant('r0', arena)}
            {constant('r1', lut_path)}
            {invoke(m['lv_init'])}
            pop {{r4, pc}};
            """,
            boot_entry,
        )
        plan.alloc(boot_code, is_code=True, thumb=True, name="lv_boot")
        plan.on_load(boot_entry)
        m["lv_boot"] = boot_entry

    def go(pc):
        return constant("r12", pc | 1) + " bx r12;"

    hook_addr = plan.address
    hook_src = f"""
        mov r1, r6;
        mov r2, r4;
        {invoke(0x100AADD6)}
        {constant('r0', arena)}
        mov r1, r7;
        mov r2, r6;
        {invoke(m['lv_hook'])}
        mov r0, r4;
        {go(LV_SITE + 10)}
    """
    hook_code = assemble(hook_src, hook_addr)
    expected = assemble("mov r1, r6; mov r2, r4; bl #0x100aadd6; mov r0, r4;", LV_SITE)
    assert len(expected) == 10
    plan.alloc(hook_code, is_code=True, thumb=True, name="lv_mipu_hook")
    plan.edit(LV_SITE, jump(LV_SITE, hook_addr, length=10), "lv_mipu_hook", expected=expected, is_code=True, thumb=True)

    if install_page:
        _entry(
            plan,
            PAGE,
            "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",
            f"""
            push.w {{r0-r12,lr}};
            {constant('r0', arena)}
            {constant('r1', ref_path)}
            {constant('r2', log_path)}
            {invoke(m['lv_export'])}
            {constant('r1', ZfcLoaderConfig().page0_record + 32)} str r0,[r1];
            pop.w {{r0-r12,lr}};
            """,
            "lv_page",
        )
