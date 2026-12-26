"""C 1.81 M13: Slimmed WL.PAT + native Extension Menu Framework + 8th tab + Photo Shooting direct row.

Keeps Firmware Version page clean (zero LT row widget or key hijack); only silent ER/log export runs on open.
"""

from __future__ import annotations

from ..assembly import assemble, constant, invoke
from . import lv_lut, m9
from . import menu_framework as mf
from . import menu_layout as ml
from .photo_observer import PAGE, _entry

M13_SITES = [
    *m9.SITES[:-1],
    lv_lut.LV_SITE,
    PAGE,
    *mf.MENU_SITES,
    ml.TAB_STORE_SITE,
    ml.TAB_RESTORE_SITE,
]


def install_m13(
    plan,
    m9_kernel: bytes,
    m9_symbols: dict[str, int],
    lv_kernel: bytes,
    lv_symbols: dict[str, int],
    m11_kernel: bytes,
    m11_symbols: dict[str, int],
    menu_kernel: bytes,
    menu_symbols: dict[str, int],
    *,
    np3_kernel: bytes | None = None,
    np3_symbols: dict[str, int] | None = None,
):
    """Install M13 (dynamic m9_lut + M10 + LV1 + M11 state + Z fc Extension Menu + 8th tab)."""
    fx_enabled = np3_kernel is not None and np3_symbols is not None
    m11_arena = plan.alloc(bytes(2048), name="m13_m11_arena")
    m11_cpu = plan.alloc(m11_kernel, name="m13_m11_cpu", thumb=True, is_code=True)

    # Dynamic m9_lut shrinks WL.PAT from ~2.09 MiB down to <200 KiB!
    m9.install(
        plan,
        m9_kernel,
        m9_symbols,
        install_page=False,
        install_boot=False,
        dynamic_lut=True,
    )
    lv_lut.install(
        plan,
        lv_kernel,
        lv_symbols,
        install_page=False,
        install_boot=False,
    )
    m9_m = plan.features["m9"]
    lv_m = plan.features["lv_lut"]

    m11_funcs = {
        k: m11_cpu + m11_symbols[k]
        for k in (
            "m11_init",
            "m11_page_open",
            "m11_select_slot",
            "m11_toggle_lv",
            "m11_export_logs",
            "m11_get_slot_name",
        )
    }

    # Silent Firmware Version open hook (updates ER/logs without touching UI widgets or keys).
    page_addr = plan.address
    _entry(
        plan,
        PAGE,
        "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",
        f"""
        push.w {{r0-r12,lr}};
        mov r3, r0;
        {constant('r0', m11_arena)}
        {constant('r1', m9_m['arena'])}
        {constant('r2', lv_m['arena'])}
        {invoke(m11_funcs['m11_page_open'])}
        pop.w {{r0-r12,lr}};
        """,
        "m13_fw_silent_export",
    )

    menu_info = mf.install_menu_framework(
        plan,
        menu_kernel,
        menu_symbols,
        m11_arena=m11_arena,
        m9_arena=m9_m["arena"],
        lv_arena=lv_m["arena"],
        m11_funcs=m11_funcs,
        install_tab=True,
        install_photo_direct=True,
        fx=fx_enabled,
    )

    fx_info = None
    if fx_enabled:
        from .photo_fx import install_photo_fx
        view_state = plan.features.get("view", {}).get("state", 0)
        fx_info = install_photo_fx(
            plan,
            m9_features=m9_m,
            menu_box=menu_info["menu_box"],
            view_state=view_state,
            np3_kernel=np3_kernel,
            np3_symbols=np3_symbols,
        )

    recipe_boot = ""
    if "fn_boot" in m11_symbols:
        from .fn_recipe import install as bind_recipe
        recipe_boot = bind_recipe(plan, arena=m11_arena, cpu=m11_cpu, symbols=m11_symbols,
                                  m9=m9_m, fx=fx_info)

    # Single boot entry: 1) dynamically allocate m9_lut via POOL_ALLOC, 2) m11_init, 3) zfc_menu_init.
    boot_addr = plan.address
    boot_code = assemble(
        f"""
        push {{r4-r6, lr}};
        {constant('r0', m9_m['lut_alloc_bytes'])}
        movs r1, #0;
        {constant('r12', ml.POOL_ALLOC | 1)}
        blx r12;
        mov r5, r0;
        cmp r5, #0;
        beq lut_aligned;
        adds r5, #63;
        bic r5, r5, #63;
    lut_aligned:
        {constant('r1', m9_m['lut_ptr'])}
        str r5, [r1];
        {constant('r4', m11_arena)}
        {constant('r0', m9_m['ml_cb'])}
        str r0, [r4, #44];
        {constant('r0', m9_m['m9_init'])}
        str r0, [r4, #48];
        {constant('r0', m9_m['m9_export'])}
        str r0, [r4, #52];
        {constant('r0', lv_m['lv_init'])}
        str r0, [r4, #56];
        {constant('r0', lv_m['lv_export'])}
        str r0, [r4, #60];
        {constant('r0', m9_m['m9_path'])}
        str r0, [r4, #64];
        {constant('r0', m9_m['m9_log'])}
        str r0, [r4, #68];
        {constant('r0', lv_m['ref_path'])}
        str r0, [r4, #72];
        mov r0, r4;
        {constant('r1', m9_m['arena'])}
        mov r2, r5;
        {constant('r3', lv_m['arena'])}
        {invoke(m11_funcs['m11_init'])}
        {invoke(fx_info['fx_boot']) if fx_info else ''}
        {invoke(menu_info['menu_boot'])}
        {recipe_boot}
        pop {{r4-r6, pc}};
        """,
        boot_addr,
    )
    plan.alloc(boot_code, name="m13_boot", is_code=True, thumb=True)
    plan.on_load(boot_addr)

    plan.features["m13"] = dict(
        m11_arena=m11_arena,
        m11_boot=boot_addr,
        fw_page_entry=page_addr,
        m11_funcs=m11_funcs,
        m9=m9_m,
        lv_lut=lv_m,
        menu=menu_info,
        **({"fx": fx_info} if fx_info else {}),
    )
    return plan.features["m13"]
