# Z fc 全源码工程开发路线图

## 2026-12-11 进度

Phase 0–2 已完成诊断回传。用户确认常驻加载器已在本机运行，卡上产生了成功日志和 128 KiB 引导区转储。恢复可用性仍待独立验证。

Phase 3 选择 B（Gyroflow）与 C（3D LUT）。B 已完成主机 MOV 遥测封装与读回，C 已完成标准色表预览与 17³ 色表采样。两项均已完成独立 ARM 数据处理函数的静态检查与 Unicorn 验证。在更新后的 QEMU 上，独立客体已通过 I²C 读取可控三轴样本，并对同一帧逐像素核对两种 LUT 的输出。下一步分别对接机内带时间戳的角速度和录像帧时钟、具有已知色彩空间和缓冲区生命周期的成片/取景帧。专用卡模块与带卡冷启动回归仍待完成。[当前实现和验证步骤](PHASE3-MEDIA.md)

## Phase 0：全源码底座与只读侦察

- [x] 建立纯 Python 标准库容器编解码与校验底座（无 `numpy` 强依赖，支持零样本恢复与第三方表两种模式）。
- [x] 建立 Keystone + Capstone 汇编/反汇编门禁（强制显式区分 `thumb=True/False`，拦截 `cbz/cbnz` 静默回绕）。
- [x] 建立 `Plan` / `apply_patch` 补丁引擎（强制 SHA-256、CRC-16 归零、零重叠、容量上限与目标哈希校验）。
- [x] 建立 `WLCP` v2 卡补丁打包/解包与 Thumb-2 加载器核心原语（Unicorn 指令级仿真验证通过）。
- [x] 使用用户自备 `inputs/Z_fc_0181.bin` 运行 `zfc-prism recon`：
  - 验证 Z fc C 1.81 `SCATTER` 表、已知功能锚点与字符串；
  - **重点确认**：Z fc 主板是否搭载六轴 `ICM-42605`（I2C `0x68`/`0x69`）或仅三轴加速度计；
  - 定位 `card-loader` 所需原厂符号（FS 读写、内存池、SMP IPI、IMU 钩子与固件版本页布局）。
- [ ] 完成 NOR 引导区（`0x10000000..0x1001FFFF`）只读转储通道规划并确认 Z fc `SAPP*.BIN` 触发位与 Model ID（见 [SAPP-RECOVERY-PLAN.md](SAPP-RECOVERY-PLAN.md)）。

## Phase 1：本地无真机三层验证闭环

1. **构建期静态门禁（Dry-Run）**：输入指纹 + `expected` 逐字节校验 + Capstone 反汇编完整覆盖校验 + `jump()` 目标 Thumb 位检查 + CRC-16 归零。
2. **Unicorn 指令级仿真**：在宿主机映射真实 `eg` 代码段与 `scatter` 数据段，隔离执行所有注入函数与加载器逻辑，验证栈平衡与 `R4-R11` 守恒。
3. **QEMU 辅助界面回归（`zfc-qemu`）**：基于 `WonderLantern/z30-qemu` / `z5-qemu` 在 WSL Ubuntu 中搭建 Z fc C 1.81 双核机器模型，将**简/繁/英三语下打开「设定菜单 → 固件版本」页面**设为每次发版前的强制自动化测试（见 [QEMU-PORTING-PLAN.md](QEMU-PORTING-PLAN.md)）。

## Phase 2：升级加载架构（一次性常驻 Loader + `ZFC/WL.PAT`）

- 借鉴 `wonder-lantern-z30` 第 2 版 `card-loader`：
  - 板载 `EG198581.BIN` 仅刷入**一次**轻量常驻镜像（原厂 + Noto Sans CJK 常用字补字 + `WLCP` 加载器 + 固件版本页标识）；
  - 所有扩展功能（`photo-lut`、码率/时长、HUD、IMU 等）编译成 SD 卡上的 `ZFC/WL.PAT`，开机通过 DRAM 别名动态注入并同步缓存；
  - 加载前全量校验 CRC32、`resident_id` 与运行时原字节，任一项不符立即放弃加载并保持原厂；**拔卡重启即恢复原厂状态**。

## Phase 3：核心需求分阶段落地

1. **色彩直出（松下 / 索尼风格 3D LUT）**：
   - 短期零改固件探索：主机端 `.cube → .NP3` 近似拟合脚本放入 `NIKON\CUSTOMPC\`；
   - 完整方案移植 `photo-lut`：重定位 Z fc C 1.81 JPEG 编码前钩子（套用 64 MiB `.YF4` 3D LUT）与取景前端 ISP 注入点（叠加 `MP01` 62 参数 MIPU 60fps 硬件近似预览）。
2. **硬件能力与取景 HUD 解锁**：
   - 移植 `bitrate-slowmo-uncap`（含 4K 200/168 Mbps 与 125 min 上限）、`liveview-dual`、`af-frame-colour`、`3d-tracking`、`focus-lock`、`m900`、`nef-menu`；
   - 若 Phase 0 证实具备 `ICM-42605`，移植 `imu-embedding`（Gyroflow 元数据轨道无损追加）与 `gyro-evr`。

2026-12-11 六轴读取模型已完成独立客体验证。静止及三个单轴运动段逐项匹配，同帧 LUT 核对与三语原厂显示复测通过。B 待核对录制时的传感器配置及帧时钟，C 待核对 JPEG 与取景缓冲区。当前已验证的图像为合成 RGB24 帧。[本轮六轴与像素报告](PHASE3-MEDIA.md#六轴-i²c-回放与原厂显示复测2026-12-11)
