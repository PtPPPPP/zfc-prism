# `zfc-prism` 开发交接文档（面向原生 Ubuntu 接续开发）
**2026-12-19 22:02 CST · M10 v3 真机连拍双 L 已通过，M11 多槽选择器代码就绪（交接 Codex 收尾）**　详见精简交接文档 [M11-HANDOFF.md](docs/M11-HANDOFF.md) 与 [AGENTS.md §7](../AGENTS.md)。M10 v3 真机归档 `outputs/phase4/camera-baseline/m10-v3-r1-20261219/`：`ER 4D391002`，零卡顿零重启，`published_m=2/quarantined=0/sample_mismatches=0`，第 1 张 `DSC_8108` Pool 8 `2.351 s` `mae_lut=1.20`（`error=2` 未误隔离），第 2 张 `DSC_8109` Pool 16 `0xDF2E0000` `1.823 s` `mae_lut=1.15`（`error=0`），`DCIM=795`。M11（[presets.py](src/zfc_prism/presets.py)、[m11_sel.c](src/media/m11_sel.c)、[m11.py](src/zfc_prism/loader/m11.py)、[fast_gate.py](tools/fast_gate.py)）已完成 L1/L2 及首轮 L3 UI 重绘定位，修复两遍隐藏重绘与 `0x10035E48` mock 后因额度收尾，尚未写卡（`/dev/sda1` `5AD1-6B03` 仍保持 M10 v3 完好）。

**2026-12-19 21:30 CST · M10 v3 已部署至 64 GB 测试卡（5AD1-6B03），待双拍验收 → 下一站 M11（历史记录）**　详见最新精简交接文档 [M10-HANDOFF.md](docs/M10-HANDOFF.md)。M10 v2 真机（`m10-v2-r1-20261219/`）双拍零卡顿零重启，间隔 `0.63 s`，抓到并发借走 Pool 8 引发 `error=2` 误隔离（`ER 4D391801`）。M10 v3（[m9.c](src/media/m9.c) `#ifdef M10` 忽略 bit 2 隔离 + [m10.h](src/media/m10.h) 4 槽缩略图过滤队列及每张独立 `x->start`）`2,057,296` B / SHA-256 `0ef7913002b17d1a1807607fe6ca9feb09b5caaeb620049ea67b9f3e5cdb4a55`，已过 L1 静态、L2 定向 `13 passed`、L3 QEMU 五场景（`8/8` 发布、`Pool 8/16`、`pri=[(0,40),(0,0)]`、`copy_reject=0`、`unmodeled=0`），已隔离 v2（`WL.V2P`/`M9.V2`/`WL.L2`）并只读校验写卡卸载（`outputs/phase4/m10/deployment-v3-20261219/verified.json`）。

**2026-12-19 21:10 CST · M10 v2 已获批装入 64 GB 测试卡（5AD1-6B03）（历史记录）**　旧 M10 v1 文件已于卡内隔离为 `WL.M10`/`M9.V1`/`WL.L10`；已写入 `ZFC/WL.PAT`（`2,057,152` B，`466735484fbe0d15ef559e08318d7b2ed27e3e3c2e59640100e590fdd434506e`）并复核卡上 `LUT65.BIN`（`eb118695...`），经 `O_DIRECT` 与只读重挂 `cmp`/`sha256sum` 一致，DCIM 790 文件未变，已安全卸载（见 `outputs/phase4/m10/deployment-v2-20261219/verified.json`）。阶段 B（M10 v1）归档 `outputs/phase4/camera-baseline/m10-r2-double-reboot-20261219/`：`DSC_8103.JPG`/`DSC_8104.JPG` 均完整解码且均已套用非线性 LUT（vs `LUT(preview)` MAE=`1.16`/`1.10`）；反汇编定位到 `DEBUGWDG`（双核优先级 `39`）与 `EXMCUSRV`（CPU0 `30`）被 M10 v1（CPU1 `16`/CPU0 `29`）饿死（重启前 `M9.BIN` 已覆盖，不完全排除次生 Pool 16 因素）。M10 v2 在 [m10.h](src/media/m10.h) 改用 `WORK_PRI=40` 与 ARM 模式 `chg_pri(0,40)`/`chg_pri(0,0)`，L1/L2（全量 `554 passed, 2 skipped, 0 failed`）/L3 QEMU 5 场景 + 冷启动 MMU 全过。

**2026-12-19 20:45 CST · M10 v1 阶段 A 真机首拍 L 全尺寸通过（历史记录）**　64 GB 测试卡（`5AD1-6B03`）实拍 `5568×3712` L 单张，屏显 `WL B4F F4 S2 C01 ER 4D391001 P4 T2`；已只读归档于 `outputs/phase4/camera-baseline/m10-r1-20261219/`（`M9.BIN` SHA-256 `87a9d749...`、`WL.LOG` `b6f9453d...`、`DSC_8102.JPG` `7,160,355` B / `d83c664a...`，`FFmpeg`/`Pillow` 完整解码为 `5568×3712` MPO/RGB、`mean_rgb=[77.94, 59.15, 43.40]`）。`read_m9.py` 退出 0：`lut_status=1`（`0x2611c878`）、`0/256` 采样失配、`codec_valid=1/status=0/bytes=6,039,175/event_bits=1`、**双核 `caller_cpu=1: 1872` 行 / `helper_cpu=0: 1840` 行**（`ready=1/joined=1`）、`palette=704`、**`prepare_us=20,720 µs` / `process_us=1,835,382 µs` / `elapsed_us=1,856,436 µs`（1.856 s，余量 1,623.6 ms）**、`orig_us=52,125 µs`、Pool 8 `2->1->2`（`error=0/quarantined=0`）。

**2026-12-19 20:38 CST · M10 已获批装入 64 GB 测试卡（5AD1-6B03）（历史记录）**　旧 M8 v2 已归档至 `outputs/phase4/camera-baseline/m10-before-deploy-20261219/` 并于卡内改名为 `WL.M2P`/`M8.V2`/`WL.M2`；已写入 `ZFC/WL.PAT`（`2,057,096` B，`69576c4b...`）与 `ZFC/LUT65.BIN`（`1,099,012` B，`eb118695...`），经 `O_DIRECT` 与只读重挂 `cmp`/`sha256sum` 校验一致，DCIM 787 个文件未变，已安全卸载（见 `outputs/phase4/m10/deployment-20261219/verified.json`）。

**2026-12-19 20:34 CST · M10 审核包已就绪（历史记录）**　已完成双核等待 / RTOS ABI / MMU `0x14426` / Pool 16 静态审计，全量 `pytest` **554 passed, 2 skipped, 0 failed**（`M10.wlcp` 与 `cli/ZFC/WL.PAT` 均未变，`2,057,096` B / SHA-256 `69576c4b1d0d5d739f9af4a05a679c0633e1ab599bbe8262ce22dc57cc7818fe`）。审核包 `outputs/phase4/m10/M10-review.zip`（SHA-256 `743c797838ac410ed1ed5a2a64192950edefa0ae40a7a03f1936646d2122f78c`）及 [审核报告](docs/PHASE4-M10-REVIEW.md) / [实拍清单](docs/M10-CHECKLIST.md) / [交接文档](docs/M10-HANDOFF.md) 已备妥。

**2026-12-17 02:21 CST · M1 Phase 3B：录像生命周期 `G1` 陀螺仪遥测卡离线全过**　新增 [gyro_rec.c](src/media/gyro_rec.c)（1,976 B Thumb-2）、[gyro_rec.py](src/zfc_prism/loader/gyro_rec.py)、[build_gyro_rec.py](tools/build_gyro_rec.py)、[verify_gyro_rec_qemu.py](tools/verify_gyro_rec_qemu.py) 与 `zfc_prism build-gyro-rec`：挂载录像开始 `0x102874D4`、MP4 样本 `0x10449D06`、头部收尾 `0x102EC940` 与版本页 `0x104D030C`，录像期间零 SD I/O 仅写私有 DRAM 环形区（20 B `GYRO.TS6`），进版本页导出 `GYRO.TS6`/`GYRO.INF`/`WL.LOG`。`G1.wlcp` `86,092` B（SHA-256 `4e734236...`），L2 [test_gyro_rec.py](tests/test_gyro_rec.py) 5/5（联合 28 passed, 2 skipped），L3 QEMU 通过（`ER=0x47310000`/`0x4731100C`，`unmodeled=0`/`copy_reject=0`）。**仅离线仿真，真机录像标定待 SD 卡。**

**2026-12-17 02:09 CST · 合一 `M9 + LV1` 统一卡与 `build-lut-card` CLI**　新增 [lut_combo.py](src/zfc_prism/loader/lut_combo.py)、[build_lut_combo.py](tools/build_lut_combo.py) 与 `zfc_prism build-lut-card`（`--mode combo|m9|lv1`、可选 `--cube` / `--no-lvlut`）：共享版本页一次导出 `M9.BIN`、`LVREF.BIN` 与 `WL.LOG`（`M91`），`COMBO.wlcp` `1,204,228` B（SHA-256 `ca3da548...`）。通过静态、[test_lut_combo.py](tests/test_lut_combo.py)（联合 6 套 `pytest` 52/52 通过）与 [verify_lut_combo_qemu.py](tools/verify_lut_combo_qemu.py) QEMU 冷启动（`ER=0x434C1202`/`0x434C1102`，256/256 精确匹配、`unmodeled=0`/`copy_reject=0`）。**仅离线验证，待有 SD 卡后上机实测。**

**2026-12-14 22:20 CST · Task B：LV1 实时取景 LVIIP/LVMIPU 参数重定向与参考导出**　新增 [lv_lut.c](src/media/lv_lut.c)、[lv_lut.py](src/zfc_prism/loader/lv_lut.py)、[build_lv_lut.py](tools/build_lv_lut.py) 与 [fit_liveview_lut.py](tools/fit_liveview_lut.py)：Hook `0x100AA71A`（`0x100AADD6` 之后）无损读取原厂表至 `A:\ZFC\LVREF.BIN`（`4,096` B），仅将瞬态 `mipu_desc` 槽位指向 `A:\ZFC\LVLUT.BIN`（`5,120` B）。`LV1.wlcp`（`17,640` B，SHA-256 `cf326015...`）已过静态重定位、[test_lv_lut.py](tests/test_lv_lut.py)（含 Unicorn real `0x100AA6E8 -> 0x100C9092 -> ISP MMIO` bank 0/1）与 [verify_lv_lut_qemu.py](tools/verify_lv_lut_qemu.py) QEMU 冷启动（49/49 `pytest` 通过，`no-lvlut` `0x4C562000` / `with-lvlut` `0x4C561001`）。**仅离线仿真验证；硬件寄存器位打包精度待真机抓回 `LVREF.BIN` 后对照标定。**

**2026-12-14 22:14 CST · Task A：M9 多张连拍 + SD 动态 `LUT65.BIN` 离线门禁全过**　新增 [m9.c](src/media/m9.c)、[m9.py](src/zfc_prism/loader/m9.py)、[build_m9.py](tools/build_m9.py) 与 [read_m9.py](tools/read_m9.py)（冻结的 `M8 v2` 零改动）：开机从 `A:\ZFC\LUT65.BIN` 动态读取 `1,099,012` B `NV65` 表，解除“仅首张 M 生效”限制（支持 Pool 9 三槽位轮换与 `event_bits & 1`），版本页导出 4,096 B `M9.BIN`（含 16 条拍摄记录与 256 对采样校验）。`M9.wlcp`（`1,186,668` B，SHA-256 `53d0a104...`）通过静态重定位、[test_m9.py](tests/test_m9.py) Unicorn 与 [verify_m9_qemu.py](tools/verify_m9_qemu.py) QEMU 冷启动（45/45 `pytest` 通过，`no-lut` `0x4D392000` / `multi-cube` `0x4D391002`、256/256 抽样零误差）。**仅离线仿真验证，尚未真机实拍。**

**2026-12-14 21:50 CST · M8 v2 首次真机实拍通过（DSC_7947 / DSC_7948）**　64 GB 测试卡装入 [M8-v2.wlcp](outputs/phase4/m8-v2/M8-v2.wlcp)（SHA-256 `61e802ba...`）后完成双拍，屏显 `WL B33 F4 S2 C01 ER 4D381008 P4 T2`，双日志与原片只读归档于 `outputs/phase4/camera-baseline/m8-v2-r1-20261214/`。`read_m8.py` 退出 0：首张 M `DSC_7947`（4176×2784）`0/11,136` 错误、`jpeg_mae=0.296`、`mae_against_source=10.736`、`codec_valid=1/status=0/bytes=3,293,330`、Pool 8 `2->1->2` 平衡；全帧 `2,643.8 ms`（余量 `836.1 ms`），696 条带揭示多出的 ~0.64 s 为全帧均匀 RTOS 抢占而非单点阻塞；第 2 张 `DSC_7948` 干净透传并实测到 `event_bits=3` 与 Pool 8 `free=1/reclaim=2`。同日已完成 Liveview `LVIIP`/`LVMIPU` 构造链测试（[test_photo_isp.py](tests/test_photo_isp.py)）与 Adobe `.cube` -> `NV65` 编译器（[nv65_table.py](tools/nv65_table.py)）。

**[2026-12-12 20:14 CST · Phase 4 离线决策](docs/PHASE4-SCALE-AND-SIMD-EVAL.md)**　推荐 M 主图先核实路径、池 1 和等待预算，L 专用池次之。原厂启动禁止 CP10/11，直接使用 NEON/VFP 不安全。无新包、无实卡操作，等机主选择目标。

**[2026-12-12 20:01 CST · DMA640 v3 实拍 DSC_7912](docs/DMA640-V3-HARDWARE-7912.md)**　首张真实青橙 640×424 预览验证通过，ER 64030001，双日志一致。实测 60.980 ms，L 线性外推 4.534 s。保留 LDMIA，未启用别名。测试卡已卸载。
 
**2026-12-12 19:57 CST · DMA640 v3 已批准并部署至 64 GB 5AD1-6B03**　直接回读及只读重挂验证一致，已卸载。基线 602 张。回卡用 /usr/bin/python3 outputs/phase3/dma640-v3/deployment-20261212-195601-Bfdb/collect.py。待实拍，以下为历史记录。

**2026-12-12 19:38 CST**　[DMA640 v3 待审核](docs/PHASE3-DMA640-V3-PLAN.md)　4 行 LDMIA 暂存接原 nv65.S。离线 475 项通过，v3 五次 QEMU 通过。审核包位于 outputs/phase3/dma640-v3/。未装卡，尚无实机测速。获批后按 [单张清单](docs/DMA640-V3-CHECKLIST.md) 取原片与双日志。

**[2026-12-12 19:24 CST · DMA640 v2 实机 DSC_7911](docs/DMA640-V2-HARDWARE-7911.md)**　ER 64020001，640×424 彩条 8,480/8,480 位置无异常。三项探针完成，B 源比私有区慢 38.56 倍，优先验证对齐宽读取。以下为此前记录。

**[2026-12-12 19:19 CST · DMA640 v2 已获批装卡](outputs/phase3/dma640-v2/deployment-20261212-191855/verified.json)**　仅 64 GB 5AD1-6B03，直接及只读重挂回读一致，已卸载。旧文件保留为 DMA640.V1 和 WL.D1。待新原片与双日志，回卡时用同目录 collect.py 归档，查 flags 和 completed。尚未验证实机彩条可见性。下文为历史记录。

**[2026-12-12 19:15 CST · DMA640 v2 待审核](docs/PHASE3-DMA640-V2-PLAN.md)**　原有 345 项与 20 次冷启动、新增 65 项与 5 次冷启动均通过。仅在私有区生成 640×424 彩条，三项探针共 20 ms，保留 80 ms 全局回退。批准后才可部署，须先隔离 v1 日志。使用 tools/read_dma640_v2.py 核验。 以下为此前记录。

**[2026-12-12 19:02 CST · DMA640 首拍](docs/DMA640-HARDWARE-7910.md)**　ER 64000003，128/424 行，累计 81,945 µs。验片支持原图回退。未执行最终 Clean，未发布目标，DMA 可见性未判定。以下为历史记录。

**[2026-12-12 18:58 CST · DMA640 已批准并装卡](outputs/phase3/dma640/deployment-20261212-185703/verified.json)**　仅 64 GB 测试卡 5AD1-6B03。直接回读和只读重挂校验一致，已安全卸载。三次 v3 归档已核对。旧日志保留为 WL.V3 和 LBCPU.V3。待原片、屏显和新日志，使用 tools/collect_dma640.py 与装卡前 600 张清单对照。硬件 DMA 可见性待实拍。下文保留审核时记录。

**[2026-12-12 18:53 CST · v3 真机 3/3 已归档](docs/CPU640-V3-HARDWARE.md)**　21/21 组完整，无超时，签名一致。照片切片 L 外推中位数 65³ 为 3.011 秒、33³ 为 3.760 秒，最慢分别 3.665 和 4.533 秒。DMA640 仍待机主审核，未写卡。下文为历史记录。

**[2026-12-12 18:51 CST · v3 真机 2/3](outputs/phase3/camera-baseline/cpu640-v3-20261212-1851/result.json)**　ER 6B030000 P4 T2，双日志一致，7/7 完成且签名通过。65³ 照片切片仍为 2,797 µs，33³ 从 3,285 增至 4,211 µs（+28.2%）。待第 3 次冷启动，DMA640 未装卡。

**2026-12-12 18:48 CST · [DMA640 离线审核](docs/PHASE3-DMA640-PLAN.md)**　基线 309 项及 16 次冷启动通过，新增 36 项及 4 次 QEMU 冷启动通过。仅一次 640×424 任务，80 ms 预算。未写卡。v3 仍只有 18:28 一次实机归档，待另外两次冷启动及机主审核。真机 JPEG 可见性未验证。

**2026-12-12 18:28 CST · [v3 首次真机对照](docs/CPU640-V3-HARDWARE.md)**　ER 6B030000，七组完整。实拍切片 65³ / 33³ 分别 2,797 / 3,285 µs，L 外推 3.011 / 3.536 秒。优先复测 65³，规格未锁定。下文为此前记录。


**2026-12-12 18:26 CST 装卡更新**　机主授权将审核版 CPU640 v3 写入 64 GB exFAT 卡 5AD1-6B03。直接读回和只读重挂核对一致，已卸载。下文待审核状态为装卡前记录。待首次实机测试，使用新生成的 ZFC/LBCPU.BIN 和 ZFC/WL.LOG。

v2 备份在 outputs/phase3/camera-baseline/cpu640-before-v3-20261212-182630。卡上旧结果改名 WL.V2 和 LBCPU.V2。解读本轮使用 tools/read_lut_v3.py LBCPU.BIN --log WL.LOG --hardware。


## 2026-12-12 16:38 CST · CPU640 v3 待审核

[七组基准与判定](docs/PHASE3-LUT33-BENCHMARK.md)。原图拷贝及两种表各三组，统一 160×120，独立子预算与累计 100 ms。选择 33³ 硬截断参加对照。全量 309 项无跳过，原 6 次、v2 5 次、v3 5 次 QEMU 冷启动通过。未写卡，未确认 v3 真机耗时与最终规格。

outputs/phase3/lut-bench-v3/CPU640-v3-review.zip 共 717,113 B，SHA-256 0e99166a988660ce9f8aebe55107e3296a6b5c7cf3d8e661864c354e10e9fa17。模块 1,289,648 B，SHA-256 800f14173ecd4fead682fce6c9d9e522338f4a0973a7af408d4575956ddd043a。待审核后独立卡采集。用 tools/read_lut_v3.py LBCPU.BIN --log WL.LOG --hardware；画质复核后才声明 --visual-33 pass 或 --better-65。


## 2026-12-12 16:17 CST · CPU640 v2 首次真机回读

[实机结果与边界](docs/CPU640-V2-HARDWARE.md)。ER 6F20004A，exFAT 双日志校验通过。随机输入每像素耗时为平滑的 5.54 / 5.70 倍，640 平滑仅生成 288 行。建议优先比较 33³。时钟频率、内存属性与 DMA 仍未确认。下文为此前记录。


## 历史记录（2026-12-12 16:14 CST）

机主已授权在 64 GB exFAT 卷 5AD1-6B03 上安装 [CPU640 v2](docs/CPU640-V2-REVIEW.md)。审核快照在 outputs/phase3/lut-bench-v2/CPU640-v2-review.zip。卡上 ZFC/WL.PAT 1,102,576 B，直接读回及只读重挂逐字节相符，SHA-256 0f408f30ab692381ef970ef6edb8d26068b9c73206e74f6bfb7ed2bbc86c4120。已卸载。

旧卡包与 S=05 归档于 outputs/phase3/camera-baseline/cpu640-before-v2-1614。旧模块读回正确，该次加载 CRC 拒绝原因未定。待机主记录本次 WL、ER，归档 ZFC 两份日志后运行 tools/read_lut_v2.py LBCPU.BIN --log WL.LOG。仅能取到摘要时用同一脚本读 WL.LOG。未取得 v2 实机结果。


## 历史记录（2026-12-12 15:57 CST）

64 GB 卡实机 CPU640 首次运行，WL B1B F4 S2 C01 ER 6F000004 P4 T2。WL.LOG 为 S=01，无 LBCPU.BIN。处理块后触及软件预算，无法得出纯处理时长。归档 outputs/phase3/camera-baseline/cpu640-20261212-1557。建议保持原预算，分开记录准备耗时、处理耗时与完成行数。

## 历史记录（2026-12-12 15:55 CST）

32 GB 卡在机内未挂载，改用机主指定的 64 GB exFAT 卡（5AD1-6B03）。卡上原无 ZFC 目录。保留原文件系统与照片，仅新增 ZFC/WL.PAT。同步后直接读回 1,100,792 B，与 CPU640 审核包一致。待空闲进固件版本页一次，记录 WL、ER，检查本轮 ZFC/LBCPU.BIN、WL.LOG。

## 历史记录（2026-12-12 14:29 CST）

32 GB 卡在相机上无法访问或格式化，WL B0A F0 S0 C00，ER 00000000 P0 T0。文件系统未挂载，未产生 CPU640 计时。电脑只读复核文件系统与模块哈希通过，无 WL.LOG 和 LBCPU.BIN，已卸载。先用已知正常卡验证机身挂载，保留 JP5 原卡。

## 历史记录（2026-12-12 14:24 CST）

机主选择 CPU640。独立 32 GB 测试卡（5C19-1C12）仅放置 ZFC/WL.PAT，1,100,792 B，卸载后只读重挂，逐字节一致，已卸载。SHA-256 `998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254`。未改 JP5 卡。
待首次真机计时。空闲时进入固件版本页一次，记录 WL、ER，再取回本轮 ZFC/LBCPU.BIN 和 WL.LOG。下一轮开机前分别归档。见[测速流程](docs/PHASE3-LUT-BENCHMARK.md)。

## 历史记录（2026-12-12 13:57 CST）

[CPU640 与 NV65](docs/PHASE3-LUT-BENCHMARK.md)。稳态 29.00 次/像素，实机耗时未知。旧版 71 项和 6 次冷启动保持通过，另 23 项和独立基准 QEMU 默认三语超时路径、控制时钟成功路径通过。隔离产物 `outputs/phase3/lut-bench/review-only/CPU640.wlcp`，1,100,792 B，SHA-256 `998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254`。
等待用户审核，未部署、未改第五版。只计私有合成 CPU 与 Clean，不接 DMA。暂缓大图池与原地改写，后续按实机 CPU 时间和独立小图 DMA 证据再决策。核验本次记录用 `.venv/bin/python tools/read_lut_bench.py <文件>`。

## 历史记录（2026-12-12 13:38 CST）

[离线副本实验](docs/PHASE3-MEDIA.md#jpeg-独立副本实验)通过 71 项定向测试和 6 次冷启动。模拟器中一次准备可供三次提交，未写原图。离线模块没有相机回调，未装卡。JP5 保持原样。
[模拟内存记录](docs/ZFC-C181-ADDRESS-MAP.md#jpeg-内存映射与分配边界)显示 L 双平面连续副本 39.42 MiB，超过两个通用池各自的总容量。M 两种假设跨度仅在空闲 QEMU 中验证分配。下一步优先查专用图像缓冲的申请、同步和归还，评估小尺寸处理预算。勿把模拟器的缓存属性、指令数当作真机数据。

## 历史记录（2026-12-12 13:27 CST）

第五版[色卡回传](outputs/phase3/camera-baseline/observer-v5-7909/profile.json)通过原阈值，支持本次 JPEG L 全范围 8 位 NV16，无需补拍。37 项定向测试通过。卡未改动。
主图准备发生在提交循环外。模拟事件下同一任务可多次提交，0x42181803 可提前通知。见[地址与生命周期](docs/ZFC-C181-ADDRESS-MAP.md#jpeg-双路径与第三版机内观测)。下一步确认原厂缓存同步、平面所有权和占用时段。BT.601 仍为离线假设，不能据此直接写相机缓冲区。

## 历史记录（2026-12-12 13:21 CST）

[第五版实机回传](outputs/phase3/camera-baseline/observer-v5-7908/profile.json)已归档。DSC_7908.JPG 亮度全范围，排列支持 CbCr 4:2:2，色度范围差距仅 0.455，未通过 1.5 判据。不要调低门槛。既有 ARM LUT 在样本副本上的两组测试通过。
仍用第五版，下一次单拍 [JP5 色卡](tools/jp5-chart.html)。将新 JP5_01.BIN 和原始 JPEG 单独归档，用 tools/check_photo_samples.py 核对。继续调查帧生命周期、DMA 缓存同步及取景路径。

## 历史记录（2026-12-12 13:17 CST）

已将[第五版](outputs/phase3/photo-observer-v5/ZFC-JPEG-observer-v5.zip)写入原卡、同步、回读并卸载。2192 B，SHA-256 `2473c99ba768bf9a59b828d994ecef2bce7b1a47ed7016fdcb0feecb849ed827`。65 项定向测试及六次合成输入冷启动通过。照片与旧日志保持原样。
待真机同次开机单拍，按[第五版操作](docs/PHASE3-MEDIA.md#jpeg-参数诊断卡)收集 JP5_01.BIN 和对应原始 JPEG。先归档再执行 `.venv/bin/python tools/check_photo_samples.py JP5_01.BIN DSC_xxxx.JPG`。第五版每次开机只采第一张符合条件的主图，换次开机会重用文件名。未确认 DMA 时序，禁止据此直接写图像。

## 历史记录（2026-12-12 13:06 CST）

第四版实机 4A4E090B。JP4_0B.BIN 与 DSC_7907.JPG 已归档并严格解析。四组输入和 IMPJPGCO 的八个参数字段全部配对，另有三次 EXIF 宽度读取。四组复用同一描述符，不能按指针单独去重。[配对报告](outputs/phase3/camera-baseline/observer-v4-7907/verified-pairs.json) · [状态说明](docs/PHASE3-MEDIA.md#第四版实机结果与屏幕字段)

无需重复本轮试拍。下一步仍需核对像素内存格式、范围及 CPU/DMA 的使用时间，不能将参数准备间隔当成安全写入窗口。当前卡只观察参数，不修改图像。

## 历史记录（2026-12-12 13:02 CST）

第三版三张 JPEG 对应屏显 4A360815。JP3_15.BIN 头为零条，内容比对失败。仅将 21 条恢复记录视作候选，见[原始坐标与双路径](docs/ZFC-C181-ADDRESS-MAP.md#jpeg-双路径与第三版机内观测)。第四版加入 IMPJPGCO 参数准备观测，已授权写卡并正常卸载。待同次开机先看版本页、退出单拍一张、再看版本页，回传 JP4_*.BIN、WL/ER 和原片。[操作与校验](docs/PHASE3-MEDIA.md#jpeg-参数诊断卡)

## 历史记录（2026-12-12 12:52 CST）

第三版首轮实机屏显 4A300900，JP3_00.BIN 是完整零记录。DSC_7903.JPG 和文件已存入 outputs/phase3/camera-baseline/observer-v3-7903/。本轮只验证了实机空文件导出。B0F 无法证明曝光时卡包已就绪。沿用第三版，在同一次开机先确认版本页、退出拍摄、再进页，比较 ER。见[同次开机对照](docs/PHASE3-MEDIA.md#jpeg-参数诊断卡)。

## 历史记录（2026-12-12 12:48 CST）

第二版实机 ER 4A320407，卡上 JPGOBS.BIN 却只有 16 B、零条事件。原件归档于 outputs/phase3/camera-baseline/observer-v2-7902/。机主同次开机多次进版本页，未证实缺失原因。第三版经授权写入并核回 3,936 B，SHA-256 `9b8c3b22070ee7789b634d9a2652b127346c9d21e0b5630c597cf04c50189e15`。已正常卸载。

待机主单拍一张并进版本页一次，读取最新 JPEG、屏幕 WL / ER 及所有 JP3_*.BIN。保留的 JPGOBS.BIN 属于上轮。第三版尚无实机结果。[读回判据](docs/PHASE3-MEDIA.md#jpeg-参数诊断卡) · [第三版](outputs/phase3/photo-observer-v3/ZFC-JPEG-observer-v3.zip)

## 历史记录（2026-12-12 12:39 CST）

首版卡上 WL.LOG 为 S=01，机主确认拍摄后进了版本页，未见 JPGOBS.BIN。首版零条目会直接返回，暂不能定位原因。原片 DSC_7901.JPG 与日志已归档 outputs/phase3/camera-baseline/observer-v1/。第二版已获授权替换卡上 ZFC/WL.PAT，读回 2,332 B，SHA-256 `c8acd659e4d284e924de785b3b9bf0fdc04c89c86c850d34b808d5fba50cf1b7`。[第二版说明](docs/PHASE3-MEDIA.md#第二版-jpo2) · [测试包](outputs/phase3/photo-observer-v2/ZFC-JPEG-observer-v2.zip)

下一步核对机主第二次试拍的 ER 状态照片、JPGOBS.BIN、原片及日志。旧 WL.LOG 保留在卡上，单凭内容不能证明第二版已运行。第二版只验证到模拟三层，未实机验收。

## 历史记录（2026-12-12 12:26 CST）

第一份 JPEG 参数诊断卡已完成三层离线验证。[单文件压缩包](outputs/phase3/photo-observer/ZFC-JPEG-observer.zip)只含 `ZFC/WL.PAT`，1,868 B，SHA-256 `c23ea408d10bac8d800d90b625a0f4aec77729a54558fde986fd78490d971109`。不要使用旧的 outputs/card 目录。只记录参数，不读写像素。打开固件版本页会导出 `ZFC/JPGOBS.BIN`，无需升级。

下一步由机主在 C 1.81 已装指定常驻的机身做一次单张 JPEG 试拍。详见[操作与回传](docs/PHASE3-MEDIA.md#jpeg-参数诊断卡)。[五次冷启动](../zfc-qemu/.local/photo-observer-e8vfa70c/summary.json)使用合成参数和原厂菜单，未模拟物理快门或硬件编码完成。诊断卡没有 LUT 处理，现有照片 LUT 实验模块仍未发布。

## 2026-12-12 12:16 CST · 上游复用与既有台架

机主指定优先复用 [PuzzleFF/zfc-patchkit](https://github.com/PuzzleFF/zfc-patchkit/tree/35983cf8d19f0e99e2258b5f181f94a641593203)。画幅采集、菜单、遮罩、斑马纹和录像参数先查[配方对照表](docs/ZFC-C181-ADDRESS-MAP.md#patchkit-v2)。原厂及归档常驻文件各匹配 48/48 个窗口。上游方案构建整份 EG，本项目继续使用已刷常驻和 SD 模块。下文旧清单中的重复定位任务以对照表为准。

照片优先查 P3/W2 中的采集、宽高及回放处理，核对能否关联到同一个 IMPJPGEN 请求。P2 的快门声和 P8 的取景遮罩各有独立用途。暂未找到能替代机内图像平面观测的上游证据。未构建或发布新卡。

按机主要求转入照片 LUT（M2）。录像 M1.1 保留未验项。机主目前无需重录或换卡。

- **录像输入与回放**。Z fc C 1.81 原片 ZFC_7900.MP4 为 336 帧，时长 11.2112 秒。原厂封装器单包提交和每 8 包批量提交均记录 336 次样本表更新；容量拒绝时零次。[逐样本记录](outputs/phase3/movie-observer/87710b19dd0c10fa6773a4803788e584ca1cced3184d449bdbf6b207e7a25a72/sample-replay.json)
- **录像离线验证边界**。QEMU 台架延迟一个样本后，第 169、170 帧分别记录零次、两次。完整原厂系统挂载虚拟卡，两次服务命令间隔 12.053301 客体秒，样本提交为零，卡内容前后相同。尚缺从 REC 到关闭文件的独立事件记录。命令及输入说明见[录像验证](docs/PHASE3-MEDIA.md#336-帧原片的样本回调验证2026-12-11-2208-cst)，本地保留了[窗口报告](../zfc-qemu/.local/movie-callbacks-t4s8oev5/summary.json)和[整机报告](../zfc-qemu/.local/movie-service-7bsxu6xa/summary.json)。
- **照片 LUT**。16,248 B 实验模块通过 45 项定向测试和三语菜单回归。QEMU 用 8×4 合成平面，台架显式调用模块，执行原厂配置和启动函数。主机 FFmpeg 编码后经客体文件接口写入虚拟卡。恒等与缺表成片逐字节相同，非线性表改变全部 64 个输入分量字节。[验证索引](../zfc-qemu/.local/photo-worker-0ur_vt4m/evidence.json) · [读回结果](../zfc-qemu/.local/photo-worker-0ur_vt4m/summary.json) · [复跑命令](docs/PHASE3-MEDIA.md#照片-lut-虚拟卡与-jpeg-设备边界)
- **接入限制**。原厂消息 0x42181C01 在模拟事件下可对同一平面重复编码，参数准备只执行一次。采集应按请求区分首次提交与重试。仍缺同一请求的真实像素格式、可写时段和缓存同步证据。应先验证只读采集，再考虑改写相机图像。未注册拍照回调，未验证快门到原厂成片。M2.1/.2/.3 仍开放，默认卡目录仍是 784 B 陀螺仪模块。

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
git clone https://github.com/PtPPPPP/zfc-prism.git zfc-prism-main
cd zfc-prism-main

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

# 4. 验证环境与原厂底包
python -m zfc_prism verify-env
python -m zfc_prism recon --firmware inputs/Z_fc_0181.bin --out outputs/recon.json
```

接下来按 [QEMU 换机还原与验证](integrations/zfc-qemu/README.md) 恢复同级的 `zfc-qemu`，准备原厂 EG 并验证启动和菜单。两个项目的目录名须与示例一致。完整 Python 回归命令为 `pytest -v`，部分媒体测试另需 [媒体工具及输入](docs/PHASE3-MEDIA.md)。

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

### 2026-12-12 · Phase 4.1 只读主图探针待审

[审核报告](docs/PHASE4-ML-PROBE-PLAN.md) · [M → L 清单](docs/PROBE-ML-CHECKLIST.md)。PROBE-ML.wlcp 6,416 B，SHA-256 `32c9f2c7a2aff01fdd34638e946828d6232684a12d3e5d24dde041ae99152426`。隔离完整测试 496 通过，新增 5 次 QEMU 冷启动通过。包在 outputs/phase4/probe-ml/，未部署。
池 8/9 在配置 2 下都为 0x14422，未见别名。硬件启动异步，任务函数等待并可能重试，异常归还未获保证。只采集元数据，首次非空版本页导出 PRBML.BIN 和 WL.LOG。暂缓池 1 大块，禁止原地和 VFP/NEON。

### 2026-12-12 · PROBE-ML 已批准并装卡
[回读证据](outputs/phase4/probe-ml/deployment-20261212-204110-ksmy/verified.json) · [上游等待补查](outputs/phase4/probe-ml/deployment-20261212-204110-ksmy/UPSTREAM.md)。仅 5AD1-6B03，已安全卸载。回卡用同目录 dcim-before.json 差分，归档两张原片和 PRBML.BIN、WL.LOG，再执行 tools/read_probe_ml.py。1801 同步路径传入 5000，超时会释放任务描述符。1802 默认 1000，非本 Hook。尚未收到 M/L 实拍。

### 2026-12-12 · PROBE-ML 已回卡，部分解码

[实拍报告](docs/PHASE4-ML-PROBE-CAPTURE.md)。ER 4D4C0008，卡已卸载，新增两 M 一 L。双日志不满足完整校验，L 主图记录全零。M 受约束恢复，4224 双步幅、UV 间距 20668416 B，池 1 装不下原间距，池 8/9 各闲两块。先解决导出可靠性，未改模块。

### 2026-12-12 · M8 v1 待审核，未装卡

[审核报告](docs/PHASE4-M8-V1-PLAN.md) · [操作清单](docs/M8-V1-CHECKLIST.md)。独立包 outputs/phase4/m8-v1/M8-v1-review.zip，WLCP 1,358,180 B，SHA-256 `e380724817f0e0875547831fd7ffd7c21a70009d8deca098fa3eec7ff7589a9b`。515 项通过，6 次新包 QEMU 冷启动及 18 组旧回归。新日志 M8.BIN 和 WL.LOG，使用 tools/read_m8.py。只处理同步 1801 的首个 M 候选，L 只读。提交丢失终态不能提前归还，归还锁忙进入待还。短于 3.5 s 的软件检查不保证任意抢占下的硬实时性。实拍须另行审核。

### 2026-12-12 21:37 CST · M8 v1 已部署，首轮待回卡

[回读证据](outputs/phase4/m8-v1/deployment-20261212-213730-Sypt/verified.json)。仅 5AD1-6B03，已卸载。旧文件改名 WL.PML、PRBML.OLD、WL.PMP。按同目录 dcim-before.json 对比路径，归档首轮 M、L 原片与 ZFC/M8.BIN、WL.LOG，运行 tools/read_m8.py。首轮耗时、借还、日志完整性与成片验收通过后方可第二轮快拍。

### 2026-12-12 · [M8 v1 实拍首轮验收](docs/PHASE4-M8-V1-ROUND1.md)
DSC_7916 的 M 青橙通过，DSC_7917 的 L 原色透传。池 8 已还，日志无异常零行。4D388008 为本次结果极性误报，v1 的成功码同样不能单独采信。
第二轮限同卡冷启动快速双拍 M，第一张才有处理资格。回卡先核对原片和双日志。原版解析器的 MPO 首帧读取和状态 8 诊断方法见报告。未重打包。

### 2026-12-12 · [M8 v1 第二轮已验收](docs/PHASE4-M8-V1-ROUND2.md)
7919 青橙、7920 原色。7918 提前 85.37 s，无本轮配套事件。两次编码未重叠。首张错误极性不改变准入，模拟换源及同源均只借还一次。
[下一版方案](docs/PHASE4-M8-V2-PLAN.md) 尚未实现或装卡。先修状态有效位与极性，再补第二张配置和探针计时证据。保留 65³、3.48 s 提前截止与 L 只读。

### 2026-12-12 · [M8 v2 待审核](docs/PHASE4-M8-V2-REVIEW.md)
outputs/phase4/m8-v2/M8-v2-review.zip 与 .sha256 已核对，未装卡。529 项通过，既有 18 项回归及 v2 七次 QEMU 冷启动通过。新版本只认可匹配完成后的有效零状态、非零长度与完整事件链。
M8.BIN 104448 B，M82 文本保留前两张主图。tools/read_m8.py --photos 支持 MPO 配对并保留旧版状态。每次开机仍只尝试首个 M，L 只读。
两轮 v1 不足以区分降频、争用和抢占。等亮度候选仅在 outputs/phase4/m8-v2/lab 离线运行，不得装卡。后续部署需另行批准。

### 2026-12-19 · M9 自适应查表离线候选
[实验与复现](docs/M9-ADAPTIVE.md) · [Z30 功能对照](docs/Z30-COMPARISON.md)。仅独立 M9 显式启用。CLI 与三语仿真输入 SHA-256 为 `91ae6bd15cea188b260bccb21794757589952fd3956e9d5fe6fb0ec79790a8bb`。原版行为保留，池 8 余量为 1 仍跳过。真机速度、连拍及 L 主图未验，未装卡。
