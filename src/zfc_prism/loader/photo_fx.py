"""Z fc C 1.81 M16 Batch 2 photo effects & Cloud Color NP3 hook installer."""
from __future__ import annotations

import struct

from ..assembly import assemble, constant, invoke, jump
from ..host import date_stamp, film_grain
from . import menu_layout as ml

ENCODE_GATEWAY = 0x10096F7E
ENCODE_CALL_SITES = (
    0x100A621A + 5,
    0x100A6388 + 5,
    0x100A65C4 + 5,
    0x100A6732 + 5,
    0x100A68CE + 5,
)
CRD_SITE = 0x101B806E
CRD_CLOSE = 0x101B81CC
CRD_APPEND = 0x101B8088
MIPU_APPLY = 0x100C9092

SITES = {
    ENCODE_GATEWAY: "2de9f041012605460021",          # 10 B
    CRD_SITE: "57a1384600f009f8d4f84408",            # 12 B (incl. ldr.w r0, [r4, #0x844])
    MIPU_APPLY: "2de9f0410d4604464ff00007",          # 12 B
}

FX_STATE_BYTES = 320
NP3_BOX_BYTES = 26304
SOFT_SCRATCH_ALLOC = 0x31000 + 64


def install_photo_fx(
    plan,
    *,
    m9_features: dict,
    menu_box: int,
    view_state: int,
    np3_kernel: bytes,
    np3_symbols: dict[str, int],
) -> dict:
    """Install M16 photo_fx state, assets, Cloud Color NP3 runtime, and 3 firmware hooks."""
    pad = (-plan.address) % 64
    if pad:
        plan.alloc(bytes(pad), name="m16_fx_align")
    fx_state = plan.alloc(bytes(FX_STATE_BYTES), name="m16_fx_state")
    np3_box = plan.alloc(bytes(NP3_BOX_BYTES), name="m16_np3_box")
    np3_cpu = plan.alloc(np3_kernel, name="m16_np3_cpu", thumb=True, is_code=True)
    grain_blob = film_grain.data_blob()
    stamp_blob = date_stamp.font_table()
    grain_data = plan.alloc(grain_blob, name="m16_grain_data")
    stamp_table = plan.alloc(stamp_blob, name="m16_stamp_table")
    cfg_path = plan.alloc(b"A:\\ZFC\\FXCFG.BIN\0", name="m16_cfg_path")

    np3_funcs = {k: np3_cpu + v for k, v in np3_symbols.items() if k.startswith("np3_")}
    view_mask_ptr = (view_state + 64) if view_state else 0

    if "batch3" in plan.features:
        from .batch3 import bind_rows
        bind_rows(plan, fx_state)
    # Populate static pointers inside struct fx_state
    plan.put(fx_state + 48, struct.pack("<IIII", grain_data, stamp_table, 0, view_mask_ptr))
    plan.put(fx_state + 136, struct.pack("<I", cfg_path))

    # Wire menu_box fields (offsets verified by _Static_assert in zfc_menu.c)
    plan.put(
        menu_box + 1332,
        struct.pack("<IIII", fx_state, np3_box, np3_funcs["np3_scan_slots"], np3_funcs["np3_select_slot"]),
    )

    # Boot routine: allocate 196 KiB soft_scratch (64 B aligned) & bind fx_state to m9/m10/previews.
    fx_boot = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r4-r5, lr}};
            {constant('r0', SOFT_SCRATCH_ALLOC)}
            movs r1, #0;
            {constant('r12', ml.POOL_ALLOC | 1)}
            blx r12;
            mov r5, r0;
            cbz r5, sf_done;
            adds r5, #63;
            bic r5, r5, #63;
        sf_done:
            {constant('r4', fx_state)}
            str r5, [r4, #56];
            {constant('r0', m9_features['arena'])}
            mov r1, r4;
            {invoke(m9_features['m16_set_fx'])}
            pop {{r4-r5, pc}};
            """,
            fx_boot,
        ),
        name="m16_fx_boot",
        is_code=True,
        thumb=True,
    )

    def hook(site: int, name: str, asm: str) -> int:
        at = plan.address
        expected = bytes.fromhex(SITES[site])
        plan.alloc(assemble(asm, at), name="fx_" + name, thumb=True, is_code=True)
        plan.edit(site, jump(site, at, len(expected)), "fx_" + name, expected=expected, is_code=True, thumb=True)
        return at

    # 1) ENCODE_GATEWAY (0x10096F7E, 10 B): latch capture date/time & orientation on capture calls.
    checks = "".join(f"{constant('r1', c)} cmp lr, r1; beq eg_hit;" for c in ENCODE_CALL_SITES)
    eg_hook = hook(
        ENCODE_GATEWAY,
        "encode_gate",
        f"""
        push {{r0-r3, r12, lr}};
        {checks}
        b eg_done;
    eg_hit:
        {constant('r0', fx_state)}
        mov r1, r4;
        {invoke(m9_features['m16_fx_latch_shot'])}
    eg_done:
        pop {{r0-r3, r12, lr}};
        push.w {{r4-r8, lr}};
        movs r6, #1;
        mov r5, r0;
        movs r1, #0;
        {constant('r12', (ENCODE_GATEWAY + 10) | 1)}
        bx r12;
        """,
    )

    # 2) CRD_SITE (0x101B806E, 12 B): append <crd:GrainAmount/Size/Frequency> before </rdf:Description>.
    crop = ""
    if "precapture" in plan.features:
        from .xmp_crop import after_close
        crop = after_close(plan, view_mask_ptr)
    crd_hook = hook(
        CRD_SITE,
        "crd_grain",
        f"""
        push {{r0-r3, r12, lr}};
        {constant('r0', fx_state)}
        mov r1, r7;
        {invoke(m9_features['m16_fx_crd_hook'])}
        pop {{r0-r3, r12, lr}};
        {constant('r1', CRD_CLOSE)}
        mov r0, r7;
        {invoke(CRD_APPEND)}
        {crop}
        ldr.w r0, [r4, #0x844];
        {constant('r12', (CRD_SITE + 12) | 1)}
        bx r12;
        """,
    )

    # 3) MIPU_APPLY (0x100C9092, 12 B): run stock MIPU_APPLY first, then compose Cloud Color NP3 overlay.
    mipu_runner = plan.address
    plan.alloc(
        assemble(
            f"""
            push.w {{r4-r8, lr}};
            mov r5, r1;
            mov r4, r0;
            mov.w r7, #0;
            {constant('r12', (MIPU_APPLY + 12) | 1)}
            bx r12;
            """,
            mipu_runner,
        ),
        name="fx_mipu_runner",
        is_code=True,
        thumb=True,
    )
    mipu_hook = hook(
        MIPU_APPLY,
        "mipu_np3",
        f"""
        push {{r0, r1, r4, r5, r6, lr}};
        mov r5, r0;
        mov r6, r1;
        {invoke(mipu_runner)}
        mov r4, r0;
        cbnz r4, mipu_skip;
        {constant('r0', np3_box)}
        mov r1, r5;
        mov r2, r6;
        ldr r3, [sp, #20];
        {invoke(np3_funcs['np3_mipu_hook'])}
    mipu_skip:
        mov r0, r4;
        pop {{r1, r2, r4, r5, r6, pc}};
        """,
    )

    info = dict(
        fx_state=fx_state,
        np3_box=np3_box,
        np3_cpu=np3_cpu,
        grain_data=grain_data,
        stamp_table=stamp_table,
        cfg_path=cfg_path,
        fx_boot=fx_boot,
        eg_hook=eg_hook,
        crd_hook=crd_hook,
        mipu_hook=mipu_hook,
        np3_scan_slots=np3_funcs["np3_scan_slots"],
        np3_select_slot=np3_funcs["np3_select_slot"],
        np3_mipu_hook=np3_funcs["np3_mipu_hook"],
    )
    plan.features["fx"] = info
    return info
