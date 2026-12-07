# Nikon Z fc (C 1.81) 地址与符号台账

> 本表严格区分**已在本地官方 `Z_fc_0181.bin` 静态反汇编实证的地址**与**待在 `zfc-qemu` 运行期复核的项**。

## 一、底包与容器指纹（已实证）

| 项 | 值 | 状态 |
|---|---|---|
| 官方升级容器 | `Z_fc_0181.bin` (`35,578,974` B, SHA-256 `e4cd838a215c113659416983b31dbdba8896591caacf7309170d4cc3c60bd1b6`) | 已实证 |
| 容器内模块 0 (`EX`) | `ex1985_014000.bi` (`524,290` B, CRC `0x7179`, 含 `PowMgCyc`/`PowMgFlg`/`PowSvFlg`) | 已实证 |
| 容器内模块 1 (`TPJ`) | `_tpj04_v10a5.bin` (`32,802` B, CRC `0x0592`) | 已实证 |
| 容器内模块 2 (`EG`) | `eg1985_018100.bi` (`35,021,690` B, SHA-256 `cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3`) | 已实证 |
| EG 虚拟加载基址 | `0x10020000` | 已实证 |
| `SCATTER` 描述表 (`0x10034000`) | `source=0x120893D4`, `destination=0xC1800000`, `length=0xF8E58`, `entry=0x1002006C` | 已实证 |
| 7 MiB NOR-in-DRAM 镜像表 (`0x10215624`) | `0xC1800000` / `0xCC400000`..`0xCCB00000`（支持 DRAM 别名写入与 `VA 0x10000000..0x1001FFFF` 只读引导区转储） | 已实证 |

## 二、WLCP v2 常驻卡加载器全量原生符号（34 项已实证）

### 2.1 IMU 钩子与内存/池原语
| 符号 | 地址 (VA) | 模式 / 实证详情 |
|---|---|---|
| `IMU_HOOK_SITE` | `0x10219842` | Thumb, 8 字节 `fff76bfc0128b5d1` (`bl #0x1021911c; cmp r0, #1; bne #0x102197b6`) |
| `ACCEL_READ` | `0x1021911C` | Thumb, 双源驱动 (`1=ICM-42605 @ 0x68`, `0=12-bit accel @ 0x1D`) |
| `IMU_SUCCESS` / `IMU_FAILURE` | `0x1021984A` / `0x102197B6` | Thumb |
| `IMU_INIT` / `IMU_CHIP_SELECTOR` | `0x1021959C` / `0x10219BC0..0x10219BD2` | 读逻辑 `GPIO 0x77` 写入 `[0xC1807DDC]` |
| `MEMSET_ZERO` | `0x1019890C` | Thumb, 2 参数 `(dst, len)` 清零 |
| `MEMCPY_ARM` (`0x101989BC`) | `0x101989BC`（快路径 `0x10198A48`） | **ARM 模式**，必须 `thumb=False` 调用 |
| `POOL_ALLOC` / `POOL_FREE` | `0x1020DA74` / `0x1020DA86` | Thumb, 堆表 `0xC1F8AE18` → ARM `0x10036150` |

### 2.2 SD 卡文件 I/O 原语
| 符号 | 地址 (VA) | 实证详情 |
|---|---|---|
| `FS_SUCCESS` | `0x04370080` | 成功状态常量（`0x1033729C` 为 `0x04370089 - 9`） |
| `FS_SET_PATH` | `0x103370AE` | `01607047` (`str r1, [r0]; bx lr`) |
| `FS_OPEN` / `FS_CLOSE` / `FS_READ` | `0x103370B2` / `0x1033713E` / `0x10337224` | Thumb, 4 参数（另 `0x10337232` 为 `FD_READ` 封装） |
| `FD_CLOSE` / `FD_WRITE` | `0x102C63FE` / `0x102C647A` | Thumb, 底层文件描述符 op 6 / op 9 |

### 2.3 跨核 SMP IPI 原语（ARM 模式）
| 符号 | 地址 (VA) | 实证详情 |
|---|---|---|
| `SMP_REGISTRY` | `0xC2A2EC10` | `[0x10051BA8]` 指向的 SMP 控制块 |
| `IPI_SLOT` / `IPI_HANDLER` | `0xC2A126D8` / `0x100527A8` | 表基址 `0xC2A126D4 + SGI1*4` |
| `IPI_LOCK` / `IPI_UNLOCK` | `0x10051978` / `0x100519A0` | ARM 自旋锁（`0x10052BAC` / `0x10052BE0`） |
| `IPI_CALL` / `IPI_WAIT_DONE` | `0x100519B0` / `0x10051A54` | ARM 跨核 GIC SGI (`[0xC18EBB3C]+0xF00`) |
| `CPU_COUNT`（候选） | `0xC18EBB38` | 待在 `zfc-qemu` 核实运行期稳定为 `2` |

### 2.4 Page-0 状态槽与固件版本页横幅 (`firmware_banner`)
| 符号 | 地址 (VA) | 实证详情 |
|---|---|---|
| `PAGE0_RECORD` / `CELL` | `0xC18365F8` / `0xC1836604` | `SCATTER` 中 44 字节全零（`0x1046BECC` 引用，Page 394 `0xC183A9B0` 首字 `0x018A0002`） |
| `FW_PAGE_BUILDER` | `0x104D030C` | 固件版本页构造器 |
| `FW_BANNER_SITE` | `0x104D047E` | `062c4ddbed4e4ff00005` (`cmp r4,#6; blt #0x104d051e; ldr r6,[pc,#0x3b4]; mov.w r5,#0`) |
| `FW_BANNER_SMALL` / `LARGE` / `TABLE` | `0x104D051E` / `0x104D0488` / `0x10756D78` | 与 Z30 `firmware_banner` 完全同构 |
| `WIDGET` / `SET_TEXT` / `BIND` / `ALIGN` / `SHOW` | `0x1044C1D4` / `0x1044CEC2` / `0x1044C68A` / `0x1044C6A6` / `0x1044C674` | 已反汇编核对调用签名 |

## 三、UI、PTP 与 `photo-lut` 相关已实证坐标

| 功能 / 符号 | 虚拟地址 (VA) | 实证详情 |
|---|---|---|
| 拍照斑马纹门控 A / B | `0x101765DA` / `0x10176706` | `bl #0x10163232; cbz r5, reject; cmp r4/r7, #3; bne reject` |
| 慢动作 3 → 25 min / 引擎门限 | `0x102A0470` (`180000` ms) / `0x1029E088` | 已实证 |
| 视频模式表 (30 × `0x1C`) / 索引器 | `0x10717144` / `0x103543DC` | 已解析 4K/1080p 码率表 |
| PTP 服务模式分发表 | `0x116E2674` | `0x94FD` / `0x94FE` / `0x94FF` 调度表 |
| 前端 ISP 实时 LUT 寄存器写入点 | `0x1011D68C` (`0x20383900` gamma) / `0x1011DAD8` (`0x20385134` 257 点曲线) / `0x1011DF14` (`0x20381F90` 36 段色相) | 对应 `wl-z30` `MP01` 60fps 实时预览管线 |
| `PICCON` / `NP3` / `CUSTOMPC` | `0x10214028` / `0x10214024` / `0x1021403D` | 自定义优化校准解析路径 |

## 四、待在 `zfc-qemu` / 原生 Ubuntu 完成的项目

1. **运行期核实 3 项动态 RAM 状态**：`CPU_COUNT` (`0xC18EBB38 == 2`？)、`CELL` (`0xC1836604`) 运行期是否保持清零、以及定位冷启动加速器 `UI_SERVICE_PHASE`（定位前可默认使用 `START = 60` ticks 约 3 秒安全延时）。
2. **只读确认实机硬件与 SAPP 救砖**：构建只读 `nor_dump` 卡模块转储 `0x10000000..0x1001FFFF`（确认 Z fc `SAPP*.BIN` 触发 GPIO 与 Model ID）并读出 `[0xC1807DDC]`（确认本机是否搭载 `ICM-42605` 六轴陀螺仪）。
3. **重定位 `photo-lut` 拍照链**：定位 JPEG 编码前 YCbCr 缓冲钩子与 `IMPIIP`/`IMPMIPU` 回调挂载点。
