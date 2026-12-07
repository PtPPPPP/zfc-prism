# zfc-qemu 移植与多语言固件页回归方案

> 参考基线：`WonderLantern/z30-qemu` 与 `WonderLantern/z5-qemu`（基于 QEMU 10.2.4 的 EXPEED 6 辅助系统仿真器）。

## 1. 目标与边界

`zfc-qemu` 的首要任务**不是**模拟真实 CMOS 图像采集或完整视频录制，而是提供：
1. **最高优先级红线回归**：每次构建常驻 Loader 或扩展菜单修改后，自动在宿主机启动真实 Z fc C 1.81 双核固件，验证**简体中文 / 繁体中文 / 英文**三种系统语言下均能正常进入「设定菜单 → 固件版本」页面并无重叠/无崩溃退出，从而在软件层守住原厂菜单回退通道。
2. **扩展菜单与取景 HUD 渲染检查**：使用原厂 GPU 绘制命令输出 720×480 LCD 帧缓冲 PNG，离线检查字库补字、第 8 菜单标签、自定义菜单页及状态页排版。
3. **ISP 前端表观察**：借助合成 RAW 辅助启动流程观测取景 ISP 寄存器/色彩表写入（用于验证 `photo-lut` 的 `MP01` MIPU 近似管线）。

## 2. Windows 11 + WSL 部署与移植步骤

当前本机已检测到 `C:\WINDOWS\system32\wsl.EXE`（尚无已安装 Linux 发行版）。后续启用流程：

1. 安装 WSL Ubuntu（例如 `wsl --install -d Ubuntu-24.04`）并在 Ubuntu 内安装编译依赖：
   ```bash
   sudo apt-get update && sudo apt-get install -y build-essential ninja-build pkg-config python3-venv libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev
   ```
2. 克隆 `WonderLantern/z30-qemu`（或 `z5-qemu`）作为基底仓库，使用 `zfc-prism recon` 定位到的 Z fc C 1.81 对应地址替换机器配置文件：
   - 主模块指纹（`STOCK_EG_SHA256`、`BASE = 0x10020000`）；
   - 双核启动入口、`SCATTER` 映射与辅助任务检查点（`UI service`、`Setup -> Firmware version` 页面结构地址、`GPU` 帧缓冲提交点）；
   - 语言属性 ID（已知 Z fc `PROP_GET(0x1400)`）与资源偏移。
3. 建立一键回归脚本：在 CI / 本地发布门禁中运行 `verify_firmware_update_qemu.py`（检查 3 种语言下固件版本页正常渲染）及 `verify_card_loader_qemu.py`（模拟插入 `ZFC/WL.PATCH` 并校验 `WL.LOG` 为 `S=01`）。
