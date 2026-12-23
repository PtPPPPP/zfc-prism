# PC 端全链路测试指南（最大限度减少上机测试）

目标：把 **字体、布局、内存越界、像素效果、XMP 元数据、MIPU 寄存器合成与恢复、配置持久化、SD 卡安全写入** 全部前移到电脑上自动化完成，把真机测试压缩成一次 **2 分钟抽检**。

## 5 层 PC 端测试体系

| 层级 | 耗时 | 命令 / 工具 | 拦住的问题 |
| --- | --- | --- | --- |
| **L0 静态字体校验** | ~0.04 s | `pytest tests/test_m16.py::test_m16_hans_font_coverage`（基于 `src/zfc_prism/platform/fonts.py` 解析 `0x107D4788` 849 字形） | `HANS_FONT=2` 缺字（如 `云/胶/颗/粒/样/橙`、`'/Y/j/q/w`），无需等启动 QEMU 才发现 `●` 方块 |
| **L1 构建与静态审计** | ~2 s | `/usr/bin/python3 tools/fast_gate.py m16 --skip-qemu` | `.rodata`/`.data`/VFP/`udiv` 违规、重定位错位、CRC 错误、hook 窗口长度不符、`_Static_assert` 失败 |
| **L2 Unicorn 字节级单测** | ~4 s | 同上（跑 `tests/test_m16.py` + `tests/test_m15.py`） | C/Thumb 算子与 Host 参考逐字节一致、栈平衡、R4–R11 保存、NEF `crd:Grain*` 输出、NP3 MIPU 合成与恢复 |
| **L2+ PC 视觉与 MIPU 仿真** | ~4 s | `/usr/bin/python3 tools/pc_sim_m16.py --yf4 outputs/phase4/m16/np3/B01.YF4` | 生成 `3×3` 可视化对比图 `outputs/phase4/m16/pc_sim_preview.png` 与 `pc_sim_report.json`，直接肉眼验收柔焦/噪点/水印/LUT 强度/真实 `.YF4` 效果（*注：NP3 预览图目前渲染 `CMAT+RGB65`，实机 MIPU 另叠加 `HSL/Y2C/tone`*） |
| **L3 QEMU 冷启动全链路** | ~45 s | `/usr/bin/python3 tools/fast_gate.py m16` | 真实固件启动 `S=01`、`POOL_ALLOC`、SD 目录扫描、中文菜单按键导航、**严格缺字检测**（标题栏+首列+实心/圆框方块）、结构体越界（本次直接拦住 `cfg_wire` 覆盖 `np3_box`！）、`FXCFG.BIN` 落盘、`Z30_LAB_UNMODELED == 0`、`Z30_COPY_REJECT == 0` |
| **L4 安全写卡器** | ~2 s | `/usr/bin/python3 tools/deploy_sd.py ... --unmount` | 硬锁 UUID `5AD1-6B03`（拒碰 `/dev/sdb1`）、本地归档、卡上 `WL.XXP/L` 隔离、`.YF4` 校验、字节 `cmp` + SHA-256、保护 22 项用户文件/目录、`sync` + 安全卸载 |

## 一键常用命令

```bash
cd /home/ptp/Projects/ZFC/zfc-prism-main

# 1. 快速迭代（L0 + L1 + L2，约 6 秒）
/usr/bin/python3 tools/fast_gate.py m16 --skip-qemu

# 2. 完整发版门禁（L0 + L1 + L2 + L3 QEMU，约 50 秒）
/usr/bin/python3 tools/fast_gate.py m16

# 3. 确认未破坏 M15.2g 基线
/usr/bin/python3 tools/fast_gate.py m15 --skip-qemu

# 4. 生成 PC 端 3×3 视觉效果图 + NP3 MIPU 写入/恢复报告
PYTHONPATH="src:tools:.venv/lib/python3.12/site-packages:/usr/lib/python3/dist-packages" \
PATH="$PWD/../zfc-qemu/.local/photo-toolchain/usr/bin:$PWD/.venv/bin:$PATH" \
  /usr/bin/python3 tools/pc_sim_m16.py --yf4 outputs/phase4/m16/np3/B01.YF4

# 5. 转换任意 Flexible Color .NP3 -> 1 KiB Direct-ISP .YF4
/usr/bin/python3 tools/convert_np3.py convert input.np3 outputs/phase4/m16/np3/B09.YF4 --name my-look

# 6. 安全写卡（先 --dry-run，确认后去掉 --dry-run 并加 --unmount）
/usr/bin/python3 tools/deploy_sd.py \
  --wl-pat outputs/phase4/m16/WL.PAT \
  --np3-dir outputs/phase4/m16/np3 \
  --archive-dir outputs/phase4/m16/before-m16 \
  --dry-run
```

## PC 能 100% 替代 vs 必须真机抽检的边界

| 项目 | PC 可覆盖程度 | 说明 |
| --- | --- | --- |
| 字体缺字 / 菜单排版 / 按键跳转 | **100%** | L0 静态表 + L3 QEMU 逐帧截图与严格检测 |
| 配置读写 / 校验和 / 互斥状态机 | **100%** | L2 Unicorn + L3 QEMU 实际写入 Fat32 镜像 |
| 像素算法（LUT 强度、柔焦、噪点、水印、XPAN） | **~98%** | L2 与 Host 逐字节一致 + `pc_sim_preview.png` 肉眼预览 |
| 内存越界 / 栈平衡 / 寄存器破坏 / 零浮点 | **~95%** | `_Static_assert` + Unicorn + QEMU 冷启动 |
| 真实 ISP `MIPU` 色偏/动态范围、`HSL+Y2C` 观感 | 抽检 | 实机拍 1–2 张肉眼确认 |
| 真实拍摄耗时（20.7 MP 发热/连拍缓冲）与 SD 卡兼容性 | 抽检 | 实机按快门体验一次即可 |
| 真实 RTC 时间、竖拍传感器方向、Lightroom 读 NEF XMP | 抽检 | 实机横竖各拍一张即可 |

## 给 Codex 后续扩展 PC 测试的建议（Batch 1 可直接复用）

1. **QEMU 双次冷启动持久化回归**：在同一张 `boot.img` 上第一次修改参数并关闭，第二次冷启动验证 `FXCFG.BIN` / `VEW2` / `SNDCFG` 与 `NP3` 自动恢复一致。
2. **动态 ASCII 字符静态校验**：把 `zfc_menu.c` 中 `put_ascii_auto` 的所有字符串统一检查，凡含 `'/Y/j/q/w` 一律走 `put_ascii_p` + 清 `wide_mask`。
3. **Batch 1 表驱动单测**：给 `bitrate-slowmo-uncap`、`video-rot`、`nef-menu`、`red-night`、`mtp-fast`、`af-frame-colour` 先补齐 Unicorn 补丁前后字节与分支行为单测，再用一次 QEMU 冒烟完成整批上线。
