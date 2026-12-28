"""Native Nikon Z fc C 1.81 Extension Menu Framework installer."""

from __future__ import annotations

import struct

from ..assembly import assemble, constant, invoke, jump
from . import menu_layout as ml
from . import menu_tab

MENU_SOURCES = ("zfc_menu.c",)

# Offsets in struct zfc_menu_box (verified against zfc_menu.c)
OFF_READY = 0
OFF_M11_BOX = 4
OFF_M9_ARENA = 8
OFF_LV_ARENA = 12
OFF_FN_SELECT = 16
OFF_FN_TOGGLE_LV = 20
OFF_FN_EXPORT = 24
OFF_FN_GET_NAME = 28
OFF_ROOT_TMPL = 32
OFF_LEAF_TMPL = 36
OFF_ROOT_META_A = 40
OFF_ROOT_META_U = 44
OFF_LUT_META_A = 48
OFF_LUT_META_U = 52
OFF_PICKER_META_A = 56
OFF_PICKER_META_U = 60
OFF_STATUS_META_A = 64
OFF_STATUS_META_U = 68
OFF_PHOTO_CTRLS_A = 72
OFF_PHOTO_CTRLS_U = 76
OFF_PHOTO_META = 80
OFF_PICKER_COUNT = 84
OFF_EXPORT_DONE = 88
OFF_LAST_ER = 92
OFF_STR_TABLE = 96
OFF_PICKER_GEOM = 100
OFF_LABEL_SLOTS = 104
OFF_VALUE_SLOTS = 136
OFF_PICKER_SLOTS = 168
MENU_BOX_SIZE = 512

MENU_STRINGS = (
    ("Extensions", "扩展功能"),
    ("Status", "状态"),
    ("Photo LUT", "照片色彩"),
    ("Preset", "色彩预设"),
    ("Liveview", "实时取景"),
    ("Export", "导出数据"),
    ("ON", "开启"),
    ("OFF", "关闭"),
    ("Done", "完成"),
    ("Loaded", "已加载"),
    ("Version", "版本"),
    ("Saved", "已保存"),
    ("Unsaved", "未保存"),
    ("Record", "记录"),
)
MENU_EXTRA_ASCII = ("--", "", "*", "NO MEM", "NO LV")

MENU_SITES = [
    ml.PAGE_GET_SITE,
    ml.ROW_HOOK_SITE,
    ml.ROUTE_HOOK_SITE,
    ml.ROWS_BUILD_SITE,
    ml.TOUCH_PAGE_SITE,
]


def _make_geom(plan, name: str, visible: int, label_x1: int, val_x0: int) -> int:
    boxes, labels, values = [], [], []
    for i in range(visible):
        y0 = ml.ROW_TOP + i * ml.ROW_PITCH
        y1 = y0 + ml.ROW_HEIGHT
        boxes.extend((72, y0, 702, y1))
        labels.extend((78, y0 + 4, label_x1, y1 - 4))
        values.extend((val_x0, y0, 702, y1))
    fmt = f"<{visible * 4}h"
    b_addr = plan.alloc(struct.pack(fmt, *boxes), name=f"{name}_boxes")
    l_addr = plan.alloc(struct.pack(fmt, *labels), name=f"{name}_lbls")
    v_addr = plan.alloc(struct.pack(fmt, *values), name=f"{name}_vals")
    return plan.alloc(struct.pack("<4I", visible, b_addr, l_addr, v_addr), name=f"{name}_geom")


def _make_controls(plan, name: str, row_ids, label_slots, value_slots, flags: int) -> int:
    buf = bytearray()
    for i, cid in enumerate(row_ids):
        slot = label_slots[i % len(label_slots)]
        vslot = value_slots[i % len(value_slots)]
        # +12 = 0 (never 1!), +16 = 0x1209 (ASCII) / 0x3009 (UTF-16), +20 = value_slot
        buf.extend(struct.pack("<7I", slot, 0xFFFF, 0xFFFF, 0, flags, vslot, cid))
    return plan.alloc(bytes(buf), name=name)


def _make_root_layout(plan, im) -> int:
    """Root page layout: SETUP title record (0x0A15) + blank right-corner text (0x0A16) + terminator."""
    base = im.read(ml.SETUP_LAY_ADDR, 64)
    title_rec = bytearray(base[:32])
    struct.pack_into("<I", title_rec, 0, ml.SLOT_ROOT_TITLE)
    blank_rec = bytearray(base[:32])
    struct.pack_into("<I", blank_rec, 0, ml.SLOT_EMPTY)
    struct.pack_into("<4h", blank_rec, 16, 628, 0, 720, 54)
    struct.pack_into("<I", blank_rec, 28, 0x0A16 << 16)
    term_rec = base[32:64]
    return plan.alloc(bytes(title_rec) + bytes(blank_rec) + term_rec, name="root_layout")


def _make_leaf_layout(plan, im, name: str, title_slot: int, title_id: int) -> int:
    """Child page layout: cloned LEAF_18C title record with unique title_id + back-arrow record (0x4) + terminator."""
    raw = bytearray(im.read(ml.LEAF_LAY_ADDR, 96))
    struct.pack_into("<I", raw, 0, title_slot)
    struct.pack_into("<I", raw, 28, title_id << 16)
    return plan.alloc(bytes(raw), name=name)


def _read_page_events(image, addr: int) -> list[int]:
    words = []
    for i in range(64):
        rec = struct.unpack_from("<4I", image.data, (addr - image.base) + i * 16)
        words.extend(rec)
        if rec[0] == ml.EVT_TERMINATOR:
            return words
    raise ValueError(f"Missing 0x31B terminator in leaf event table at {addr:#x}")


def _make_page_meta(plan, name: str, base_flags: int, geom: int, layout: int, ctrls: int, disp: int, rows: int, extra: int) -> int:
    return plan.alloc(
        struct.pack("<7I", base_flags, geom, layout, ctrls, disp, rows, extra),
        name=name,
    )


def _install_photo_direct_row(plan, direct_lut_addr: int) -> tuple[int, int, tuple[tuple[int, int], ...]]:
    im = plan.image
    scat_src = 0x120893D4 - im.base
    meta_off = ml.PHOTO_META - 0xC1800000
    flags, geom, layout, ctrls, disp, rows, extra = struct.unpack_from("<7I", im.data, scat_src + meta_off)
    if (rows & 0xFFFF) != ml.PHOTO_STOCK_ROWS:
        raise ValueError(f"Unexpected Photo Shooting menu row count: {rows:#x}")

    stock_ctrls = im.read(ctrls, ml.PHOTO_STOCK_ROWS * 28)
    entry = bytearray(stock_ctrls[-28:])
    struct.pack_into("<I", entry, 0, ml.SLOT_LUT_TITLE)
    struct.pack_into("<I", entry, 20, 0)  # clear inherited Silent photography 'OFF' value slot
    struct.pack_into("<I", entry, 24, ml.PHOTO_DIRECT_ID)
    struct.pack_into("<I", entry, 16, 0x300D)
    ctrls_u = plan.alloc(stock_ctrls + entry, name="photo_ctrls_u")
    struct.pack_into("<I", entry, 16, 0x120D)
    ctrls_a = plan.alloc(stock_ctrls + entry, name="photo_ctrls_a")

    # Clone last photo row's event table (1696 B) and redirect activation events to `direct_lut_addr`.
    raw_disp = im.read(ml.PHOTO_LAST_DISP, ml.PHOTO_LAST_DISP_BYTES)
    words = list(struct.unpack(f"<{len(raw_disp) // 4}I", raw_disp))
    redirected = []
    for i in range(0, len(words), 4):
        ev = words[i]
        if ev == ml.EVT_TERMINATOR:
            break
        if ev in ml.ACTIVATE_EVENTS:
            words[i + 1] = direct_lut_addr | 1
            words[i + 2] = 0
            words[i + 3] = ml.EVT_NO_CHANGE
            redirected.append(ev)
    if sorted(redirected) != sorted(ml.ACTIVATE_EVENTS):
        raise ValueError(f"Unexpected Photo last-row events: {[hex(e) for e in redirected]}")
    row_ev = plan.alloc(struct.pack(f"<{len(words)}I", *words), name="photo_direct_ev")
    stock_disp = im.read(disp, ml.PHOTO_STOCK_ROWS * 4)
    new_disp = plan.alloc(stock_disp + struct.pack("<I", row_ev), name="photo_disp")

    new_rows = (rows & 0xFFFF0000) | (ml.PHOTO_STOCK_ROWS + 1)
    ram_writes = (
        (ml.PHOTO_META + 12, ctrls_a),
        (ml.PHOTO_META + 16, new_disp),
        (ml.PHOTO_META + 20, new_rows),
    )
    return ctrls_a, ctrls_u, ram_writes


def install_menu_framework(
    plan,
    menu_kernel: bytes,
    menu_symbols: dict[str, int],
    *,
    m11_arena: int,
    m9_arena: int,
    lv_arena: int,
    m11_funcs: dict[str, int],
    install_tab: bool = True,
    install_photo_direct: bool = True,
    fx: bool = False,
) -> dict:
    """Install Z fc Extension Menu Framework (Root 955, Photo LUT 960, Preset 961, Status 974)."""
    im = plan.image
    scat_src = 0x120893D4 - im.base

    sound = "sound_init" in menu_symbols
    root_ids = (*ml.ROOT_IDS, 0x241B) if sound else ml.ROOT_IDS
    view = "view_init" in menu_symbols
    if view:
        root_ids = (*root_ids, 0x2421)
    if fx:
        root_ids = (*root_ids, 0x2429)
    capture = "capture_tick" in menu_symbols
    if capture:
        root_ids = (*root_ids, 0x2446)
    pre = plan.features.get("precapture")
    if pre:
        root_ids = (*root_ids, 0x2450) if capture else (ml.ROOT_IDS[0],)
    b3 = plan.features.get("batch3")
    if b3:
        root_ids = (*root_ids, 0x2451) if capture else (0x2452, 0x2451)
    rows = len(root_ids)
    menu_box = plan.alloc(bytes(1536 if fx else 1216 if view else 832 if sound else MENU_BOX_SIZE), name="zfc_menu_box")
    menu_cpu = plan.alloc(menu_kernel, name="zfc_menu_cpu", thumb=True, is_code=True)
    mf = {k: menu_cpu + v for k, v in menu_symbols.items()}

    # Build per-page geometries & custom layouts matching Z fc C 1.81 / Z30 menu framework.
    root_geom = _make_geom(plan, "menu_root", visible=rows, label_x1=398, val_x0=408)
    recipe = "fn_fx_load" in menu_symbols
    lut_rows = 6 if recipe else 5 if fx else 3
    lut_geom = _make_geom(plan, "menu_lut", visible=lut_rows, label_x1=398, val_x0=408)
    status_geom = _make_geom(plan, "menu_status", visible=5, label_x1=398, val_x0=408)
    pick_geom = _make_geom(plan, "menu_pick", visible=8, label_x1=620, val_x0=630)

    root_layout = _make_root_layout(plan, im)
    lut_layout = _make_leaf_layout(plan, im, "lut_layout", ml.SLOT_LUT_TITLE, 0x2418)
    pick_layout = _make_leaf_layout(plan, im, "picker_layout", ml.SLOT_PRESET_TITLE, 0x2419)
    status_layout = _make_leaf_layout(plan, im, "status_layout", ml.SLOT_STATUS_TITLE, 0x241A)

    leaf_meta = struct.unpack_from("<7I", im.data, scat_src + (ml.LEAF_TEMPLATE_META - 0xC1800000))
    root_flags = leaf_meta[0] & ~8  # 0x1000: keep ancestor tab bar visible on root page
    leaf_flags = leaf_meta[0]       # 0x1008: stock LEAF_18C flags cleanly hide parent page
    ext_extra = leaf_meta[6]

    # Clone LEAF_18C event table for extension rows (route hook intercepts activate events).
    leaf_ev_words = _read_page_events(im, ml.LEAF_DISP0)
    page_ev = plan.alloc(struct.pack(f"<{len(leaf_ev_words)}I", *leaf_ev_words), name="menu_row_ev")
    disp_root = plan.alloc(struct.pack(f"<{rows}I", *([page_ev]*rows)), name="menu_disp_root")
    disp_lut = plan.alloc(struct.pack(f"<{lut_rows}I", *([page_ev] * lut_rows)), name="menu_disp_lut")
    disp_status = plan.alloc(struct.pack("<5I", *([page_ev] * 5)), name="menu_disp_status")
    disp_picker = plan.alloc(struct.pack("<17I", *([page_ev] * 17)), name="menu_disp_picker")

    # Language-paired control tables (flags 0x1209 ASCII / 0x3009 UTF-16, +12=0, +20=value_slot).
    lut_ids = (0x23F6, 0x242A, 0x23F7, 0x242B, 0x23F8) if fx else ml.LUT_IDS
    if recipe:
        # Scan the stock scatter-initialized page objects and 28-byte controls.
        def word(va):
            offset = scat_src + va - 0xC1800000 if va >= 0xC1800000 else va - im.base
            return struct.unpack_from("<I", im.data, offset)[0]
        ids = []
        for idx in range(942):
            meta = word(ml.PAGE0_BASE + 44*idx + 40)
            if 0xC1800000 <= meta < 0xC18F8E50:
                ctrls, count = word(meta+12), word(meta+20) & 0xffff
                if 0x10020000 <= ctrls <= 0x12000000 and count < 512:
                    ids.extend(word(ctrls+28*j+24) for j in range(count))
        assert len(ids) == 3845 and max(ids) < 0x244F
        lut_ids += (0x244F,)
    root_c_a = _make_controls(plan, "root_ca", root_ids, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x1209)
    root_c_u = _make_controls(plan, "root_cu", root_ids, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x3009)
    lut_c_a = _make_controls(plan, "lut_ca", lut_ids, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x1209)
    lut_c_u = _make_controls(plan, "lut_cu", lut_ids, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x3009)
    st_c_a = _make_controls(plan, "st_ca", ml.STATUS_IDS, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x1209)
    st_c_u = _make_controls(plan, "st_cu", ml.STATUS_IDS, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x3009)
    pk_c_a = _make_controls(plan, "pk_ca", ml.PICKER_IDS, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x1209)
    pk_c_u = _make_controls(plan, "pk_cu", ml.PICKER_IDS, ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, 0x3009)

    # Root page uses flags 0x1000 (tab bar visible); child pages use stock LEAF_18C flags 0x1008.
    root_meta_a = _make_page_meta(plan, "root_ma", root_flags, root_geom, root_layout, root_c_a, disp_root, (rows << 16) | rows, ext_extra)
    root_meta_u = _make_page_meta(plan, "root_mu", root_flags, root_geom, root_layout, root_c_u, disp_root, (rows << 16) | rows, ext_extra)
    lut_meta_a = _make_page_meta(plan, "lut_ma", leaf_flags, lut_geom, lut_layout, lut_c_a, disp_lut, (lut_rows << 16) | lut_rows, ext_extra)
    lut_meta_u = _make_page_meta(plan, "lut_mu", leaf_flags, lut_geom, lut_layout, lut_c_u, disp_lut, (lut_rows << 16) | lut_rows, ext_extra)
    pk_meta_a = _make_page_meta(plan, "pk_ma", leaf_flags, pick_geom, pick_layout, pk_c_a, disp_picker, (1 << 16) | 1, ext_extra)
    pk_meta_u = _make_page_meta(plan, "pk_mu", leaf_flags, pick_geom, pick_layout, pk_c_u, disp_picker, (1 << 16) | 1, ext_extra)
    st_meta_a = _make_page_meta(plan, "st_ma", leaf_flags, status_geom, status_layout, st_c_a, disp_status, (5 << 16) | 5, ext_extra)
    st_meta_u = _make_page_meta(plan, "st_mu", leaf_flags, status_geom, status_layout, st_c_u, disp_status, (5 << 16) | 5, ext_extra)

    # Custom vtable: render_cb refreshes text slots & binds row label/value widgets.
    # vtable[3] (zero_cb + 4) is page_is_enabled(): MUST return 1 or TAB_BAR recurses infinitely!
    zero_cb = plan.address
    plan.alloc(assemble("movs r0, #0; bx lr; movs r0, #1; bx lr;", zero_cb), name="menu_zero_cb", is_code=True, thumb=True)

    render_cb = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r4, lr}};
            mov r1, r0;
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_render'])}
            movs r0, #0;
            pop {{r4, pc}};
            """,
            render_cb,
        ),
        name="menu_render_cb",
        is_code=True,
        thumb=True,
    )
    vtable = plan.alloc(
        struct.pack(
            "<8I",
            render_cb | 1,
            zero_cb | 1,
            ml.EVENT_DEF_FN,
            (zero_cb + 4) | 1,
            zero_cb | 1,
            zero_cb | 1,
            zero_cb | 1,
            ml.EVENT_DEF_FN,
        ),
        name="menu_vtable",
    )

    # Photo Shooting direct row callback.
    direct_lut_cb = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r4, lr}};
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_open_direct_lut'])}
            movs r0, #0;
            pop {{r4, pc}};
            """,
            direct_lut_cb,
        ),
        name="menu_direct_lut_cb",
        is_code=True,
        thumb=True,
    )
    photo_ctrls_a, photo_ctrls_u, photo_ram_writes = (0, 0, ())
    if install_photo_direct:
        photo_ctrls_a, photo_ctrls_u, photo_ram_writes = _install_photo_direct_row(plan, direct_lut_cb)

    # 8th tab activation callback (bypasses 0x104545a4's target >= 0x3AE no-op ceiling).
    open_root_cb = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r4, lr}};
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_open_root'])}
            movs r0, #0;
            pop {{r4, pc}};
            """,
            open_root_cb,
        ),
        name="menu_open_root_cb",
        is_code=True,
        thumb=True,
    )

    tab_info = (
        menu_tab.install_menu_tab(plan, root_page=ml.ROOT_PAGE, open_root_cb=open_root_cb)
        if install_tab
        else None
    )
    all_ram_writes = (*photo_ram_writes, *(tab_info["ram_writes"] if tab_info else ()))

    # Boot initializer (runs AFTER m11_boot sets up slot_mask & arenas!).
    str_ptrs = []
    for en, zh in MENU_STRINGS:
        str_ptrs.append(plan.alloc(en.encode("ascii") + b"\x00"))
        str_ptrs.append(plan.alloc(zh.encode("utf-16le") + b"\x00\x00"))
    for s in MENU_EXTRA_ASCII:
        str_ptrs.append(plan.alloc(s.encode("ascii") + b"\x00"))
    if sound:
        for en, zh in (("Shutter Sound", "快门声音"), ("Sound", "声音"), ("Volume", "音量"),
                       ("Preview", "播放"), ("Reload", "重新加载"), ("Stock", "原声"),
                       ("Busy", "播放中"), ("Failed", "失败"), ("SHUTTER.WAV", "SHUTTER.WAV")):
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
        layout = _make_leaf_layout(plan, im, "sound_layout", 276, 0x2420)
        geom = _make_geom(plan, "sound", visible=4, label_x1=370, val_x0=380)
        disp = plan.alloc(struct.pack("<4I", *([page_ev]*4)), name="sound_events")
        for i, flags in enumerate((0x1209, 0x3009)):
            ctrls = _make_controls(plan, f"sound_c{i}", tuple(range(0x241C, 0x2420)),
                                   ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, flags)
            meta = _make_page_meta(plan, f"sound_m{i}", leaf_flags, geom, layout, ctrls,
                                   disp, 0x40004, ext_extra)
            plan.put(menu_box + 556 + i*4, struct.pack("<I", meta))
        from .shutter_sound import install_audio
        install_audio(plan, menu_box + 576, mf)
    if view:
        assert len(str_ptrs) == 51
        for en, zh in (("View Assist", "取景显示"), ("Focal length", "焦距显示"),
                       ("Photo highlights", "照片高光显示"), ("Brightness", "亮度"),
                       ("Histogram DISP", "直方图 DISP"), ("All", "全部"),
                       ("Normal", "标准"), ("+ Horizon", "+ 水平"),
                       ("Scope mode", "直方图模式"), ("Aspect mask", "画幅比例"),
                       ("RGB", "RGB"), ("Waveform", "波形图"),
                       ("Parade", "分量"), ("False Color", "曝光色"),
                       ("XPAN", "XPAN"), ("2.35:1", "2.35:1"),
                       ("16:9", "16:9"), ("1:1", "1:1")):
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
        layout = _make_leaf_layout(plan, im, "view_layout", 270, 0x2428)
        geom = _make_geom(plan, "view", visible=6, label_x1=380, val_x0=390)
        disp = plan.alloc(struct.pack("<6I", *([page_ev]*6)), name="view_events")
        for i, flags in enumerate((0x1209, 0x3009)):
            ctrls = _make_controls(plan, f"view_c{i}", tuple(range(0x2422, 0x2428)),
                                   ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, flags)
            meta = _make_page_meta(plan, f"view_m{i}", leaf_flags, geom, layout, ctrls,
                                   disp, 0x60006, ext_extra)
            plan.put(menu_box + 876 + i*4, struct.pack("<I", meta))
        from .view_assist import install_view
        install_view(plan, menu_box + 896, mf)
    if fx:
        assert len(str_ptrs) == 87, f"Expected 87 strings before M16, got {len(str_ptrs)}"
        for en, zh in (
            ("Photo FX", "照片效果"), ("Strength", "强度"), ("Cloud NP3", "创意色彩"),
            ("Soft Focus", "柔焦风格"), ("Soft Level", "柔焦强度"), ("White Mist", "白柔"),
            ("Black Mist", "黑柔"), ("Low", "弱"), ("Mid", "中"), ("Strong", "强"),
            ("Film Grain", "电影噪点"), ("Grain Level", "噪点强度"), ("Grain NEF", "噪点写NEF"),
            ("Date Stamp", "日期水印"), ("Stamp Style", "水印风格"),
            ("Orange", "琥珀"), ("Red", "红"), ("Yellow", "黄"), ("White", "白"),
            ("Orange+G", "琥珀+光"), ("Red+G", "红+光"), ("Yellow+G", "黄+光"), ("White+G", "白+光"),
        ):
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
        fx_layout = _make_leaf_layout(plan, im, "fx_layout", 271, 0x2433)
        fx_ids = tuple(range(0x242C, 0x2433)) + ((0x2452,) if b3 else ())
        nfx = len(fx_ids)
        fx_geom = _make_geom(plan, "fx", visible=nfx, label_x1=380, val_x0=390)
        fx_disp = plan.alloc(struct.pack(f"<{nfx}I", *([page_ev] * nfx)), name="fx_events")
        for i, flags in enumerate((0x1209, 0x3009)):
            ctrls = _make_controls(plan, f"fx_c{i}", fx_ids,
                                   ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, flags)
            meta = _make_page_meta(plan, f"fx_m{i}", leaf_flags, fx_geom, fx_layout, ctrls,
                                   fx_disp, nfx*0x10001, ext_extra)
            plan.put(menu_box + 1260 + i * 4, struct.pack("<I", meta))
        np3_layout = _make_leaf_layout(plan, im, "np3_layout", 272, 0x2445)
        np3_geom = _make_geom(plan, "np3_pick", visible=8, label_x1=620, val_x0=630)
        np3_disp = plan.alloc(struct.pack("<17I", *([page_ev] * 17)), name="np3_events")
        for i, flags in enumerate((0x1209, 0x3009)):
            ctrls = _make_controls(plan, f"np3_c{i}", tuple(range(0x2434, 0x2445)),
                                   ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, flags)
            meta = _make_page_meta(plan, f"np3_m{i}", leaf_flags, np3_geom, np3_layout, ctrls,
                                   np3_disp, (1 << 16) | 1, ext_extra)
            plan.put(menu_box + 1324 + i * 4, struct.pack("<I", meta))
        plan.put(menu_box + 1348, struct.pack("<I", np3_geom))
    if capture:
        from .capture_options import LABELS, PAGE_OFFSET
        assert len(str_ptrs) == 133
        for en, zh in LABELS:
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
        lp_f = plan.features.get("live_photo")
        cap_ids = tuple(range(0x2447, 0x244E)) + ((0x245A,) if lp_f else ())
        ncap = len(cap_ids)
        layout = _make_leaf_layout(plan, im, "capture_layout", 273, 0x244E)
        geom = _make_geom(plan, "capture", visible=ncap, label_x1=398, val_x0=408)
        events = plan.alloc(struct.pack(f"<{ncap}I", *([page_ev]*ncap)), name="capture_events")
        for i, flags in enumerate((0x1209, 0x3009)):
            ctrls = _make_controls(plan, f"capture_c{i}", cap_ids,
                                   ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, flags)
            meta = _make_page_meta(plan, f"capture_m{i}", leaf_flags, geom, layout, ctrls,
                                   events, ncap * 0x10001, ext_extra)
            plan.put(menu_box + PAGE_OFFSET + 44 + i*4, struct.pack("<I", meta))
    if recipe:
        assert len(str_ptrs) == 173
        str_ptrs.extend((plan.alloc(b"Fn style dial\0"), plan.alloc("Fn 风格快调\0".encode("utf-16le"))))
    if pre:
        from .precapture import LABELS
        assert len(str_ptrs) <= 256
        str_ptrs.extend([0] * (256 - len(str_ptrs)))
        str_ptrs.extend([pre["state"], pre["pc_cycle"] | 1])
        for en, zh in LABELS:
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
    if b3:
        from .batch3 import LABELS
        page = plan.alloc(bytes(56), name="b3_page")
        b3["page"] = page
        layout = _make_leaf_layout(plan, im, "b3_layout", 253, 0x2459)
        geom = _make_geom(plan, "b3", visible=6, label_x1=398, val_x0=408)
        events = plan.alloc(struct.pack("<6I", *([page_ev]*6)), name="b3_events")
        for i, flags in enumerate((0x1209, 0x3009)):
            ctrls = _make_controls(plan, f"b3_c{i}", range(0x2453, 0x2459),
                                   ml.SCREEN_LABEL_SLOTS, ml.SCREEN_VALUE_SLOTS, flags)
            meta = _make_page_meta(plan, f"b3_m{i}", leaf_flags, geom, layout, ctrls,
                                   events, 0x60006, ext_extra)
            plan.put(page + 44 + i*4, struct.pack("<I", meta))
        assert len(str_ptrs) <= 272
        str_ptrs.extend([0] * (272-len(str_ptrs)))
        str_ptrs.extend([b3["state"], b3["b3_action"] | 1, page])
        for en, zh in LABELS:
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
    lp_f = plan.features.get("live_photo")
    if lp_f and capture:
        from ..platform.fonts import hans_codepoints, missing_hans_glyphs
        from .live_photo import LABELS as LP_LABELS, STATUS_LABELS
        assert len(str_ptrs) <= 304
        str_ptrs.extend([0] * (304 - len(str_ptrs)))
        str_ptrs.extend([lp_f["state"], lp_f["functions"]["lp_select"] | 1, lp_f["functions"]["lp_status"] | 1])
        for en, zh in LP_LABELS:
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(plan.alloc(zh.encode("utf-16le") + bytes(2)))
        assert len(str_ptrs) == 317
        str_ptrs.extend([lp_f["functions"]["lp_export"] | 1, lp_f["log_path"]])
        # This font has a small subset of Chinese characters. The menu uses
        # the ASCII widget for any unsupported status, never a missing glyph.
        glyphs = hans_codepoints(plan.source)
        for en, zh in STATUS_LABELS:
            str_ptrs.append(plan.alloc(en.encode("ascii") + bytes(1)))
            str_ptrs.append(0 if missing_hans_glyphs(zh, glyphs)
                            else plan.alloc(zh.encode("utf-16le") + bytes(2)))
        assert len(str_ptrs) == 345
    str_table = plan.alloc(struct.pack(f"<{len(str_ptrs)}I", *str_ptrs), name="menu_str_table")

    boot_addr = plan.address
    stores = [
        (OFF_M11_BOX, m11_arena),
        (OFF_M9_ARENA, m9_arena),
        (OFF_LV_ARENA, lv_arena),
        (OFF_FN_SELECT, m11_funcs["m11_select_slot"]),
        (OFF_FN_TOGGLE_LV, m11_funcs["m11_toggle_lv"]),
        (OFF_FN_EXPORT, m11_funcs["m11_export_logs"]),
        (OFF_FN_GET_NAME, m11_funcs["m11_get_slot_name"]),
        (OFF_ROOT_TMPL, ml.SETUP_OBJECT),
        (OFF_LEAF_TMPL, ml.LEAF_TEMPLATE_OBJ),
        (OFF_ROOT_META_A, root_meta_a),
        (OFF_ROOT_META_U, root_meta_u),
        (OFF_LUT_META_A, lut_meta_a),
        (OFF_LUT_META_U, lut_meta_u),
        (OFF_PICKER_META_A, pk_meta_a),
        (OFF_PICKER_META_U, pk_meta_u),
        (OFF_STATUS_META_A, st_meta_a),
        (OFF_STATUS_META_U, st_meta_u),
        (OFF_PHOTO_CTRLS_A, photo_ctrls_a),
        (OFF_PHOTO_CTRLS_U, photo_ctrls_u),
        (OFF_PHOTO_META, ml.PHOTO_META),
        (OFF_STR_TABLE, str_table),
        (OFF_PICKER_GEOM, pick_geom),
    ]
    asm_lines = ["push {r4, lr};", constant("r4", menu_box)]
    for off, val in stores:
        asm_lines.append(f"{constant('r0', val)} str r0, [r4, #{off}];")
    for i, slot in enumerate(ml.SCREEN_LABEL_SLOTS):
        asm_lines.append(f"movw r0, #{slot}; str r0, [r4, #{OFF_LABEL_SLOTS + i * 4}];")
    for i, slot in enumerate(ml.SCREEN_VALUE_SLOTS):
        asm_lines.append(f"movw r0, #{slot}; str r0, [r4, #{OFF_VALUE_SLOTS + i * 4}];")
    asm_lines.append("mov r0, r4;")
    asm_lines.append(invoke(mf["zfc_menu_init"]))
    # Assign our shared vtable (+16 = +4 words) to all four extension page objects.
    asm_lines.append(constant("r1", vtable))
    if b3:
        asm_lines.append(constant("r0", page) + "str r1, [r0,#16];")
    for page_off in (240, 288, 336, 384) + ((512,) if sound else ()) + ((832,) if view else ()) + ((1216, 1280) if fx else ()) + ((PAGE_OFFSET,) if capture else ()):
        asm_lines.append(f"{constant('r0', page_off + 16)} str r1, [r4, r0];")
    # Apply RAM metadata patches (Photo Shooting direct row & 8th menu tab) after menu_box is ready.
    for addr, val in all_ram_writes:
        asm_lines.append(f"{constant('r0', addr)} {constant('r1', val)} str r1, [r0];")
    asm_lines.append("pop {r4, pc};")
    boot_code = assemble("\n".join(asm_lines), boot_addr)
    plan.alloc(boot_code, name="menu_boot", is_code=True, thumb=True)

    # Wait: verify exact C offsetof for root_page, lut_page, picker_page, status_page!
    # We'll verify via compile-time _Static_assert in zfc_menu.c OR check exact struct layout:
    # 24*4 = 96, +32 (label_slots) = 128, +32 (value_slots) = 160, +68 (picker_slots[17]) = 228, +4 (pad0) = 232, align(16) -> 240!
    # Good thing we checked manually! Let's fix those offsets dynamically below? Better: fix zfc_menu.c or use exact offsets 240, 288, 336, 384 (240+44=284->288, +44=332->336, +44=380->384; text_buf at 384+44=428->432, +64=496 <= 512!).
    # Re-patch the 4 page_off constants in the code above cleanly by rebuilding after fixing struct!

    # Install the 5 verified UI hooks.
    # 1) PAGE_GET (0x1044F1D6, 12 B)
    get_hook = plan.address
    plan.alloc(
        assemble(
            f"""
            cmp r0, #2;
            bne orig_get;
            push {{r1-r3, lr}};
            mov r2, r1;
            mov r1, r0;
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_get_page'])}
            cmp r0, #0;
            pop {{r1-r3, lr}};
            beq orig_get_reload;
            bx lr;
        orig_get_reload:
            movs r0, #2;
        orig_get:
            cmp r0, #7;
            mov r2, r0;
            mov.w r0, #0;
            bhs out_get;
            {constant('r0', ml.PAGE_TABLES_PTR)}
            {constant('r12', ml.PAGE_GET_RESUME | 1)}
            bx r12;
        out_get:
            bx lr;
            """,
            get_hook,
        ),
        name="menu_page_get_hook",
        is_code=True,
        thumb=True,
    )
    plan.edit(
        ml.PAGE_GET_SITE,
        jump(ml.PAGE_GET_SITE, get_hook, len(ml.PAGE_GET_EXPECTED)),
        "menu_page_get",
        expected=ml.PAGE_GET_EXPECTED,
        is_code=True,
        thumb=True,
    )

    # 2) ROW_HOOK (0x10455998, 8 B)
    row_hook = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r0-r4, lr}};
            mov r2, r1;
            mov r1, r0;
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_prepare_row'])}
            str r0, [sp, #4];
            pop {{r0-r4, lr}};
            push.w {{r0-r11, lr}};
            mov r7, r0;
            ldr r0, [r0, #0x28];
            {constant('r12', ml.ROW_HOOK_RESUME | 1)}
            bx r12;
            """,
            row_hook,
        ),
        name="menu_row_hook",
        is_code=True,
        thumb=True,
    )
    plan.edit(
        ml.ROW_HOOK_SITE,
        jump(ml.ROW_HOOK_SITE, row_hook, len(ml.ROW_HOOK_EXPECTED)),
        "menu_row_hook",
        expected=ml.ROW_HOOK_EXPECTED,
        is_code=True,
        thumb=True,
    )

    # 3) ROUTE_HOOK (0x103C61F8, 8 B) — Z fc handled sentinel is 0x3AE!
    route_hook = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r0-r4, lr}};
            mov r4, r0;
            mov r1, r4;
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_is_owned'])}
            cmp r0, #0;
            beq route_orig;
            ldr r3, [sp, #4];
            {constant('r2', ml.EVT_RIGHT)} cmp r3, r2; beq route_act;
            {constant('r2', ml.EVT_OK_CENTER)} cmp r3, r2; beq route_act;
            {constant('r2', ml.EVT_SUBDIAL_PRESS)} cmp r3, r2; beq route_act;
            {constant('r2', ml.EVT_TOUCH_OK)} cmp r3, r2; beq route_act;
            {constant('r2', ml.EVT_COMPAT_OK)} cmp r3, r2; bne route_orig;
        route_act:
            {constant('r0', menu_box)}
            mov r1, r4;
            mov r2, r3;
            {invoke(mf['zfc_menu_action'])}
            add sp, #4;
            pop {{r1-r4, lr}};
            movw r0, #{ml.EVT_NO_CHANGE};
            bx lr;
        route_orig:
            pop {{r0-r4, lr}};
            push.w {{r4-r10, lr}};
            movs r5, r0;
            mov r6, r1;
            {constant('r12', ml.ROUTE_HOOK_RESUME | 1)}
            bx r12;
            """,
            route_hook,
        ),
        name="menu_route_hook",
        is_code=True,
        thumb=True,
    )
    plan.edit(
        ml.ROUTE_HOOK_SITE,
        jump(ml.ROUTE_HOOK_SITE, route_hook, len(ml.ROUTE_HOOK_EXPECTED)),
        "menu_route_hook",
        expected=ml.ROUTE_HOOK_EXPECTED,
        is_code=True,
        thumb=True,
    )

    # 4) ROWS_BUILD (0x10453FF4, 10 B)
    rb_hook = plan.address
    plan.alloc(
        assemble(
            f"""
            cmp r1, #0;
            bne rb_orig;
            cmp r0, #0;
            beq rb_orig;
            push {{r0-r4, lr}};
            mov r1, r0;
            {constant('r0', menu_box)}
            {invoke(mf['zfc_menu_on_rows_build'])}
            pop {{r0-r4, lr}};
        rb_orig:
            push.w {{r0, r1, r4-r11, lr}};
            movs r5, r0;
            mov.w r6, #0;
            {constant('r12', ml.ROWS_BUILD_RESUME | 1)}
            bx r12;
            """,
            rb_hook,
        ),
        name="menu_rows_build_hook",
        is_code=True,
        thumb=True,
    )
    plan.edit(
        ml.ROWS_BUILD_SITE,
        jump(ml.ROWS_BUILD_SITE, rb_hook, len(ml.ROWS_BUILD_EXPECTED)),
        "menu_rows_build",
        expected=ml.ROWS_BUILD_EXPECTED,
        is_code=True,
        thumb=True,
    )

    # 5) TOUCH_PAGE_HOOK (0x1046BFD8, 8 B) — preserve cmp r1, #1 flags!
    touch_hook = plan.address
    plan.alloc(
        assemble(
            f"""
            cmp r8, r0;
            bne active_page;
            ldr r5, [r0, #8];
            b done_touch;
        active_page:
            mov r5, r8;
        done_touch:
            add.w fp, r4, #12;
            cmp r1, #1;
            {constant('r12', ml.TOUCH_PAGE_RESUME | 1)}
            bx r12;
            """,
            touch_hook,
        ),
        name="menu_touch_hook",
        is_code=True,
        thumb=True,
    )
    plan.edit(
        ml.TOUCH_PAGE_SITE,
        jump(ml.TOUCH_PAGE_SITE, touch_hook, len(ml.TOUCH_PAGE_EXPECTED)),
        "menu_touch_page",
        expected=ml.TOUCH_PAGE_EXPECTED,
        is_code=True,
        thumb=True,
    )

    info = dict(
        menu_box=menu_box,
        menu_boot=boot_addr,
        vtable=vtable,
        render_cb=render_cb,
        open_root_cb=open_root_cb,
        direct_lut_cb=direct_lut_cb,
        funcs=mf,
        tab=tab_info,
        pages=dict(
            root=ml.ROOT_PAGE,
            photo_lut=ml.PHOTO_LUT_PAGE,
            preset=ml.PRESET_PAGE,
            status=ml.STATUS_PAGE,
            **({"sound": 962} if sound else {}),
            **({"view": 963} if view else {}),
            **({"batch3": 967} if b3 else {}),
            **({"capture": 966} if capture else {}),
            **({"fx": 964, "np3": 965} if fx else {}),
        ),
        photo_direct_installed=install_photo_direct,
    )
    plan.features["menu_framework"] = info
    return info
