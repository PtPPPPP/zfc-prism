# Nikon Z fc C 1.81 · M15.2e 已装卡待实测

Read **only this file** at startup. Work directly in `/home/ptp/Projects/ZFC/zfc-prism-main`.

## M15.2e · 2026-12-23 电子取景器回退原厂，已写卡卸载
- LCD 720×480 自绘，其他输出回退。卡上 8145 早于 2d 启动，新版回放尚未验证。下次看新 JPEG、96 B VIEWLOG 和眼感应切换反馈，见 [M15-VIEW](M15-VIEW.md)。
- fast_gate.py m15 定向 2 项与一次 QEMU 通过。195644 B，SHA-256 `204fdc2476dc41544c76782e93f26db6e1ae87477f76d501fbbb3cf2c50eea7e`。旧包 WL.25P，旧日志 WL.25L。

## M15.2d · 2026-12-23 已装卡，待验证 EXIF 与缩略图
- [实机证据与上机步骤](M15-VIEW.md) · M15.1 焦距和直方图叠加、M15.2b RGB 已通过。M15.2c 的 102Z_FC_/DSC_8142..8145 主图和两级预览均已裁切，EXIF 与 160×120 缩略图仍为原构图。无新 VIEWLOG.BIN。
- M15.2d 同步 0x102D2AD8、0x102D2AF6 的 EXIF 尺寸并为缩略图加边。定向 2 项与一次 QEMU 通过。195752 B，SHA-256 `d16176a219a74d4133d2f23eafb097e0076aa6d7b78ccf9c5b0d3ae659cd614b`。旧包 WL.24P。
- 下次按 DCIM 目录和时间定位新照片，核对 JPEG SOF、EXIF、缩略图与机内回放。卡上存在重名照片。
- [双工作区分工](PARALLEL.md) · Codex 用 zfc-prism-main，Antigravity 用 zfc-prism-agy。由主目录合并并写卡。

## M14.1 · 普通拍照触发修复，用户已确认实机生效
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

## 2. EXPEED 6 Hardware Constraints & Revised Roadmap (M15–M19)
- **Full roadmap**: [ROADMAP.md](ROADMAP.md). Build every new feature against the actual hardware engine:
  - **CPU ceiling**: dual-core `CA7` (`0x105B6996`), `SMP T-Kernel 1.00.01`, `CP10/11` VFP/NEON disabled at `0x10035724` (76 B switch frame). Real-HW 20.7 MP scalar 65³ LUT = `2.03 s` (~10 Mpx/s). **No CPU per-pixel loops for 30/60fps video or liveview.**
  - **GPU / Liveview**: `GEVG_GP/PPF/PSC` (OpenVG 1.1 / GLES) + cached preview alias `0x34000000 -> 0xCEA00000` (100 MiB). Use for **M15.2** true RGB histogram, Waveform, False Color, XPAN masks, and **M16** `Fn+Dial` floating bar.
  - **ISP / Video color**: dual `MIPU_0/1` (0-CPU 3×3 CMAT + 412B Gamma + 516B Tone + 36B Hue/Sat). Extend to **M18** video (Flat-Pro / pseudo N-Log / film curves, 0 frame drops).
  - **Pools / RAM (2 GiB, MMU `0x10030000`)**: config-2 table `0x11687144` = `1,056.9 MiB` (`Pool 0 = 812.06 MiB` cached = 163×4.98 MiB; `Pool 8/9 = 118.27 MiB` each). **M17** targets `Pool 0` for Pre-Release Capture (0.5–1 s ring buffer) + crop/watermark/NEF.
  - **Video / IMU**: `H264` table `0x10717144` (max 144/120 Mbps, no H.265/10-bit); `1800s` & `180000 ms @ 0x102A0470` limits; TDK `ICM-42605` 6-axis IMU (gyro + FIFO unused by stock) for **M18** Gyroflow `meta/gyrf` + `[eVR]` (`0x102436C1`).
  - **M19 (independent research)**: `IIP` hardware filters (20.7 MP in tens of ms), `BCM4345C0` 5GHz/`PTPIP`, in-body eVR.
- **Hard non-goals**: no CPU real-time video 3D LUT, no 10-bit/H.265, no mechanical IBIS, no custom microcode for `A926`/`DSP_0..2`/`TL4_0..1`.
- **Menu notes**: free IDs above `0x2426`, free pages `964..973`. Keep `put_ascii_auto()`, `lbl_wide_mask`/`val_wide_mask`, unique leaf `title_id`, and `no_jump_tables=True` (zero `.rodata` in `zfc_menu.c`).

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
