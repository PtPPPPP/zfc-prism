# `zfc-prism` 开发交接文档（面向原生 Ubuntu 接续开发）

## 当前接续点（2026-12-11 22:33 CST）

按机主要求转入照片 LUT（M2）。录像 M1.1 保留未验项。机主目前无需重录或换卡。

- **录像输入与回放**。Z fc C 1.81 原片 ZFC_7900.MP4 为 336 帧，时长 11.2112 秒。原厂封装器单包提交和每 8 包批量提交均记录 336 次样本表更新；容量拒绝时零次。[逐样本记录](outputs/phase3/movie-observer/87710b19dd0c10fa6773a4803788e584ca1cced3184d449bdbf6b207e7a25a72/sample-replay.json)
- **录像离线验证边界**。QEMU 台架延迟一个样本后，第 169、170 帧分别记录零次、两次。完整原厂系统挂载虚拟卡，两次服务命令间隔 12.053301 客体秒，样本提交为零，卡内容前后相同。尚缺从 REC 到关闭文件的独立事件记录。命令及输入说明见[录像验证](docs/PHASE3-MEDIA.md#336-帧原片的样本回调验证2026-12-11-2208-cst)，本地保留了[窗口报告](../zfc-qemu/.local/movie-callbacks-t4s8oev5/summary.json)和[整机报告](../zfc-qemu/.local/movie-service-7bsxu6xa/summary.json)。
- **照片 LUT**。16,248 B 实验模块在虚拟卡中读取 17³ 色表。QEMU 用原厂参数函数配置 8×4 合成双平面，显式调用模块后恒等表改变 0 字节，非线性表改变 64 个分量字节，最大误差 1。模块没有注册到快门或 JPEG 回调。完整原厂系统在 JPEG 设备的第一笔配置写入即报告未建模，无法取得编码结果。M2.1/.2/.3 仍开放，默认卡目录仍是既有陀螺仪模块。[复跑与阻塞证据](docs/PHASE3-MEDIA.md#照片-lut-虚拟卡与-jpeg-设备边界) · [同版卡包的定向测试](outputs/phase3/photo-lut/integration-check.xml)

> **目标机型**：Nikon Z fc（固件 **C 1.81** / EXPEED 6）  
> **最终产品目标**：① 松下/索尼风格机内 3D LUT 直出与 MIPU 实时预览（`photo-lut` / `.YF4`）；② 解锁机身硬件能力（4K/1080p 码率、录制时长、对焦与取景 HUD，及在确认硬件支持前提下的 Gyroflow IMU 嵌入）；③ 全流程基于 **`WLCP` v2 常驻 Loader + SD 卡动态加载（拔卡回退原厂）** 与 **无真机三层验证闭环**。

---

## 一、当前已完成状态（Windows Phase 0 里程碑）

截至本交接点，已全部完成并验证通过以下底座工作：

1. **全源码、零黑盒工程骨架**：
   - 纯 Python 标准库 Nikon legacy 容器解码/编码器（`src/zfc_prism/container.py`，零 `numpy` 依赖），内置从官方 `Z_fc_0181.bin` 提取的纯整数 511 点零样本掩码 `src/zfc_prism/platform/zfc_181_zero_samples.json`（不附带任何尼康固件字节或第三方表）。
   - Keystone 汇编 + Capstone 全字节反汇编门禁（`src/zfc_prism/assembly.py`），强制区分 `thumb=True/False` 并拦截超距 `cbz`/`cbnz` 静默回绕。
   - `Plan` / `apply_patch` 补丁构建器（`patch.py` / `plan.py`）+ `WLCP` v2 SD 卡补丁容器打包/解包与双基址 `ABS32`/`MOVT` 重定位引擎（`wlcp.py`）。
   - Unicorn ARM Thumb-2 指令级仿真验证器（`verify/unicorn_emu.py`）与静态门禁（`verify/static_gate.py`）。
2. **Z fc C 1.81 全量原生符号静默侦察完成**：
   - 已在官方 `Z_fc_0181.bin` 上实证 **34 项 `WLCP` v2 常驻卡加载器与固件版本页横幅所需原生符号**，全部固化在 `src/zfc_prism/loader/card_loader.py`、`src/zfc_prism/recon/probe_eg.py` 与 `docs/ZFC-C181-ADDRESS-MAP.md`，并纳入 `tests/test_recon_zfc.py` 自动化回归断言。
   - 完整地址列表见 [docs/ZFC-C181-ADDRESS-MAP.md](docs/ZFC-C181-ADDRESS-MAP.md)。
3. **关键硬件实证结论**：
   - **Z fc 存在双源 IMU 批次切换**：`0x10219BC0..0x10219BD2` 在开机时读取逻辑 `GPIO 0x77` 写入 `[0xC1807DDC]`——`1` 对应 **TDK `ICM-42605` 六轴 IMU**（I2C `0x68`，可解锁 `imu-embedding` 与 `gyro-evr`）；`0` 对应 `0x1D` 12-bit 三轴加速度计（无陀螺仪）。**必须先用只读诊断读取实机 `[0xC1807DDC]` 才能决定能否上 Gyroflow。**
   - **7 MiB NOR-in-DRAM 镜像已确认**：`0x10215624` 证实 `0xCC400000..0xCCB00000` 与 Z30 同构，因此 `WLCP` 动态内存打补丁与只读转储 NOR 引导区（`VA 0x10000000..0x1001FFFF`）在 Z fc 上物理可行。

---

## 二、原生 Ubuntu 接续环境准备

在原生 Ubuntu 中克隆本仓库后，按以下步骤恢复本地工作环境（注意官方固件 `Z_fc_0181.bin` 因版权原因不入库，需从本机 Windows 分区或原目录复制过来）：

```bash
git clone https://github.com/PtPPPPP/zfc-prism.git
cd zfc-prism

# 1. 安装基础编译与交叉编译工具链
sudo apt-get update
sudo apt-get install -y python3-venv gcc-arm-none-eabi build-essential ninja-build pkg-config \
  libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev

# 2. 创建 Python 3.12 (或 3.10+) 虚拟环境并安装工具链依赖
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 3. 放入你自己持有的官方 Z fc C 1.81 固件（SHA-256 e4cd838a...）
cp /path/to/Z_fc_0181.bin inputs/Z_fc_0181.bin

# 4. 验证环境与全套离线+真底包回归（预期全部 PASSED）
python -m zfc_prism verify-env
python -m zfc_prism recon --firmware inputs/Z_fc_0181.bin --out outputs/recon.json
pytest -v
```

---

## 三、严格顺序的下一步任务清单

> **安全铁律**：`ZfcLoaderConfig.qemu_verified` 当前为 `False`。在完成第 1 步和第 2 步的 QEMU 回归前，**禁止解除 `require_flash_ready()` 门禁或向实体相机刷入自制常驻 EG**。

### 第 1 步：移植 `z30-qemu` → `zfc-qemu`（建立第 3 层验证门禁）
1. 在 Ubuntu 同级目录克隆 `https://github.com/WonderLantern/z30-qemu`（或 `z5-qemu`）。
2. 参考 [docs/QEMU-PORTING-PLAN.md](docs/QEMU-PORTING-PLAN.md)，把 `z30-qemu` 的指纹、入口与 `SCATTER` 配置切换为 Z fc C 1.81（`BASE = 0x10020000`, `STOCK_EG_SHA256 = cd47efc1...`, `SCATTER = 0x120893D4 -> 0xC1800000`, `len=0xF8E58`）。
3. 在 `zfc-qemu` 中跑通原厂菜单渲染后，**重点核实 3 个运行期 RAM 地址**：
   - `CPU_COUNT`（验证 `0xC18EBB38` 运行后是否为 `2`，若不是则检查 `SMP_REGISTRY` 邻域）；
   - `CELL`（验证 `0xC1836604` 在原厂正常运行菜单和拍照/录像时是否始终保持为 `0`）；
   - `UI_SERVICE_PHASE`（定位 UI 服务就绪标志，用于在 `card-loader` 中取代固定 `3s` 启动等待）。
4. 编写 `verify_firmware_update_qemu.py`：在 **简体中文 / 繁体中文 / 英文** 下验证「设定菜单 → 固件版本」页面可正常进入且布局无重叠。

### 第 2 步：补齐 `card_loader.py` 完整加载流与 `firmware_banner` 模块
1. 参照已阅读对齐的 `wonder-lantern-z30/src/z30_extensions/features/card/loader.py`（行 161-390）与 `firmware_banner.py`，在 `src/zfc_prism/loader/` 中用纯 Keystone Thumb-2 源码补全：
   - `check_init` / `call_init` / `validate` / `sync` / `peer_park` / `apply_edits` / `write_log` / `load` / `stub`；
   - `firmware_banner.py`（已在 `FirmwareBannerConfig` 锁定全部 10 个 C 1.81 地址）；
   - Noto Sans CJK 常用字补字模块（需先在 C 1.81 上定位 `font[0]`/`font[2]` 字体索引表与表尾空间）。
2. 先用 `UnicornHarness` 对 `validate`、`apply_edits`（模拟 `SMP_REGISTRY`、`CPU_COUNT=2`、`IPI_SLOT`）与完整 `load` 状态机做全分支单元测试；
3. 再将构建出的常驻 `EG198581.BIN` 与合成 `ZFC/WL.PATCH` 放进 `zfc-qemu` 跑通冷启动加载（验证 `WL.LOG` 输出 `S=01`）与多语言「固件版本」页回归，确认通过后才可将 `qemu_verified` 置 `True`。

### 第 3 步：只读硬件确诊与 SAPP 救砖安全网（零写入 NOR）
1. 基于 `WLCP` 构建只读诊断卡包（参照 `wonder-lantern-z30/docs/nor-dump.md` 与 `docs/SAPP-RECOVERY-PLAN.md`）：
   - 通过扩展菜单或 PTP 只读窗口（`0x116E2674` 已定位 `0x94FD..0x94FF` 分发表）读出 **`[0xC1807DDC]`**，确认你的机身是否为 **`ICM-42605` 六轴版本**；
   - 转储 **`VA 0x10000000..0x1001FFFF`（128 KiB NOR 引导区）**，在离线逆向中确认 Z fc 的 `SAPP*.BIN` 触发 GPIO 与 16 字节尾部校验（Device ID / Model ID），配合 `ex1985_014000.bi` 确认物理组合键，补齐不拆机救砖安全网。

### 第 4 步：落地核心需求（`photo-lut` + 硬件能力解锁）
1. **机内 3D LUT（松下 / 索尼风格直出）**：
   - 前端 ISP 60fps 硬件近似预览（`MP01`）：已定位 `0x1011D68C` (`0x20383900` gamma)、`0x1011DAD8` (`0x20385134` 257 点曲线)、`0x1011DF14` (`0x20381F90` 36 段色相)，继续往回追 `LVIIP` 参数构建函数即可挂载 62 参数实时预览；
   - 成片精确直出：在 `IMPIIP` / `IMPMIPU` 定位 JPEG 编码前 YCbCr 缓冲钩子，读取 SD 卡 64 MiB `.YF4` 文件并套用。
2. **硬件能力与 HUD 解锁**（全部打包为 `ZFC/WL.PATCH` 热插拔模块）：
   - `bitrate-slowmo-uncap`（利用已验证模式表 `0x10717144`、`0x103543DC` 与 `0x102A0470` 新增 4K `200/168 Mbps` 与 125 min）；
   - `liveview-dual`、`af-frame-colour`、`3d-tracking`、`focus-lock`、`m900`、`nef-menu`；
   - 若第 3 步证实 `[0xC1807DDC] == 1`，再移植 `imu-embedding`（Gyroflow 轨道无损追加到 `.MOV` 尾部）或 `gyro-evr`。

---

## 四、Git 提交与版权红线

- **绝对禁止提交到 GitHub**：`inputs/*.bin` / `*.BIN` / `*.bi`、任何提取出的固件片段/字库原始表、或未经验证的可刷镜像。
- 本仓库所有自研代码仅使用纯源码 + 纯整数偏移指纹，遵循仓库 `LICENSE`（MIT）与各模块注释标明的开源声明。

---

## 五、Ubuntu 接续进度快照（当前交接点）

1. **第 1 步（`zfc-qemu` 移植 + 运行时地址核验 + 三语言原版 `C 1.81` 回归）— 已完成并通过**：
   - `zfc-qemu` 仓库位于 `/home/ptp/Projects/ZFC/zfc-qemu`（QEMU 10.2.4 已编译至 `.build/build/qemu-system-arm`；调用 `tools/build.py` 时需把 `/home/ptp/Projects/ZFC/zfc-prism-main/.venv/bin` 加入 `PATH` 以提供 `ninja`）。原版 EG 已提取至 `.local/firmware/eg1985_018100.bi`（`35021690` 字节，SHA-256 `cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3`）。
   - 已解决 Z fc 启动拨盘阻塞 `0x2c`：进入菜单前先调用原生 `0x103573A2()` 再调用 `0x102328B6(0xC1832320, 1)`，已写入 `zfc-qemu/tools/display_session.py` 与 `tools/gui.py`。
   - 实测核定的运行时 RAM 地址与交互常量：
     - `CPU_COUNT = 0xC18EBAFC`（开机实测为 `2`，`TKerPrNum @ 0x10037D90`；旧候选 `0xC18EBB38` 实为 `GICC_BASE = 0x2C002000`，已同步修正 `src/zfc_prism/loader/card_loader.py`、`src/zfc_prism/recon/probe_eg.py` 与 `docs/ZFC-C181-ADDRESS-MAP.md`）。
     - `SMP_REGISTRY = 0xC2A2EC10`（`+0x00=1`、`+0x04=1`、`ipi_slot=0xC2A126D8`、`+0x14=0x3`）。
     - `PAGE0_RECORD = 0xC18365F8` / `CELL = 0xC1836604`（开机、菜单及固件版本页全程为 `0`）。
     - 语言属性 `0x1400`（`0x1044ACB0()` 同步）：`en=4`、`zh_hans=26`、`zh_hant=27`；按键事件（`0x103C6360`）：`up=0x253`、`down=0x254`、`left=0x255`、`right/enter=0x256`；从初始 `MY MENU` 到「设定 → 固件版本」按键序列为 `[0x255, 0x253, 0x253, 0x256, 0x253, 0x256]`。
   - `/home/ptp/Projects/ZFC/zfc-qemu/tests/verify_firmware_update_qemu.py` 与 `tests/verify.py` 均已通过，三语言原版 `C 1.81` 截图已目视核验（位于 `.local/verify-firmware-update/`）。

2. **第 2 步（`WLCP` v2 卡加载器 + `firmware_banner` 三层离线验证）— 已全部通过（三层闭环 100% 完成）**：
   - `src/zfc_prism/loader/card_loader.py` 与 `src/zfc_prism/loader/firmware_banner.py` 已补全纯 Keystone Thumb-2/ARM 源码（含 `INITTASK_SLEEP_SITE = 0x100531BC` 1 Hz 主循环入口、`SD_MOUNT_FLAG = 0xC180FFE4`、`ipi_call(peer_park, peer_flag, 0, 0)` + `ipi_wait_done`、`SET_TEXT` ASCII 横幅 `WL PRISM`）；**`ZfcLoaderConfig.qemu_verified` 已经用户确认置为 `True`**。
   - **重要实证修正（2 项真实硬件/仿真陷阱）**：
     1. **EXPEED 6 原生 FAT32 严格 8.3 文件名约束**：实机 QEMU 探测证实 `0x102c63d4`（`fs_open`）不支持 LFN 长文件名（打开 `A:\ZFC\WL.PATCH` 会返回 `0x80001001`、`fs_open` 报 `0x04370089`），因此已将 `PATCH_PATH` 统一改为严格 8.3 格式 **`A:\ZFC\WL.PAT`**；
     2. **QEMU 10.2.4 `ACMD22` 大端序修复**：`hw/sd/sd.c` 原版 `sd_acmd_SEND_NUM_WR_BLOCKS` 以主机小端返回 `&sd->blk_written`（`01 00 00 00`），导致尼康写校验重试 3 次后返回 `0xfffffccd`；已在 `zfc-qemu/qemu/prepare_source.py` 中用 `stl_be_p` 修复为标准 SD 大端序并重建通过 `tests/verify.py`。
   - **三层验证结果**：
     - Layer 1（Capstone 静态门禁）+ Layer 2（Unicorn 单元测试）：`cd /home/ptp/Projects/ZFC/zfc-prism-main && .venv/bin/pytest -v` → **`21 passed`**；
     - Layer 3（`zfc-qemu` 实机 `WLCP` 冷启动全自动加载 + `WL.LOG` + 三语种横幅）：`cd /home/ptp/Projects/ZFC/zfc-qemu && /home/ptp/Projects/ZFC/zfc-prism-main/.venv/bin/python tests/verify_wlcp_qemu.py` → **`exit 0`（`"passed": true`）**，英文/简中/繁中三语均实证 `wait_for_autonomous_load` 无手动干预自动完成、`CELL == 1`、`alloc_base == 0xc2ba0000`、`ZFC/WL.LOG == b"S=01\r\n"`、`unmodeled == 0`、`copy_reject == 0`，三张实机渲染截图（`en/zh_hans/zh_hant-wlcp-fw-version.png`）均目视确认 `[C] 1.81` 与 `[WL] PRISM` 对齐清晰、无重叠。

3. **第 3 步（只读 NOR 引导区转储 + `[0xC1807DDC]` IMU 批次诊断）— 离线构建与三层验证已完成，待真机采集 `NORBOOT.BIN` / `DIAG.TXT`**：
   - 新增只读卡模块 `src/zfc_prism/loader/nor_diag.py`（硬编码只读范围 `0x10000000..0x1001FFFF` 128 KiB，零 NOR 擦写操作）、容器重打包助手 `rebuild_container_with_eg`（`src/zfc_prism/container.py`）与 CLI 命令 `build-resident` / `build-diag-card` / `analyze-nor`（`src/zfc_prism/cli.py`）。
   - **真机实测定位并修复的 2 项关键根因**：
     1. 原先挂在 IMU 轮询点 `0x10219840` 且无 SD 挂载门控，真机 `ZFC/` 未写入 `WL.LOG`；已改挂到全机型无条件运行的 **`InitTask` 1 Hz 主循环 `0x100531BC`**，并绑定 **`SD_MOUNT_FLAG = 0xC180FFE4` != 0**（实机 QEMU 核实未挂载为 `0`、挂载 FAT32 为 `3`），且严格保持 8 字节栈对齐；
     2. `fd_write`（`0x102C647A`）会以 `0x80005013` 拒绝非 DRAM 源地址 `0x10000000`，且 `pool_alloc`（`0x1020DA74`）需传双参 `(size, pool_id=0)`；现已通过 `pool_alloc(0x1000, 0)` 分配 4 KiB DRAM 中转缓冲逐块 `memcpy_arm` 后写入 `A:\ZFC\NORBOOT.BIN` 并 `pool_free` 释放。
   - **三层验证结果**：
     - Layer 1 + Layer 2：`pytest -v` → **`21 passed`**（含 `test_unicorn_inittask_stub_waits_for_sd_mount_then_loads`、`test_unicorn_nor_diag_module_dumps_boot_and_imu` 与 `test_rebuild_container_roundtrip_and_cli_builds`）；
     - Layer 3：`zfc-qemu/tests/verify_nor_diag_qemu.py` → **`exit 0`（`"passed": true`）**，实测未插/未挂载前 `ticks == 0` 静默等待，挂载后自动触发生成 `131072` 字节 `ZFC/NORBOOT.BIN`、`ZFC/DIAG.TXT`（`IMU=00`, `IMU_WORD=00770000`, `CPU=00000002`, `DUMP=00020000`）、`ZFC/WL.LOG`（`S=01`），零 `Z30_LAB_UNMODELED`/`Z30_COPY_REJECT`，且截图 `.local/verify-nor-diag/fw-version-diag.png` 已目视确认显示 `[C] 1.81` + `[WL] DIAG`。
   - **已就绪的本地产物**（`outputs/` 已在 `.gitignore` 中忽略，禁止入库）：
     - 常驻 Loader 容器：`outputs/resident/Z_fc_0181.bin`（`35,582,402` B，SHA-256 `e7e9bdb83907aafe033d1e2d21bb832d642a788697e340ae2733c87e732affde`）；
     - 只读诊断卡补丁：`outputs/card/ZFC/WL.PAT`（`1,004` B，SHA-256 `945d4accbd7c0c95626fb25a7613713e5aaf2cb24f7120198f32defeac6332c4`）。
   - 拿到实体相机转储的 `NORBOOT.BIN` 与 `DIAG.TXT` 后，执行 `.venv/bin/python -m zfc_prism analyze-nor --nor NORBOOT.BIN --diag DIAG.TXT` 即可核对转储与日志、列出静态标记并识别 IMU 配置，再进入第 4 步（`photo-lut` + 硬件能力解锁）。

4. **第 4 步（`photo-lut` + 硬件能力解锁）**：待拿到实体机 `NORBOOT.BIN` / `DIAG.TXT` 后接续开始。

---

## 2026-12-11 诊断回传核对

用户已确认 `outputs/diag/` 中的三个文件来自真机。原始转储长 131,072 字节，SHA-256 为 `4d560f9be5cd2ab4b9a2d2a61849fa18ac2a41edd6a7edc274177788e50d31d4`，CRC32 为 `F321EA12`。本地完整报告见 `outputs/diag/analysis.json`。

- **引导区**。转储非空白，日志的 `DUMP=00020000` 等于文件长度，`BL0` 和 `BL1` 都等于文件开头对应的小端字 `E59FF018`。向量表形态和明确的 `DSC BootLoader` 横幅支持认定为引导区镜像。报告检出一处 `SAPP` 标记，属于恢复相关静态证据。实际恢复入口、映像校验行为和成功恢复均未经真机验证。
- **IMU 批次**。`IMU=01` 与 `IMU_WORD=00770001` 的低字节相符。按 C 1.81 驱动的选择逻辑，这台机身使用 ICM-42605 六轴配置。该日志记录的是机型内的硬件变体，未记录芯片生产批号或器件身份寄存器读数。`CPU=00000002`，`WL.LOG` 记录 `S=01`。
- **陀螺仪数据**。在散列校验通过的 C 1.81 原厂 EG 中，`ACCEL_READ` 在选择值为 1 时向 I²C 设备 `0x68` 请求从寄存器 `0x1F` 开始的 6 字节，覆盖加速度 X/Y/Z。角速度 X/Y/Z 从 `0x25` 开始，超出这次读取。后续采集验收需要带时间戳的三轴角速度序列，含静止段及沿已知轴转动的片段，以核对时间间隔、轴向与符号。当前回传文件只提供配置和引导区快照。[TDK ICM-42605 寄存器表，第 13.1 节](https://invensense.tdk.com/wp-content/uploads/2022/09/DS-000292-ICM-42605-v1.7.pdf#page=57)

在本项目根目录执行以下命令即可复核，原始转储和日志仅保存在本地。

```sh
.venv/bin/python -m zfc_prism analyze-nor --nor outputs/diag/NORBOOT.BIN --diag outputs/diag/DIAG.TXT
.venv/bin/python -m pytest -q tests/test_diag_capture.py tests/test_recon_zfc.py
```

本次解析退出码为 0。上述回归使用本地 C 1.81 原厂固件，11 项全部通过，覆盖诊断文件一致性和原厂 IMU 读取范围。

原厂 QEMU 菜单回归已复测，英语、简体中文、繁体中文均显示 C 1.81，三份设备日志的未建模访问与复制拒绝计数均为 0。移植补丁与基线见 `integrations/zfc-qemu/README.md`。


## 2026-12-11 Phase 3 B/C 接续点

选定 Gyroflow 元数据嵌入与 3D LUT。只读解析、原厂固件核对和 ARM 核心测试 16 项通过，主机媒体格式测试 3 项通过。原厂冷启动三语页面已目视复核，各语言 `unmodeled=0`、`copy_reject=0`。专用卡模块尚未完成。本轮没有生成可供真机使用的新 `WL.PAT`。复跑命令、输出与下一步验收见 [B/C 实施记录](docs/PHASE3-MEDIA.md) 和 [恢复证据表](docs/SAPP-RECOVERY-PLAN.md)。

2026-12-11 已补齐可选 ICM-42605 I²C 模型。独立 ARM 客体读回四组角速度计数，并对同一帧实际执行恒等与测试 LUT，3,059/3,072 个像素改变，逐像素参考误差为零。详见 [客体回归与复跑命令](docs/PHASE3-MEDIA.md#icm-42605-客体读取与同帧双-lut2026-12-11)。B/C 专用卡包及其三层验收仍待完成。旧卡包指纹、验收所需观测及真机原始素材清单见 [卡包与采集交接](docs/PHASE3-MEDIA.md#卡包核对与真机素材交接2026-12-11)。

## 2026-12-11 · M0 只读核验与六轴仿真

真机恢复能力未验证。NOR 向量头的小端解析通过合成边界测试，EX 的三个电源管理标记已定位。文件名规则、恢复尾部和 GPIO 至按键的对应仍属“只读范围已达上限 / 待补充”。地址与适用边界见恢复规划和地址表。

ICM-42605 模型已用独立 ARM 客体完成六轴连续/分段读取、四条输入逐项核对和末条保持。原有三轴输入通过兼容性检查。64×48 合成帧的恒等 LUT 改变 0 个像素，测试 LUT 改变 3059 个，两组参考误差均为零。原厂显示三语各自 unmodeled=0、copy_reject=0。该客体走仿真总线，未经过 SD 卡或原厂录像链路。

复跑命令、媒体与采集清单见 [Phase 3 媒体记录](docs/PHASE3-MEDIA.md)。只读和媒体等测试共 37 项通过，另有 12 项 Loader 用例未运行。当前门禁和哈希见 [Progress Log](../GOAL.md#progress-log)。实机常驻 Loader 与 680 字节诊断卡仍为原指纹。

## 2026-12-11 · M1.3 gyro 卡模块（Phase 3B imu-embedding）

Phase 3B 的 `WLCP` v2 卡模块 `src/zfc_prism/loader/gyro_card.py`（`install_gyro_card`）与 CLI `build-gyro-card` 已完成并跑通 L1 静态门禁 + L2 Unicorn 验证。卡模块直接驱动 QEMU I²C 测试通道 `0x2C019000`（通道 1，配 `ZFC_ICM42605_BUS=1`，避开固件在通道 0 `0x2C018000` 的驱动布局差异）。

**已完成**：
- 卡模块流程：`configure(0x4F,0x27)` GYRO_CONFIG0 → `configure(0x50,0x47)` ACCEL_CONFIG0 → `configure(0x4E,0x0F)` PWR_MGMT0 → 8 次 `select_reg(0x1F)` + 读 12 字节（accel 0x1F..0x24 + gyro 0x25..0x2A，大端 int16）→ 写 16 字节记录（u32 LE 单调序号 + 12B 原始 IMU）到 `A:\ZFC\GYRO.BIN`（严格 8.3）。
- 寄存器协议完全复刻 `tests/qemu_media_guest.c`：CTRL@0/STATUS@4/ADDRESS@8/DATA@0xC/ISR@0x10/TRANSFER_SIZE@0x14；MASTER=2/READ=1/NACK=4/DONE=1/RX_VALID=0x20/FIFO_CLEAR=0x40。
- 真实产物与验证（详见 [Progress Log](../GOAL.md#progress-log) 21:14 条）：`WL.PAT` **784 B，SHA-256 `97edd79c9f74b572e6496af6701bee62bbed5fef7449b1288d698fed461d906e`**；L1 Capstone 672/672 字节全覆盖；L2 Unicorn 校验记录逐字节相符 + config 事务 + 栈平衡 + R4-R11 保存；全量 `pytest -v` **46 passed, 4 skipped**（无回归）。

**未完成 / 下一步（M1.3 后半 + M1.4 起）**：
1. 主机侧 `GYRO.BIN`（16B 记录）→ Gyroflow Protobuf JSONL 转换器（供 `tools/embed_gyro.py` 嵌入 MOV）。当前时间戳是单调采样序号而非微秒，需结合 M1.1 高分辨率时钟与真机帧率标定。
2. L3：新增 `zfc-qemu/tests/verify_gyro_qemu.py`（冷启动 WL.PAT、静止 + 旋转 I²C 采样、带时间戳三轴回读、`Z30_LAB_UNMODELED==0`、`Z30_COPY_REJECT==0`），参照 `tests/verify_wlcp_qemu.py` 并设 `ZFC_ICM42605_TRACE6`/`ZFC_ICM42605_BUS=1`。
3. 真机标定：轴向/符号/尺度（实机采集静止 + yaw/pitch/roll 序列），写入 `docs/PHASE3-MEDIA.md`。
4. M1.1 仍未勾选：录影起/停/帧节拍与高分辨率时钟只定位到中高置信度（`0x102873C0` 派发器、`0x102EC940` muxer、`0x10036090` SVC#6 睡眠），详见 `outputs/phase3/m11-hooks-report.md`。

**⚠️ 覆盖警示**：本次 `build-gyro-card` 覆盖了 `outputs/card/ZFC/WL.PAT` 原诊断卡（旧 1004 B，SHA-256 `945d4accbd7c0c95626fb25a7613713e5aaf2cb24f7120198f32defeac6332c4`）；如需只读诊断卡请重跑 `build-diag-card`。

### 2026-12-11 21:36 CST · M1.2 与 Phase 3B 启动采样

- 四项既有 QEMU 回归齐全，M1.2 已验收。归档常驻带遥测横幅，旧 784 B 卡的横幅编辑与它冲突。构建器现默认沿用常驻横幅。
- 序号版 512 B、计时版 528 B 已在模拟静止和轴转动输入下分别通过三语冷启动。计时版 SHA-256 为 ed8faf8b11cd80690239e1c18b981e7eb2cab9e4c90763ee18a625745edc6e1b。主机工具接受 GYRO.BIN / GYRO.TS6，已将实际模拟 SD 回读嵌入合成 MOV 并逐样本反解。
- 已确认原厂 64 位计数器读取函数。录像帧事件的调用频率、实际 I²C 通道/配置和录像关闭边界仍待只读观测。M1.3/M1.4 的录像期验收继续开放。[格式、命令及标定步骤](docs/PHASE3-MEDIA.md)

### 2026-12-11 21:49 CST · 录像只读诊断

已有原片即可做视频 PTS 基线，主机检查器也可读取原厂 TRACE.BIN 布局和独立同步事件。原厂 QEMU 冷启动对照通过，原厂 trace 写出例程在 Unicorn 的合成环形输入上通过，定向 pytest 8 passed / 0 skipped。真机录像期间，能被动取得独立帧与 IMU 事件的采集端仍待确定；本轮无可上机诊断卡。[方案及操作](docs/PHASE3-MEDIA.md)

### 2026-12-11 22:08 CST · 原厂逐样本回调回放

C 1.81 的 0x10449D06 在单包和批量路径均对桌面原片的 336 个视频样本各命中一次；QEMU 逐帧窗口能检出保持总数的 169/170 帧错配。完整原厂系统在虚拟卡挂载后接受了服务命令 2、3，间隔 12.05 秒，未触发样本提交或生成文件。M1.1 仍缺真实录像开始、逐帧与关闭边界，当前没有通过部署门禁的录像采集卡。[复现方法](docs/PHASE3-MEDIA.md)
