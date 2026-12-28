# USB-C 实机半自动测试（`libgphoto2`）

通过官方 `libgphoto2` PTP 接口对直连 USB-C 的 Nikon Z fc 进行无损实机测量，无需反复拔插 SD 卡。工具仅执行只读状态查询、实时取景抓帧、自动对焦驱动与可选远程拍照（不删卡内文件、不发未文档化厂商指令、不触碰 NOR / `EG198581.BIN`）。

## 依赖
- Linux 主机安装 `gcc`、`libgphoto2-dev`、`ffmpeg` / `ffprobe` 与 Python 3.12+（`tools/usb_hw_test.py` 零第三方依赖，仅用标准库）。
- 相机开机并通过 Type-C 线直连电脑（USB ID `04b0:044f`）。

## 常用命令（供 Codex / 本机共用）
```bash
# Windows 或 Linux 离线回放。选择同一轮的 probe.log、lv/ 和 captured/ 所在目录
python tools/usb_hw_test.py --analyze-dir outputs/phase4/live-photo/usb-test

# 离线单测（无需连接相机，编译 -Wall -Werror + 灰屏/延迟统计测试）
.venv/bin/pytest -q tests/test_usb_hw_test.py

# 连接相机后观察 USB 取景延迟与 AF 返回后的色度变化（不拍照）
.venv/bin/python tools/usb_hw_test.py --out-dir outputs/phase4/live-photo/usb-test \
  --lv-frames 20 --af-cycles 5 --af-hold-ms 400 --capture 0

# 追加远程拍照落卡并回传校验（不会删除相机上文件）
.venv/bin/python tools/usb_hw_test.py --out-dir outputs/phase4/live-photo/usb-test \
  --lv-frames 15 --af-cycles 3 --capture 1
```
编译产物缓存于被忽略的 `outputs/.cache/usb_hw_probe`，所有日志与样张均写入被忽略的 `outputs/` 目录，禁止提交。

已存在内容的输出目录会保留，新一轮写入其下独立的 `run-*` 目录。`--analyze-dir` 只需 Python、FFmpeg 和 FFprobe，不连接 USB、不更新原报告。只使用日志中列出的成功传输，文件长度须一致。

默认在 AF 指令返回后尽快、约 200 毫秒和约 400 毫秒发起三次预览请求。`--af-hold-ms` 控制首末请求之间的目标时间。传输较慢时以 `offset_ms` 为准。旧日志没有时间偏移，回放时显示为 `null`。AF 指令执行期间和取景器内部的变化仍需单独观察。

## `report.json` 关键字段
| 字段 | 含义 |
| --- | --- |
| `transport` | 固定为 `"usb-ptp"` |
| `evf_visual_verified` | 固定为 `false`（USB-C 无法替人眼确认 EVF 观感） |
| `zfc_dir_visible_over_ptp` | 成功列目录时显示 `ZFC/` 是否可见，未查询或查询失败为 `null` |
| `lv_base_latency` / `lv_af_latency` | `min_ms` / `median_ms` / `p95_ms` / `max_ms` |
| `lv_base_chroma` / `lv_af_chroma` | RGB24 色度（`max-min`）均值/最值 |
| `sample_plan` / `af_drives` / `af_samples` | 预期采样数量、各对焦指令耗时和返回码、各预览请求的时间偏移与色度 |
| `af_observation` | `drop_detected` 表示发现明显色度下降，`insufficient_data` 表示无有效对照，`partial` 表示采样不完整，`no_drop_in_samples` 仅表示样本中未见超过阈值的下降 |
| `af_grey_drops_gt30pct` | AF 后色度相对基线均值下降超过 30% 的样本。空列表须结合 `af_observation` 判读 |
| `unusable_files` | 丢失、长度不符、下载失败或无法用于统计的文件 |
| `captured` | 回传 JPEG 的分辨率、色度和 `motion_structure`。旧字段 `motion_photo_or_seft` 只提示标记存在，确认视频可用性见[离线检查](OFFLINE-CHECK.md) |

## 能力边界
- 可测 USB 预览请求耗时、固定场景下的相对色度变化、远程拍照、回传样张的尺寸和实况结构。USB 延迟不能换算成机身帧率，场景或曝光改变也会影响色度。
- 取景器观感、实体半按、切屏和自定义菜单仍需在机身复核。PTP 只列出 `DCIM` 时，应从卡的备份中读取 `ZFC/VIEWLOG.BIN` 和 `ZFC/LPLOG.BIN`。只回传 `DSC_*.JPG` 不能判断是否另存了 `LVP_*.JPG`。
