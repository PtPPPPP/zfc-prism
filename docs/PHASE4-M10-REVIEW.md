# M10 审核报告 · Z fc C 1.81（全尺寸 L 直出、双核分工与 Pool 16 备用池）

**仅供离线审核，尚未装卡或实拍。** 候选模块 [M10.wlcp](outputs/phase4/m10/M10.wlcp) 与 CLI 产物 [WL.PAT](outputs/phase4/m10/cli/ZFC/WL.PAT) 逐字节一致，共 `2,057,096` B，SHA-256 为 `69576c4b1d0d5d739f9af4a05a679c0633e1ab599bbe8262ce22dc57cc7818fe`。配套合成非线性测试表 `LUT65.BIN` 为 `1,099,012` B，SHA-256 为 `eb11869541f228725fd4d9ef63e4003bfdad1064b0db664016060fc5463ac3bd`（按零 `.bin` 规则未放入审核 ZIP，可通过 `build-lut-card --mode m10` 复现）。未修改测试卡、正式卡、常驻 `EG198581.BIN` 或 NOR 区域。

## 一　双核等待、`p->gate` 同步与 MMU 一致性审计

基于 `eg1985_018100.bi`（C 1.81）只读反汇编与 `outputs/phase4/m10/m9_call-10000.elf` 反汇编复核，未发现阻塞性缺陷：

1. **MMU 缓存与 SMP 一致性（ROM L1 表 `@ 0x10030000`）**：
   - `WLCP` 私有区段（`0xC2D00000..0xC2F00000`，承载 `m9_arena`、`ml_state`、`m9_lut`）：描述符低 20 位为 `0x14426`（`S=1, TEX=4, C=0, B=1`），即 Outer Non-Cacheable、Inner Write-Back Write-Allocate、**Shareable**。Cortex-A9 SCU 在硬件层面维护双核 D-Cache 一致性与全局独占监视器，支撑编译产出的 `ldrex`/`strex`/`dmb ish`/`dsb sy` 原子原语。
   - Pool 16（`0xD4E00000..0xE55E8000`）、Pool 8（`0xEF56A800`）、Pool 9（`0xF6BAE800`）：描述符低 20 位均为 `0x14422`（`S=1, TEX=4, C=0, B=0`），即 Normal Non-Cacheable、Shareable，独立冷启动页表审计（`mmu.json`）确认 `aliases == 0`。
2. **RTOS 任务创建与分派 ABI**：
   - `start_helper()` 与原厂 `0x1019897a` 构造序列一致：
     - `0x10198AAC(&task[8], "ZFC-LUT")` 内部调用 `0x101A2B88`（严格拷贝 8 B 到 `task+0x24..0x2b`，不触碰 `task[11]`）。
     - `0x10216F52(task, 0x1019895d, config)` 内部调用 `0x1021702C`（严格拷贝 8 B 到 `task+0x18..0x1f`，不触碰 `task[8]`），将 16 位任务 ID 写回 `config+0x1a`（位于 `U config[8]` 内）。
     - 亲和编码 `1`=CPU0、`2`=CPU1（`2 - caller_cpu`）；优先级 `29` 在原厂限幅 `[2, 40]` 内；请求栈 `4096` B（加系统默认 `2048` B = `6144` B，远大于 `< 160` B 峰值调用链）。
   - `TASK_DISPATCH`（`0x1019895C`）循环调用 `0x10198B64`（`twai_flg`，模式 `0x21 = TWF_ORW | TWF_CLR`，自动清除第 1 位），触发 `ml_callback -> ml_worker(arena)`。
3. **`p->gate` 状态机与内存隔离**：
   - 状态转换 `0 -> 1 -> 2 -> 0`：主任务写 `gate=1`（release）后触发事件；辅助任务 CAS `1 -> 2`（acquire）且确认 `helper_cpu != caller_cpu` 后才运行 `run_rows(x, 1)`，结束 `dsb` 并写 `gate=0`（release）；主任务完成后先 CAS `1 -> 0` 关闭未认领唤醒，再 `while (load_acquire(gate)) dly_tsk(1)` 等待辅助任务退出。
   - 即使触发 `TIMEOUT`（`p->stop = 1`），主任务仍须等到 `gate == 0` 才提交或归还缓冲，避免提前释放仍被访问的租约。
   - `x->in` / `x->out` 按 `who * 2 * LW`（`11,136` B，64 B 对齐，`22,272 <= 33,408` B）严格切分，无重叠、无伪共享；`nv65.S` / `ml_row.S` 对 `table` 与 `src` 仅只读。
4. **须显式记录的残余风险**：
   - `while (gate) dly_tsk(1)` 无强制终止机制（有意设计，防止提前释放活跃缓冲）。若第二核在优先级 29 饥饿或卡死，JPEG 任务会阻塞至当前 16 行块结束。
   - `"ZFC-LUT"` 辅助任务在单次开机周期内常驻阻塞于 `wai_flg`（空闲时不持有锁与图像池租约；若 `caller_cpu` 迁移则回退单核）。真机上静态拍摄 / 录像 / 回放模式切换与关机交互尚未验证。

## 二　Pool 16（`0xC1DBC4E0`）备用池生命周期审计

1. **只读 ROM 定义（`0x11687764`）**：Pool 16 区间 `0xD4E00000..0xE55E8000`（`0x107E8000` = `264 MiB`），按 `0x50`（80）个 `0x34C800` B 单元管理（标志 `0x701`）。每个 `BLOCK`（`0x276C000` B）占 12 单元（`0x2796000` B），理论上限 6 块。
2. **借入前置与完整性校验（`p16_ok()` / `spare()`）**：
   - `p16_ok()` 校验拍照模式 `BYTE(0xc265d2e4) == 2`、基址/长度精确匹配、`BYTE(P16+0x2f28) == 1`（走 `0x100cc584` 直接 `0x10126782` 归还分支，不经等待队列）、`!RD(P16+0x2f6c)`（池有效）、`!RD(0xc18102cc)`（未禁锁）。
   - `spare()` 要求可用量 `2 <= before <= 6`，调用 `0x100cc1ee(OWNER_TAG, 16, BLOCK)`，核对包装指针位于 `[0xc2800000, 0xc5ffffe0]`、`OWNER_TAG` 与句柄双向引用、64 B 对齐、整段首尾均通过 `0x1021558a` 确认为非缓存类，并复核 `1 <= after < before`。
3. **归还与隔离（`return_spare()`）**：
   - `dsb()` 后重验全部不变量，调用 `0x100cc264(w, 16)` 并记录 `j->returned`；若任何校验失败、归还返回 0 或发生丢失完成（`submits != completions`），置 `x->quarantined = 1`、`j->error |= 8`，永久停用后续处理并保留原色透传。
4. **须显式记录的细节边界**：
   - 若 `[P16+0x2f6c]` 在 `p16_ok()` 之后被并发置为非零，`0x100cc264` 仍可能返回 `1` 并跳过内部释放；该情况可在 `M9.BIN` 中通过 `returned != before` 检出。
   - 若在 `before` 与 `after` 之间存在外部并发释放导致 `after >= before`，`spare()` 会保守返回 `POOL_LOW` 并安全释放本次租约（无泄漏）。
   - 真机上 Pool 16 的并发争用与实拍时序尚未验证；**不得**放宽余量下限（`>= 2`）或所有权校验。

## 三　三层离线验证结果

本节仅覆盖上述确切字节。**QEMU 与 Unicorn 的输入、时钟和硬件编码完成事件均为合成模拟，零真机验证。**

- **L1 静态门禁（`evidence/static.json`）**：双地址编译一致，`kernel_bytes = 7,344`（`kernel_sha256 = 9c39abd58eb88b2b18d0bcfb26b4c3da3c9eaad2b17a7a383f7d4e8b660f63a2`），`relocations = 20`，`init_count = 1`，5 个安装点（`0x102163bc`, `0x10216346`, `0x102162ce`, `0x1021611e`, `0x104d030c`）与全部代码段反汇编通过，无 VFP/NEON/`__aeabi` 助手。
- **L2 Unicorn 与全量回归（`evidence/targeted.log`、`evidence/tests.json`）**：
  - 定向回归 `13 passed`（L 帧双平面逐字节匹配、首张池 8 / 第二张池 16、低余量/无表/异常长度/错误头/丢失完成与源图保护）。
  - 全量 `pytest`（本地 ARM 工具链已加入 `PATH`）：**`554 passed, 2 skipped, 0 failed`**（2 项跳过为既有的 `test_phase3_media_files.py::test_gyro_mov_round_trip[False/True]`，因未设置 `GYROFLOW_PROTO`）；运行前后复核 `M10.wlcp` 与 `cli/ZFC/WL.PAT` SHA-256 均未改变。
- **L3 QEMU 冷启动（`evidence/qemu-complete.json`、`evidence/readback.json`、`evidence/mmu.json`）**：
  - 5 个场景（`no-lut`, `multi-cube`, `identity`, `m-cube`, `l-identity`）覆盖英/简中/繁中三语；4 个有表场景共 `8/8` 模拟主图发布，256 对采样校验 `0` 失配，每组第 2 张在人为占用池 8 至余 1 后改借池 16（`6 -> 5 -> 6`），全部 `joined == 1`、`caller_rows + helper_rows == height`、`copy_reject == 0`、`unmodeled == 0`。
  - 独立冷启动页表校验 `startup == "S=01\r\n"`，Pool 8/9/16 属性均为 `0x14422`、`aliases == 0`。
  - 注：`M10` 的 `lut_us` 含 `prepare_us` 与 `process_us`，请勿直接与旧版单核 LUT 净耗时对比；`Z30` 主图时间也不可与 QEMU 时钟比较。

## 四　审核校验与下一步

在审核包解压目录执行：

```sh
sha256sum -c SHA256SUMS
python3 tools/read_m9.py --bin /path/to/M9.BIN --log /path/to/WL.LOG --table /path/to/LUT65.BIN
```

待机主审核并明确批准装卡后，按 [M10-CHECKLIST.md](M10-CHECKLIST.md) 先执行 L 单张基线测试，通过后再进行 L/M 连续双拍核验。

## 五　阶段 A 真机首拍归档（2026-12-19）

本节为实机测量数据（与前四节离线审核结论独立分开）：

- **测试环境**：64 GB exFAT 测试卡 `5AD1-6B03`，已核验卡内 `ZFC/WL.PAT`（`69576c4b...`）与 `ZFC/LUT65.BIN`（`eb118695...`）未变；只读归档位于 `outputs/phase4/camera-baseline/m10-r1-20261219/`（未入库）。
- **屏显**：`WL B4F F4 S2 C01 ER 4D391001 P4 T2`。
- **原片与双日志**：
  - `DSC_8102.JPG`：`7,160,355` B，SHA-256 `d83c664af64633bef1e795f35281c36b09c16ff10e64d5d702ac937671f0244a`；`ffprobe` / `FFmpeg` / `Pillow` 完整解码通过（`5568×3712` MPO/RGB、`yuvj422p`、`mean_rgb=[77.94, 59.15, 43.40]`）。
  - `M9.BIN`：`4,096` B，SHA-256 `87a9d749a7e8957ce8bdcd0dea1addb92bbd5c581d5700677e86297bc0a84dda`。
  - `WL.LOG`：`128` B，SHA-256 `b6f9453d7f5a0d4f45ea8c1eb1a0c8c3e669130edd985031a68e2c3e9cfa2746`（首行 `S=01`，`M91` 摘要与 `M9.BIN` 头部一致）。
- **`read_m9.py` 实测结果（退出 0）**：
  - `lut_status = 1`（`READY`，`0x2611c878`），`table_hash_match = true`，`sample_mismatches = 0 / 256`。
  - `status = 1`（已发布），`ownership = 2`（Pool 8 `2 -> 1 -> 2`），`error = 0`，`quarantined = 0`，`codec_valid = 1`，`codec_status = 0`，`codec_bytes = 6,039,175`，`event_bits = 1`。
  - 双核分工：`caller_cpu = 1`（`1,872` 行）/ `helper_cpu = 0`（`1,840` 行），`ready = 1`，`joined = 1`，`palette = 704`。
  - 墙钟耗时：`prepare_us = 20,720 µs`，`process_us = 1,835,382 µs`，`lut_us = 1,856,102 µs`，`elapsed_us = 1,856,436 µs`（1.856 s，距 `3.48 s` 截止余量 `1,623.6 ms`），`orig_us = 52,125 µs`。
- **未验证边界**：阶段 B（L/M 快速双拍与 Pool 16 真机借还）以及机内 LUT 选表/预览 UI 尚未验证，不可由单张 L 实拍外推连拍稳定。
