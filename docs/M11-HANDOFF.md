# Nikon Z fc C 1.81 · 新会话从这里接手（2026-12-22，M11 选择器 + M12 真机标定 CMAT=9）

请直接在 `/home/ptp/Projects/ZFC/zfc-prism-main` 继续，按上级 `AGENTS.md` §7 执行。开局只读这份交接。
M12 标定细节见 [M12-HANDOFF.md](M12-HANDOFF.md)。8117 排查见 [008](troubleshooting/008-8117-preview-retry.md)。八档中文名见 [007](troubleshooting/007-lut-names.md)。

## 当前装卡版（2026-12-22 `m12-cmat9`，待真机复测）

- `outputs/phase4/m11/m12-cmat9/cli/`：`WL.PAT` 为 `2,086,312` B，SHA-256 `8dd65f7bae751387c88305299414fd348bc85086361a2570c6e58b84cfedd1ce`（与 `M11.wlcp` 一致）。
- 8 份 `LVL01..08.BIN` 已用真机 `LVR2` `LVREF.BIN`（1,039 commits，Q10 `slot0_0x00`）标定为 `cmat_flags=9`（`PureM + residual chroma33`、`mode=direct`、`cmat_verified=True`）。
- `/usr/bin/python3 tools/fast_gate.py m11` ✅ L1/L2/L3 全绿（4 QEMU 场景，`lv_cmat_applied=1`、`copy_reject=0`、`unmodeled=0`）。目视 `m11-en-slot2.png` 与 `m11-en-slot2-lvoff.png` 清晰无残影。
- 卡 `5AD1-6B03` 已更新 18 文件（`WL.PAT`、`LUT01–08.BIN`、`LVL01–08.BIN`、`LUTNAM.BIN`），**保留用户 `LUTCFG.BIN`（槽位 06、LV 开启）**，19 文件核验通过，`DCIM` `804 → 804`，已卸载。记录见 `outputs/phase4/m11/m12-cmat9/verified.json`。
- 卡内旧包与日志隔离为 `WL.14P`、`WL.14L`、`M9.14`、`LVR.14`、`M11K.14`、`LV01..08.14`；旧 `WL.PAT` / `LVL` 备份在 `m12-cmat9/before/`。
- 机身「设定菜单 → 固件版本」看 LT 行。▲/▼ 或拨盘换档，00 原厂，▶/OK 切换取景预览，◀ 退出。拍照 LUT 与取景开关独立。

## 实拍归档（原件仅在本机）

最新归档：`outputs/phase4/camera-baseline/m12-r3-20261222/`（8 文件 + `summary.json`）：
- `DSC_8118.JPG`（06:41）：三张预览直接对主图 YCbCr MAE 为 `160×120: 1.655`、`640×424: 0.446`、`1620×1080: 0.192`，**主图与三尺寸预览一致**。
- `M9.BIN` 为空（`total_m=0`），因固件版本页在 06:40 打开（`M11K` 仅 1 条 `PAGE_OPEN`），早于 06:41 拍摄。
- `LUTCFG.BIN`：`active_slot=6`、`lv_enable=1`。
- `LVR.12` / `LVR.13` / `LVREF.BIN` 合计 1,039 commits，`slot0_0x00` 均恒为 `[[1004,13,7],[5,1024,-5],[2,16,1006]]`（Q10）。

历史归档：`m12-r2-20261221/`（`8115` 黑白全中性、`8116` 三尺寸一致、`8117` 预览偏暖需复测）。

## 下一步真机复测

1. 装镜头开机，对比 `01 晴日暖光`、`05 冷暖电影`、`06 明艳风光`、`07 硬调黑白`、`08 轻柔淡彩` 的实时取景色彩与饱和度是否贴近成片（确认 `cmat_flags=9` 效果）。
2. 固定机位、曝光和白平衡，拍 `00` 与 `05`（或 `06`）。
3. **拍完后务必再进一次「设定菜单 → 固件版本」再关机**，确保 `M9.BIN`（逐拍 `preview_status`）与 `LVREF.BIN`（确认 `cmat_applied > 0`）落盘到卡。
4. 插回电脑后运行 `tools/read_m9.py`、`tools/check_jpeg_previews.py --compare-luts`、`tools/fit_liveview_lut.py --inspect`。

## 执行边界

- 本地分析、改代码直接做。迭代用 `/usr/bin/python3 tools/fast_gate.py m11 --skip-qemu`，同一验证问题两次失败按 §5 停下说明。
- 仅用户要求部署时写卡：只认 UUID `5AD1-6B03`，先隔离旧包和日志，保留用户 `LUTCFG.BIN`，核对 `sha256sum`/`cmp` 并安全卸载。
- 绝不碰 `/dev/sdb1`、常驻 `EG198581.BIN` 或写擦 NOR。照片、输出、固件、二进制和原始字库不入 Git。

## 已核实 C 1.81 UI 地址（勿重复反汇编）
- `FW_ROW_SITE = 0x104D03E8`（`40f211108df7e3fab8b1`）：固件版本页 `LT` 行注入点。
- `0x10756CD8` / `0x10756D28`：奇/偶行数居中矩形表；`0x104D0548` 将 `(x0, y0, x1, y1)` 写入 `widget+0x10..0x16`。
- `MENU_KEY_FN = 0x103C6360`（全局事件分发；`0x0249` 释放）；`GET_TOP_PAGE_FN = 0x104584D2`（版本页 `[+2]==0x0258`）。
- `UI_FILL_RECT_FN = 0x1044D7EE`、`UI_DRAW_PAGE_FN = 0x1044F270`、`UI_FLUSH_FN = 0x1044BF70`。
