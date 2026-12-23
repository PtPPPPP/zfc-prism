# Nikon Z fc C 1.81 · M16 Batch 2 已三层验证并装卡待实测

Read **only this file** at startup. Work directly in `/home/ptp/Projects/ZFC/zfc-prism-main`.

## M16 Batch 2 · 2026-12-23 统一照片效果条带 + 创意色彩 NP3，已写卡卸载
- **产物**：`outputs/phase4/m16/WL.PAT`（**`438,128` B**，SHA-256 `e9ade53e2130a1f4578424d9701923b19dc7353c6af47da91fbab5437f4aa638`）。
- **验证**：`/usr/bin/python3 tools/fast_gate.py m16` **L0+L1+L2+L3 全通**（`unmodeled=0`、`copy_reject=0`、6 屏严格无缺字、`FXCFG.BIN` 持久化）；`fast_gate.py m15 --skip-qemu` 字节级不变（`199,172` B、`b6e820813ba77daa27731fe63fa51fa229fb0fe6d213e3e6d73ce6b034b7af6f`）；`tools/pc_sim_m16.py --yf4 outputs/phase4/m16/np3/B01.YF4` 已生成 3×3 效果图与 MIPU 审计报告。**尚待真机 2 分钟抽检。**
- **SD 卡 `5AD1-6B03`（`/dev/sda1`）状态**：已部署并安全卸载；旧包备份 `ZFC/WL.28P` / `ZFC/WL.28L`，本地归档 `outputs/phase4/m16/before-m16/`；已写入 8 个 1 KiB Direct-ISP `.YF4` 预设至 `ZFC/NP3/B01..B08.YF4`（`filmic`, `japanesque-fil`, `air-green`, `pale-tale`, `vintage-flash`, `cafe-cat`, `teal-orange`, `vibrant-2383`）；22 项用户文件/目录校验无损。
- **关键修复**：
  1. `src/media/photo_fx.h` + `src/zfc_prism/loader/photo_fx.py`：`cfg_wire[32]`（`sizeof(fx_state)=320`）+ 64B 对齐，修复保存配置时越界清零 `np3_box->slot/gen`。
  2. `src/zfc_prism/platform/fonts.py` + `tests/test_m16.py::test_m16_hans_font_coverage`：静态解析 `HANS_FONT=2`（`0x107D4788`, 849 字形），替换缺字 `云胶颗粒样橙`；`zfc_menu.c` 中动态 ASCII 槽位改走 `put_ascii_p` + 清 `wide_mask`（修复 `'/Y/j/q/w`）。
- **文档与工具**：[M16-BATCH2.md](M16-BATCH2.md) · [PC-TESTING-GUIDE.md](PC-TESTING-GUIDE.md) · `tools/{convert_np3.py,pc_sim_m16.py,deploy_sd.py}`。
- **下一步（Batch 1 整批速胜，直接对照 `.local/wonder-lantern-z30` 移植）**：
  1. `bitrate-slowmo-uncap`（视频码率 / 慢动作解锁）
  2. `video-rot`（视频旋转元数据）
  3. `nef-menu`（NEF 压缩选项）
  4. `red-night`（夜间红光 UI）
  5. `mtp-fast`（MTP 传输加速）
  6. `af-frame-colour`（对焦框颜色）
  先一次映射齐整批 Z fc C 1.81 钩子 + 补 L0/L2/PC 端单测 → `fast_gate.py` 过关后整批交付，禁止微版本拆分。

## 0. 开发纪律更新（2026-12-23 · 禁止重复造轮子与过度拆分）
- **禁止重复造轮子**：`WonderLantern/wonder-lantern-z30`（commit `697a78a`）已只读克隆至忽略目录 `.local/wonder-lantern-z30`（严禁提交到 Git）。凡 Z30 已实现的功能，开工前必须先读对应源码与完整钩子清单，在遵循协议并保留原始版权/SPDX 声明（MIT / Wonder Lantern Community License / MIT-NC 见其 `THIRD_PARTY_NOTICES.md`）的前提下直接代码级对照移植并重定位到 Z fc C 1.81，仅补齐 Z fc 独有的 EVF 与实体拨盘差异。
- **禁止拆得太碎**：严禁再拆出只挂一半钩子的微版本（`v1/v2/v3`、`a–g`）或为单次微调写长篇过程文档、让用户反复插拔卡；必须先一次映射齐整批全部固件钩子，离线跑通 `fast_gate.py` 三层验证后整批交付。
- **当前主攻批次**：优先冲**第二批（照片特效统一条带：LUT 强度 0–100%、16 槽、黑柔/白柔 `soft-focus`、胶片颗粒 `film-grain`、日期水印 `date-stamp`、云创色彩 `cloud_np3`）**；完成后再整批推进第一批速胜项（视频码率/慢动作解锁、视频旋转、NEF 压缩、夜间红光、MTP 加速、对焦框颜色）。

## M15.2g · 2026-12-23 回放全链路与实时 OSD 提交修复，已写卡卸载
- 修复 M15.2f 实测无效的 4 个根因：补挂普通拍照文件索引 `0x102B0454`；挂齐 5 处回放预览/SOF/缓冲钩子（`0x1033FB00`/`0x1033FB80`/`0x1033F85A`/`0x1034448C`/`0x10344A48`）放行并正确缩放裁切 `MP[1]`/`MP[2]`（跳过 RAW 与原生 1:1）；EVF 不再调用恒返回 `720×480` 的 `0x1044B652`，`0xC2017738` 取消 `sw==cw && sh==ch` 并限 `ry1<=484`；移除失活 `0x1032A56C`，改为包裹 LCD/EVF 同步 OSD 提交 `0x1032402E` 后执行 `view_mask_overlay`。见 [M15-VIEW](M15-VIEW.md)。
- `fast_gate.py m15` 三层全通（L2 `tests/test_m15.py` 12 项 + L3 QEMU）。`199,172` B，SHA-256 `b6e820813ba77daa27731fe63fa51fa229fb0fe6d213e3e6d73ce6b034b7af6f`。旧包 `WL.27P`，旧日志 `WL.27L`。待实机复测相册尺寸/比例与 LCD/EVF 取景框。

## M15.2f · 2026-12-23 历史包（已由 M15.2g 取代）
- `197,448` B，SHA-256 `8c067dd8957dd40efda271716d542a1f8ad731358815575b15b6874b3fce1c8c`；旧包 `WL.26P`，旧日志 `WL.26L`。实测 `MN16` 已修为 `5568×2048`，但相册回放与 LCD/EVF 取景框仍受上述 4 处根因影响。

## M15.2d–e · 历史基线
- M15.2e (`195,644` B, `WL.25P`) / M15.2d (`195,752` B, `WL.24P`) 均已被 M15.2g 取代。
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
