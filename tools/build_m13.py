"""Build and statically verify M13 (slimmed WL.PAT + native Extension Menu + 8th tab + direct row)."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.loader.lut_combo import LV1_SOURCES, M9_SOURCES, compile_thumb_kernel
from zfc_prism.loader.m11 import M11_SOURCES
from zfc_prism.loader.m13 import M13_SITES, install_m13
from zfc_prism.loader.menu_framework import MENU_SOURCES
from zfc_prism.plan import Plan
from zfc_prism.verify.static_gate import verify_build
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/m13"
FIRMWARE = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
QEMU_TELEMETRY = ROOT.parent / "zfc-qemu/.local/verify-telemetry/eg1985_018100_telemetry.bi"
RESIDENT_SHA = "4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7"


def build(out: Path = OUT, *, sound=False, view=False, fx=False, capture=False, recipe=False, feature_only=False, pre=False, batch3=False, live_photo=False):
    if not feature_only:
        out.mkdir(exist_ok=True, parents=True)
        stock = FIRMWARE.read_bytes()
        assert sha256(stock).hexdigest() == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
        image = QEMU_TELEMETRY if recipe and QEMU_TELEMETRY.exists() else ROOT / "outputs/resident/EG198581.BIN"
        resident = image.read_bytes()
        assert verify_build(resident, dict(size=len(stock), sha256=RESIDENT_SHA)).passed

    media_dir = ROOT / "src/media"
    m9_syms = ("m9_init", "m9_done", "m9_bind", "m9_start", "m9_export")
    if fx:
        m9_syms += (
            "m16_set_fx", "m16_fx_soft_prepare", "m16_fx_soft_row",
            "m16_fx_grain_row", "m16_fx_lut_blend_row", "m16_fx_date_stamp",
            "m16_fx_crd_hook", "m16_fx_latch_shot",
        )
    from zfc_prism.loader.fn_recipe import SELECTOR, PHOTO
    b3 = ("BATCH3",) if batch3 else ()
    extra = ("FN_RECIPE",) if recipe else ()
    if recipe:
        assert capture and fx and sound and view
        m9_syms += PHOTO
    m9_kernel, m9_symbols = compile_thumb_kernel(
        media_dir,
        M9_SOURCES,
        "m9_call",
        m9_syms,
        adaptive=True,
        ml=True,
        no_jump_tables=fx,
        defines=("M16",) + extra + b3 + (("M17",) if pre else ()) if fx else (),
    )
    np3_kernel, np3_symbols = (None, None)
    if fx:
        np3_kernel, np3_symbols = compile_thumb_kernel(
            media_dir,
            ("cloud_np3.c",),
            "np3_mipu_hook",
            ("np3_scan_slots", "np3_select_slot", "np3_mipu_hook"),
            no_jump_tables=True,
        )
    lv_kernel, lv_symbols = compile_thumb_kernel(
        media_dir, LV1_SOURCES, "lv_hook", ("lv_init", "lv_hook", "lv_export")
    )
    m11_kernel, m11_symbols = compile_thumb_kernel(
        media_dir,
        M11_SOURCES,
        "m11_init",
        (
            "m11_init",
            "m11_page_open",
            "m11_select_slot",
            "m11_toggle_lv",
            "m11_export_logs",
            "m11_get_slot_name",
        ) + (SELECTOR if recipe else ()),
        defines=extra, no_jump_tables=recipe,
    )
    menu_kernel, menu_symbols = compile_thumb_kernel(
        media_dir,
        ("zfc_menu16.c" if fx else "zfc_menu15.c" if view else "zfc_menu14.c", "dma640_clean.S") if sound else MENU_SOURCES,
        "zfc_menu_init",
        (
            *(("fn_fx_load",) if recipe else ()),
            *(("capture_tick", "capture_gamma", "capture_decode") if capture else ()),
            "zfc_menu_init",
            "zfc_menu_get_page",
            "zfc_menu_is_owned",
            "zfc_menu_open_root",
            "zfc_menu_open_direct_lut",
            "zfc_menu_prepare_row",
            "zfc_menu_on_rows_build",
            "zfc_menu_render",
            "zfc_menu_action",
            "zfc_menu_fill_page",
            *(("sound_init", "sound_convert", "sound_trigger", "sound_complete",
               "sound_route", "sound_action") if sound else ()),
            *(("view_focal", "view_hist_allowed", "view_init", "view_action", "view_scope_render", "view_crop_jpeg", "view_exif_size", "view_main_size", "view_mask_overlay", "view_pb_preview", "view_pb_sof_match", "view_pb_small_dim") if view else ()),
        ),
        no_jump_tables=True,
        defines=("CAPTURE_OPTIONS",) + extra + b3 + (("M17",) if pre else ()) + (("LIVE_PHOTO",) if live_photo else ()) if capture else (),
    )

    if recipe:
        from zfc_prism.loader import fn_strip
        strip_kernel, strip_symbols = fn_strip.compile_fn_strip_kernel()

    def feature(plan):
        initial_edits = len(plan.edits)
        installed = install_m13(
            plan,
            m9_kernel,
            m9_symbols,
            lv_kernel,
            lv_symbols,
            m11_kernel,
            m11_symbols,
            menu_kernel,
            menu_symbols,
            np3_kernel=np3_kernel,
            np3_symbols=np3_symbols,
        )

        if capture:
            from zfc_prism.loader.capture_options import install
            install(plan, installed["menu"])
        if recipe:
            r = plan.features["fn_recipe"]
            assert len(plan.edits) - initial_edits == 57
            strip = fn_strip.install_fn_strip(
                plan, ctx=r["ctx"], snapshot=r["fn_snapshot"], submit=r["fn_submit"],
                label=r["fn_label"], kernel=strip_kernel, symbols=strip_symbols, extension_menu=True)
            f = strip["functions"]
            import struct
            plan.put(r["ctx"] + 316, struct.pack("<8I", strip["state"], f["fn_strip_init"],
                     strip["cfg_path"], f["fn_strip_cfg_encode"], f["fn_strip_cfg_decode"],
                     f["fn_strip_menu_select"], f["fn_strip_menu_clear"], f["fn_strip_is_assigned"]))

    if feature_only:
        return feature

    blob, _ = build_card_patch(stock, features=[feature])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    max_bytes = 600_000 if fx else 250_000
    assert len(blob) < max_bytes, f"WL.PAT too large ({len(blob)} B >= {max_bytes} B)"
    assert len(patch.init) == 1
    assert set(M13_SITES).issubset({e.address for e in patch.edits})

    spans = {}
    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        assert relocate(patch.tail, patch.relocs, base - LINK_BASE) == bytes(plan.tail)
        for e, edit in zip(patch.edits, plan.edits, strict=True):
            assert relocate(e.replacement, e.relocs, base - LINK_BASE) == edit.replacement
        spans = {}
        for addr, n, thumb, name in plan.code_spans:
            ins = disassemble(bytes(plan.tail[addr - base : addr - base + n]), addr, thumb=thumb)
            spans[name] = dict(bytes=n, instructions=len(ins))

    m13_m = plan.features["m13"]
    info = dict(
        bytes=len(blob),
        tail_bytes=len(blob) - 24,
        spare_bytes=0x200000 - (len(blob) - 24),
        sha256=sha256(blob).hexdigest(),
        m9_kernel_bytes=len(m9_kernel),
        lv_kernel_bytes=len(lv_kernel),
        m11_kernel_bytes=len(m11_kernel),
        menu_kernel_bytes=len(menu_kernel),
        bases=[*CHECK_BASES, LINK_BASE],
        relocations=len(patch.relocs),
        init_count=len(patch.init),
        edit_count=len(patch.edits),
        edits=[hex(e.address) for e in patch.edits],
        spans=spans,
        m11_symbols=m11_symbols,
        menu_symbols=menu_symbols,
        offsets=dict(
            m11_arena=m13_m["m11_arena"] - LINK_BASE,
            m9_arena=m13_m["m9"]["arena"] - LINK_BASE,
            m9_lut_ptr=m13_m["m9"]["lut_ptr"] - LINK_BASE,
            lv_arena=m13_m["lv_lut"]["arena"] - LINK_BASE,
            menu_box=m13_m["menu"]["menu_box"] - LINK_BASE,
            last_ext_cell=m13_m["menu"]["tab"]["last_ext_cell"] - LINK_BASE,
        ),
    )
    if sound:
        from zfc_prism.loader.menu_layout import TAB_PAGE_TBL_LIT
        from zfc_prism.loader.shutter_sound import SITES
        expected = set(M13_SITES) | {TAB_PAGE_TBL_LIT} | SITES.keys()
        if view:
            from zfc_prism.loader.view_assist import SITES as view_sites
            expected.update(view_sites)
            info["view"] = {k: v-LINK_BASE for k, v in plan.features["view"].items()}
        if fx:
            from zfc_prism.loader.photo_fx import SITES as fx_sites
            expected.update(fx_sites)
            info["fx"] = {k: v - LINK_BASE for k, v in plan.features["fx"].items()}
            info["np3_kernel_bytes"] = len(np3_kernel)
        if capture:
            from zfc_prism.loader.capture_options import SITES as cap_sites
            assert expected.isdisjoint(cap_sites)
            expected.update(cap_sites)
            info["capture"] = {k: v - LINK_BASE for k, v in plan.features["capture"].items()}
            info["capture"]["cpu"] = m13_m["menu"]["funcs"]["capture_tick"] - menu_symbols["capture_tick"] - LINK_BASE
            if recipe:
                native = {a for a in fn_strip.SITES if not 0x103C0000 <= a < 0x103E0000}
                assert len(expected)==57 and len(native)==16 and expected.isdisjoint(native)
                expected.update(native)
            assert len(patch.edits) == len(expected)
        assert {e.address for e in patch.edits} == expected
        info["sound"] = {k: v-LINK_BASE for k, v in plan.features["sound"].items()}
    if recipe:
        edits = sorted(patch.edits, key=lambda e: e.address)
        assert len(edits) == 73
        assert not any(0x103C0000 <= a < 0x103E0000 for a in native)
        for a, b in zip(edits, edits[1:]):
            assert a.address + len(a.replacement) <= b.address
        info["fn_recipe"] = {k: v - LINK_BASE for k, v in plan.features["fn_recipe"].items()}
        info["fn_recipe"]["m9_call"] = m13_m["m9"]["m9_call"] - LINK_BASE
        info["fn_recipe"]["m11_init"] = m13_m["m11_funcs"]["m11_init"] - LINK_BASE
        info["fn_recipe"]["fn_fx_load"] = m13_m["menu"]["funcs"]["fn_fx_load"] - LINK_BASE
        info["fn_recipe"]["lv_init"] = m13_m["lv_lut"]["lv_init"] - LINK_BASE
        strip = plan.features["fn_strip"]
        info["fn_strip"] = dict(state=strip["state"]-LINK_BASE,
                                 functions={k:v-LINK_BASE for k,v in strip["functions"].items()},
                                 sites=strip["sites"])
        info["backend_only"] = False
    (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
    (out / ("FnLut.wlcp" if recipe else "Batch1.wlcp" if capture else "M16.wlcp" if fx else "M15.wlcp" if view else "M14.wlcp" if sound else "M13.wlcp")).write_bytes(blob)
    (out / "WL.PAT").write_bytes(blob)
    return blob, plan, feature


if __name__ == "__main__":
    build()
    print((OUT / "static.json").read_text())
