# Z fc C 1.81 · M10 交接（2026-12-19）

**暂停点：L 全尺寸直出和第二张漏套 LUT 已通过离线验证。M10 尚未在相机运行。** 用户要求节省额度，交接后停止。未打审核 ZIP、未写实体卡、未修改常驻或 NOR。工作区包含本次未提交源码、测试和文档，保留既有 QEMU 工作区改动。接续时先按根目录 AGENTS.md 读取基线。

## 用户目标和优先级

先验证 5568×3712 L 图和 M/L 连续第二张都实际调色，再比较速度。长期目标是超过 Wonder Lantern Z30。见[全部 25 项主线预设和 3 项实验功能对照](Z30-COMPARISON.md)。Z30 的[双核调度](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/features/photo/parallel.py)与[图像池管理](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/features/photo/photo_lut.py)提供设计参考。Z30 报告的热表主图 263–268 ms 不能与 QEMU 时钟比较。

## 文件和版本

- 主项目 `/home/ptp/Projects/ZFC/zfc-prism-main`，本次起点 `8a69b21`。运行 `git status --short` 查看未提交文件，尤其注意未跟踪的头文件、汇编、工具及文档。
- M10 候选 [M10.wlcp](../outputs/phase4/m10/M10.wlcp) 和 [CLI 的 WL.PAT](../outputs/phase4/m10/cli/ZFC/WL.PAT) 逐字节相同，2,057,096 B，SHA-256 `69576c4b1d0d5d739f9af4a05a679c0633e1ab599bbe8262ce22dc57cc7818fe`。
- [测试 LUT65.BIN](../outputs/phase4/m10/cli/ZFC/LUT65.BIN) 为合成非线性表，1,099,012 B，SHA-256 `eb11869541f228725fd4d9ef63e4003bfdad1064b0db664016060fc5463ac3bd`。源文件位于 `../zfc-qemu/.local/m9-qemu-3wwy74yr/test_warm33.cube`。默认 combo 仍是旧 M9+LV1，M10 仅独立照片卡，沿用 M9.BIN 和 WL.LOG。不要误用 outputs/card/ZFC/WL.PAT 的 784 B 旧测试包。
- 前一版 [M9 Adaptive 实验](M9-ADAPTIVE.md)只支持 M。原 M9、M9 Adaptive、COMBO 哈希未变。M8 v2 是有真机归档的 M 版，首张约 2.644 s。不能把 M8 真机结论归到 M10。

## 实现与边界

1. [m10.h](../src/media/m10.h)、[m9.c](../src/media/m9.c)、[ml_row.S](../src/media/ml_row.S) 共用原提交链。只接收同步 NV16 主图。M 为 4176×2784、步幅 4224，L 为 5568×3712、步幅 5568。UV 间隔 20,668,416 B，L 合计 41,336,832 B。只读池 9 源，优先借池 8。M8 快速双拍记录两次出现池 8 从 2 余块降到 1。M10 此时通过原厂接口向池 16 申请，要求可用量至少 2，检查句柄、范围、对齐、缓存类型及余量，终态确认后归还。两池不足仍原色透传，完成不明隔离。
2. 每张采 16 行 UV，选最多 704 组色度；覆盖不足退回原插值。每 16 行原子分工，两个任务使用独立暂存，等待辅助任务退出本次工作后再提交。辅助任务创建失败可单核处理。保留 3.48 秒提交截止检查。第二核卡死时等待退出没有独立强制终止机制，不能提前释放被使用的缓冲。上机前审核此风险、任务生命周期和模式切换。
3. [loader/m9.py](../src/zfc_prism/loader/m9.py) 追加 1536 B 私有状态及回调。构建必须保留 ml_worker 符号。原厂任务创建 0x10216F52、启动 0x101989A2、事件 0x10198AAC / 0x101989A8、分派 0x1019895C。池 16 对象 0xC1DBC4E0，查询/借/还 0x100CC318 / 0x100CC1EE / 0x100CC264。均来自 Z fc C 1.81 静态和模拟验证。
4. [read_m9.py](../tools/read_m9.py) 识别扩展日志的 ml 字段。旧名称 total_m / published_m 在 M10 包含 M 和 L。每张有尺寸、池、两核行数、归还状态。256 组颜色样本仅保留最后成功的一张。M10 的 lut_us 含建表和搬运，勿直接与旧版 LUT 净时间相比。

## 已验结果

- [静态报告](../outputs/phase4/m10/static.json) 覆盖双地址编译、完整解码、CRC 和重定位。[定向回归](../outputs/phase4/m10/targeted.log) 13 passed。Unicorn 的 L 帧比对使用合成源、单核回退，首张池 8、第二张池 16，完整两平面逐字节匹配。覆盖低余量、无表、异常长度、错误头、丢失完成和源图保护。没有运行全量 pytest。
- [完整五场景](../outputs/phase4/m10/qemu-complete.json) 和[独立回读](../outputs/phase4/m10/readback.json) 覆盖英、简中、繁中。先跑三组，再对同哈希补两组。旧 qemu.json 只含前三组，目前脚本一次可跑五组。M/L 各测非线性和恒等双拍，8/8 模拟主图发布，每组第二张人为占用池 8 至余 1，改借池 16，6→5→6。缺表对照保留原色。每组两类告警均 0。L 非线性两张的主任务/辅助任务各 752/2960 行。模拟输入、时钟和硬件编码完成事件，未验证快门、实机 DMA、实际 JPEG 或真实帧率。
- [独立冷启动页表](../outputs/phase4/m10/mmu.json) 启动 WL.LOG 为 S=01 加 CRLF。池 8/9/16 模拟页表与 ROM 相符，无别名。导出后 WL.LOG 另有 M91 摘要。虚拟卡目录在 zfc-qemu/.local/m9-qemu-3wwy74yr 和 ml-extra-pg3zfufn。

## 阶段 A 真机首拍已通过（2026-12-19）

已获批将上述确切 `M10.wlcp`（`69576c4b...`）与测试 `LUT65.BIN`（`eb118695...`）部署至 64 GB 测试卡 `5AD1-6B03`，完成 L（`5568×3712`）单张实拍，屏显 `WL B4F F4 S2 C01 ER 4D391001 P4 T2`。只读归档位于 `outputs/phase4/camera-baseline/m10-r1-20261219/`（`DSC_8102.JPG` `7,160,355` B / `d83c664a...`、`M9.BIN` `87a9d749...`、`WL.LOG` `b6f9453d...`）：

- `read_m9.py` 退出 0：`lut_hash=0x2611c878`、`table_hash_match=true`、`0/256` 失配、`status=1`、`ownership=2`（Pool 8 `2->1->2`）、`error=0`、`quarantined=0`、`codec_valid=1/status=0/bytes=6,039,175/event_bits=1`。
- 双核分工：`caller_cpu=1` 处理 `1,872` 行、`helper_cpu=0` 处理 `1,840` 行（`ready=1`、`joined=1`），`palette=704`；`prepare_us=20,720`、`process_us=1,835,382`、`elapsed_us=1,856,436`（**1.856 s**，余量 `1,623.6 ms`）、`orig_us=52,125`。
- **尚未真机验证**：阶段 B（L/M 快速双拍与 Pool 16 实机借还）、同场景原色对照以及机内 LUT 槽位/选单 UI。不得从单张结果推出双拍或连拍稳定。

## 阶段 B 双拍重启取证与 M10 v2（2026-12-19）

M10 v1（`69576c4b...`，备份于 `outputs/phase4/m10-v1-69576c4b/`）在阶段 B 快速双拍后卡顿并重启，重启后屏显 `WL B05 F4 S2 C01 ER 4D391000 P4 T2`。只读归档位于 `outputs/phase4/camera-baseline/m10-r2-double-reboot-20261219/`：`DSC_8103.JPG`（`7,276,017` B，`c6416bca...`，EXIF `20:48:03.30` / mtime `20:48:06.18`）与 `DSC_8104.JPG`（`6,829,351` B，`51ac5626...`，EXIF `20:48:08.72` / mtime `20:48:11.07`）均 `ffmpeg_rc=0` 完整解码且**均已套用非线性 LUT**（`main` vs `LUT(preview)` `mae=1.16`/`1.10`，vs 未调色预览 `7.33`/`7.27`）。

反汇编确认双核硬件看门狗（`DEBUGWDG` `0x0426C000`，优先级 `39`）与 `EXMCUSRV`（CPU0 优先级 `30`）被 M10 v1（CPU1 `16` / CPU0 `29` 满载零让出）饿死；重启后 `M9.BIN` 已覆盖，不完全排除第 2 张 Pool 16 次生因素。**M10 v2**（`2,057,152` B，SHA-256 `466735484fbe0d15ef559e08318d7b2ed27e3e3c2e59640100e590fdd434506e`）将 `ZFC-LUT` 改为优先级 `40` 并在 `process()` 中用 ARM 模式 `chg_pri`（`0x10035E48`）切换 `40 -> 0`（恢复 `16`），已过 L1、L2（全量 `554 passed, 2 skipped, 0 failed`）与 L3 QEMU 5 场景 + 冷启动 MMU（详见 [PHASE4-M10-REVIEW.md](PHASE4-M10-REVIEW.md)）。**尚未写卡或真机复测，等待机主批准。**

## 接手后下一步

已完成双核等待、`p->gate` / RTOS ABI / ROM L1 MMU（`0x14426` Shareable、`0x14422` 非缓存）与 Pool 16 生命周期静态审计（未发现阻塞性缺陷，未修改源码），全量离线 `pytest` 通过（`554 passed, 2 skipped, 0 failed`，2 项跳过为既有的 `test_gyro_mov_round_trip`），已恢复并保留原 `M10.wlcp`（`69576c4b1d0d5d739f9af4a05a679c0633e1ab599bbe8262ce22dc57cc7818fe`）与 `static.json`（`1e7fb75c2036fe57ed498f22a68b7ee30f6c9687f4deb13bf4096ae52ceb5d9f`），生成审核包 `outputs/phase4/m10/M10-review.zip`（SHA-256 `743c797838ac410ed1ed5a2a64192950edefa0ae40a7a03f1936646d2122f78c`）以及 [审核报告](PHASE4-M10-REVIEW.md) 与 [实拍操作卡](M10-CHECKLIST.md)。

阶段 A 已通过，下一步按 [M10-CHECKLIST.md](M10-CHECKLIST.md) 执行阶段 B（L/M 快速双拍），逐张核对两张原片确实套用同一非线性 LUT 与 Pool 16 借还平衡。若池 16 不可用，先记录状态，不能取消余量和所有权检查。不得从这次双拍推出高速连拍稳定。

以下命令从主项目运行，仅供恢复环境，现有证据完整时无须重跑。重跑先保留原报告。

```sh
export PATH="$PWD/../zfc-qemu/.local/photo-toolchain/usr/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src:/usr/lib/python3/dist-packages"
python tools/build_m9.py --m10
python -m zfc_prism build-lut-card --mode m10 --firmware ../zfc-qemu/.local/firmware/eg1985_018100.bi --cube ../zfc-qemu/.local/m9-qemu-3wwy74yr/test_warm33.cube --out-dir outputs/phase4/m10/cli/ZFC
python tools/verify_m9_qemu.py --m10
PYTHONPATH="$PWD/src:$PWD/tools:$PWD/.venv/lib/python3.12/site-packages" /usr/bin/python3 -m pytest -q tests/test_m9.py tests/test_lut_combo.py tests/test_cube_nv65.py::test_pack_cube_33_cli_and_nv65_accuracy
```
