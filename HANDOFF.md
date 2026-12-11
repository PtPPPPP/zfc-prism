# `zfc-prism` 开发交接文档（面向原生 Ubuntu 接续开发）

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


## 2026-12-11 诊断回传核对

工作区已出现 `outputs/diag/NORBOOT.BIN`、`DIAG.TXT` 和 `WL.LOG`。用 `analyze-nor` 复核的转储长 131,072 字节，非全零、非全 FF，SHA-256 为 `4d560f9be5cd2ab4b9a2d2a61849fa18ac2a41edd6a7edc274177788e50d31d4`。日志记录的写入长度和两个起始字与该转储一致。`IMU=01` 与 `IMU_WORD=00770001` 的低字节一致，`CPU=00000002`，`WL.LOG` 记录 `S=01`。这组数据与项目 QEMU 的空白 NOR、`IMU=00` 样例不同。采集设备及过程仍待确认。IMU 选择值对应项目中的六轴配置，实际陀螺仪采样仍待验证。

在本项目根目录执行以下命令即可复核，原始转储和日志仅保存在本地。

```sh
python -m zfc_prism analyze-nor --nor outputs/diag/NORBOOT.BIN --diag outputs/diag/DIAG.TXT
```

原厂 QEMU 菜单回归已复测，英语、简体中文、繁体中文均显示 C 1.81，三份设备日志的未建模访问与复制拒绝计数均为 0。移植补丁与基线见 `integrations/zfc-qemu/README.md`。
