# Phase 3 · Gyroflow 与 3D LUT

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
- 单独的整机探针从原厂启动，用 32×16 合成描述符运行参数转换与编码器配置。第一次外设写入即停在 0x24073000，未请求启用 DMA，没有 JPEG 输出。最终门禁要求补齐有依据的像素契约及设备行为，并在原厂拍照路径中核对从快门到文件关闭的编码结果。用于判定这些行为的输入应包含同一请求的描述符、带已知色块的原始两平面、提交/完成时刻和关联 JPEG。普通成片自身无法给出这些字段。当前实验模块不发布到实机。[整机设备诊断](../../zfc-qemu/.local/jpeg-setup-kcffvmu9/summary.json)

在主项目目录运行，ARM GCC、binutils、FFmpeg 和归档固件需可用。以下均为离线命令。

```sh
.venv/bin/pytest -q -o junit_family=legacy tests/test_photo_table.py tests/test_photo_isp.py tests/test_photo_lut_frame.py --junitxml=outputs/phase3/photo-lut/integration-check.xml
.venv/bin/python tools/verify_photo_table_qemu.py
.venv/bin/python tools/verify_photo_worker_qemu.py
.venv/bin/python tools/probe_qemu_photo_encoder.py
```
