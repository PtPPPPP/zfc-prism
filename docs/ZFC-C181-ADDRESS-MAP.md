# Nikon Z fc (C 1.81) 地址与符号台账

> 本表严格区分**已在本地官方 `Z_fc_0181.bin` 静态反汇编实证的地址**与**待进一步定位的符号**。

## 一、底包与容器指纹（已实证）

| 项 | 值 | 状态 |
|---|---|---|
| 官方升级容器 | `Z_fc_0181.bin` (`35,578,974` B, SHA-256 `e4cd838a215c113659416983b31dbdba8896591caacf7309170d4cc3c60bd1b6`) | 已实证 |
| 容器内模块 0 (`EX`) | `ex1985_014000.bi` (`524,290` B, CRC `0x7179`, 含 `PowMgCyc`/`PowMgFlg`/`PowSvFlg`) | 已实证 |
| 容器内模块 1 (`TPJ`) | `_tpj04_v10a5.bin` (`32,802` B, CRC `0x0592`) | 已实证 |
| 容器内模块 2 (`EG`) | `eg1985_018100.bi` (`35,021,690` B, SHA-256 `cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3`) | 已实证 |
| EG 虚拟加载基址 | `0x10020000` | 已实证 |
| `SCATTER` 描述表 (`0x10034000`) | `source=0x120893D4`, `destination=0xC1800000`, `length=0xF8E58`, `entry=0x1002006C` | 已实证 |
| 7 MiB NOR-in-DRAM 镜像表 (`0x10215624`) | `0xC1800000` / `0xCC400000`..`0xCCB00000`（证实可走 DRAM 别名打 `WLCP` 内存补丁，且 `VA 0x10000000..0x1001FFFF` 可只读转储引导区） | 已实证 |

## 二、IMU 与 `WLCP` 卡加载器钩子锚点（已实证）

| 符号 / 位置 | 虚拟地址 (VA) | 实证详情 |
|---|---|---|
| `IMU_HOOK_SITE` | `0x10219842` | 8 字节 `fff76bfc0128b5d1`（`bl #0x1021911c; cmp r0, #1; bne #0x102197b6`） |
| `ACCEL_READ` | `0x1021911C` | 分支 1: `I2C 0x68` / reg `0x1F` (`ICM-42605`)；分支 0: `I2C 0x1D` (`12-bit accel`) |
| `IMU_SUCCESS` / `IMU_FAILURE` | `0x1021984A` / `0x102197B6` | 成功路径 / 失败转停车路径 |
| `IMU_INIT` | `0x1021959C` | 初始化 `0x76` / `0x50` / `0x4E` 等 `ICM-42605` 寄存器 |
| `IMU_CHIP_SELECTOR` | `0x10219BC0..0x10219BD2` | 调 `0x101D2686(0x77)` + `0x101D286A` 写入 `[0xC1807DDC]`（`1=ICM-42605`、`0=0x1D accel`） |
| 方向获取函数 `orientation_getter` | `0x10218AD6` | 已反汇编验证 |
| 原厂 `memcpy` (**ARM 模式**) | `0x10198A48` | ARM 代码（`push {r4, lr}` + `ldm`），必须 `thumb=False` 调用 |

## 三、UI、PTP 与 `photo-lut` 相关已实证坐标

| 功能 / 符号 | 虚拟地址 (VA) | 实证详情 |
|---|---|---|
| 拍照斑马纹门控 A / B | `0x101765DA` / `0x10176706` | `bl #0x10163232; cbz r5, reject; cmp r4/r7, #3; bne reject` |
| 慢动作 3 → 25 min / 引擎门限 | `0x102A0470` (`180000` ms) / `0x1029E088` | 已实证 |
| 视频模式表 (30 × `0x1C`) / 索引器 | `0x10717144` / `0x103543DC` | 已解析 4K/1080p 码率表 |
| `Setup → Firmware version` 页面 (`0x0C94`) | `0x104E05F8` | 命中 `movw r1, #0xc94` 控件初始化序列 |
| PTP 服务模式分发表 | `0x116E2674` | `0x94FD` / `0x94FE` / `0x94FF` 调度表 |
| 前端 ISP 实时 LUT 寄存器写入点 | `0x1011D68C` (`0x20383900` gamma) / `0x1011DAD8` (`0x20385134` 257 点曲线) / `0x1011DF14` (`0x20381F90` 36 段色相) | 对应 `wl-z30` `MP01` 60fps 实时预览管线 |
| `PICCON` / `NP3` / `CUSTOMPC` | `0x10214028` / `0x10214024` / `0x1021403D` | 自定义优化校准解析路径 |
| `LVIIP` / `LVMIPU` / `IMPIIP` / `IMPMIPU` | `0x12174840` / `0x12174824` / `0x12173A78` / `0x12173BC8` | 取景与拍摄开发任务名表 |

## 四、待继续定址符号（Phase 0 ~ Phase 2 下一步）

| 类别 | 目标符号 |
|---|---|
| **`WLCP` 常驻加载器底座** | Page 0 未使用 `CELL` 地址、`SET_PATH`/`OPEN`/`READ`/`CLOSE`、`POOL_ALLOC`/`POOL_FREE`、跨核 `SMP IPI` (`IPI_LOCK`/`IPI_CALL`/`IPI_HANDLER`)、CJK 字库索引表 |
| **只读确认实机硬件** | 用 PTP 服务只读或 `WLCP` 只读诊断确认本机 `[0xC1807DDC]` 是否为 `1`（确认是否含 `ICM-42605` 六轴陀螺仪）及转储 NOR `0x10000000..0x1001FFFF` (`SAPP*.BIN` 触发位) |
| **`photo-lut` 拍照链** | JPEG 编码前 YCbCr 缓冲钩子与 `IMPIIP`/`IMPMIPU` 回调挂载点 |
