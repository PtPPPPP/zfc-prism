# M11 交接文档（2026-12-21 · M11 v2.1 动态清底修复已部署待真机验收）

> **Codex 执行纪律（必读，反过度防御）**：
> - 开局**只读本文件**，禁止通读 `GOAL.md`/`HANDOFF.md`/`PHASE3-MEDIA.md`/`SAPP-RECOVERY-PLAN.md`（仅允许 `grep` 单个符号）。
> - 本地改代码、跑 `tools/fast_gate.py`、跑 Unicorn/QEMU、只读归档 SD 卡（仅 `5AD1-6B03`，绝不碰 `/dev/sdb1`）**全部预授权，直接干，不要停下来问批准**。
> - **唯一硬件红线**：禁止写/擦 NOR Flash（`0x10000000..0x1001FFFF`），禁止重刷常驻 `EG198581.BIN`。其他全部在 SD 卡 `ZFC/WL.PAT` 完成。

## 1. M10 v3 真机双 L 连拍验收：✅ 已通过并归档
- 归档：`outputs/phase4/camera-baseline/m10-v3-r1-20261219/`（`DSC_8108.JPG` Pool 8 `2.351 s` `mae_lut=1.20`；`DSC_8109.JPG` Pool 16 `0xDF2E0000` `1.823 s` `mae_lut=1.15`；零卡顿无重启，`ER 4D391002`）。

## 2. M11 v2 真机按键验收：✅ 已通过（发现带镜头行高清底错位）
- 归档：`outputs/phase4/camera-baseline/m11-v2-r1-20261221/`（`M11K.BIN` `c63213d7...`、`m11k.json`、`WL.LOG`、`M9.BIN`、`LVREF.BIN`、`LUTCFG.BIN`）。
- **真机 `M11K.BIN` 实证**（`total_events=33`、`switches=12`、`page_id=0x258`、`last_er=0x434c6301`、`DCIM=797`）：
  - 进版本页后立刻收到 `0x0249`（`PASS_OPEN_OTHER`，`open=1->1`），印证 v1 失效根因。
  - ▲/▼（`0x0253`/`0x0254`）完整切换 `1->2->3->4->3->2->1->0->8->7->6->5` 并 `0x0255` 正常退出；重进后 `5->6` 且 `0x024c` 放行拍照。
- **真机发现的显示缺陷**：装镜头时版本页为 5 行奇数表（`C / LF / LT / WL / ER`，`0x10756CD8`），`LT` 位于 `(324, 172, 482, 208)`；原 `refresh_widget()` 写死清底 `(320, 144, 720, 192)`（4 行无镜头位置 `148..184`），削到 `LF` 下半截并漏清 `LT` 下半截导致字形叠乱。

## 3. M11 v2.1 修复与验证（仅离线已过；真机待测）
- **修复**（`src/media/m11_sel.c`）：`refresh_widget()` 改为实时读取原厂 `0x104D0548` 写入 `val_widget+0x10..0x16` 的真实矩形坐标清底（4 行无镜头清 `(320, 146, 720, 188)`，5 行带镜头清 `(320, 170, 720, 212)`）。
- **产物**：`outputs/phase4/m11/M11.wlcp` = `cli/WL.PAT`（`cmp` 一致），**`2,081,684` B**，SHA-256 `37198a8a5705cad73989bd97cdb08402e7258000bbf51de9fb593e4ccf81dd8e`。
- **离线门禁 `/usr/bin/python3 tools/fast_gate.py m11`：✅ 全绿**
  - L2：`test_m11.py` 新增 4 行/5 行/fallback 三种清底矩形断言，联合 4 套全过。
  - L3 QEMU（`m11-qemu-n3t9002w`）：4 场景全过（`m11-en`/`zh_hans`/`zh_hant` 均 `ER=0x434c1302`、`m11k_events=26`、`m11k_page_id=0x258`、`Pool 8/16`；`slot0-off` `ER=0x434c0000`；`copy_reject=0`、`unmodeled=0`）。
  - 目视确认 `m11-en-slot2.png`（`LT 02 CLASSIC NEG [LV]`）与 `m11-en-slot2-lvoff.png`（`[--]`）清晰无残影。
- **部署记录**：`outputs/phase4/m11/deployment-20261221-v21/verified.json`（已写入 `/dev/sda1` `5AD1-6B03` 全部 19 文件，v2 隔离为 `WL.20P`/`WL.20L`/`M9.20`/`LVR.20`/`M11K.20`，`cmp`/`sha256sum` 一致，`DCIM=797` 未变，已 `udisksctl unmount` 安全卸载）。

## 4. 已核实 C 1.81 UI 地址（勿重复反汇编）
- `FW_ROW_SITE = 0x104D03E8`（`40f211108df7e3fab8b1`）：固件版本页 `LT` 行注入点。
- `0x10756CD8` / `0x10756D28`：奇/偶行数居中矩形表；`0x104D0548` 将 `(x0, y0, x1, y1)` 写入 `widget+0x10..0x16`。
- `MENU_KEY_FN = 0x103C6360`（全局事件分发；`0x0249` 释放）；`GET_TOP_PAGE_FN = 0x104584D2`（版本页 `[+2]==0x0258`）。
- `UI_FILL_RECT_FN = 0x1044D7EE`、`UI_DRAW_PAGE_FN = 0x1044F270`、`UI_FLUSH_FN = 0x1044BF70`。

## 5. 机内验收（M11 v2.1）
1. 装镜头进「设定菜单 → 固件版本」，连续按 ▲/▼/拨盘切换 `00..08`，确认 `LF` 行与 `LT` 行上下均清晰无削边、无重影。
2. 按 ▶/居中 OK 切换 `[LV]`/`[--]`，按 ◀ 退出后确认菜单及拍照正常。

## 6. 后续待办（M12）
- 结合已归档真机 `LVREF.BIN`（`m11-v1-r1-20261221/` 与 `m11-v2-r1-20261221/`）与 `desc+0x54` 3×3 矩阵（`0x20380B00/B64/B94`）、`desc+0xC0` 17 点表标定 `CMAT` + `TONE_LUT`。
