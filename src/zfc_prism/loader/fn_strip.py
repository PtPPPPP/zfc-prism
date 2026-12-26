# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# Adapted from WonderLantern/wonder-lantern-z30 (697a78a)
# src/z30_extensions/features/photo/{fn_zebra,fn_lut_strip}.py
# for Nikon Z fc C 1.81 (single Fn button, Photo LUT quick-adjust strip).
"""Standalone installer for Z fc C 1.81 Photo LUT Fn+dual-dial quick-adjust strip.

Exports:
  - ``SITES``: mapping of every ROM hook / literal patch VA -> stock hex window.
  - ``compile_fn_strip_kernel()``: two-base PIC Thumb-2 compiler for ``src/media/fn_strip.c``.
  - ``install_fn_strip(plan, *, ctx, snapshot, submit, label)`` -> ``{state, sites, functions}``.

Does NOT modify shared menus, existing hooks, builders, fast_gate, or Codex backend.
Does NOT write LUTCFG, FXCFG, or CAPCFG (Fn assignment uses independent A:\\ZFC\\FNCFG.BIN).
"""
from __future__ import annotations

from pathlib import Path
import struct
import subprocess
import tempfile

from ..assembly import assemble, constant, invoke, jump

ROOT = Path(__file__).resolve().parents[3]
MEDIA_DIR = ROOT / "src/media"

# Independent 8.3 config file (strictly separate from LUTCFG/FXCFG/CAPCFG).
CFG_PATH = b"A:\\ZFC\\FNCFG.BIN\0"

# Verified free Z fc C 1.81 IDs (unused across stock 942 pages + M13..Batch1).
CONTROL_ID = 0x2E00
PSEUDO_CODE = 0x61
SAFE_STOCK_ICON = 0x1322  # Built-in stock icon (zero unlicensed PNGs).
TEXT_SLOT_TITLE = 279     # Slots 0..299 exist in TEXT_SLOT_TABLE (0xC2013598).
TEXT_SLOT_MAIN = 280
TEXT_SLOT_SUB = 281

# Unused UI State 9 IDs (verified free on Z fc C 1.81).
BIND_MODE = 0x19
UI_MODE = 0x18
STRIP_1A0B = 0x17
STRIP_TYPE = 0x19

# Custom Controls f2 / page 0x150 stock tables (single Fn button, key 0x1045).
FN_KEY = 0x1045
PROP_GET = 0x1045D964
PROP_SET = 0x1045D970
FIND_CONTROL = 0x1044C1D4
WIDGET_SET = 0x1044C686
BIND_FN = 0x1044C68A
FOCUS_CTRL_FN = 0x10454BAA
TEXT_ASCII_FN = 0x1044CEC2
TEXT_UTF16_FN = 0x1044CF1E
UI_SET_PROP = 0x1041F476
STRIP_GET_PROP = 0x10484EF0
STRIP_CREATE_TITLE = 0x10309344
STRIP_RET0 = 0x1030D50D
STRIP_TICK_FN = 0x10309CC0
STRIP_COMMIT_OSD = 0x1032402E  # CALL ONLY — already hooked by M15/Batch 1!
STRIP_EXIT_HELPER = 0x1048725C
STRIP_GET_CTX = 0x1032319C
UI_STATE_FN = 0x1030E21C
NON_LV_DIAL_PRE = 0x102EF9BE

NAMES_ADDR = 0x10750F2C
NAME_ROWS = 45
INFO_ADDR = 0x107514CC
ROWS = 41
STEPS_ADDR = 0x107524F8
INFO_ARRAY_RAM = 0xC1832590
PAGE150_META_RAM = 0xC1876084
PAGE150_CTRLS = 0x11431294
PAGE150_DISP = 0x1145BD8C

# UI State 9 globals & stock tables.
UI_MODES_STATE = 0xC25818E4
STRIP_STATE = 0xC182C858
STRIP_STATE_1 = 0xC182C890
STRIP_FLAG_ADDR = 0xC20197EC
STRIP_CBS_DST = 0xC201956C
STRIP_DESC = 0xC2019580
STRIP_DLIST = 0xC2019650
STRIP_POST_TBL = 0x10744FA0
STRIP_UPD_TBL = 0x10745004
STRIP_TITLE_TBL = 0x10745084
STRIP_ACTION_DISPATCH = 0x10447BFC

# Exact stock C 1.81 bytes at every ROM hook / literal patch site.
SITES: dict[int, str] = {
    # Custom Controls f2 (page 0x150 row 41, id=0x2E00, Screen 5 — no screen-table edit)
    0x103CB068: "2c0f7510",  # NAME_LIT_0 (4 B)
    0x103CB494: "2c0f7510",  # NAME_LIT_1 (4 B)
    0x103CAE84: "2d21",      # NAME_CNT_0 (2 B): movs r1, #0x2d -> 0x2e
    0x103CB148: "2d26",      # NAME_CNT_1 (2 B): movs r6, #0x2d -> 0x2e
    0x103CB484: "cc147510",  # INFO_LIT_0 (4 B)
    0x103CB8D4: "cc147510",  # INFO_LIT_1 (4 B)
    0x103D1D58: "cc147510",  # INFO_LIT_2 (4 B)
    0x103D1D54: "f8247510",  # STEP_LIT_0 (4 B)
    0x103CB310: "2921",      # ROW_CNT_0 (2 B): movs r1, #0x29 -> 0x2a
    0x103D1C8C: "2921",      # ROW_CNT_1 (2 B): movs r1, #0x29 -> 0x2a
    0x103D1D06: "2921",      # ROW_CNT_2 (2 B): movs r1, #0x29 -> 0x2a
    0x103CB758: "012803d02146304689f023fa",  # FN_TAIL (12 B)
    0x103CB192: "696a01293ed0298a02293fd0",  # OVERVIEW_ICON (12 B)
    0x103CAE08: "0490042104aa3046",          # OVERVIEW_NAME (8 B)
    0x103CAE68: "e16840f63f0081f0b1f9514681f009fc",  # OVERVIEW_NAME_SET (16 B)
    # Fn binding scan, dial map (LV + State 9 non-LV), action filter
    0x100836AE: "9af83800d0b1e26857f82810",  # BIND_SCAN (12 B)
    0x10303246: "70b504460546ecf7b7fb",      # NON_LV_DIAL_MAP (10 B, State 9 real path)
    0x103036FC: "352817d025dc0d284cd009dc",  # DIAL_MAP_FN (12 B)
    0x10358572: "1228204603d2bde81040",      # ACTION_FILTER_HOOK (10 B)
    # All 11 native UI State 9 strip hooks + State 9 exit hook
    0x10080914: "0146002019290fd2",          # mode_to_ui (8 B)
    0x1053148E: "2de9f041334e04460125",      # ui_notify (10 B)
    0x1053176E: "2de9f041844c0546a078",      # ui_apply_1a0b (10 B)
    0x1030D6D0: "2de9f04141f60b2077f10afc",  # strip_map_1a0b (12 B)
    0x103093C4: "3c4904f1280265785b5d0b70",  # strip_setup_flag (12 B)
    0x103093F0: "657804f15c01142205eb8500",  # strip_setup_cbs (12 B)
    0x10309424: "254940f200181c3151f820004146fff787ff",  # strip_setup_title (18 B)
    0x1030958E: "d848617850f8210000b18047",  # strip_post_init (12 B)
    0x10309740: "2de9f14f704a82b0674c",      # strip_dial_act (10 B)
    0x10309CF8: "1e4922483839497850f82110",  # strip_tick_upd (12 B)
    0x1030A484: "6248407814280dd0",          # strip_ceac_hide (8 B)
    0x103095F4: "70b57df131fe19f0cffd",      # strip_exit (10 B)
}

# Verified 52 edit VAs from mainline Batch 1 (outputs/phase4/batch1/static.json).
MAINLINE_BATCH1_EDITS: frozenset[int] = frozenset(
    {
        0x1006BDDC, 0x1006BE2A, 0x100725CA, 0x10096F7E, 0x100AA71A, 0x100C9092,
        0x1014240E, 0x101523CE, 0x10152736, 0x1015E672, 0x101765D4, 0x101766FE,
        0x101B806E, 0x101E510C, 0x1021611E, 0x102162CE, 0x10216346, 0x102163BC,
        0x10299644, 0x1029F560, 0x102A02B2, 0x102A041E, 0x102B0454, 0x102B0850,
        0x102D2AD8, 0x102D2AF6, 0x102D3934, 0x102EBF02, 0x102ECAE2, 0x10323556,
        0x1032402E, 0x10329B22, 0x1033F85A, 0x1033FB00, 0x1033FB80, 0x1034448C,
        0x10344A48, 0x103544C4, 0x1036DA14, 0x1039CD32, 0x103C61F8, 0x104207B4,
        0x10420870, 0x10420894, 0x1044739E, 0x10447F4C, 0x1044F1D6, 0x10453FF4,
        0x10455998, 0x1046BFD8, 0x104D030C, 0x1059C608,
    }
)

STATE_BYTES = 0x340  # >= sizeof(struct fn_strip_state), padded to 64 B alignment.

EXPORTED_SYMBOLS = (
    "fn_native_action", "fn_native_tick", "fn_caption_widget",
    "fn_strip_init_state",
    "fn_strip_is_assigned",
    "fn_strip_menu_select",
    "fn_strip_menu_clear",
    "fn_strip_bind_mode",
    "fn_strip_cfg_encode",
    "fn_strip_cfg_decode",
    "fn_strip_open",
    "fn_strip_dial_filter",
    "fn_strip_tick",
    "fn_strip_format_caption",
    "fn_strip_cancel",
    "fn_strip_exit",
)


def check_no_overlap(plan=None, *, batch1_sites: frozenset[int] = MAINLINE_BATCH1_EDITS) -> None:
    """Assert zero byte-range overlap with Batch 1 sites and any existing Plan edits."""
    ours = [(addr, addr + len(bytes.fromhex(hx))) for addr, hx in SITES.items()]
    for addr in batch1_sites:
        for lo, hi in ours:
            if lo <= addr < hi or lo <= addr + 11 < hi:
                raise ValueError(f"fn_strip site {lo:#x}..{hi:#x} overlaps Batch 1 edit {addr:#x}")
    if plan is not None:
        base = plan.image.base
        for edit in plan.edits:
            elo = base + edit.offset
            ehi = elo + len(edit.replacement)
            for lo, hi in ours:
                if lo < ehi and elo < hi:
                    raise ValueError(
                        f"fn_strip site {lo:#x}..{hi:#x} overlaps Plan edit '{edit.name}' {elo:#x}..{ehi:#x}"
                    )


def compile_fn_strip_kernel(work: Path | None = None) -> tuple[bytes, dict[str, int]]:
    """Compile src/media/fn_strip.c at two bases and verify strict PIC identity."""
    src = MEDIA_DIR / "fn_strip.c"
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) if work is None else Path(work)
        images = []
        sym_maps = []
        for base in (0x10000, 0x20000):
            elf = tmp / f"fn_strip_{base:x}.elf"
            raw = tmp / f"fn_strip_{base:x}.bin"
            subprocess.run(
                [
                    "arm-none-eabi-gcc",
                    "-mcpu=cortex-a9",
                    "-mthumb",
                    "-O2",
                    "-ffreestanding",
                    "-fno-jump-tables",
                    "-fno-tree-switch-conversion",
                    "-ffunction-sections",
                    "-nostdlib",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    f"-Wl,--gc-sections,--build-id=none,-Ttext={base:#x},-e,fn_strip_init_state,"
                    + ",".join(f"--undefined={s}" for s in EXPORTED_SYMBOLS),
                    str(src),
                    "-o",
                    str(elf),
                ],
                check=True,
            )
            # Ensure zero .rodata / .data / .bss sections exist in final ELF.
            sec_out = subprocess.check_output(["arm-none-eabi-size", "-A", str(elf)], text=True)
            for line in sec_out.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] in (".rodata", ".data", ".bss"):
                    if int(parts[1]) != 0:
                        raise RuntimeError(f"Non-empty {parts[0]} ({parts[1]} B) in fn_strip.c")
            nm_out = subprocess.check_output(["arm-none-eabi-nm", str(elf)], text=True)
            syms: dict[str, int] = {}
            for line in nm_out.splitlines():
                parts = line.split()
                if len(parts) == 3 and parts[1] == "T":
                    syms[parts[2]] = int(parts[0], 16) - base
            missing = [s for s in EXPORTED_SYMBOLS if s not in syms]
            if missing:
                raise RuntimeError(f"Missing exported symbols in fn_strip.c: {missing}")
            subprocess.run(
                ["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", str(elf), str(raw)],
                check=True,
            )
            images.append(raw.read_bytes())
            sym_maps.append(syms)
        if images[0] != images[1] or sym_maps[0] != sym_maps[1]:
            raise RuntimeError("fn_strip.c is not strictly position-independent across bases")
        return images[0], sym_maps[0]


def _aligned_call(asm_body: str) -> str:
    """Wrap body so C calls run with 8-byte aligned SP and R4-R11 preserved."""
    return (
        "push {r4, lr};"
        "mov r4, sp;"
        "bic r12, r4, #7;"
        "mov sp, r12;"
        + asm_body
        + "mov sp, r4;"
        "pop {r4, lr};"
    )


def _check_even_thumb(name: str, addr: int) -> None:
    if addr < 0 or (addr & 1) != 0:
        raise ValueError(f"{name} must be an even Thumb entry address, got {addr:#x}")


def install_fn_strip(
    plan,
    *,
    ctx: int,
    snapshot: int,
    submit: int,
    label: int,
    extension_menu: bool = False,
    kernel: bytes | None = None,
    symbols: dict[str, int] | None = None,
) -> dict:
    """Install Photo LUT Fn+dual-dial quick-adjust strip into ``plan``.

    Returns dict with keys ``state``, ``sites``, and ``functions`` (all VAs in ``plan``).
    """
    _check_even_thumb("snapshot", snapshot)
    _check_even_thumb("submit", submit)
    _check_even_thumb("label", label)
    check_no_overlap(plan)

    if kernel is None or symbols is None:
        kernel, symbols = compile_fn_strip_kernel()

    pad = (-plan.address) % 8
    if pad:
        plan.alloc(bytes(pad), name="fn_strip_align")

    state_va = plan.alloc(bytes(STATE_BYTES), name="fn_strip_state")
    cfg_path_va = plan.alloc(CFG_PATH, name="fn_strip_cfg_path")
    cpu_va = plan.alloc(kernel, is_code=True, thumb=True, name="fn_strip_cpu")
    fns = {name: cpu_va + symbols[name] for name in EXPORTED_SYMBOLS}

    # Initialize state pointers (callbacks + verified C 1.81 addresses).
    plan.put(
        state_va,
        struct.pack(
            "<12I",
            ctx & 0xFFFFFFFF,
            snapshot & 0xFFFFFFFF,
            submit & 0xFFFFFFFF,
            label & 0xFFFFFFFF,
            PROP_GET,
            PROP_SET,
            0xC2016C84,  # MODE_ADDR
            0xC200A9D4,  # FN_HOLD_ADDR
            STRIP_DESC,
            0xC2019510,  # STRIP_ROW0_GEO
            0xC2019538,  # STRIP_ROW1_GEO
            STRIP_STATE,
        ),
    )

    sites_va: dict[str, int] = {}
    # Keep the experimental f2 descriptors out of integrated builds. There
    # is no verified callback for the extra row on this firmware yet.
    if not extension_menu:
        # Copy page 0x150 stock tables and append row 41 (id=0x2E00, Screen 5 — no screen-table edit).
        names_raw = bytearray(plan.image.read(NAMES_ADDR, NAME_ROWS * 12))
        names_raw.extend(struct.pack("<3I", PSEUDO_CODE, SAFE_STOCK_ICON, TEXT_SLOT_TITLE))
        names_copy = plan.alloc(bytes(names_raw), name="fn_strip_names")

        info_raw = bytearray(plan.image.read(INFO_ADDR, ROWS * 20))
        info_raw.extend(
            struct.pack("<HHIIHHII", CONTROL_ID, 0, SAFE_STOCK_ICON, 0x15AF, 0x014F, FN_KEY, 5, 7)
        )
        info_copy = plan.alloc(bytes(info_raw), name="fn_strip_info")

        steps_raw = bytearray(plan.image.read(STEPS_ADDR, ROWS * 6))
        # Patch row 40 down-step from +2 to +1, then append row 41 (-1, +2).
        struct.pack_into("<h", steps_raw, (ROWS - 1) * 6 + 4, 1)
        steps_raw.extend(struct.pack("<Hhh", CONTROL_ID, -1, 2))
        steps_copy = plan.alloc(bytes(steps_raw), name="fn_strip_steps")

        # Apply literal & count patches for page 0x150 (42 rows, 46 name entries).

        def patch_raw(addr: int, name: str, data: bytes) -> None:
            exp = bytes.fromhex(SITES[addr])
            plan.edit(addr, data, f"fn_strip_{name}", expected=exp, is_code=False)
            sites_va[name] = addr

        for i, addr in enumerate((0x103CB068, 0x103CB494)):
            patch_raw(addr, f"name_lit_{i}", struct.pack("<I", names_copy))
        patch_raw(0x103CAE84, "name_cnt_0", bytes.fromhex("2e21"))
        patch_raw(0x103CB148, "name_cnt_1", bytes.fromhex("2e26"))
        for i, addr in enumerate((0x103CB484, 0x103CB8D4, 0x103D1D58)):
            patch_raw(addr, f"info_lit_{i}", struct.pack("<I", info_copy))
        patch_raw(0x103D1D54, "step_lit_0", struct.pack("<I", steps_copy))
        for i, addr in enumerate((0x103CB310, 0x103D1C8C, 0x103D1D06)):
            patch_raw(addr, f"row_cnt_{i}", bytes.fromhex("2a21"))

    # Helper to emit a Thumb trampoline at tail and branch from ROM site.
    def hook(site: int, name: str, asm: str) -> int:
        at = plan.address
        exp = bytes.fromhex(SITES[site])
        code = assemble(asm, at)
        plan.alloc(code, is_code=True, thumb=True, name=f"fn_strip_{name}")
        plan.edit(site, jump(site, at, len(exp)), f"fn_strip_{name}", expected=exp, is_code=True, thumb=True)
        sites_va[name] = at
        return at

    if not extension_menu:
        # --- Custom Controls f2 hooks ---
        hook(
            0x103CB758,
            "fn_tail",
            f"""
            push {{r0-r3, r12, lr}};
            {constant('r0', state_va)}
            {_aligned_call(invoke(fns['fn_strip_is_assigned']))}
            pop {{r0-r3, r12, lr}};
            cmp r0, #1;
            beq ft_skip;
            mov r1, r4;
            mov r0, r6;
            {invoke(FOCUS_CTRL_FN)}
        ft_skip:
            {constant('r12', 0x103CB764 | 1)}
            bx r12;
            """,
        )

        hook(
            0x103CB192,
            "overview_icon",
            f"""
            ldr r1, [r5, #0x24];
            cmp r1, #1;
            beq oi_eq1;
            ldrh r1, [r5, #0x10];
            cmp r1, #2;
            beq oi_eq2;
            {constant('r12', 0x103CB19E | 1)}
            bx r12;
        oi_eq1:
            {constant('r12', 0x103CB216 | 1)}
            bx r12;
        oi_eq2:
            {constant('r12', 0x103CB21E | 1)}
            bx r12;
            """,
        )

        hook(
            0x103CAE08,
            "overview_name",
            f"""
            push {{r0-r3, r12, lr}};
            ldrh r0, [r7, #0xe];
            {constant('r1', FN_KEY)}
            cmp r0, r1;
            bne on_stock;
            {constant('r0', state_va)}
            {_aligned_call(invoke(fns['fn_strip_is_assigned']))}
            cmp r0, #1;
            bne on_stock;
            pop {{r0-r3, r12, lr}};
            movs r0, #{PSEUDO_CODE};
            b on_done;
        on_stock:
            pop {{r0-r3, r12, lr}};
        on_done:
            str r0, [sp, #0x10];
            movs r1, #4;
            add r2, sp, #0x10;
            mov r0, r6;
            {constant('r12', 0x103CAE10 | 1)}
            bx r12;
            """,
        )

        hook(
            0x103CAE68,
            "overview_name_set",
            f"""
            ldr r1, [r4, #0xc];
            movw r0, #0x83f;
            {invoke(FIND_CONTROL)}
            mov r1, sl;
            {invoke(BIND_FN)}
            {constant('r12', 0x103CAE78 | 1)}
            bx r12;
            """,
        )

    # --- Fn binding scan, dial map & action filter ---
    hook(
        0x100836AE,
        "bind_scan",
        f"""
        ldrb.w r0, [sl, #0x38];
        cmp r0, #0;
        beq bs_check;
        cmp r0, #{BIND_MODE};
        bne bs_ok;
    bs_check:
        push {{r0-r3, r12, lr}};
        {constant('r0', state_va)}
        ldrh.w r1, [sl, #0x2c];
        {_aligned_call(invoke(fns['fn_strip_bind_mode']))}
        strb.w r0, [sl, #0x38];
        cmp r0, #0;
        beq bs_miss;
        pop {{r0-r3, r12, lr}};
        b bs_hit;
    bs_miss:
        pop {{r0-r3, r12, lr}};
        {constant('r12', 0x100836EA | 1)}
        bx r12;
    bs_ok:
    bs_hit:
        ldr r2, [r4, #0xc];
        ldr.w r1, [r7, r8, lsl #2];
        {constant('r12', 0x100836BA | 1)}
        bx r12;
        """,
    )

    # State 9 real dial router (0x102F4BF4 -> 0x10303246).
    hook(
        0x10303246,
        "non_lv_dial_map",
        f"""
        push {{r0-r4, r12, lr}};
        mov r4, sp;
        bic r12, r4, #7;
        mov sp, r12;
        {invoke(UI_STATE_FN)}
        mov r2, r0;
        ldr r1, [r4];
        {constant('r0', state_va)}
        {invoke(fns['fn_native_action'])}
        mov sp, r4;
        cmp r0, #1;
        pop {{r0-r4, r12, lr}};
        bne nld_pass;
        movs r0, #1;
        bx lr;
    nld_pass:
        push {{r4, r5, r6, lr}};
        mov r4, r0;
        mov r5, r0;
        {invoke(NON_LV_DIAL_PRE)}
        {constant('r12', 0x10303250 | 1)}
        bx r12;
        """,
    )

    hook(
        0x103036FC,
        "dial_map",
        f"""
        push {{r0-r4, r12, lr}};
        mov r4, sp;
        bic r12, r4, #7;
        mov sp, r12;
        {invoke(UI_STATE_FN)}
        mov r2, r0;
        ldr r1, [r4];
        {constant('r0', state_va)}
        {invoke(fns['fn_native_action'])}
        mov sp, r4;
        cmp r0, #1;
        pop {{r0-r4, r12, lr}};
        bne dm_pass;
        movs r0, #1;
        bx lr;
    dm_pass:
        cmp r0, #0x35;
        beq dm_35;
        bgt dm_gt35;
        cmp r0, #0x0d;
        beq dm_0d;
        bgt dm_gt0d;
        {constant('r12', 0x10303708 | 1)}
        bx r12;
    dm_35:
        {constant('r12', 0x10303730 | 1)}
        bx r12;
    dm_gt35:
        {constant('r12', 0x1030374E | 1)}
        bx r12;
    dm_0d:
        {constant('r12', 0x103037A0 | 1)}
        bx r12;
    dm_gt0d:
        {constant('r12', 0x1030371C | 1)}
        bx r12;
        """,
    )

    hook(
        0x10358572,
        "action_filter",
        f"""
        push {{r0-r3, r12, lr}};
        mov r2, r0;
        mov r1, r4;
        {constant('r0', state_va)}
        {_aligned_call(invoke(fns['fn_native_action']))}
        cmp r0, #1;
        pop {{r0-r3, r12, lr}};
        bne af_stock;
        movs r0, #0;
        pop.w {{r4, pc}};
    af_stock:
        cmp r0, #0x12;
        mov r0, r4;
        bhs af_bhs;
        pop.w {{r4, lr}};
        {constant('r12', STRIP_ACTION_DISPATCH | 1)}
        bx r12;
    af_bhs:
        {constant('r12', 0x10358580 | 1)}
        bx r12;
        """,
    )

    # --- All 11 native UI State 9 strip hooks + State 9 exit hook ---
    hook(
        0x10080914,
        "mode_to_ui",
        f"""
        cmp r0, #{BIND_MODE};
        bne m2u_stock;
        movs r0, #{UI_MODE};
        bx lr;
    m2u_stock:
        mov r1, r0;
        movs r0, #0;
        cmp r1, #{BIND_MODE};
        bhs m2u_bhs;
        {constant('r12', 0x1008091C | 1)}
        bx r12;
    m2u_bhs:
        {constant('r12', 0x1008093C | 1)}
        bx r12;
        """,
    )

    hook(
        0x1053148E,
        "ui_notify",
        f"""
        cmp r0, #{UI_MODE};
        bne notify_stock;
        {constant('r1', UI_MODES_STATE)}
        strb r0,[r1,#2];
        {constant('r0', 0xC258167C)}
        movs r1,#0x20;
        {constant('r12', 0x1041F3E7)}
        bx r12;
    notify_stock:
        push.w {{r4-r8, lr}};
        {constant('r6', UI_MODES_STATE)}
        mov r4, r0;
        movs r5, #1;
        {constant('r12', 0x10531498 | 1)}
        bx r12;
        """,
    )

    hook(
        0x1053176E,
        "ui_apply_1a0b",
        f"""
        push.w {{r4-r8, lr}};
        {constant('r4', UI_MODES_STATE)}
        mov r5, r0;
        ldrb r0, [r4, #2];
        cmp r0, #{UI_MODE};
        bne u1a_stock;
        movw r0, #0x1a0b;
        movs r1, #{STRIP_1A0B};
        {invoke(UI_SET_PROP)}
        movs r7,#0;
        {constant('r12', 0x105317A0 | 1)}
        bx r12;
    u1a_stock:
        ldrb r0, [r4, #2];
        {constant('r12', 0x10531778 | 1)}
        bx r12;
        """,
    )

    hook(
        0x1030D6D0,
        "strip_map_1a0b",
        f"""
        push.w {{r4-r8, lr}};
        movw r0, #0x1a0b;
        {invoke(STRIP_GET_PROP)}
        cmp r0, #{STRIP_1A0B};
        bne sm_stock;
        {constant('r1', STRIP_STATE)}
        movs r0, #{STRIP_TYPE};
        strb r0,[r1,#1];
        movs r0,#1;
        pop.w {{r4-r8, pc}};
    sm_stock:
        {constant('r12', 0x1030D6DC | 1)}
        bx r12;
        """,
    )

    hook(
        0x103093C4,
        "strip_setup_flag",
        f"""
        {constant('r1', STRIP_FLAG_ADDR)}
        add.w r2, r4, #0x28;
        ldrb r5, [r4, #1];
        cmp r5, #{STRIP_TYPE};
        bne ssf_stock;
        movs r3, #0;
        strb r3, [r1];
        b ssf_done;
    ssf_stock:
        ldrb r3, [r3, r5];
        strb r3, [r1];
    ssf_done:
        {constant('r12', 0x103093D0 | 1)}
        bx r12;
        """,
    )

    strip_open_cb = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r4, lr}};
            {constant('r0', state_va)}
            {_aligned_call(invoke(fns['fn_strip_open']))}
            pop {{r4, pc}};
            """,
            strip_open_cb,
        ),
        is_code=True,
        thumb=True,
        name="fn_strip_open_cb",
    )

    hook(
        0x103093F0,
        "strip_setup_cbs",
        f"""
        ldrb r5, [r4, #1];
        cmp r5, #{STRIP_TYPE};
        bne ssc_stock;
        {constant('r0', STRIP_CBS_DST)}
        {constant('r1', STRIP_RET0)}
        str r1, [r0, #0];
        str r1, [r0, #4];
        str r1, [r0, #8];
        str r1, [r0, #12];
        str r1, [r0, #16];
        {_aligned_call(invoke(strip_open_cb))}
        {constant('r12', 0x10309412 | 1)}
        bx r12;
    ssc_stock:
        add.w r1, r4, #0x5c;
        movs r2, #0x14;
        add.w r0, r5, r5, lsl #2;
        {constant('r12', 0x103093FC | 1)}
        bx r12;
        """,
    )

    hook(
        0x10309424,
        "strip_setup_title",
        f"""
        cmp r0, #{STRIP_TYPE};
        beq sst_ours;
        {constant('r1', STRIP_TITLE_TBL)}
        movw r8, #0x100;
        ldr.w r0, [r1, r0, lsl #2];
        mov r1, r8;
        {invoke(STRIP_CREATE_TITLE)}
        {constant('r12', 0x10309436 | 1)}
        bx r12;
    sst_ours:
        movw r8, #0x100;
        movw r0, #0x22c;
        mov r1, r8;
        {invoke(STRIP_CREATE_TITLE)}
        {constant('r0',state_va)}
        {_aligned_call(invoke(fns['fn_caption_widget']))}
        {constant('r12', 0x10309436 | 1)}
        bx r12;
        """,
    )

    hook(
        0x1030958E,
        "strip_post_init",
        f"""
        ldrb r1, [r4, #1];
        cmp r1, #{STRIP_TYPE};
        beq spi_done;
        {constant('r0', STRIP_POST_TBL)}
        ldr.w r0, [r0, r1, lsl #2];
        cbz r0, spi_done;
        blx r0;
    spi_done:
        {constant('r12', 0x1030959A | 1)}
        bx r12;
        """,
    )

    hook(
        0x10309740,
        "strip_dial_act",
        f"""
        {constant('r1', STRIP_STATE)}
        ldrb r1, [r1, #1];
        cmp r1, #{STRIP_TYPE};
        bne sd_stock;
        push {{r0-r3, r12, lr}};
        mov r1, r0;
        movs r2, #9;
        {constant('r0', state_va)}
        {_aligned_call(invoke(fns['fn_native_action']))}
        pop {{r0-r3, r12, lr}};
        bx lr;
    sd_stock:
        push.w {{r0, r4-r11, lr}};
        {constant('r2', STRIP_DLIST)}
        sub sp, #8;
        {constant('r4', STRIP_STATE)}
        {constant('r12', 0x1030974A | 1)}
        bx r12;
        """,
    )

    hook(
        0x10309CF8,
        "strip_tick_upd",
        f"""
        {constant('r1', STRIP_STATE)}
        ldrb r1, [r1, #1];
        cmp r1, #{STRIP_TYPE};
        bne stu_stock;
        {constant('r0', state_va)}
        mov r1, r5;
        {_aligned_call(invoke(fns['fn_native_tick']))}
        cmp r0, #0;
        beq stu_chk_cap;
        {constant('r0', state_va)}
        {_aligned_call(invoke(fns['fn_caption_widget']))}
        {constant('r12', 0x10309D10 | 1)}
        bx r12;
    stu_chk_cap:
        {constant('r0', state_va)}
        ldrb.w r1, [r0, #0x9a];
        cmp r1, #0;
        beq stu_done;
        {_aligned_call(invoke(fns['fn_caption_widget']))}
    stu_done:
        {constant('r12', 0x10309D96 | 1)}
        bx r12;
    stu_stock:
        {constant('r0', STRIP_UPD_TBL)}
        ldr.w r1, [r0, r1, lsl #2];
        {constant('r12', 0x10309D04 | 1)}
        bx r12;
        """,
    )

    hook(
        0x1030A484,
        "strip_ceac_hide",
        f"""
        {constant('r0', STRIP_STATE)}
        ldrb r0, [r0, #1];
        cmp r0, #{STRIP_TYPE};
        beq sch_hide;
        cmp r0, #0x14;
        beq sch_hide;
        {constant('r12', 0x1030A48C | 1)}
        bx r12;
    sch_hide:
        {constant('r12', 0x1030A4A8 | 1)}
        bx r12;
        """,
    )

    hook(
        0x103095F4,
        "strip_exit",
        f"""
        push {{r4-r6, lr}};
        {constant('r0', state_va)}
        {_aligned_call(invoke(fns['fn_strip_exit']))}
        {invoke(STRIP_EXIT_HELPER)}
        {invoke(STRIP_GET_CTX)}
        {constant('r12', 0x103095FE | 1)}
        bx r12;
        """,
    )

    # Init function for SD-card WLCP builds: stores cfg_path pointer note in state if needed
    # and does NOT touch LUTCFG/FXCFG/CAPCFG or perform sync SD I/O inside strip callbacks.
    init_va = plan.address
    plan.alloc(
        assemble(
            f"""
            push {{r4, lr}};
            mov r4, sp;
            bic r12, r4, #7;
            mov sp, r12;
            sub sp, #8;
            {constant('r12', label & 0xFFFFFFFF)}
            str r12, [sp];
            {constant('r0', state_va)}
            {constant('r1', ctx & 0xFFFFFFFF)}
            {constant('r2', snapshot & 0xFFFFFFFF)}
            {constant('r3', submit & 0xFFFFFFFF)}
            {invoke(fns['fn_strip_init_state'])}
            mov sp, r4;
            pop {{r4, pc}};
            """,
            init_va,
        ),
        is_code=True,
        thumb=True,
        name="fn_strip_init",
    )

    if plan.card and not extension_menu:
        plan.on_load(init_va)
        # Update page 0x150 RAM metadata row count (41 -> 42) and info array in RAM only.
        old_meta = plan.image.read(0x120FF458, 24)
        new_meta = bytearray(old_meta)
        struct.pack_into("<I", new_meta, 20, (7 << 16) | (ROWS + 1))
        plan.ram_edit(PAGE150_META_RAM, bytes(new_meta), old_meta, "fn_strip_p150_meta")

    fns["fn_strip_init"] = init_va
    fns["fn_strip_open_cb"] = strip_open_cb

    result = {
        "state": state_va,
        "cfg_path": cfg_path_va,
        "sites": sites_va,
        "functions": fns,
        "resources": {
            "control_id": CONTROL_ID,
            "pseudo_code": PSEUDO_CODE,
            "safe_stock_icon": SAFE_STOCK_ICON,
            "text_slots": (TEXT_SLOT_TITLE, TEXT_SLOT_MAIN, TEXT_SLOT_SUB),
            "bind_mode": BIND_MODE,
            "ui_mode": UI_MODE,
            "strip_1a0b": STRIP_1A0B,
            "strip_type": STRIP_TYPE,
            "cfg_file": "A:\\ZFC\\FNCFG.BIN",
            "osd_commit_call_only": STRIP_COMMIT_OSD,
        },
    }
    plan.features["fn_strip"] = result
    return result
