"""Add an 8th left-side tab to Nikon Z fc C 1.81 menu tab bar (no image-table hooks required)."""

from __future__ import annotations

import struct

from ..assembly import assemble, constant, jump
from . import menu_layout as ml


def _read_event_table(image, addr: int, max_entries: int = 160) -> list[int]:
    """Read a 16-byte-per-entry Z fc event table up to and including EVT_TERMINATOR (0x31B)."""
    words: list[int] = []
    for i in range(max_entries):
        rec = struct.unpack_from("<4I", image.data, (addr - image.base) + i * 16)
        words.extend(rec)
        if rec[0] == ml.EVT_TERMINATOR:
            return words
    raise ValueError(f"Missing 0x{ml.EVT_TERMINATOR:x} terminator in event table at {addr:#x}")


def install_menu_tab(plan, *, root_page: int = ml.ROOT_PAGE, open_root_cb: int | None = None) -> dict:
    """Install the 8th left menu tab pointing to `root_page` with safe 0x3D07 exit clamping."""
    im = plan.image
    meta_off = ml.TAB_META - 0xC1800000
    scat_src = 0x120893D4 - im.base
    flags, geometry, layout, controls, dispatch, rows, extra = struct.unpack_from(
        "<7I", im.data, scat_src + meta_off
    )
    if rows != (ml.TAB_COUNT << 16) | ml.TAB_COUNT:
        raise ValueError(f"Unexpected stock tab bar row count: {rows:#x}")
    if im.read(ml.TAB_STORE_SITE, len(ml.TAB_STORE_EXPECTED)) != ml.TAB_STORE_EXPECTED:
        raise ValueError("Unexpected stock last-tab store bytes")
    if im.read(ml.TAB_RESTORE_SITE, len(ml.TAB_RESTORE_EXPECTED)) != ml.TAB_RESTORE_EXPECTED:
        raise ValueError("Unexpected stock last-tab restore bytes")

    # 1) Controls: 7 stock tabs + 8th tab using built-in icon_set 7 and fallback icon 0x240.
    stock_controls = im.read(controls, ml.TAB_COUNT * 28)
    ours = bytearray(stock_controls[ml.SETUP_TAB_IDX * 28 : (ml.SETUP_TAB_IDX + 1) * 28])
    struct.pack_into("<3I", ours, 0, ml.TAB_ICON_FALLBACK, 0xFFFF, 0xFFFF)
    struct.pack_into("<I", ours, 20, ml.TAB_ICON_SET_IDX)
    struct.pack_into("<I", ours, 24, ml.TAB_CONTROL_ID)
    new_controls = plan.alloc(stock_controls + bytes(ours), name="tab_controls")

    # 2) Geometry: eight 64x52 boxes (y=0..416, leaving room for '?' help icon at y=420).
    g_count, g_boxes, g_labels, g_values = struct.unpack_from("<4I", im.data, geometry - im.base)
    if g_count != ml.TAB_COUNT:
        raise ValueError(f"Unexpected stock tab geometry count: {g_count}")
    rect_words: list[int] = []
    for i in range(ml.TAB_COUNT + 1):
        rect_words.extend((0, i * ml.TAB_ROW_PX, 64, (i + 1) * ml.TAB_ROW_PX))
    boxes = plan.alloc(struct.pack("<32h", *rect_words), name="tab_boxes")
    values = plan.alloc(struct.pack("<32h", *rect_words), name="tab_values")
    label_rects = plan.alloc(struct.pack("<32h", *([-1] * 32)), name="tab_labels")
    new_geometry = plan.alloc(struct.pack("<4I", 8, boxes, label_rects, values), name="tab_geom")

    # 3) Events: clone Setup tab (disp[4]) and redirect its activation events to `open_root_cb`
    #    (Z fc's 0x104545a4 treats any event target >= 0x3AE as EVT_NO_CHANGE, so ROOT_PAGE=0x3BB
    #    must be opened directly via callback with target=0x3AE!).
    stock_disp_ptrs = struct.unpack_from(f"<{ml.TAB_COUNT}I", im.data, dispatch - im.base)
    words = _read_event_table(im, stock_disp_ptrs[ml.SETUP_TAB_IDX])
    redirected = []
    for i in range(0, len(words), 4):
        ev, fn, guard, target = words[i : i + 4]
        if ev == ml.EVT_TERMINATOR:
            break
        if ev in ml.ACTIVATE_EVENTS and target == ml.SETUP_PAGE_IDX:
            if open_root_cb is not None:
                words[i + 1] = open_root_cb | 1
                words[i + 2] = 0
                words[i + 3] = ml.EVT_NO_CHANGE
            else:
                words[i + 3] = root_page
            redirected.append(ev)
    if sorted(redirected) != sorted(ml.ACTIVATE_EVENTS):
        raise ValueError(f"Unexpected Setup tab activation events: {[hex(e) for e in redirected]}")
    ext_events = plan.alloc(struct.pack(f"<{len(words)}I", *words), name="tab_ext_events")
    new_dispatch = plan.alloc(
        struct.pack(f"<{ml.TAB_COUNT + 1}I", *stock_disp_ptrs, ext_events), name="tab_dispatch"
    )

    # 4) Tab -> Page table: replace trailing 0 with `root_page` and patch literal at 0x10420870.
    tbl_addr = struct.unpack_from("<I", im.data, ml.TAB_PAGE_TBL_LIT - im.base)[0]
    if tbl_addr != ml.TAB_PAGE_TBL:
        raise ValueError(f"Unexpected tab page table literal: {tbl_addr:#x}")
    stock_pages = struct.unpack_from("<8H", im.data, tbl_addr - im.base)
    if stock_pages[ml.TAB_COUNT] != 0:
        raise ValueError(f"Unexpected stock tab page table terminator: {stock_pages[ml.TAB_COUNT]}")
    new_pages = plan.alloc(struct.pack("<8H", *stock_pages[: ml.TAB_COUNT], root_page), name="tab_pages")
    plan.edit(
        ml.TAB_PAGE_TBL_LIT,
        struct.pack("<I", new_pages),
        "menu_tab_pages",
        expected=struct.pack("<I", tbl_addr),
    )

    # 5) Return TAB_META RAM values; menu_boot writes them to 0xC187597C directly at load time
    #    (tables first, row count last) because the resident loader allows 0x10020000..0x10700000
    #    and 0xC1800000..0xC7A00000 edits, not scatter-source 0x12xxxxxx addresses.
    tab_ram_writes = (
        (ml.TAB_META + 4, new_geometry),
        (ml.TAB_META + 12, new_controls),
        (ml.TAB_META + 16, new_dispatch),
        (ml.TAB_META + 20, (8 << 16) | 8),
    )

    # 6) Safe 0x3D07 exit clamp: never persist row 7 to NVRAM (stock/cardless boot stays valid on tab 4).
    last_ext_cell = plan.alloc(bytes(4), name="tab_last_ext")
    store_stub = plan.address
    store_code = assemble(
        f"""
        ldrh r1, [r0, #0x18];
        ldrh r0, [r0, #0x16];
        add r1, r0;
        {constant('r2', last_ext_cell)}
        movs r3, #0;
        cmp r1, #{ml.TAB_COUNT};
        it hs;
        movhs r3, #1;
        strh r3, [r2];
        cmp r1, #{ml.TAB_COUNT};
        blo store_ok;
        movs r1, #{ml.SETUP_TAB_IDX};
    store_ok:
        movw r0, #0x3d07;
        {constant('r12', ml.TAB_STORE_RESUME | 1)}
        bx r12;
        """,
        store_stub,
    )
    plan.alloc(store_code, name="tab_store_stub", is_code=True, thumb=True)
    plan.edit(
        ml.TAB_STORE_SITE,
        jump(ml.TAB_STORE_SITE, store_stub, len(ml.TAB_STORE_EXPECTED)),
        "menu_tab_store_clamp",
        expected=ml.TAB_STORE_EXPECTED,
        is_code=True,
        thumb=True,
    )

    # 7) Same-power-cycle reopen remember: restore runs stock code first, then returns to `after`.
    after_addr = plan.address
    after_code = assemble(
        f"""
        {constant('r4', last_ext_cell)}
        ldrh r0, [r4];
        cmp r0, #0;
        beq done;
        movs r0, #2;
        movs r1, #{ml.TAB_BAR_IDX};
        {constant('r12', ml.PAGE_GET_SITE | 1)}
        blx r12;
        cmp r0, #0;
        beq done;
        movs r1, #0;
        strh r1, [r0, #24];
        movs r1, #{ml.TAB_COUNT};
        strh r1, [r0, #22];
        movs r0, #2;
        {constant('r1', root_page)}
        {constant('r12', ml.PAGE_GET_SITE | 1)}
        blx r12;
        cmp r0, #0;
        beq done;
        movs r1, #0;
        strh r1, [r0, #24];
        strh r1, [r0, #22];
    done:
        pop {{r4, pc}};
        """,
        after_addr,
    )
    plan.alloc(after_code, name="tab_restore_after", is_code=True, thumb=True)

    restore_stub = plan.address
    restore_code = assemble(
        f"""
        push {{r4, lr}};
        {constant('r4', after_addr | 1)}
        push {{r0, r4}};
        movs r1, #1;
        movs r0, #2;
        {constant('r12', ml.PAGE_GET_SITE | 1)}
        blx r12;
        {constant('r12', ml.TAB_RESTORE_RESUME | 1)}
        bx r12;
        """,
        restore_stub,
    )
    plan.alloc(restore_code, name="tab_restore_stub", is_code=True, thumb=True)
    plan.edit(
        ml.TAB_RESTORE_SITE,
        jump(ml.TAB_RESTORE_SITE, restore_stub, len(ml.TAB_RESTORE_EXPECTED)),
        "menu_tab_restore",
        expected=ml.TAB_RESTORE_EXPECTED,
        is_code=True,
        thumb=True,
    )

    return dict(
        root_page=root_page,
        control_id=ml.TAB_CONTROL_ID,
        icon_set=ml.TAB_ICON_SET_IDX,
        last_ext_cell=last_ext_cell,
        open_root_cb=open_root_cb,
        store_stub=store_stub,
        restore_stub=restore_stub,
        restore_after=after_addr,
        ram_writes=tab_ram_writes,
    )
