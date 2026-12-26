# Photo LUT Fn + Dual-Dial Quick-Adjust Strip (`agy/dev`)

> Historical component report at `7bdbe63`. See [the integrated Fn build](FN-LUT.md) for current behavior. Only 15 non-f2 windows are enabled. The integrated allocator reserves 832 bytes. The original 608-byte allocation was too small for the 808-byte state. Standalone callback stubs and the upstream hook inventory do not establish camera behavior.

SPDX-License-Identifier: `LicenseRef-Wonder-Lantern-Community`

Offline implementation and verification of **Nikon Z fc C 1.81「照片 Fn＋双拨盘风格快调」** on branch `agy/dev` (baseline `20c7313`, keeping M16 and Batch 1 untouched). Built against the agreed callback contract using mock stubs so it integrates cleanly with Codex's backend without blocking on backend changes.

---

## 1. Delivered Files (Strictly Scoped)

- `src/media/fn_strip.h` — Shared state struct (`_Static_assert`-checked offsets), constants, and ABI declarations.
- `src/media/fn_strip.c` — Freestanding PIC Thumb-2 state machine (`4,208 B`, **zero** `.rodata`/`.data`/`.bss`/VFP/`udiv`/`__aeabi`).
- `src/zfc_prism/loader/fn_strip.py` — `SITES`, `MAINLINE_BATCH1_EDITS`, `check_no_overlap()`, `compile_fn_strip_kernel()`, and `install_fn_strip()`.
- `tests/test_fn_strip.py` — Focused static/Plan/font + Unicorn ARM Thumb-2 behavioral suite (`12` tests).
- `tools/verify_fn_strip.py` — Standalone multi-base `WLCP` v2 packer/relocation/overlap verifier.
- `docs/FN-STRIP-AGY.md` — This handoff specification.

No shared menus, existing hooks, builders, `fast_gate.py`, `CODEX-HANDOFF.md`, `THIRD_PARTY_NOTICES.md`, or SD/NOR/resident binaries were modified.

---

## 2. Agreed Interface & Callback ABI

```python
from zfc_prism.loader import fn_strip

fn_strip.SITES  # dict[int, str]: 30 ROM hook / literal patch VAs -> stock hex windows
res = fn_strip.install_fn_strip(plan, ctx=ctx, snapshot=snap_va, submit=sub_va, label=lbl_va)
# Returns: {"state": va, "cfg_path": va, "sites": {...}, "functions": {...}, "resources": {...}}
```

- `snapshot`, `submit`, and `label` must be **even** Thumb entry addresses (caller invokes with `| 1`, AAPCS, 8-byte SP aligned, preserving `R4–R11`, u32 args/returns, no sync SD I/O / locks / large loads).
- `snapshot(ctx, out) -> u32`: returns `1` on success, `0` if busy/unready. `out[6]` LE u32: `(generation, mask, slot, strength_idx, np3_slot, status)`. Slot `00` is always valid; `status`: `0=ready, 1=pending, 2=load_failed, 3=unsaved`.
- `submit(ctx, generation, slot, strength_idx) -> u32`: returns `0=no_change, 1=accepted, 2=busy, 3=stale, 4=invalid`. Called **at most once** on release and only on effective change (`cand_slot != orig_slot` or `cand_slot != 0 && cand_str != orig_str`). `1` sets `awaiting_poll=1` (status comes from subsequent `snapshot` via `fn_strip_tick`, never claiming saved prematurely). `3` triggers one `snapshot` re-read.
- `label(ctx, slot, out64, zh) -> u32`: `0=ASCII`, `1=UTF-16LE` (<=64 B incl. NUL). Empty name falls back to 2-digit slot (`"03"`) or `"OFF"`/`"关闭"` on slot `00`.

---

## 3. Z30 -> Z fc C 1.81 Mapping Table

| Group | Item | Z fc C 1.81 VA | Size | Stock Window / Note |
|---|---|---:|---:|---|
| f2 / `page 0x150` | `NAME_LIT_0/1` | `0x103CB068`, `0x103CB494` | 4 B | `0x10750F2C` -> copied 46-row `NAMES` (`PSEUDO=0x61`) |
| f2 / `page 0x150` | `NAME_CNT_0/1` | `0x103CAE84`, `0x103CB148` | 2 B | `0x2D` -> `0x2E` (`46` rows) |
| f2 / `page 0x150` | `INFO_LIT_0/1/2` | `0x103CB484`, `0x103CB8D4`, `0x103D1D58` | 4 B | `0x107514CC` -> copied 42-row `INFO` (row 41 `id=0x2E00`, Screen 5) |
| f2 / `page 0x150` | `STEP_LIT_0` | `0x103D1D54` | 4 B | `0x107524F8` -> copied 42-row `STEPS` (row 40 down `+2->+1`) |
| f2 / `page 0x150` | `ROW_CNT_0/1/2` | `0x103CB310`, `0x103D1C8C`, `0x103D1D06` | 2 B | `0x29` -> `0x2A` (`42` rows) |
| f2 / `page 0x150` | `FN_TAIL` | `0x103CB758` | 12 B | Checks `fn_strip_is_assigned()` |
| f2 / `page 0x14F` | `OVERVIEW_ICON` | `0x103CB192` | 12 B | Stock icon path (`SAFE_STOCK_ICON=0x1322`) |
| f2 / `page 0x14F` | `OVERVIEW_NAME` | `0x103CAE08` | 8 B | Returns `PSEUDO=0x61` when `key==0x1045` and shadow assigned |
| f2 / `page 0x14F` | `OVERVIEW_NAME_SET` | `0x103CAE68` | 16 B | Widget `0x83F` (Z30 was `0x840`) |
| Fn / Dial | `BIND_SCAN` | `0x100836AE` | 12 B | Calls `fn_strip_bind_mode(state, key)` |
| Fn / Dial | `DIAL_MAP_FN` | `0x103036FC` | 12 B | Z fc compares `#0x35` (Z30 was `#0x36`) |
| Fn / Dial | `ACTION_FILTER_HOOK` | `0x10358572` | 10 B | Z fc compares `#0x12` (Z30 was `#0x11`) |
| State 9 (#1) | `mode_to_ui` | `0x10080914` | 8 B | Maps `BIND_MODE=0x19` -> `UI_MODE=0x18` |
| State 9 (#2) | `ui_notify` | `0x1053148E` | 10 B | `UI_MODES_STATE=0xC25818E4` |
| State 9 (#3) | `ui_apply_1a0b` | `0x1053176E` | 10 B | Sets property `0x1A0B` -> `STRIP_1A0B=0x17` |
| State 9 (#4) | `strip_map_1a0b` | `0x1030D6D0` | 12 B | Maps `0x1A0B==0x17` -> `STRIP_TYPE=0x19` |
| State 9 (#5) | `strip_setup_flag` | `0x103093C4` | 12 B | Forces 2-row strip layout flag `0` |
| State 9 (#6) | `strip_setup_cbs` | `0x103093F0` | 12 B | Installs `STRIP_RET0` table + calls `fn_strip_open()` |
| State 9 (#7) | `strip_setup_title` | `0x10309424` | 18 B | Creates title widget `0x100` |
| State 9 (#8) | `strip_post_init` | `0x1030958E` | 12 B | Skips stock post-init for `STRIP_TYPE=0x19` |
| State 9 (#9) | `strip_dial_act` | `0x10309740` | 10 B | `STRIP_DLIST=0xC2019650`, `STRIP_STATE=0xC182C858` |
| State 9 (#10) | `strip_tick_upd` | `0x10309CF8` | 12 B | Calls `fn_strip_tick(state, r5)` for `STRIP_TYPE=0x19` |
| State 9 (#11) | `strip_ceac_hide` | `0x1030A484` | 8 B | Routes `STRIP_TYPE=0x19` to hide path |
| State 9 Exit | `strip_exit` | `0x103095F4` | 10 B | LCD↔EVF guard (`0xC200A9D4 & 0x4000`) + submit-once |

### Z30 Items Not Applicable on Z fc
- **Fn2 button (`0x1144`)**: Z fc has a single physical `Fn` button (`0x1045` photo / `0x1087` movie).
- **Screen-table edit / `SCREEN_SEARCH`**: `page 0x150` has `41` stock rows (`35..40` on Screen 5), so row `41` fits directly as the 7th row of Screen 5.
- **`POST` wrapper**: Stock `page 0x150` callbacks branch straight to `PROP_SET (0x1045D970)`. Shadow deactivates automatically whenever `PROP_GET(0x1045) != 0`.
- **PNG icon assets**: No unlicensed icons; strip tiles use native mode-3 ASCII strings (`"OFF"`, `"01".."16"`, `"100%".."25%"`) and f2 uses stock icon `0x1322`.

---

## 4. Shared-Hook Wiring & Resource Registry

- **Zero overlap with all 52 Batch 1 edits**: Enforced automatically by `fn_strip.check_no_overlap(plan)`.
- **`0x1032402E` (`STRIP_COMMIT_OSD`)**: Already hooked by M15/Batch 1. This module marks it **call-only** and never hooks it.
- **IDs allocated (verified unused)**:
  - Control ID: `0x2E00` (stock max `0x23F1`, Batch 1 max `0x244E`)
  - Pseudo function code: `0x61`
  - Safe stock icon: `0x1322`
  - Text slots: `279` (title), `280` (main), `281` (sub) — `TEXT_SLOT_TABLE @ 0xC2013598` holds `300` slots (`0..299`).
  - UI State 9 IDs: `BIND_MODE=0x19`, `UI_MODE=0x18`, `STRIP_1A0B=0x17`, `STRIP_TYPE=0x19`.
- **Language & `HANS_FONT=2`**: Simplified Chinese (`PROP_GET(0x1400) == 26`) renders UTF-16LE using only verified glyphs: `风格快调 / 关闭 / 强度 / 处理中 / 加载失败 / 未保存 / 无效 / 过期 / 无变化 / 已取消`. English and Traditional Chinese follow existing Z fc policy (ASCII English).
- **Persistence**: Independent 8.3 file `A:\ZFC\FNCFG.BIN` (32 bytes: magic `0x31534E46` `"FNS1"`, version `1`, `shadow_assigned`, `saved_str`, rotate-XOR checksum at `+0x1C`). Pure RAM helpers `fn_strip_cfg_encode` / `fn_strip_cfg_decode` are exported; never touches `LUTCFG`, `FXCFG`, or `CAPCFG`. Any invalid magic/version/checksum or stock `PROP_GET(0x1045) != 0` resets `shadow_assigned` to `0`.

### Codex Integration Checklist
1. Implement `snapshot`, `submit`, and `label` as even Thumb entry points matching §2.
2. Call `install_fn_strip(plan, ctx=..., snapshot=..., submit=..., label=...)` during WLCP assembly.
3. Wire `fn_strip_menu_select` / `fn_strip_menu_clear` into `page 0x150` row 41 / row 40 (`None`), persisting `A:\ZFC\FNCFG.BIN` via verified C 1.81 FS helpers (`0x103370B2`/`0x10337224`/`0x1033713E`/`0x102C647A`/`0x102C63FE`) outside strip callbacks.
4. Translate physical State 9 shutter half-press (`S1`, `0x53` at `0x102F4C4A`) to `FN_STRIP_ACT_HALF_PRESS` (`0xA0`) or call `fn_strip_cancel(state, FN_STRIP_CANCEL_HALF)` directly so it never collides with the abstract sub-dial CW enum (`0x53`).
5. Run the unified `zfc-qemu` full-pack regression after merging Codex backend + `fn_strip`.

---

## 5. Upstream Sources & Licenses

Read-only reference: `WonderLantern/wonder-lantern-z30` @ `697a78a` (`/home/ptp/Projects/ZFC/zfc-prism-main/.local/wonder-lantern-z30`):
- `docs/quick-access-research.md`
- `src/z30_extensions/features/photo/fn_zebra.py`
- `src/z30_extensions/features/photo/fn_lut_strip.py`
- `src/z30_extensions/features/photo/photo_lut_hud.py`
- `src/z30_extensions/features/photo/photo_lut_ui.py`
- License: Wonder Lantern Community License (`SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community`), preserved on all new files in this branch.

---

## 6. Verification Results (Offline vs Unverified)

### Commands Run
```bash
export PATH="/home/ptp/Projects/ZFC/zfc-qemu/.local/photo-toolchain/usr/bin:$PWD/.venv/bin:$PATH"
PYTHONPATH=src:tools .venv/bin/python -m pytest -q tests/test_fn_strip*.py
PYTHONPATH=src:tools .venv/bin/python tools/verify_fn_strip.py
```

### Offline / Simulated Results (PASS)
- `tests/test_fn_strip.py`: **`12 passed in 0.46s`** (stock byte match for all `30` `SITES`, zero overlap with `52` Batch 1 edits, `Plan` install + odd-callback/overlap rejection + Capstone Thumb disassembly, `HANS_FONT=2` glyph coverage, and Unicorn Thumb-2 suite covering unbound/stock-reassign, no-turn, round-trip, sparse mask CW/CCW wraparound, slot `00` hide + preserved strength, strength `0..3`, S1 cancel, duplicate release, `submit` codes `0..4`, busy `snapshot=0`, LCD↔EVF suspend/resume, non-photo/non-strip passthrough, EN/zh-Hant/zh-Hans captions, `FNCFG.BIN` encode/decode/corrupt fallback, with strict AAPCS 8-byte SP alignment, SP balance, and `R4–R11` checks on every call).
- `tools/verify_fn_strip.py`:
  - `kernel_bytes`: `4,208 B` (`SHA-256: 9828d3aff7d7b3766d369129d97d9686dd66d9d311bf81a8fc8afd29521c7db9`) — two-base PIC identical (`0x10000` vs `0x20000`), zero `.rodata`/`.data`/`.bss`.
  - `wlcp_bytes`: `8,824 B` (`SHA-256: 7194ce33065a74bb9de1813046ed8625578923afe08a4ee09c9f719bd8274c74`), `17` relocations, `31` edits (`30` ROM + `1` RAM metadata), `batch1_overlap: 0`.

### Pending / Not Verified Yet
- **QEMU full-pack integration**: To be run by Codex once `fn_strip` is wired to the real backend callbacks (`snapshot`/`submit`/`label`) and `A:\ZFC\FNCFG.BIN` FS calls.
- **Physical Z fc hardware checks**: Actual `0xC200A9D4 & 0x4000` Fn hold polarity during LCD↔EVF sensor switching, State 9 `0x10303246` dial code mapping under real dials, exact f2 `page 0x150` row 41 scroll/focus visuals, and live mode-3 ASCII tile rendering legibility on LCD & EVF.

---

## 7. Notes on Over-Defense & Over-Testing Discipline
- Avoided duplicating state logic in Python vs C: a single `4,208 B` PIC Thumb-2 binary executes in both `Plan`/`WLCP` builds and Unicorn tests.
- Consolidated `submit` return-code scenarios into one `@pytest.mark.parametrize` test instead of 5 boilerplate functions.
- Reused `build_card_patch` + `unpack_wlcp` and `platform.fonts.missing_hans_glyphs` instead of writing bespoke validators.
- Skipped speculative micro-tests and redundant full-repo `pytest` runs; every check maps directly to a concrete contract requirement.
