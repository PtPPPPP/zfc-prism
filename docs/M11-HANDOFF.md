# M11 交接文档（2026-12-21 · M11 v2 按键修复已过 3 层离线门禁并部署待真机验收）

> **Codex 执行纪律（必读，反过度防御）**：
> - 开局**只读本文件**，禁止通读 `GOAL.md`/`HANDOFF.md`/`PHASE3-MEDIA.md`/`SAPP-RECOVERY-PLAN.md`（仅允许 `grep` 单个符号）。
> - 本地改代码、跑 `tools/fast_gate.py`、跑 Unicorn/QEMU、只读归档 SD 卡（仅 `5AD1-6B03`，绝不碰 `/dev/sdb1`）**全部预授权，直接干，不要停下来问批准**。
> - **唯一硬件红线**：禁止写/擦 NOR Flash（`0x10000000..0x1001FFFF`），禁止重刷常驻 `EG198581.BIN`。其他全部在 SD 卡 `ZFC/WL.PAT` 完成。

## 1. M10 v3 真机双 L 连拍验收：✅ 已通过并归档
- 归档：`outputs/phase4/camera-baseline/m10-v3-r1-20261219/`（`DSC_8108.JPG` Pool 8 `2.351 s` `mae_lut=1.20`；`DSC_8109.JPG` Pool 16 `0xDF2E0000` `1.823 s` `mae_lut=1.15`；零卡顿无重启，`ER 4D391002`）。

## 2. M11 v1 真机反馈与根因定位（2026-12-21）
- 真机现象：进入固件版本页正确显示 `LT 01 WARM33 [LV]`，但按 ▼ / ▶ 无反应；v1 日志与有效真机 `LVREF.BIN`（`seen_commits=82`、`applied_frames=9`、`hue_seen=1`、`ref_captured=4`）已归档至 `outputs/phase4/camera-baseline/m11-v1-r1-20261221/`。
- **已验证根因**（C 1.81 反汇编 `0x103C708A` / `0x103C70F8` / `0x1073F5B8`）：`KEY_SITE = 0x103C6360` 是全局 UI 事件分发器；真机按键后会立刻派发 `KEY_RELEASE (0x0249)`，背景/重绘事件（`0x01FE`/`0x0216`/`0x0181` 等）也走此入口。v1 `m11_on_key()` 对所有非 `0x253/0x254/0x256/0x27E` 事件清零 `page_open=0`，导致刚进固件版本页就被提前关闭拦截。

## 3. M11 v2 修复与验证（仅离线已过；真机待测）
- **核心修复**（`src/media/m11_sel.c`）：
  - 未知/释放/背景事件原样放行并保持 `page_open=1`；
  - 改用 `GET_TOP_PAGE_FN (0x104584D2)` 校验 `page_obj` / `page_id=0x0258` 自动关闭非 ◀ 退出；
  - 支持方向键（`0x253`/`0x254`）、拨盘（`0x26D`/`0x26E`）、▶/居中OK/OK（`0x256`/`0x25B`/`0x27E`）开关 `[LV]`；显式退出键：`0x255`/`0x270`/`0x24F`/`0x250`/`0x2D4`；
  - 新增 1,024 B 环形按键诊断缓冲（`M11K.BIN`，60 条事件，仅在进入版本页时写卡，无同步卡顿）；解析器：`presets.unpack_m11_klog()`。
- **产物**：`outputs/phase4/m11/M11.wlcp` = `cli/WL.PAT`（`cmp` 一致），**`2,081,552` B**（余量 `15,624` B），SHA-256 `ca51e21ed306f566c3f153137120c2688f20cbcce3f6f9c99b77e9eceba1e9e0`。
- **离线门禁 `/usr/bin/python3 tools/fast_gate.py m11`：✅ 全绿**
  - L1：40 重定位、8 注入点、1 init、零 VFP/`__aeabi`。
  - L2：`test_m11.py` + `m9/lut_combo/lv_lut` 20/20 通过（覆盖释放/背景事件、拨盘、居中 OK、`MENU`、非 ◀ 切页自动关闭、`M11K.BIN` 回环）。
  - L3 QEMU（`m11-qemu-ghnaoc1p`）：`m11-en` / `m11-zh_hans` / `m11-zh_hant`（`ER=0x434c1302`、`published_m=2`、`Pool 8/16`、`pri_calls=[(0,40),(0,0)]×2`、`m11k_events=26`、`m11k_page_id=0x258`）+ `m11-slot0-off`（`ER=0x434c0000`），全部 `copy_reject=0`、`unmodeled=0`。
  - 目视确认 `m11-en-slot2.png`（`LT 02 CLASSIC NEG [LV]`）与 `m11-en-slot2-lvoff.png`（`[--]`）清晰无残影。
- **部署记录**：`outputs/phase4/m11/deployment-20261221-v2/verified.json`（已写入测试卡 `/dev/sda1` `5AD1-6B03` 全部 19 文件，v1 隔离为 `WL.11P`/`WL.11L`/`M9.11`/`LVR.11`，`cmp`/`sha256sum` 一致，`DCIM=795` 未变，已 `udisksctl unmount` 安全卸载）。

## 4. 已核实 C 1.81 UI 地址（勿重复反汇编）
- `FW_ROW_SITE = 0x104D03E8`（`40f211108df7e3fab8b1`）：固件版本页 `LT` 行注入点。
- `MENU_KEY_FN = 0x103C6360`（`2de9f041044692f0b4f8`）：全局 UI 事件分发；`0x103C70F8` 派发 `KEY_RELEASE=0x0249`。
- `GET_TOP_PAGE_FN = 0x104584D2`：返回当前顶层 `page_obj`，固件版本页 `[+2] == 0x0258`。
- `UI_FILL_RECT_FN = 0x1044D7EE`、`UI_DRAW_PAGE_FN = 0x1044F270`、`UI_FLUSH_FN = 0x1044BF70`。

## 5. 机内验收步骤（M11 v2）
1. 开机进「设定菜单 → 固件版本」页：默认 `LT 01 WARM33 [LV]`。
2. 按 ▼ / 拨盘切 `02 CLASSIC NEG`、`01..08`、`00 OFF (STOCK)`；按 ▶ / OK 切 `[LV]`/`[--]`。
3. 按 ◀ 退出版本页确认方向键恢复正常，拍一张照片确认不影响原厂拍摄。
4. 若按键仍异常，插卡回读 `ZFC/M11K.BIN`（用 `presets.unpack_m11_klog` 解析事件码与 `page_open` 状态变化）。

## 6. 后续待办（M12）
- 结合已归档真机 `LVREF.BIN`（`m11-v1-r1-20261221/LVREF.BIN`）与 `desc+0x54` 3×3 矩阵（`0x20380B00/B64/B94`）、`desc+0xC0` 17 点表标定 `CMAT` + `TONE_LUT`，提升 `LVL07.BIN`（`TRI-X BW`）等实时取景拟合精度。
