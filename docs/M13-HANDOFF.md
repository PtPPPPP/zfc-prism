# M13 Handoff — Phase 1: Slimmed `WL.PAT` + Native Extension Menu Framework

- **Status**: Offline verified (L1 + L2 + L3 `zh_hans`/`en` + all screenshots inspected), deployed to SD card `5AD1-6B03`, and **real-hardware verified PASS** (`outputs/phase4/camera-baseline/m13-r1-20261222/`).
- **Real-Hardware Verification (`m13-r1-20261222/`, 2026-12-22)**:
  - `WL.LOG`: `S=01`, `M91 00000001 BAFE3183 ... 0D031803`
  - `M9.BIN`: `lut_status=READY`, `total_m=2`, `published_m=1`, `skipped_no_lut=1`, dual-core `joined=1` (`prepare_us=40749`, `process_us=2030993`), all 3 previews `1620x1080`/`640x424`/`160x120` `已发布`, zero pool/timeout/error/quarantine.
  - `LVREF.BIN`: `lut_status=READY`, `lut_flags=15`, `seen_commits=738`, `applied_frames=172`, `ref_captured=12`.
  - `M11K.BIN`: `slot_mask=510`, `switches=2` (`3->0->1`), `page_id=600`, `last_er=0x434C1301`.
  - `LUTCFG.BIN`: `active_slot=8`, `lv_enable=1`; `DCIM`: `805 -> 814` (`DSC_8120..8128.JPG`).
- **Artifact**: `outputs/phase4/m13/WL.PAT`
  - Size: **`134,300` B** (down from `2,086,312` B — **15.5× smaller**, `~1.96 MB` spare headroom in 2 MB arena)
  - SHA-256: `aa7c70534d85852f8365014d8919d0e0032e7fe5ae99d8e22b6413258b0ceeb2`
- **No resident firmware or NOR change**: `EG198581.BIN` and `0x10000000..0x1001FFFF` were not modified.

## What Shipped in Phase 1 (M13)

1. **Dynamic `m9_lut` Allocation** (`src/zfc_prism/loader/m9.py`, `src/media/m9.c`, `src/zfc_prism/loader/m13.py`):
   - `m9_lut` (1,099,012 B) is now allocated 64B-aligned from `POOL_ALLOC` at boot (`lut_addr=0xc2be2dc0` in QEMU) instead of embedded statically in `WL.PAT`.
   - `m9`/`m10`/`combo`/`m11` remain backward compatible (`dynamic_lut=False` default; `fast_gate.py m11 --skip-qemu` PASS, `2,086,340` B, SHA-256 `58eb36ca207a4b14397bc4a37588a2399a432cb176c396c2b725c8d0748bef51`).
2. **Native Extension Menu Framework** (`src/media/zfc_menu.c`, `src/zfc_prism/loader/menu_{layout,tab,framework}.py`):
   - **8th left tab (`扩展功能` / `Extensions`)** pointing to `ROOT_PAGE = 955` (`0x3BB`), `open_root_cb` bypasses Z fc's `0x104545a4` `>= 0x3AE` no-op ceiling.
   - **Safe `0x3D07` exit clamp**: exiting from tab 7 always persists `4` (Setup) to NVRAM so cardless boot stays safe; `last_ext_cell` remembers tab 7 for same-power-cycle reopen via `TAB_RESTORE_SITE (0x10420894)`.
   - **4 native pages** with unique title IDs (`0x0a15`, `0x2418..0x241A`): `扩展功能`/`Extensions` (`955`), `照片色彩`/`Photo LUT` (`960`), `色彩预设`/`Preset` (`961`), `状态`/`Status` (`974`).
   - **Photo Shooting Menu direct row (row 34, `0x23F3`)**: pure submenu row (`0x300d`/`0x120d`, no bogus `OFF`/hourglass badge) right under `静音拍摄` / `Silent photography`, opens `照片色彩` directly with the green camera tab visible.
   - **Clean Firmware Version page**: removed `LT` row and key hijack; only silent `PAGE` export hook remains.
   - **Verified Chinese & English rendering**: `put_ascii_auto()` handles ASCII values inside Chinese `kind=3` widgets (`M13 8 S1`, `0x434C1300`); slot 0 uses `00 原片` (`片` `0x7247`, avoiding missing `厂` `0x5382`); `lbl_wide_mask`/`val_wide_mask` render UTF-16LE Chinese preset names crisply even when camera UI is set to English.

## Verification Gates

- `fast_gate.py m13`: **PASS** (L1 build + Capstone disassembly + 3-base relocation; L2 `test_m13.py`, `test_m11.py`, `test_m9.py`; L3 QEMU `zh_hans` & `en` scenarios).
- `Z30_LAB_UNMODELED = 0`, `Z30_COPY_REJECT = 0`, `WL.LOG` starts with `S=01\r\n`, `LUTCFG.BIN == {"active_slot": 2, "lv_enable": 0}`, `M10` sample pair `0xbc409752 -> 0xbd4c9b52`, `stored_0x3d07 = 4`, `restored_tab = 7`, `restored_root_cur = 0`.
- All 16 key QEMU screenshots (`zh_hans` & `en`) visually verified via `read_file`.
- SD card `5AD1-6B03`: previous files backed up to `outputs/phase4/m13/before/` and isolated on card as `WL.15P`, `WL.15L`, `M9.15`, `LVR.15`, `M11K.15`. `LUT01..08.BIN`, `LVL01..08.BIN`, `LUTNAM.BIN`, `LUTCFG.BIN` preserved. `DCIM` unchanged (`805` files). `sha256sum`/`cmp` exact match.

## Camera Controls (On-Hardware Test Checklist)

- `MENU` → 左侧第 8 个标签页 `扩展功能` → `状态`（查看 `M13 8 Sx`、`0x434C13xx`、自动导出诊断） / `照片色彩`（选择 `色彩预设`、`实时取景` 开关、`导出数据`）。
- `MENU` → `照片拍摄菜单` → 底部 `照片色彩`（位于 `静音拍摄` 下方）可直达 LUT 控制页。
- `MENU` → `设定菜单` → `固件版本`：应恢复干净原厂显示（`C 1.81`、`WL B97 F3 S2 C01`、`ER ...`，无 `LT` 行）。
- 切换预设/实时取景后重启相机，确认 `LUTCFG.BIN` 持久化生效；若从第 8 个标签页退出后拔卡开机，应安全落回设定标签（`0x3D07=4`）。

## Next Phases (Not Started Yet)

- **Phase 2**: Custom electronic shutter sound (`SHUTTER.WAV`, `SHUTTER/1..4.WAV`, 8 kHz→48 kHz stereo PCM, volume 25%–200%, preview/reload/persist, Z fc audio queue `0x04180022 @ 0x1006BD5C`).
- **Phase 3**: 3A display/shooting tools (`focal-length`, `photo-zebra`, `nef-menu`, `custom-disp`), 3B creative pipeline (soft focus, grain, date stamp, LUT strength, Fn+Dial bar), 3C video & Gyroflow (`ICM-42605` FIFO, bitrate/slow-mo, rotation).
