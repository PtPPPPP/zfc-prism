# USB-C 实机半自动测试（`libgphoto2`）

通过官方 `libgphoto2` PTP 接口对直连 USB-C 的 Nikon Z fc 进行无损实机测量，无需反复拔插 SD 卡。工具仅执行只读状态查询、实时取景抓帧、自动对焦驱动与可选远程拍照（不删卡内文件、不发未文档化厂商指令、不触碰 NOR / `EG198581.BIN`）。

## 依赖
- Linux 主机安装 `gcc`、`libgphoto2-dev`、`ffmpeg` / `ffprobe` 与 Python 3.12+（`tools/usb_hw_test.py` 零第三方依赖，仅用标准库）。
- 相机开机并通过 Type-C 线直连电脑（USB ID `04b0:044f`）。

## 常用命令（供 Codex / 本机共用）
```bash
# 离线单测（无需连接相机，编译 -Wall -Werror + 灰屏/延迟统计测试）
.venv/bin/pytest -q tests/test_usb_hw_test.py

# 连接相机后运行 LV 流畅度 + AF 半按灰屏检测（不拍照）
.venv/bin/python tools/usb_hw_test.py --out-dir outputs/phase4/live-photo/usb-test \
  --lv-frames 20 --af-cycles 5 --af-hold-ms 400 --capture 0

# 追加远程拍照落卡并回传校验（不会删除相机上文件）
.venv/bin/python tools/usb_hw_test.py --out-dir outputs/phase4/live-photo/usb-test \
  --lv-frames 15 --af-cycles 3 --capture 1
```
编译产物缓存于被忽略的 `outputs/.cache/usb_hw_probe`，所有日志与样张均写入被忽略的 `outputs/` 目录，禁止提交。

## `report.json` 关键字段
| 字段 | 含义 |
| --- | --- |
| `transport` | 固定为 `"usb-ptp"` |
| `evf_visual_verified` | 固定为 `false`（USB-C 无法替人眼确认 EVF 观感） |
| `zfc_dir_visible_over_ptp` | 实机 MTP/PTP 是否暴露 `ZFC/` 目录（Z fc V1.81 实测仅暴露 `DCIM`，返回 `false`） |
| `lv_base_latency` / `lv_af_latency` | `min_ms` / `median_ms` / `p95_ms` / `max_ms` |
| `lv_base_chroma` / `lv_af_chroma` | RGB24 色度（`max-min`）均值/最值 |
| `af_grey_drops_gt30pct` | AF/半按帧相对基线色度骤降 `>30%` 的异常帧列表（空列表表示未见灰屏） |
| `captured` | 远程拍摄回传 JPEG 的分辨率、`pix_fmt`、MotionPhoto/SEFT 标记与色度 |

## 能力边界
- **可自动测**：Live View 帧率/卡顿延迟、AF/半按前后色度稳定性（客观判灰）、远程触发拍照落卡、样张 XPAN 尺寸与 MotionPhoto/SEFT 检查、电池/光圈/快门/ISO/对焦模式读数。
- **不可替代**：EVF 眼罩传感器切屏肉眼观感、机身自定义菜单键操作手感，以及读取被 Nikon MTP 隐藏的 `A:\ZFC\VIEWLOG.BIN` / `LPLOG.BIN`（需直读 SD 卡）。
