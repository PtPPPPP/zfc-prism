# Phase 3 · Gyroflow 与 3D LUT

**2026-12-17 02:21 CST · `G1` 录像生命周期 `ICM-42605` 陀螺仪卡与 `build-gyro-rec` CLI**　新建 [gyro_rec.c](../src/media/gyro_rec.c) / [gyro_rec.py](../src/zfc_prism/loader/gyro_rec.py) / [build_gyro_rec.py](../tools/build_gyro_rec.py) 与 `zfc_prism build-gyro-rec`：挂载录像复位 (`0x102874D4`)、每帧样本 (`0x10449D06`)、MP4 头部收尾 (`0x102EC940`) 与版本页 (`0x104D030C`)；录像期仅写入私有 DRAM（20 B `GYRO.TS6`），零 SD I/O，进版本页导出 `A:\ZFC\GYRO.TS6`、`A:\ZFC\GYRO.INF` 与 `A:\ZFC\WL.LOG`。`G1.wlcp`（`86,092` B，SHA-256 `4e734236...`）已过 L1 静态、L2 [test_gyro_rec.py](../tests/test_gyro_rec.py)（5/5；联合 28 passed, 2 skipped）与 L3 [verify_gyro_rec_qemu.py](../tools/verify_gyro_rec_qemu.py)（`ER=0x47310000`/`0x4731100C`）。仅离线仿真验证。

**2026-12-17 · M1.1 静态 IMU 与录像生命周期坐标补全**　已在本地 `Z_fc_0181.bin` 反汇编实证：`ICM_WRITE_REG` (`0x10219212`)、`I2C_CHECK` (`0x101DCF30`)、`I2C_XFER` (`0x101DCFAC`)、`I2C_LL_XFER` (`0x1007F6F8`)、`CLOCK_US` (`0x101D6708`，`CNTPCT/48` 微秒) 及录像/封装三处安全挂钩窗口：`0x102874D4`（10 B，`MOVIE_REC_RESET_SITE`）、`0x10449D06`（12 B，`MP4_SAMPLE_ENTRY`）、`0x102EC940`（12 B，`MP4_HEADER_BUILDER+8`），并确认 `0x102874A0` 因 `0x102874A6` 为分支目标不可直接覆写。详见 [ZFC-C181-ADDRESS-MAP.md](ZFC-C181-ADDRESS-MAP.md#m11-静态反汇编补全2026-12-17)。

**2026-12-17 02:09 CST · 合一 `M9 + LV1` 统一卡与 `build-lut-card` CLI**　新建 [lut_combo.py](../src/zfc_prism/loader/lut_combo.py) / [build_lut_combo.py](../tools/build_lut_combo.py) 与 `zfc_prism build-lut-card`：合并 `M9 + LV1` 为单一 `COMBO.wlcp`（`1,204,228` B，SHA-256 `ca3da548...`），共享版本页导出 `M9.BIN`、`LVREF.BIN` 与 `WL.LOG`。联合 6 套 `pytest` 52/52 通过；[verify_lut_combo_qemu.py](../tools/verify_lut_combo_qemu.py) 两场景 QEMU 冷启动通过（`ER=0x434C1202`/`0x434C1102`，256/256 精确）。仅离线验证。

**2026-12-14 22:20 CST · Task B（LV1）实时取景 `LVIIP` LUT 重定向与 `LVREF` 参考导出离线通过**　新建 [lv_lut.c](../src/media/lv_lut.c) / [lv_lut.py](../src/zfc_prism/loader/lv_lut.py) / [build_lv_lut.py](../tools/build_lv_lut.py) / [fit_liveview_lut.py](../tools/fit_liveview_lut.py)：在 `0x100AA71A` 仅修改瞬态 `mipu_desc` 指针至 `A:\ZFC\LVLUT.BIN`（`5,120` B），同时保存原厂表至 `A:\ZFC\LVREF.BIN`（`4,096` B）。`LV1.wlcp`（`17,640` B，SHA-256 `cf326015...`）已过静态、Unicorn（[test_lv_lut.py](../tests/test_lv_lut.py) 4/4）与 QEMU 冷启动（[verify_lv_lut_qemu.py](../tools/verify_lv_lut_qemu.py) `ER=0x4C562000`/`0x4C561001`）。仅离线仿真验证；硬件寄存器位打包精度待真机抓回 `LVREF.BIN` 后标定。

**2026-12-14 22:14 CST · Task A（M9）多张连拍 + SD 动态 `LUT65.BIN` 离线通过**　新建 [m9.c](../src/media/m9.c) / [m9.py](../src/zfc_prism/loader/m9.py) / [build_m9.py](../tools/build_m9.py) / [read_m9.py](../tools/read_m9.py)：开机读取 `A:\ZFC\LUT65.BIN`（`1,099,012` B），支持不限张数 M 照处理、Pool 9 三槽位与 `event_bits & 1`，导出 4,096 B `M9.BIN`；`M9.wlcp`（`1,186,668` B，SHA-256 `53d0a104...`）已过静态、Unicorn（[test_m9.py](../tests/test_m9.py)）与 QEMU 冷启动（[verify_m9_qemu.py](../tools/verify_m9_qemu.py) `ER=0x4D392000` / `0x4D391002`，256/256 样本精确匹配）。冻结版 `M8 v2` 零改动；`M9` 尚未真机实拍。

**2026-12-14 21:50 CST · M8 v2 首次真机实拍通过（DSC_7947 / DSC_7948）**　64 GB 测试卡首轮实拍屏显 `WL B33 F4 S2 C01 ER 4D381008 P4 T2`，归档于 `outputs/phase4/camera-baseline/m8-v2-r1-20261214/`。`read_m8.py` 核验首张 M `DSC_7947.JPG` `0/11,136` 抽样错误（`jpeg_mae=0.296`、`mae_against_source=10.736`、`codec_valid=1/status=0/bytes=3,293,330`、Pool 8 `2->1->2`）；全帧 `2,643.8 ms`（余量 `836.1 ms`），696 条带四等分均衡但各段中位与峰值存在 2–4 ms 尖峰，定位慢段约为均匀分布的 RTOS 抢占所致。第 2 张 `DSC_7948.JPG` 干净透传（`codec_bytes=3,145,556`），并发期观测到 `event_bits=3` 与 Pool 8 `free=1/reclaim=2`。

**[2026-12-14 20:59 CST · M2.1/M2.2 离线推进](ZFC-C181-ADDRESS-MAP.md)**　补全 Liveview `LVIIP`/`LVMIPU` 参数构造链（`0x1009DFC4 -> 0x100AA6E8 -> 0x100AADD6 -> 0x100C9092 -> 0x1011D44C/0x1011D8FA/0x1011DE20`）的 Unicorn bank 0/1 测试（`tests/test_photo_isp.py`）；`tools/nv65_table.py --cube` 新增 Adobe `.cube` 直接编译 `NV65` 二进制 LUT 表（`tests/test_cube_nv65.py`）。未改动冻结的 `M8 v2`。

**[2026-12-12 20:14 CST · Phase 4 离线决策](PHASE4-SCALE-AND-SIMD-EVAL.md)**　不再追加 640 单拍或条带调参。7912 主图近似输入的 65³ / 33³ 覆盖 2,539 / 571 条节点行。M 保守留距申请在空闲模拟器通过，尚未验证实拍 M 或 L 主图发布。

**[2026-12-12 20:01 CST · DMA640 v3 实拍 DSC_7912](DMA640-V3-HARDWARE-7912.md)**　实拍 424/424 行，LDMIA 两行短测 32.03×，搬运 / LUT / Clean 为 9.572 / 49.797 / 0.156 ms。只有 640×424 符合青橙参考。未对 L 主图套用 LUT。
 
**2026-12-12 19:57 CST · DMA640 v3 已装测试卡**　已核验 5AD1-6B03 上的 WL.PAT，与审核版逐字节一致。未更改代码、地址或映射。待一张原始 JPG 与 D3 双日志。

**2026-12-12 19:38 CST**　[DMA640 v3 离线候选](PHASE3-DMA640-V3-PLAN.md)　单次 640×424 NV16，2 行四宽度对照，4 行条带和青橙 65³，6 ms 子预算、80 ms 全局回退，版本页导出 D3。旧片回放 542,720 B 与整帧及整数参考一致。真实读宽与发布待拍。

**[2026-12-12 19:24 CST · DMA640 v2 实机 DSC_7911](DMA640-V2-HARDWARE-7911.md)**　ER 64020001，640×424 彩条 8,480/8,480 位置无异常。三项探针完成，B 源比私有区慢 38.56 倍，优先验证对齐宽读取。以下为此前记录。

**[2026-12-12 19:19 CST · DMA640 v2 已获批装卡](../outputs/phase3/dma640-v2/deployment-20261212-191855/verified.json)**　仅 64 GB 5AD1-6B03，直接及只读重挂回读一致，已卸载。旧文件保留为 DMA640.V1 和 WL.D1。待新原片与双日志，回卡时用同目录 collect.py 归档，查 flags 和 completed。尚未验证实机彩条可见性。下文为历史记录。

**[2026-12-12 19:15 CST · DMA640 v2 待审核](PHASE3-DMA640-V2-PLAN.md)**　彩条加 13 组定位线，DM64 v2 128 B、WL.LOG 298 B。成功 ER 64020001，超时 ER 64020003。主机分批清零 8,480/8,480 处检出，实机可见性和时延待测。 以下为此前记录。

**[2026-12-12 19:02 CST · DMA640 首拍](DMA640-HARDWARE-7910.md)**　ER 64000003，128/424 行，累计 81,945 µs。验片支持原图回退。未执行最终 Clean，未发布目标，DMA 可见性未判定。以下为历史记录。

**[2026-12-12 18:58 CST · DMA640 已批准并装卡](../outputs/phase3/dma640/deployment-20261212-185703/verified.json)**　仅 64 GB 测试卡 5AD1-6B03。直接回读和只读重挂校验一致，已安全卸载。三次 v3 归档已核对。旧日志保留为 WL.V3 和 LBCPU.V3。待原片、屏显和新日志，使用 tools/collect_dma640.py 与装卡前 600 张清单对照。硬件 DMA 可见性待实拍。下文保留审核时记录。

**[2026-12-12 18:53 CST · v3 真机 3/3 已归档](CPU640-V3-HARDWARE.md)**　21/21 组完整，无超时，签名一致。照片切片 L 外推中位数 65³ 为 3.011 秒、33³ 为 3.760 秒，最慢分别 3.665 和 4.533 秒。DMA640 仍待机主审核，未写卡。下文为历史记录。

**[2026-12-12 18:51 CST · v3 真机 2/3](../outputs/phase3/camera-baseline/cpu640-v3-20261212-1851/result.json)**　ER 6B030000 P4 T2，双日志一致，7/7 完成且签名通过。65³ 照片切片仍为 2,797 µs，33³ 从 3,285 增至 4,211 µs（+28.2%）。待第 3 次冷启动，DMA640 未装卡。

**2026-12-12 18:48 CST · [DMA640 离线审核](PHASE3-DMA640-PLAN.md)**　仅首次几何匹配且命中 JP4 已知地址的 640×424 任务可发布。尾部目标保留至关机，空闲进版本页导出 DMA640.BIN。原 16 次及新增 4 次 QEMU 验证通过，仍缺两次 v3 真机归档与机主审核，未验证硬件 DMA。

**2026-12-12 18:28 CST · [v3 首次真机对照](CPU640-V3-HARDWARE.md)**　ER 6B030000，七组完整。实拍切片 65³ / 33³ 分别 2,797 / 3,285 µs，L 外推 3.011 / 3.536 秒。优先复测 65³，规格未锁定。下文为此前记录。


**2026-12-12 18:26 CST 装卡更新**　机主授权将审核版 CPU640 v3 写入 64 GB exFAT 卡 5AD1-6B03。直接读回和只读重挂核对一致，已卸载。下文待审核状态为装卡前记录。待首次实机测试，使用新生成的 ZFC/LBCPU.BIN 和 ZFC/WL.LOG。


## 2026-12-12 16:38 CST · CPU640 v3 待审核

[七组基准与判定](PHASE3-LUT33-BENCHMARK.md)。原图拷贝及两种表各三组，统一 160×120，独立子预算与累计 100 ms。选择 33³ 硬截断参加对照。全量 309 项无跳过，原 6 次、v2 5 次、v3 5 次 QEMU 冷启动通过。未写卡，未确认 v3 真机耗时与最终规格。


## 2026-12-12 16:17 CST · CPU640 v2 首次真机回读

[实机结果与边界](CPU640-V2-HARDWARE.md)。ER 6F20004A，exFAT 双日志校验通过。随机输入每像素耗时为平滑的 5.54 / 5.70 倍，640 平滑仅生成 288 行。建议优先比较 33³。时钟频率、内存属性与 DMA 仍未确认。下文为此前记录。


## 2026-12-12 16:14 CST · CPU640 v2

[独立诊断与判读](CPU640-V2-REVIEW.md)。原有 71+23 项和 6 次冷启动通过，v2 新增 24 项和 5 次冷启动。模拟第四组超时保存 72 行，正常组和超时组均核对二进制、文本和菜单退出。经机主后续授权，将同一包写入 64 GB 卡并核验。暂无 v2 真机数据。


## 当前优先级 · CPU 与缓存基准

**2026-12-12 15:57 CST 实机 CPU640**　64 GB 卡 WL B1B F4 S2 C01 ER 6F000004 P4 T2。WL.LOG 为 S=01，无 LBCPU.BIN。每 8 行检查纯处理及含准备累计时间，任一达到 100000 计时单位即返回 4，跳过 Clean 和记录文件。时基未独立校准，不能据此推算纯处理耗时或完成比例。

**2026-12-12 15:55 CST 换卡**　机主指定 64 GB exFAT 卡，原无 ZFC 目录，保留原文件并写入同一 CPU640，直接回读哈希一致。待实机挂载与计时。

**2026-12-12 14:29 CST 首次插卡**　机主报告无法访问或机内格式化，F0 S0 C00，ER 00000000 P0 T0。未挂卡，无有效计时。电脑端 FAT 检查通过，模块哈希一致，未见 WL.LOG 或 LBCPU.BIN。

**2026-12-12 14:24 CST 装卡更新**　机主已选择独立 CPU640 测试，32 GB 卡回读一致并卸载。以下待审核说明为装卡前记录。真机计时仍待回传，不需要拍摄。

[详细测量、部署隔离与决策](PHASE3-LUT-BENCHMARK.md)。NV65 将 296.41 降至 29.00 次/像素，表占 1,099,012 B。保留源图零写入。旧版 71 项和 6 次冷启动均通过，CPU640 另测静态、Unicorn、三语超时及独立成功路径。CPU640 只有版本页合成测试，未启用 JPEG 重定向。第五版卡保持原样。审核通过前不部署。CPU 实测和 DMA 确认完成前暂缓大图池与原地方案。

## JPEG 独立副本实验

[代码](../src/media/photo_stage.c)沿用 NV16 全范围 BT.601 假设及原有 17³ LUT，只接收显式传入的私有任务和紧密排列的平面。源和目标容量由试验台提供。拒绝短缓冲、地址回绕、重叠、未对齐、非紧密跨度或已发布任务。调用者串行独占一个任务，完成后只替换该任务参数块 +0x70/+0x74。published 只防串行重复调用，不提供跨核互斥。未安装镜头或 JPEG 回调，未实现硬件缓存交接和设备完成后的回收。

[静态及定向验证](../outputs/phase3/photo-stage/verified.json)覆盖 16,660 B 离线 WLCP，SHA-256 `bec475357614906c496e92f8f4fd657b6961e88cb9516361bfd45773ed3c7687`。Unicorn 在 0x1021625A 以测试回调调用一次，原厂控制流连续三次提交时源平面零写入，重复提交的地址和内容一致。[QEMU](../../zfc-qemu/.local/photo-stage-5687vdmu/summary.json) 显式调用处理重新排列的 7909 真机 96 对样本，三个虚拟卡场景与[三语菜单](../../zfc-qemu/.local/photo-stage-5687vdmu/menus.json)均通过。没有实机拍摄、物理 DMA 或相机 JPEG 成片验证。

| 输入 | 验证环境 | 恒等改动 B | 非线性改动 B | 缺表改动 B |
|---|---|---:|---:|---:|
| 24×8 重排样本 | QEMU / Unicorn | 0 | 347 | 0 |
| 160×120 平铺样本 | Unicorn | 0 | 34700 | 0 |
| 640×424 平铺样本 | Unicorn | 0 | 490417 | 0 |

[页表和分配记录](ZFC-C181-ADDRESS-MAP.md#jpeg-内存映射与分配边界)显示 L 主图双平面需 41,336,832 B，两个通用池都容纳不了连续副本，没有尝试超容量分配。M 4176×2784 假定跨度 4176 或 4224，空闲模拟器池 1 均能分配，实拍几何和剩余空间未测。1620×1080 按第四版实测跨度 1664 核对分配，当前紧密排列处理器仍会跳过该跨度。两个小尺寸的分配也通过，但实际预览像素布局未知。[运算量](../outputs/phase3/photo-stage/profile.json)按 192、384、768 像素重复素材的 Unicorn 指令钩子计数做线性外推。非线性约 296 次/像素，L 约 61.3 亿次，无法推算真机耗时。

历史计划由上方 CPU 与缓存基准优先级替代。小尺寸可用于离线验证，任何真实重定向前都需要确认平面寿命、同步与预算。保持真机 JP5。

## JPEG 参数诊断卡

### 第五版色卡复测 · DSC_7909.JPG

实机 WL B17 F3 S2 C01，ER 4A580901 P4 T2。JP5_01.BIN 440 B，无丢失。[原片比较](../outputs/phase3/camera-baseline/observer-v5-7909/profile.json)沿用原阈值且返回 0。主图两平面采样与 8 位全范围 NV16 一致。亮度全范围与视频范围平均绝对误差分别为 0.531、8.911，色度分别为 0.349、3.935。色度分差 3.586 超过 1.5 门槛。预测相差至少 2 级的 115 个分量分布在 65 个位置，全部更接近全范围。此结论针对这次 5568×3712 主图及已比较的候选，未测定 RGB 转换矩阵或取景格式。

[37 项定向测试](../outputs/phase3/camera-baseline/observer-v5-7909/verified.xml)通过。两批真机样本在 Unicorn 私有副本上按 BT.601 假设各运行两种 LUT，恒等均改动 0 B，非线性依次改动 312 B 和 347 B。原厂 IMPJPGCO 模拟事件测试覆盖单次准备、多次提交与提前通知。下一步追踪缓存同步和独占时段。不要将每次寄存器提交或首次通知当作独立新帧。


### 第五版首次真机回传 · DSC_7908.JPG

WL B20 F3 S2 C01，ER 4A580901 P4 T2。JP5_00.BIN 与 JP5_01.BIN 分别为 16 和 440 B，后者含一条完整记录，未报告丢失。[同次原片比较](../outputs/phase3/camera-baseline/observer-v5-7908/profile.json)在 96 个位置上，亮度全范围与视频范围平均绝对误差 0.281 和 8.307。分别优化各布局的范围后，CbCr 4:2:2 为 0.344，次优 CbCr 4:2:0 为 6.907。支持 NV16 排列。全范围和视频范围色度误差 0.344 和 0.799，差 0.455 小于 1.5。两种预测相差至少 2 级的 8 个分量均更接近全范围，仅来自 4 个位置。工具返回 1，保留未决范围。

[离线测试](../outputs/phase3/camera-baseline/observer-v5-7908/lut.xml)将 96 对样本重排成 24×8 私有平面，按候选全范围 BT.601 运行既有 ARM LUT，恒等与非线性分别改变 0/384 和 312/384 字节。未证明机内转换矩阵或 DMA 时序。沿用同一卡补拍[全屏色卡](../tools/jp5-chart.html)，仅用于提高色度区分度。每次开机只拍一张并先归档再复测。


### 第五版，比较编码前的两个平面与原片

[卡包](../outputs/phase3/photo-observer-v5/ZFC-JPEG-observer-v5.zip)只含 ZFC/WL.PAT，2192 B，SHA-256 `2473c99ba768bf9a59b828d994ecef2bce7b1a47ed7016fdcb0feecb849ed827`。[核验](../outputs/phase3/photo-observer-v5/checks.json)覆盖静态检查、Unicorn 及[六次冷启动](../../zfc-qemu/.local/jp5-grid-cgxrem38/summary.json)。模拟器使用合成图像，独立 LUT 对照改变 0/64 个分量，观测模块改变 0 个。两次实机结果见上文。

同次开机先看版本页，空记录应为 ER 4A500900，JP5_00.BIN 长 16 B。退出菜单，用 JPEG L 5568×3712 横拍一张无隐私的静物图，画面上半部分有红、蓝、黑、白和灰，下半部分颜色排列有变化。等写卡完成后再进版本页。预期 ER 4A580901，JP5_01.BIN 长 440 B。4A5 标记第五版，8 表示采到了 IMPJPGCO 主图，09 表示机内回读一致，01 表示一条。先归档再重启测试，同名文件可能被覆盖。

文件含 JPO5 头、40 B 参数及 96 组四字节样本。使用 `.venv/bin/python tools/check_photo_samples.py JP5_01.BIN DSC_xxxx.JPG` 对照同一张原始 JPEG。工具只解码主图首帧的原生全范围 4:2:2 分量。分别比较亮度全范围或视频范围，色度两种次序、两种范围以及原行或双行假设。分量跨度至少 48，平均绝对误差至多 6，次优误差差距亮度至少 2、色度至少 1.5 才输出候选。阈值为探索性选择，返回 1 表示有未决项，不能确定矩阵、缓存一致性或安全写入时机。

### 第四版实机结果与屏幕字段

2026-12-12，Z fc C 1.81，DSC_7907.JPG。拍摄前 JP4_00.BIN 为 16 B 零记录。拍摄后 JP4_0B.BIN 为 456 B，严格解析 11 条，无丢失标记，未使用恢复参数。四组图像均为输入表面紧接 IMPJPGCO 参数准备，另有三次 EXIF 宽度读取。[原始解析](../outputs/phase3/camera-baseline/observer-v4-7907/check.json) · [图像配对报告](../outputs/phase3/camera-baseline/observer-v4-7907/verified-pairs.json)

WL 是常驻加载器状态。ER 在常驻版本页显示文件状态和同步信息，第四版观测卡将前八位用于报告导出结果。各字段按十六进制显示。ER 的符号本身不表示出错。

| 显示 | 含义 |
|---|---|
| B15 | InitTask 每轮约一秒，8 位计数为 21，挂卡前也计数，满 256 回绕。 |
| F3 | SD 挂载标志低四位为 3，本次卡已挂载。 |
| S2 C01 | 加载流程结束，返回 01 表示成功。独立的 WL.LOG 写入 S=01，对应这里的 C01。 |
| 4A4 / E / 09 / 0B | 第四版标识、事件位 2+4+8、机内逐字节回读相符、11 条。 |
| P4 | 第二核心完成代码同步后回报状态 4，和 JPEG 的像素缓存无关。 |
| T2 | 挂载后满足加载条件的累计次数低四位为 2，已达到本版启动门槛。 |

### 第四版，区分两条 JPEG 参数准备路径

[第四版](../outputs/phase3/photo-observer-v4/ZFC-JPEG-observer-v4.zip) 内 WL.PAT 为 4,292 B，SHA-256 `dda372929151c97527db6293b3b18f65e125169d3dba3d9938f5a217803944f3`。[定向测试](../outputs/phase3/photo-observer-v4/observer.xml) 52 项通过、无跳过。[六次 QEMU 冷启动](../../zfc-qemu/.local/photo-observer-fc49nv6e/summary.json) 三语各 8 条、空白 0 条、重复进页 0→9、独立 LUT 对照改变 0/64 个分量。合成参数由台架分别送入两个转换器，不能据此推断同一次真机拍摄会使用两者。第四版实机结果见上文。

第三版第二轮真机测试屏显 4A360815，JP3_15.BIN 的文件头计数为 0，记录区可按屏幕码解析出 21 条候选。原始文件、三张 JPEG 和 [候选数据](../outputs/phase3/camera-baseline/observer-v3-7904-7906/candidates.json) 分开保存。[字段和原厂双路径](ZFC-C181-ADDRESS-MAP.md#jpeg-双路径与第三版机内观测) · [两条路径共 24 次候选参数回放](../outputs/phase3/camera-baseline/observer-v3-7904-7906/v4-replay.json)。回放在 Unicorn 中使用模拟时钟和未映射的像素地址。屏幕读回不一致的原因尚未查明。

严格检查仍拒绝旧文件。显式执行 `.venv/bin/python tools/check_photo_observer.py outputs/phase3/camera-baseline/observer-v3-7904-7906/JP3_15.BIN --recover-er 4A360815` 可生成候选 JSON。退出码 3 表示未校验候选，丢失情况未知。文件名、长度、类型位、时间顺序或空头不匹配时拒绝。原文件不变。

第四版文件 JP4_NN.BIN 使用 JPO4 头和原有 40 B 记录。增加来源 3（掩码 8）观测 IMPJPGCO；IMPJPGEN 为 1、输入表面为 2、EXIF 宽度为 4。空记录使用独立缓冲区，未调整全局缓存。ER 显示 4A4MSSNN，阶段 SS 沿用第三版，09 表示机内逐字节回读相符。M 为 E 表示看到输入表面、EXIF 和 IMPJPGCO，M 为 F 表示四类齐全。不能把一个掩码直接归因于主图。

同一次开机先确认版本页 WL 与 ER（空记录 4A400900），退出单拍一张 L 尺寸 JPEG，写卡完成后重进版本页，保留两次屏显及 JP4_*.BIN、原片。仅作参数观测，不读写像素，不进入升级。第三版文件保留作对照。

### 第三版，按事件数分文件并回读

[第三版](../outputs/phase3/photo-observer-v3/ZFC-JPEG-observer-v3.zip) · [37 项定向测试通过，无跳过](../outputs/phase3/photo-observer-v3/observer.xml) · [五次模拟冷启动](../../zfc-qemu/.local/photo-observer-s5h8kh_3/summary.json)。三语各六条 4A370906，空白 4A300900。独立 LUT 台架组预置同名 16 B 文件，写入后取得 256 B，未重现实机旧文件现象。该组恒等与非线性分量变化为 0 和 64，观测前后像素不变。虚拟 FAT 回读及两项零告警逐组检查。未在真机验证第三版。

第二版实机观察到 WL B2D F3 S2 C01、ER 4A320407 P4 T2。机主同一次开机多次进入版本页。卡上 DSC_7902.JPG 为 5568×3712。JPGOBS.BIN 仅 16 B，头为 JPO2、40、0、0。按屏幕计数期望 296 B。文件时间较照片晚约 20 秒，WL.LOG 修改时间仍为上次。现有证据无法判定哪次进页产生了这个文件，也不能恢复七条事件的来源。归档在 outputs/phase3/camera-baseline/observer-v2-7902/。

第三版保留 JPO2 记录格式，使用 `ZFC/JP3_NN.BIN`，NN 为十六进制记录数。每次启动后保留前 32 条事件，空文件与有效记录分开。导出后检查写关闭结果，重新打开，逐字节比较并检查 EOF。已校验成功且计数和丢失标志不变时，再次进页沿用结果。不同开机之间同名文件可能被替换，先归档旧文件。机内读回成功不保证断电后数据持久保存。

第三版首轮实机屏显 B0F F3 S2 C01、ER 4A300900。JP3_00.BIN 回读 16 B，无事件、无丢失标记。DSC_7903.JPG 为 5568×3712，EXIF 拍摄时间 12:50:30.80。FAT 上两文件修改时间相差约 14 秒。B 是 8 位循环计数，挂卡前也递增，不能反推模块实际就绪时刻。

同次开机对照。先打开版本页确认 S2 C01 及 ER 4A3M09NN，记录两行。退出菜单后单拍一张 L 尺寸 JPEG，待写卡结束后再进版本页，记录两行，待读写结束后正常关机取卡。无需升级。回传所有 JP3_*.BIN 和原始 JPEG，保留屏幕照片。[同包模拟回归](../../zfc-qemu/.local/photo-revisit-psmz0ocm/summary.json)在第一次进页后触发七个合成事件，第二次进页后两个文件分别为 16 B 和 296 B。该数量与事件类型不代表实机快门结果。检查命令为 `.venv/bin/python tools/check_photo_observer.py /path/to/JP3_07.BIN --jpeg /path/to/photo.JPG`，文件名按实际记录数选择。

| ER 字段 4A3MSSNN | 解释 |
|---|---|
| M | 事件类型按位合并，1 为参数准备，2 为输入表面，4 为 EXIF 宽度。7 表示三种都见过，事件未必属于同一张照片。 |
| SS 为 01、02、03、04 | 分别停在导出前检查、打开写文件、写入计数不足、关闭写文件异常。 |
| SS 为 05、06、07、08 | 分别为重新打开失败、读取或长度异常、关闭读文件异常、内容不一致。 |
| SS 为 09 | 本次开机内已完整回读相同字节。NN 为记录数，预期长度为 16 + 40 × 记录数。 |

### 第二版 JPO2（历史）

[第二版压缩包](../outputs/phase3/photo-observer-v2/ZFC-JPEG-observer-v2.zip) · [定向测试 27 项通过、无跳过](../outputs/phase3/photo-observer-v2/observer.xml) · [五次 QEMU 冷启动](../../zfc-qemu/.local/photo-observer-9mpb3hnh/summary.json)。三语各读回六条合成事件，空白对照读回 16 B，独立 LUT 对照改变 0/64 个分量，观测器未改变像素。两类告警均为零。尚无第二版实机结果。

第一版实机卡上的模块散列匹配，WL.LOG 为 S=01，机主确认拍照后同一次开机进入版本页并看到 WL / ER。卡上没有 JPGOBS.BIN。DSC_7901.JPG 为 5568×3712，ffprobe 报告 yuvj422p、pc。该结果描述压缩成片，不能推定编码前的内存布局。第一版遇到零记录直接返回，因此无法区分未命中与文件导出失败。

第二版模块 2,332 B，SHA-256 `c8acd659e4d284e924de785b3b9bf0fdc04c89c86c850d34b808d5fba50cf1b7`。记录前三十二个事件，分别标记输入表面、参数准备及 EXIF 宽度。不同事件可来自同一张照片。EXIF 事件只读取选择值和宽度，不能据其对象地址判定主图。无像素或 DMA 写入。保留既有 WL 行，ER 的前八位改作本次导出状态，常驻文件不变。

开机等约十秒，单拍一张 L 尺寸 JPEG。等写卡结束，在关机前进入「设定菜单 → 固件版本」，用手机拍下 WL 和 ER 两行，等待写卡结束再正常关机。无需进入升级操作。读取卡上的 ZFC/JPGOBS.BIN、WL.LOG 和原片。不要用第一版包重复试验。

| ER 显示 | 含义 |
|---|---|
| 4A320100 | 进入导出逻辑，未通过挂载或计数检查 |
| 4A3202xx | 到达文件打开阶段，未确认打开成功 |
| 4A3203xx | 已打开，未确认足量写出 |
| 4A3204xx | 写出计数符合预期，已调用关闭。仍以卡上实际回读为准 |
| 没有 4A32 前缀 | 需要核对卡包、WL 行和版本页入口是否生效 |

xx 为十六进制记录数。零记录也应写出 16 B 头，ER 为 4A320400。仍以 40 B 为记录单位，模式字 bits 8 及以上为事件类型 0/1/2（prepare/surface/exif_width），低字节为模式或 EXIF 选择值。运行 `.venv/bin/python tools/check_photo_observer.py /path/to/JPGOBS.BIN --jpeg /path/to/photo.JPG`。旧 JPO1 文件仍可读。原始照片和仿真输入严格区分。

### 第一版 JPO1 历史记录（已替代）

2026-12-12 12:26 CST，供已装本项目常驻（SHA-256 `4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7`）的 Z fc C 1.81 首轮观测。通过离线测试，尚未实机试用。模块在内存中接入 JPEG 参数准备与固件版本页，写诊断文件，不读写像素，不改变固件文件。尚不能给照片套用 LUT。

1. 保留原卡，准备一张已能在相机正常拍照的备用卡，先备份。确认没有旧 `ZFC/WL.PAT`、`WL.LOG`、`JPGOBS.BIN` 或升级文件。诊断日志使用固定文件名，再次导出有覆盖风险。
2. 将[诊断压缩包](../outputs/phase3/photo-observer/ZFC-JPEG-observer.zip)解压至卡根，文件应为 `ZFC/WL.PAT`。核对 1,868 B，SHA-256 `c23ea408d10bac8d800d90b625a0f4aec77729a54558fde986fd78490d971109`。旧 outputs/card 下的 784 B 文件与本次无关。
3. 关机插卡，开机后等约 10 秒。选照片单张、仅 JPEG、L 尺寸，拍一张含明显色块的静物，记录画幅设置。待写卡灯熄灭，在本次开机内打开「设定菜单 → 固件版本」一次，停留数秒。不要选择升级。等待读写结束、正常关机后取卡。若出现异常，停止测试，正常关机后换回原卡。
4. 保留相机原始 JPEG、`ZFC/WL.LOG` 和 `ZFC/JPGOBS.BIN`。若未产生后者，保留现有文件和版本页照片，不要据此推断快门失败。没有记录时模块不会创建新文件。回传后可在主项目执行以下命令。

```sh
.venv/bin/python tools/check_photo_observer.py /path/to/JPGOBS.BIN --jpeg /path/to/original.JPG
```

每次启动保留前 32 次参数准备，记录可包含缩略图或其他内部请求。时间为原厂计数器换算的微秒。头为小端 JPO1、记录字节数、记录数、丢失标志（各 4 B）。每条为 LE64 时间及八个 LE32 字段，依次为描述符地址、模式、宽、高、两个候选跨度、两个平面地址。无像素采样。丢失标志为真时检查器返回 1，非法格式返回 2。JPEG 尺寸匹配只列候选，不能证明和成片一一对应。DMA 交接时刻、色度顺序、范围仍待验证。

### 诊断卡离线复核

```sh
export PATH="$PWD/../zfc-qemu/.local/photo-toolchain/usr/bin:$PATH"
.venv/bin/pytest -q tests/test_photo_observer.py tests/test_photo_isp.py::test_stock_jpeg_request_lifetime
.venv/bin/python tools/verify_photo_observer_qemu.py
```

以上命令按当前代码构建第二版。第一版历史结果见[25 项定向测试](../outputs/phase3/photo-observer/observer.xml)、[尺寸表三例](../outputs/phase3/photo-observer/geometry.xml)与[五次冷启动](../../zfc-qemu/.local/photo-observer-e8vfa70c/summary.json)。第一版空白对照无文件。复跑产物在新建的 photo-observer-* 目录内，文件名 observer.wlcp。

## 2026-12-12 · 复用 C 1.81 已有工作

参考 [Patchkit v2 对照表](ZFC-C181-ADDRESS-MAP.md#patchkit-v2)。拍照优先从 P3/W2 追踪画幅和尺寸来源，并与 IMPJPGEN 同一请求的平面、提交和完成事件交叉核对。取景遮罩、快门声、录像时长及品质菜单均有上游定位。它们无法单独证明预编码 YCbCr 排列、DMA 交接时刻、MP01 参数或录像期六轴同步。保留既有 SD 读表、像素处理及主机工具，暂不重复开发外围功能。

## B · 陀螺仪与 MOV

`src/media/samples.c` 中的 `decode_gyro_xyz` 将六个大端寄存器字节解码为三轴有符号计数，检查长度后才写输出。换算为 °/s 需要采样时的量程；匹配视频还需要传感器与帧时钟的对应关系。本次真机诊断只有 IMU 选择值。

`tools/embed_gyro.py` 接受起始显示时间为零的 MOV 和 Gyroflow Protobuf v1 的逐帧 JSONL。工具读取视频帧的实际显示时间，按相同时间表写入 `meta/gyrf` 轨。首帧携带片段头，支持首行单独提供头。帧号须从 1 连续递增，帧数须与视频一致。该工具输出新文件。每个时间戳应由采集端给出，图像显示时间不能代替传感器的物理曝光或读出时刻。[Gyroflow Protobuf 格式](https://github.com/gyroflow/docs.gyroflow.xyz/blob/main/technical-details/gyroflow-protobuf.md)

使用 FFmpeg/ffprobe、GPAC MP4Box、protoc 和 Python protobuf，指定本地官方 `gyroflow.proto` 路径。本次测试所用 schema 的 SHA-256 为 `49c4dc1b6195ffa41ce6610ede3753e79e12b4f4a8042458f09eaf993b3ee8ae`。[上游协议定义](https://github.com/AdrianEddy/telemetry-parser/blob/master/src/gyroflow/gyroflow.proto)

```sh
python3 tools/embed_gyro.py input.mov capture.jsonl "$GYROFLOW_PROTO" output.mov
```

合成回归使用 3 帧视频和 45 个音频包，逐包核对音视频 SHA-256、时序及轨道信息，从 MOV 中按包读回并用官方协议解码三条元数据。缺帧输入会失败。尚未使用真机角速度做稳定性或 Gyroflow 应用内验收。

## C · 色表与 RGB 帧

`tools/preview_lut.py render` 使用 FFmpeg 的四面体插值，将照片或视频第一帧经指定色表渲染为 PNG。`pack` 在均匀 RGB 网格上采样，输出 17³ 个 RGB8 三元组，共 14,739 字节，红轴索引变化最快。`apply_lut17` 使用同样的轴序和四面体插值，在独立 ARM 缓冲区中计算单个像素。此表供本项目的 RGB 运算使用。机内 YCbCr、YF4 与预览 ISP 的数据布局仍需分别核对。

```sh
python3 tools/preview_lut.py render frame.png grade.cube preview.png
python3 tools/preview_lut.py pack grade.cube grade.rgb8
```

回归覆盖通道交换、绿色反转、端点、全部网格节点、三轴分数的六种排列，以及能区分四面体和三线性插值的非线性色表。主机色块案例容许 1 个 RGB8 码值的量化误差。

## 验证与剩余工作

从 `zfc-prism-main` 根目录执行。运行 ARM 用例时需将 `arm-none-eabi-gcc`、`objdump` 及 `objcopy` 的交叉工具链加入 PATH。主机测试使用安装了 protobuf 和 pytest 的 Python，并设置 `GYROFLOW_PROTO`。缺依赖会令相应用例跳过，复核时应检查实际通过数。

```sh
.venv/bin/python -m pytest -q tests/test_diag_capture.py tests/test_recon_zfc.py tests/test_media_thumb.py
python3 -m pytest -q tests/test_phase3_media_files.py
python3 ../zfc-qemu/tests/verify_firmware_update_qemu.py
```

| 范围 | 本次结果 |
|---|---|
| 捕获文件、原厂固件与两项 ARM 函数 | 16 项通过。两个函数编译为 Cortex-A9 Thumb，各自检查无未解析重定位与 Capstone 全字节解码。Unicorn 检查结果、错误长度、栈平衡与被调用者保存寄存器 |
| 主机 MOV 与 LUT | 3 项通过，包括两种 JSONL 头布局和色表回归 |
| 原厂 QEMU 冷启动显示 | 英、简中、繁中均显示 C 1.81，各自 `unmodeled=0`、`copy_reject=0` |
| B/C 专用 SD 卡模块 | 尚无机内采样、成片/取景回调及相应带卡冷启动验收 |

1. B 在同一段录制中取得同步帧号、时间基准、量程与带时间戳的原始角速度。用静止段和已知轴转动段检查轴向、单位、采样间隔与丢样，再进行机内封装和应用内读回。
2. C 确认成片和取景两条路径各自的像素格式、范围、色彩空间、行跨度及缓冲区生命周期。先以恒等表核对，再用同一非线性色表比较输出，单独测量预览帧率和成片耗时。
3. 在现有常驻加载器上验收新的卡模块。静态门禁与 Unicorn 需以最终产物为输入，带卡冷启动需额外断言 B 的运动样本或 C 的像素变化，并核对三语画面与两个告警计数。

## 卡包核对与真机素材交接（2026-12-11）

早期复核时 `outputs/card/ZFC/WL.PAT` 曾存放诊断包，680 字节，SHA-256 为 `c11fb1421c098a149a3212b7b59806a615ed026bfd452dbc62c0963595e53419`。本次复核的常驻 `outputs/resident/EG198581.BIN` 的 SHA-256 为 `4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7`。B/C 最终卡包尚无产物，三层最终卡包验证均待执行。

| 接入项 | 在代码或文件中观察到的情况 | 最终验收需要的观测 |
|---|---|---|
| B 运动采样 | `zfc-qemu/qemu/nikon-z30-display.c` 已接入可选的 ICM-42605 Bank 0 读取模型。独立 ARM 客体已读回受控三轴样本；原有空总线行为可用作对照。真机 DIAG 只含配置、CPU、引导区起始字及长度 | 冷启动后由客体读到可控的传感器输入；从录制结果独立读回带时间戳的三轴样本，核对静止段、转轴、符号和帧时间。仿真输入须标明来源 |
| C 像素 | 已有回归比较固件菜单截图。地址表仍把 JPEG 编码前的帧回调列为待定位；独立 QEMU 客体已对同帧执行双 LUT 并逐像素验算 | 针对同一输入帧分别使用恒等表与已知非线性色表，保存输入以及成片、取景的输出像素；分别核对颜色误差、尺寸和行跨度 |
| 显示与产物身份 | 既有三语 `stock-display.json` 对应原厂菜单基线 | 三层须使用同一份 WL.PAT 的字节，记录 SHA-256；冷启动报告同时引用样本/像素证据和实际设备日志中的两项告警计数 |

**当前可以采集的真机基线**。使用相机现有拍摄功能即可：

1. 在固定照明下拍一张含灰阶及红、绿、蓝色块的静物，记录手动曝光、固定白平衡和 Picture Control，保存相机原始 NEF+JPEG 同拍文件。用同一构图开录一段短片，以便对比照片和视频可见色彩。相机屏幕照片只能作构图参考。
2. 原机录一段连续短片，先静止约 5 秒，再依次水平向右转、镜头向上仰、绕光轴顺时针转，每段之间停约 2 秒；描述顺时针时以摄影者从机背看为准。保留相机直接生成的视频、分辨率、帧率，以及视频电子防抖开关状态。若已有独立同步的运动日志，附原文件、单位与时间基准。普通录像用于辨认运动段和检查容器是否自带遥测；它本身无法证明陀螺仪读数。
3. 上述原始素材可放到本地 `outputs/phase3/camera-baseline/`。现有 WL.LOG、DIAG.TXT 与引导区转储已归档，本轮无需重复采集。

## ICM-42605 客体读取与同帧双 LUT（2026-12-11）

本轮在 `nikon-z30-display` 上从冷启动执行独立 ARM 测试程序，通过客体 MMIO 指令完成 I²C 写寄存器指针、读取、FIFO 排空和符号解码。两张 17³ RGB8 色表也由同一客体调用 `apply_lut17` 运算。程序运行于仿真 RAM，使用 semihosting 导出结果。常驻 Loader 的 SHA-256 在测试前后均为 `4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7`。本轮验证范围为传感器读取模型与 RGB 运算；原厂任务调度、录制时间戳同步、JPEG/取景回调及专用卡包验收仍待完成。

### 控制传感器输入

`ZFC_ICM42605_TRACE` 指向一个只读二进制文件，每条记录依次为 X、Y、Z 的大端 int16 原始计数。整个仿真期间保留文件。省略变量时总线为空。`ZFC_ICM42605_BUS` 可设为 0–3（默认 0，回归显式选 1；这是仿真接线选择）。设备地址为 7 位 `0x68`。文件示例：

```python
import struct
from pathlib import Path
samples = [(0, 0, 0), (1234, -5678, 30000), (73, -91, 417)]
Path("gyro.bin").write_bytes(b"".join(struct.pack(">hhh", *xyz) for xyz in samples))
```

Bank 0 支持 `WHO_AM_I`、`PWR_MGMT0`、`GYRO_CONFIG0`、Bank 0 选择及 `GYRO_DATA_X1..Z0`。客体读取身份值 `0x42`，将陀螺仪置于低噪声模式后从 `0x25` 起读六个字节。关闭陀螺仪时模型返回无效码。一次成功的 I²C 读取覆盖 Z 轴低字节时模型才推进样本，分段读取共享同一条样本，文件末尾保持末条。输入是确定性的寄存器计数；模型没有模拟物理 ODR、漂移、FIFO 采样时钟或量程变化造成的物理换算。控制器的接收 FIFO 与传感器内部采样 FIFO 是两个不同层次。[TDK DS-000292 寄存器表](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/ds-000292-icm-42605-v1.6.pdf#page=57)

### 复跑与证据

在 `zfc-prism-main` 下执行，构建依赖包括 Ninja、ARM 裸机 GCC（`arm-none-eabi-gcc`）和 FFmpeg。第一条命令更新 QEMU 二进制；第二条构建专用测试客体、分别运行空总线与挂载传感器的用例，并保存结果。基于上游重建时请使用当前的 [QEMU 移植补丁](../integrations/zfc-qemu/README.md)。

```sh
PATH="$PWD/.venv/bin:$PATH" python3 ../zfc-qemu/tools/build.py
python3 tools/verify_qemu_media.py
```

- 运动回读依次为 `(0,0,0)`、`(1234,-5678,30000)`、`(-32768,32767,-1)`、`(73,-91,417)`，第五次保持末条。第二条分三次读完。边界值用于验证有符号原始字节。空总线、相邻地址和另一条总线均返回 NACK。跨越支持窗口的读取同样返回 NACK。客体日志中 `unmodeled=0`、`copy_reject=0`。
- 64×48 RGB24 合成帧在两次处理时共用相同的只读输入。恒等 LUT 的 3,072 个输出像素全部与输入相同。测试 LUT 按 `(R,G,B) → (B,min(R,G),R)` 变换，3,059 个像素发生变化。两种输出相对各自独立参考公式的最大通道误差均为 0，测试表相对恒等表的最大通道差为 255。
- 本地 `outputs/phase3/qemu-media/` 包含 `report.json`、`input.png`、`identity.png`、`test.png` 与 `absolute-difference.png`。报告中的图像 SHA-256 对原始 RGB24 字节计算。

## 六轴 I²C 回放与原厂显示复测（2026-12-11）

在原有六字节输入之外，`ZFC_ICM42605_TRACE6` 接受每条十二字节的大端有符号计数，轴序为 AX、AY、AZ、GX、GY、GZ。两个输入变量互斥。六轴客体在 Bank 0 配置 0x4e、0x4f、0x50 并读回配置，从 0x1f 连读到 0x2a。双传感器工作时读到陀螺 Z 低字节才推进，单加速度模式在加速度 Z 低字节推进。关断轴以无效码表示。配置读回用于核对寄存器接口，时间轴和量程换算尚待录像采集验证。[TDK DS-000292，Bank 0 寄存器表](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/ds-000292-icm-42605-v1.6.pdf#page=57)

| 合成输入段 | 加速度客体回读 (X,Y,Z) | 角速度客体回读 (X,Y,Z) |
|---|---|---|
| 静止 | (0,0,8192) | (0,0,0) |
| X 正向，分三次读取 | (-7,8000,2048) | (1234,0,0) |
| Y 负向 | (8192,-1,0) | (0,-5678,0) |
| Z 正向 | (-1,2,-8192) | (0,0,417) |
| 输入结束，再读 | (-1,2,-8192) | (0,0,417) |

双 LUT 输入与恒等结果的 RGB24 哈希相同。测试 LUT 改变 3059/3072 个像素，最大变化 255。两幅输出逐通道对照各自参考公式的最大误差均为 0。独立客体和另行冷启动的三语原厂菜单两项告警均为 0。本次使用 QEMU SHA-256 `30a68a3233818f1e157aff4607990fefeb0b1b2672d4853701fd588c5e8301cb`，独立客体报告 `outputs/phase3/qemu-media/report.json` 的 SHA-256 为 `ea78d09fbf3e22ea5e64e072b0853bac50dad4bcecc16992062fd46163b37cfb`。复跑沿用上节两条命令，测试自动生成两种格式的输入和全新输出。专用 SD 卡包、录像时间同步、JPEG 与取景输出仍待验收。

## gyro 卡模块（M1.3，2026-12-11）

新增 `src/zfc_prism/loader/gyro_card.py`（`install_gyro_card`）与 CLI `build-gyro-card`，把 Phase 3B 采样封装为 `WLCP` v2 卡模块。卡模块直接驱动 QEMU I²C 测试通道 `0x2C019000`（通道 1，配 `ZFC_ICM42605_BUS=1`），复刻独立客体协议：`configure(0x4F,0x27)` GYRO_CONFIG0、`configure(0x50,0x47)` ACCEL_CONFIG0、`configure(0x4E,0x0F)` PWR_MGMT0，采样 8 次 `select_reg(0x1F)` 读 12 字节（accel 0x1F..0x24 + gyro 0x25..0x2A，大端 int16），写 16 字节记录（u32 LE 单调序号 + 12B 原始 IMU）到 `A:\ZFC\GYRO.BIN`（严格 8.3）。

```sh
.venv/bin/python -m zfc_prism build-gyro-card \
  --firmware inputs/Z_fc_0181.bin --out outputs/card/ZFC/WL.PAT
```

产物 `WL.PAT` 784 字节，SHA-256 `97edd79c9f74b572e6496af6701bee62bbed5fef7449b1288d698fed461d906e`；L1 Capstone 672/672 全覆盖，L2 Unicorn 校验记录逐字节相符 + config 事务 + 栈平衡 + R4-R11 保存；全量 `pytest -v` 46 passed / 4 skipped（无回归）。

未完成：① 主机侧 `GYRO.BIN`（16B 记录）→ Gyroflow JSONL 转换器（当前时间戳为单调序号而非微秒，需 M1.1 高分辨率时钟与真机帧率标定）；② L3 `verify_gyro_qemu.py` 冷启动回归；③ 真机轴向/符号/尺度标定（静止 + yaw/pitch/roll 序列）。时间戳/量程换算仍是 M1.1/M1.4 未闭环项。

## 计时回读与 Gyroflow 主机链路（2026-12-11 21:36 CST）

归档常驻镜像自带遥测横幅，旧 784 字节卡要求的原厂横幅前置字节与它冲突。当前构建默认沿用常驻横幅。`--banner` 只适用于无遥测横幅的常驻版本。以下两种卡均为 **QEMU 启动采样**，挂卡后各读取八次通道 1 的模拟六轴输入。录像期间的总线归属、帧事件及真实传感器 ODR 尚待确认。

| 卡包版本 | SD 文件和逐条格式 | SHA-256 |
|---|---|---|
| 512 B 序号版 | GYRO.BIN，每条 16 B，LE32 序号和六个 BE16 | feec80348b704a512a9086b55e6d4079b187cab986f428f433c24593a3c12645 |
| 528 B 计时版 | GYRO.TS6，每条 20 B，LE64 读取时刻（客体微秒）和六个 BE16 | ed8faf8b11cd80690239e1c18b981e7eb2cab9e4c90763ee18a625745edc6e1b |

从 zfc-prism-main 复跑。两种格式都使用 AX、AY、AZ、GX、GY、GZ 顺序。回归输出目录由脚本打印，包含三份独立 SD 回读、菜单截图及 summary.json。

```sh
.venv/bin/python -m zfc_prism build-gyro-card --firmware inputs/Z_fc_0181.bin --out outputs/phase3/gyro-guarded/ZFC/WL.PAT
.venv/bin/python ../zfc-qemu/tests/verify_gyro_qemu.py
.venv/bin/python -m zfc_prism build-gyro-card --firmware inputs/Z_fc_0181.bin --clocked --out outputs/phase3/gyro-clocked/ZFC/WL.PAT
.venv/bin/python ../zfc-qemu/tests/verify_gyro_qemu.py --clocked
```

主机工具保留源文件及既有输出。对 GYRO.BIN 须提供假设采样率；对 GYRO.TS6 则逐条保留相对于首个读数的实际间隔。两者均要求显式给定视频帧率、帧数，仅生成恒定帧率模型。首个样本在视频上的位置用 `--offset-us` 指定（默认零）；`--readout-us` 默认零。真实曝光、轴映射、偏置和同步误差仍需测量。单位换算取本卡配置的 ±4 g、±1000 °/s，输出 m/s² 和 °/s。[Gyroflow Protobuf 字段定义](https://github.com/AdrianEddy/telemetry-parser/blob/master/src/gyroflow/gyroflow.proto)

```sh
python3 tools/gyro_to_jsonl.py GYRO.BIN indexed.jsonl --sample-rate 100 --frame-rate 25 --frames 2
python3 tools/gyro_to_jsonl.py GYRO.TS6 clocked.jsonl --frame-rate 25 --frames 2
python3 tools/embed_gyro.py source.mov clocked.jsonl "$GYROFLOW_PROTO" clocked.mov
```

本次相机画面由 FFmpeg 合成，25 fps 是示例视频的帧率。计时版首个英语样本为 24690577 µs，八次读数跨度 2175 µs，全部落入模型第一帧，第二帧 IMU 数为零。由 MOV 反解的两个 gyrf 包保留全部八个时间戳及 48 个六轴分量。QEMU 三语均读到 `S=01\r\n`，两项告警均为零。Unicorn 在相同卡包字节上验证了正常读取、NACK、未完成事务和第八条短读，异常时不会新建采样文件。

### 录像期只读证据与后续标定

1. 先记录一次原厂录像开始、连续已知帧数和停止的事件轨迹。需要在同一时基上对应 IMU 的 data-ready 或 FIFO 新样本、视频帧事件、录像状态及最后一次关闭。保留片段、帧率、帧数、事件计数和起止计数器。这样能区分每帧、每批和仅写文件尾三种调用频率。
2. 录制模块通过离线门禁后，按前文的静止、向右偏航、向上俯仰、从机背看顺时针横滚序列采集同一段视频和原始六轴文件。每段之间停顿，并在画面中留下可辨认的起止标记。当前两个启动采样卡只覆盖挂卡后的短窗口。
3. 用静止段均值核对零偏和重力模长，用三个独立运动段核对主轴与符号。有已知旋转角度时，再对去偏角速度按实测时间积分核对尺度。记录同一可见运动在视频与 IMU 中的起止差，分别估计固定偏移与整段漂移。

## 录像期只读诊断方案（2026-12-11 21:49 CST）

### 现在相机可以提供什么

已有同一台 C 1.81 相机直出的 MOV/MP4 即可用于视频基线。如果希望新拍，用一张有剩余空间、没有项目 `ZFC/WL.PAT` 模块的普通存储卡，沿用当前正常录像设置录约 5–10 秒，正常停止，待存储卡读写指示灯熄灭。保留完整原片，记下所选帧率。将原片复制到电脑，提供文件路径即可。机主不需要制作 JSON 或操作调试器。原片提供逐帧显示时间、帧数及轨道类型。判断固件回调和传感器新样本需要独立同期证据。[尼康 Z fc 录像菜单](https://onlinemanual.nikonimglib.com/zfc/en/09-04.html)

### 观测什么，怎样判读

1. 主机先读取单视频流的显示帧 PTS、时基、实际帧数和文件 SHA-256。已有 gyrf、音频或时间码轨只作为轨道清单。只有原片时结果为 `movie_only`。
2. 机内事件采集端仍待验证。设计要求是在按下 REC 前开始观察，直至文件关闭之后结束。在同一微秒时基记录独立录像开始、带帧号的输出帧边界、候选 mux 入口命中、IMU 新样本事件、独立停止和文件关闭，并记录丢失数。需要从真实传感器或既有驱动取得 data-ready/FIFO 新样本证据。启动时的 I²C 读取、用户按键时间与相机屏幕计时各有独立含义。
3. 按帧边界分窗，末窗止于停止事件。逐窗计数，另列首帧之前和停止之后的候选命中，报告停止到关闭的间隔与相对视频 PTS 的最大偏差。总数相等但中间某窗缺失、相邻某窗多次的情况会保留下来。即使每窗一次，也仅能说明该次观测的频率一致。工程验收还需独立确认事件来源、帧号对应及时间偏差。
4. 出口格式为单个 JSON 对象，含 `movie_sha256`、`source`（synthetic/qemu/camera）、`clock_unit="us"`、`clock_domain="shared"`、`lost_events` 和按时排序的 `events`。每项含 `t_us` 和 `event`，独立 `frame` 事件另带从 1 开始的 `frame` 序号。事件名、边界的完整示例及反例见 [判读测试](../tests/test_movie_trace.py)。导出方须能证明同录配对和共同钟域。主机校验导出的绑定值，不会自行从两个文件推定同步。

### 已完成的离线验证与真机门禁

- QEMU 用未改动的原厂 EG 从冷启动观察至 InitTask 检查点。启动阳性对照命中一次，两个原厂日志路径和三个录像候选点均为零。两类告警均为零。该窗口未触发录像。原厂跟踪控制块在此时容量、计数、控制字均为零，缓冲区指针为空。
- 原厂 SD 写出例程可生成 `TRACE.BIN`。Unicorn 使用原厂写出指令、合成 RAM 和内存文件系统收集结果，核对了环形缓冲区回绕后的写出顺序。主机校验小端 8 B 头、每项 12 B 的任务表与 16 B 记录边界。原厂事件类型和本次录像的对应关系仍未知。检查器对这类文件只报告布局。
- 主机检查器和写出测试 8 项通过，覆盖非均匀帧间隔、非零起始 PTS、集中调用、停止后调用、丢事件、错误配对、主机文件只读及原厂环形记录。QEMU 观测与合成事件测试各有独立来源。
- 只有在模拟录像窗口内能证明只读采集端实际产生上述独立事件、通过丢事件测试，并完成拟上机方案的适用门禁后，才可给出机内事件采集操作。当前的 QEMU 外部观测依赖模拟器接口；归档的两份 gyro 卡在挂卡时读取短窗口。当前适用的机主操作仅为上一节的普通录像基线。

在 zfc-prism-main 下复跑，输入文件路径按本地情况替换。

```sh
.venv/bin/python ../zfc-qemu/tests/verify_movie_observer_qemu.py
.venv/bin/pytest -q tests/test_movie_trace.py
.venv/bin/python tools/check_movie_trace.py clip.MOV
.venv/bin/python tools/check_movie_trace.py clip.MOV --native-trace TRACE.BIN
.venv/bin/python tools/check_movie_trace.py clip.MOV --trace observer.json
```

### 336 帧原片的样本回调验证（2026-12-11 22:08 CST）

桌面原片 ZFC_7900.MP4 的 336 个视频包与解码帧 PTS 一一对应，解码和显示顺序一致。以下命令在主项目目录运行，QEMU 时间窗口测试另需 arm-none-eabi-gcc 与 arm-none-eabi-nm。

```sh
.venv/bin/python tools/replay_movie_callbacks.py ~/桌面/ZFC_7900.MP4
.venv/bin/python tools/verify_qemu_movie_callbacks.py ~/桌面/ZFC_7900.MP4
.venv/bin/python ../zfc-qemu/tests/probe_movie_service_qemu.py
```

- Unicorn 从只读原厂映像运行单样本与批量提交函数。单样本 336 次提交、336 次文件写服务调用；每批 8 个样本时为 42 次提交、42 次文件写服务调用。两个路径都实测到 336 次样本表入口，原片包长度、时长及写入内容摘要逐项或整体相符。容量不足反例为零次回调、零次写入。文件服务由内存后端接收。报告中的 reference_pts 来自原片。
- 单核 QEMU 台架按原片 PTS 产生窗口，由台架直接调用原厂样本表函数。外部 TCG 逐次记录入口，客体计数器在窗口首尾取时。正例每个窗口各一次。延迟反例保持所有包顺序和总数，第 169 帧窗口零次、第 170 帧两次。此测试验证跨帧错配的检出能力。窗口由台架生成，不能用其时间推算传感器曝光时刻。
- 双核原厂系统独立启动、挂载全新 FAT32 虚拟卡，在录像服务直接输入命令 2 和 3，间隔 12.053301 秒客体时间。两个命令均返回，复位函数一次、标志函数两次。两条提交路径及样本表入口均为零次，整张卡 SHA-256 前后一致。模拟器说明将照片及视频录制列在支持范围外。当前缺少经 REC 触发的连续编码样本、独立视频帧边界和最终关文件事件；本轮上机门禁仍开放。

## 照片 LUT 首轮验证

2026-12-11 按机主要求开始 M2。已将原厂 JPEG 消息处理链追到 IMPJPGEN 请求的 +0x14 描述符，还需辨认预编码像素平面、子采样、色域/范围、行跨度及有效期。预览侧在隔离内存复现了三个参数块的原厂传送，长度分别为 412、516、36 B。尚需实证 LVIIP 构建器如何填写这些字段并用于取景。[原厂坐标与证据](ZFC-C181-ADDRESS-MAP.md)

独立 RGB24 帧处理函数 `apply_lut17_rgb24` 接收表长以及调用方声明的缓冲区长度、宽高、跨度，逐行原地变换。测试生成 23×17 的合成 4:2:2 JPEG，只解码一次，两端使用相同 RGB24 输入，行尾填充 7 B，最后一行紧贴缓冲区末尾。恒等表保持 391 个像素全部一致，非线性表改变 391 个像素。相对 FFmpeg 四面体插值参考，两种输出最大 RGB8 通道差均为 0。另覆盖截短、非法跨度、零宽高、32 位尺寸溢出及短表，拒绝时缓冲区保持原样。相机 JPEG 编码前的真实输入格式尚待确认。

在主项目目录、ARM 工具链和 FFmpeg 可见的环境中运行：

```sh
.venv/bin/pytest -q -o junit_family=legacy --junitxml=outputs/phase3/photo-lut/verification.xml tests/test_photo_lut_frame.py tests/test_photo_isp.py tests/test_media_thumb.py::test_thumb_lut17 tests/test_phase3_media_files.py::test_lut_preview_and_grid
```

## 照片 LUT 虚拟卡与 JPEG 设备边界

- 读卡组件使用原厂文件接口加载严格 8.3 路径 `A:\ZFC\LUT.BIN`，分段读取至 EOF，表长为 17³×3 字节。关闭成功后才发布就绪状态；读错、计数异常、长度不符、缺文件、关闭失败时禁用。Unicorn 对短读及异常路径检查 SP 和 R4–R11。四张独立虚拟卡用归档常驻冷启动，核对 WL.LOG 和原文件字节。[读卡报告](../../zfc-qemu/.local/photo-table-x3ljbbh_/summary.json)
- 合并实验模块的 SHA-256 为 `94631c3233f3a1b18c7fa0f0768a3113250bc760943b7820c81d6665c9ed6072`，16,248 B。三个基址均核对重定位后的全部指令区和 WLCP 结构。QEMU 台架使用原厂描述符构造与参数转换函数，把独立的私有测试平面交给卡模块。假设格式为全范围 BT.601 NV16，两平面行跨度分别为 11、12 B。恒等表、非线性表、缺表分别改变 0、64、0 个分量字节；前两者相对浮点参考最大误差为 0、1。保护字节全部相同。仅卡初始化自动执行，像素函数由台架显式调用。同一模块另行完成英文、简中和繁中菜单冷启动，三次均为 S=01、未建模和复制拒绝告警均为零。[像素结果](../../zfc-qemu/.local/photo-worker-ycdkk5sy/summary.json) · [三语菜单回归](../../zfc-qemu/.local/photo-worker-ycdkk5sy/menus.json)
- Z30 同代方案给出了 NV16 假设的来源。本机型原厂指令已实证两个地址、两项宽高和两个候选跨度到寄存器的映射，机内色度顺序、范围及平面所有权仍待独立验证。[Z30 参考实现](https://github.com/WonderLantern/wonder-lantern-z30/blob/29b4e39b226bcb5cfd2a7835cb61739d4976831f/src/z30_extensions/host/photo_lut.py) · [C 1.81 字段映射](ZFC-C181-ADDRESS-MAP.md)
- 单独的整机探针从原厂启动，用 32×16 合成描述符运行参数转换与编码器配置。在默认关闭输入模型时，第一次外设写入即停在 0x24073000，未请求启用 DMA，没有 JPEG 输出。最终门禁要求补齐有依据的像素契约及设备行为，并在原厂拍照路径中核对从快门到文件关闭的编码结果。用于判定这些行为的输入应包含同一请求的描述符、带已知色块的原始两平面、提交/完成时刻和关联 JPEG。普通成片自身无法给出这些字段。当前实验模块不发布到实机。[整机设备诊断](../../zfc-qemu/.local/jpeg-setup-kcffvmu9/summary.json)

在主项目目录运行，ARM GCC、binutils、FFmpeg 和归档固件需可用。以下均为离线命令。

```sh
.venv/bin/python tools/verify_photo_table_qemu.py
# 从主项目运行统一检查。需准备原厂及归档常驻输入、QEMU、FFmpeg、ARM GCC 和 binutils。
# 本机临时工具链放在下列目录，系统已安装工具链时可省略第一行。
export PATH="$PWD/../zfc-qemu/.local/photo-toolchain/usr/bin:$PATH"
.venv/bin/python ../zfc-qemu/tests/verify_lut_qemu.py
```


### JPEG 提交与虚拟卡读回（2026-12-12）

- 原厂 IMPJPGEN 消息处理的 Unicorn 测试中，合成事件使同一组平面出现两次编码启动。参数转换只执行一次。后续接入必须避免在重复提交时再次套表。[消息与提交地址](ZFC-C181-ADDRESS-MAP.md#impjpgen-消息与重复提交2026-12-12)
- 独立对照分别检查默认模型、开启模型但仅配置、开启模型并提交空平面。默认在 0x24073000 停止，配置不触发采样，空平面在 0x24073404 被拒绝。两项预期拒绝与正常拍照输入、菜单的零告警检查分开记录。
- 合成输入仍由测试显式调用实验模块。原厂配置与启动函数把平面交给可选的 QEMU 模型。只提取有效像素，逐字节核对后交主机 FFmpeg 编码。测试借客体文件服务写入虚拟卡 ZFC/CHECK.JPG，关闭后从 FAT 读回，检查散列、首尾标记和解码误差。恒等表与缺表的 JPEG 字节相同，非线性表相对恒等表的解码分量最大差为 82，三组压缩前后最大误差均为 2。
- 用于这个实验的 8×4 平面无法验证真实像素排列、色彩范围、缓存同步和独占时段。快门事件、相机编码完成和原厂成片流程尚未贯通，不能用于装卡试拍。
- [同包验证索引](../../zfc-qemu/.local/photo-worker-0ur_vt4m/evidence.json) · [定向测试](../../zfc-qemu/.local/photo-worker-0ur_vt4m/jpeg-input-check.xml) · [JPEG 结果](../../zfc-qemu/.local/photo-worker-0ur_vt4m/summary.json) · [三语菜单](../../zfc-qemu/.local/photo-worker-0ur_vt4m/menus.json)

### 2026-12-12 · 主图资源观测

[Phase 4.1 审核报告](PHASE4-ML-PROBE-PLAN.md) 与 [操作清单](PROBE-ML-CHECKLIST.md) 适用于独立 PROBE-ML 包。位于 0x10216346 的观察点记录同次开机前 16 个编码任务，M 和 L 拍完才进版本页。保持原厂指针和像素，未启用别名或新的成片路径。模拟器结果不代表实拍池余量。

### 2026-12-12 · PROBE-ML 实拍结果

[实拍与超时分析](PHASE4-ML-PROBE-CAPTURE.md)。M 实拍字段与先前模拟布局不同。原始 PML1 头及若干行缺失，严格解析失败。禁止从 L 后续预览推定 L 主图资源余量。

### 2026-12-12 · [M8 v1 离线审核](PHASE4-M8-V1-PLAN.md)

独立包以实测 M 几何 4176×2784、双步幅 4224、间距 20668416 B 处理独立固定块。四行紧排后交给未改动的 nv65.S，L 及预览只读。91136 B 快照按 512 B 对齐，Clean 后写入并回读，WL.LOG 备份 M/L 事件。未部署或验证真实 M 成片。

### 2026-12-12 · [首张 M 青橙真机成片](PHASE4-M8-V1-ROUND1.md)
DSC_7916 的 11,136 对 LUT 采样零差异，JPEG MAE 0.362。提交前 2.331 s，写回 128.39 MB/s。L 实拍池 8 仅一块空闲，条件外推处理 4.144 s，继续只读。v1 结果字节极性有误，按原片、事件和池状态交叉核验。

### 2026-12-12 · [第二轮 M 双拍验收](PHASE4-M8-V1-ROUND2.md)
7919 主图抽样零差异，处理 2.991 s，7920 原色透传。池 8 归还后为 2，第二张时为 1。两轮 LUT 占 77.14% / 77.69%。[M8 v2 方案](PHASE4-M8-V2-PLAN.md) 提出同亮度复用离线候选，尚无真机提速结论。

### 2026-12-12 · [M8 v2 待审核](PHASE4-M8-V2-REVIEW.md)
状态字节零成功需要独立有效位、长度和事件闭合。逐事件记录最终私有配置、池查询与原因，条带保留四个阶段分布。已通过离线验证，未实拍。M8 仍用原 nv65.S，[等亮度优化](PHASE4-M8-EQUAL-Y-EVAL.md) 未合入。

### 2026-12-19 · M9 自适应查表
[构建、测试和限制](M9-ADAPTIVE.md)。使用每张照片 29 行 UV 选择 704 组以内的色度，保持 LUT65.BIN 和四面体插值结果。33,408 对历史实拍样本离线回放逐字节一致。对照 [Z30 预设](Z30-COMPARISON.md)，未取得新实机时延或连拍证据。
