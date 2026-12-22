# Nikon Z fc C 1.81 · Codex Fast Handoff (2026-12-22, M13 Real-HW PASS → Phase 2 M14)

Read **only this file** at startup. Work directly in `/home/ptp/Projects/ZFC/zfc-prism-main`.

## M14.1 · 2026-12-22 普通拍照触发修复，已装卡，待实听
- DSC_8129–8131 电子前帘且静音关闭，旧版会拦截。有效 WAV 现支持普通和静音照片。拍完重进声音页导出 SNDDIAG.BIN，见 [字段说明](M14-SHUTTER.md)。
- `fast_gate.py m14-shot` 新增用例 1 通过，QEMU 模拟普通、静音、录像入队 1/1/0。138640 B，SHA-256 `2f331c97730e221821132ccbe83a26b62342eeb1545bdb6d747667ed9946e101`，卡上旧包 WL.17P，保留 2.WAV、100%，已卸载。

## M14 · 2026-12-22 已装卡，待实机听音
- [操作与地址](M14-SHUTTER.md) · 138408 B，SHA-256 `c7f6a10728e42231039529bfeb6e7f877e51697d542f5afc85e4208d85370bb3`。
- 定向 4 项通过，QEMU 冷启动与模拟队列通过。原厂字体缺“厂”，改用“原声”。默认关闭，音量 100%。
- 保留用户 1..4.WAV、08 档和取景设置，旧包 WL.16P，24 文件校验已卸载。下方安装信息为 M13 历史基线。

## 1. Verified Real-Hardware Baseline (Phase 1 / M13 — PASS)
- **Installed & verified on camera** (`5AD1-6B03` at `/media/ptp/NIKON Z FC`, historical):
  - `outputs/phase4/m13/WL.PAT`: **`134,300` B** (~1.96 MB free in 2 MB arena), SHA-256 `aa7c70534d85852f8365014d8919d0e0032e7fe5ae99d8e22b6413258b0ceeb2`.
  - Real-camera archive `outputs/phase4/camera-baseline/m13-r1-20261222/` (`DCIM` `805 → 814`, `DSC_8120..8128.JPG`):
    - `WL.LOG`: `S=01`, `M91 00000001 BAFE3183 ... 0D031803`.
    - `M9.BIN`: `lut_status=READY` (dynamic 64B-aligned `POOL_ALLOC` `m9_lut`), `total_m=2`, `published_m=1`, `skipped_no_lut=1`, dual-core `joined=1`, all 3 previews `1620x1080`/`640x424`/`160x120` `已发布`, zero pool/timeout/error/quarantine.
    - `LVREF.BIN`: `lut_status=READY`, `lut_flags=15`, `seen_commits=738`, `applied_frames=172`, `ref_captured=12`.
    - `M11K.BIN`: `slot_mask=510`, `switches=2` (`3→0→1`), `page_id=600`, `last_er=0x434C1301`.
    - `LUTCFG.BIN`: `active_slot=8`, `lv_enable=1` (user's live slot — preserve on card!).
- **UI shipped**: 8th left tab `扩展功能`/`Extensions` (`ROOT_PAGE=955`), `照片色彩` (`960`), `色彩预设` (`961`), `状态` (`974`), `照片拍摄菜单` row 34 direct link (`0x23F3`, flags `0x300d`/`0x120d`), clean Firmware Version page (no `LT` row), `0x3D07` exit clamp to `4` + `last_ext_cell` reopen remember.

## 2. Implemented scope: Phase 2 — Custom Electronic Shutter Sound (`shutter-sound`, M14)
- Add `快门声音` / `Shutter Sound` page under `扩展功能` (reuse `menu_framework.py` + `zfc_menu.c`).
- Scope (mirror `WonderLantern/wonder-lantern-z30`: `src/z30_extensions/features/sound/{shutter_sound,audio}.py`, `docs/shutter-sound.md`):
  - Load `A:\ZFC\SHUTTER.WAV` and `A:\ZFC\SHUTTER\1..4.WAV` (8 kHz mono 16-bit → 48 kHz stereo PCM).
  - Menu controls: sound slot selector (`OFF`/default/`1..4`), volume `25%–200%`, preview/play test, reload from card, persist config (strict 8.3 name, e.g. `SNDCFG.BIN`).
  - Silent-shot priority + clean fallback to stock shutter sound on missing/bad WAV.
- **Verified Z fc C 1.81 ROM starting anchors** (from `eg1985_018100.bi`, `BASE=0x10020000`):
  - Audio queue ID `0x04180022`: `0x1006BD5C` (table/ref `0x1110651C`).
  - Silent shot trigger `0x04190001`: `0x1007277C`.
  - PCM format tag `0x01010502`: `0x11F00C7E`, `0x11F038BB` (plus `0x11F8696A`, `0x11F895A7`).
- **Menu allocation notes**: free control IDs `0x241B..0x2420` (unused across stock pages); free page IDs `962..973`. Keep `put_ascii_auto()`, `lbl_wide_mask`/`val_wide_mask`, unique leaf `title_id` per page, and `no_jump_tables=True` (zero `.rodata` in `zfc_menu.c`).
- **Next after M14 (Phase 3)**: 3A display/shooting (`focal-length`, `photo-zebra`, `nef-menu`, `custom-disp`); 3B creative pipeline (soft focus, film grain, date stamp, LUT strength, Fn+Dial bar); 3C video & Gyroflow (`ICM-42605` FIFO, bitrate/slow-mo, rotation).

## 3. Fast-Execution & Lean-Verification Rules (No Over-Defensiveness)
- **Only 2 hard prohibitions**:
  1. Never write/erase NOR (`0x10000000..0x1001FFFF`) or modify/re-flash resident `EG198581.BIN`.
  2. Never touch `/dev/sdb1`, and never commit firmware/binaries/`outputs/`/photos to Git.
- **Everything else is pre-authorized — do NOT ask permission**: editing code/tests/docs, static ROM analysis, building `WL.PAT`, running targeted tests, and deploying the finished `WL.PAT` to SD card `5AD1-6B03` (backup old `WL.PAT` + logs, isolate on card, preserve `LUT01..08`/`LVL01..08`/`LUTNAM`/`LUTCFG`, verify `sha256sum`/`cmp`, `sync`, unmount).
- **Lean testing budget (move fast!)**:
  - While iterating: run ONLY `tools/build_m14.py` (or `fast_gate.py m14 --skip-qemu`) + ONE targeted pytest (`pytest -q tests/test_m14.py`).
  - Before deploying to SD card: run ONE QEMU smoke pass verifying boot `S=01`, menu navigation to `快门声音`, WAV/PCM conversion/fallback, and `Z30_LAB_UNMODELED == 0` / `Z30_COPY_REJECT == 0`.
  - **DO NOT**: run the 3.5-min full `pytest -v`, re-verify frozen M9/M11/M13/MMU constants (`0x10035E48`, `0x104D03E8`, `0x103C6360`, `Pool 8/9/16`), write safety memos, generate review ZIPs, or ask before doing local edits.
  - Stop and ask the user **only** for: NOR/EG198581 changes, a critical register that cannot be confirmed statically, or the same verification failure twice.

## 4. Key Files Map
- Loader / Menu: `src/zfc_prism/loader/{m13.py,menu_layout.py,menu_tab.py,menu_framework.py,m9.py}`
- C runtime: `src/media/{zfc_menu.c,m11_sel.c,m9.c}`
- Build / Gates: `tools/{fast_gate.py,build_m13.py,verify_m13_qemu.py}` (add `m14` profile to `fast_gate.py`)
- Tooling note: use `/usr/bin/python3` with `PYTHONPATH=src:tools:.venv/lib/python3.12/site-packages:/usr/lib/python3/dist-packages` for scripts importing `numpy` (`.venv/bin/python` has `capstone`, no `numpy`).
