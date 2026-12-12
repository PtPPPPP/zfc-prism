# GOAL.md — Autonomous Goal Mode Specification (Nikon Z fc C 1.81)

> Follow `/home/ptp/Projects/ZFC/AGENTS.md` at every step. Work through milestones `M0 -> M1 -> M2 -> M3` sequentially without skipping verification gates.
>
> **Scope Boundary**: All work is strictly for personal research, interoperability, and offline `zfc-qemu` hardware emulation on user-owned Nikon Z fc hardware. M0 is strictly read-only static documentation and parser validation (zero custom recovery image generation, packaging scripts, or flash-write code).

---

## Ultimate Goal

Deliver verified, SD-card-only (`A:\ZFC\WL.PAT`) Phase 3 extensions for the already-flashed `WLCP` v2 resident loader on **Nikon Z fc C 1.81**, backed by:
1. Complete read-only architectural & binary-format documentation of the archived Z fc NOR boot ROM (`NORBOOT.BIN` + EX module) for `zfc-qemu` emulation and offline parser testing,
2. **Phase 3B (`imu-embedding`)**: real-time 6-axis `ICM-42605` gyroscope sampling & Gyroflow-compatible telemetry capture/embedding via `WL.PAT`,
3. **Phase 3C (`photo-lut`)**: in-camera 3D LUT processing (JPEG encoding hook + liveview ISP `MP01` preview) via `WL.PAT`,
4. Full 3-layer offline verification (`Capstone static gate` + `Unicorn emulation` + `zfc-qemu` cold-boot SD regression with `Z30_LAB_UNMODELED == 0` & `Z30_COPY_REJECT == 0`) on the exact final `WL.PAT` artifact(s).

---

## Milestones & Acceptance Criteria

### Milestone M0: Read-Only NOR Boot ROM Architecture & Emulator Modeling (`NORBOOT.BIN` + EX Module)
- [ ] **M0.1 Read-only static control-flow & struct inventory of `outputs/diag/NORBOOT.BIN`** (`0x10000000..0x1001FFFF`):
  - Inspect function boundaries and cross-references around the five verified anchors: `0x1000a484` (`"SAPP"`), `0x10009e58` (`".BIN"`), `0x1000a424` (`"DSC-FW not exist.."`), `0x1000a732` (`"*** DSC BootLoader"`), and `0x100126d8` (`0x0428201c`).
  - Document the read-only data structures and hardware interfaces observed in static analysis for `zfc-qemu` MMIO modeling and offline parser unit tests:
    - Filename string-matching logic used by the ROM's SD reader routine.
    - Metadata struct layout parsed by the ROM (field offsets, sizes, endianness, Device/Model ID fields, and integrity-check algorithm) strictly for read-only parser validation.
    - SoC MMIO/GPIO register addresses, bitmasks, and SRAM/DRAM destination ranges referenced during initialization for emulator stub accuracy.
  - *Read-only acceptance boundary*: Document static findings only; explicitly note in handoff docs that real-hardware recovery behavior remains unverified and out of scope for code generation.
- [ ] **M0.2 Read-only EX peripheral/input table correlation in `inputs/Z_fc_0181.bin`**:
  - Inspect `ex1985_014000.bi` in memory and correlate the EX power/key-matrix polling table with the SoC MMIO/GPIO registers documented in M0.1 to record the hardware signal mapping for `zfc-qemu` input emulation (explicitly distinguishing statically inferred signal mappings from hardware-observed telemetry).
- [x] **M0.3 Offline tests & documentation sync**:
  - Update `zfc-prism-main/docs/ZFC-C181-ADDRESS-MAP.md` and the read-only reference sections of `zfc-prism-main/docs/SAPP-RECOVERY-PLAN.md` with verified static findings (zero raw firmware byte dumps in tracked files; explicitly mark real-hardware recovery as unverified).
  - Add pure offline read-only header parser/validator unit tests against synthetic fixtures in `zfc-prism-main/tests/` (strictly read-only decoding/validation; zero image encoder, packaging tool, or flash write/erase code).
  - *(Optional if beneficial)* Wire optional local read-only `NORBOOT.BIN` mapping into `zfc-qemu` without tracking any binary files.
- [x] **M0 Gate Check**: `cd /home/ptp/Projects/ZFC/zfc-prism-main && .venv/bin/pytest -v` passes completely after edits.

### Milestone M1: Phase 3B — Gyroflow 6-Axis `ICM-42605` Telemetry (`imu-embedding`)
- [ ] **M1.1 Static analysis & address mapping of `ICM-42605` and movie frame/clock hooks in stock EG (`inputs/Z_fc_0181.bin`)**:
  - Disassemble `ACCEL_READ` (`0x1021911C`) and `IMU_INIT` (`0x1021959C`) for `selector == 1` (`[0xC1807DDC] == 1`) to verify I²C bus/address (`0x68`), `ICM-42605` power/gyro-enable (`PWR_MGMT0`), gyro ODR/FSR configuration (`GYRO_CONFIG0`), and raw register sequence (`0x1F..0x2A`).
  - Locate and document exact EG VAs + instruction bytes for: movie record start, per-frame / sensor sample tick, movie record stop/close, and high-resolution hardware timer/clock counter in `docs/ZFC-C181-ADDRESS-MAP.md`.
- [x] **M1.2 Add controllable `ICM-42605` I²C (`0x68`) emulation to `zfc-qemu`**:
  - Extend `zfc-qemu/qemu/nikon-z30-display.c` so `I2C 0x68` register writes (config) and multi-byte reads (`0x1F..0x2A`) return deterministic simulated stationary & axis-rotation values instead of NACKing.
  - Ensure `zfc-qemu` builds cleanly and existing regressions (`verify.py`, `verify_firmware_update_qemu.py`, `verify_wlcp_qemu.py`, `verify_telemetry_qemu.py`) stay green.
- [ ] **M1.3 Implement Phase 3B `WLCP` v2 card module & host pipeline**:
  - Implement pure Keystone Thumb-2 (or verified ARM object) card feature under `zfc-prism-main/src/zfc_prism/` that samples timestamped 6-axis `ICM-42605` gyro/accel records during recording and emits strict 8.3 output on SD (`A:\ZFC\...`) compatible with `tools/embed_gyro.py` (or direct MOV `meta/gyrf` embedding, clearly documented).
  - [x] Convert indexed GYRO.BIN or clocked GYRO.TS6 to JSONL and verify MOV packet readback on a synthetic clip.
  - [x] Add CLI builder command (e.g. `build-gyro-card` / `--features` option) writing outputs into `outputs/card/ZFC/`.
- [ ] **M1.4 Full 3-Layer Verification of the final `WL.PAT`**:
  - **L1**: `verify_build` / `unpack_wlcp` + Capstone full disassembly pass.
  - **L2**: Unicorn unit tests verify gyro packet parsing, timestamp/frame handling, error-length guards, stack balance, and `R4–R11` preservation (and run `test_media_thumb.py` / `test_phase3_media_files.py`, reporting exact passed vs skipped counts).
  - **L3**: Add `zfc-qemu/tests/verify_gyro_qemu.py` executing cold-boot `WL.PAT` load, triggering simulated stationary + rotated `I2C 0x68` sampling, verifying timestamped 3-axis sample readback, trilingual/menu display sanity, `Z30_LAB_UNMODELED == 0`, and `Z30_COPY_REJECT == 0`.
  - [x] Document hardware calibration capture steps (stationary + yaw/pitch/roll sequence) cleanly in `docs/PHASE3-MEDIA.md`.

### Milestone M2: Phase 3C — In-Camera 3D LUT (`photo-lut`)
- [ ] **M2.1 Static analysis & address mapping of Z fc C 1.81 Still & Liveview LUT hooks**:
  - Locate and document in `docs/ZFC-C181-ADDRESS-MAP.md` and `docs/PHASE3-MEDIA.md`:
    1. Still pre-JPEG encoding YCbCr/frame callback site (`IMPIIP` / `IMPMIPU`), including exact pixel format (`YCbCr` subsampling/range), dimensions, line stride, buffer addresses, and lifecycle;
    2. Liveview frontend ISP `LVIIP` parameter builder feeding `0x1011D68C` (`0x20383900`), `0x1011DAD8` (`0x20385134`), `0x1011DF14` (`0x20381F90`) for 60fps `MP01` approximation.
- [ ] **M2.2 Implement Phase 3C `WLCP` v2 card module**:
  - Support loading a strict 8.3 LUT data table from SD card (e.g. `A:\ZFC\LUT.BIN` / `LUT.YF4` / `LUT.MP1`), safely skipping transformation with clean logging if absent.
    - [x] 独立读卡组件只接受 14,739 B 的 LUT.BIN，完整、缺失、过短、过长均已在虚拟卡冷启动回读验证。状态字区分未启用原因；完整成片路径另行验收。
  - Implement in-camera LUT processing hook(s) using Keystone Thumb-2/ARM and expose via CLI (`build-lut-card` or unified card builder).
- [ ] **M2.3 Full 3-Layer Verification of the final `WL.PAT`**:
  - **L1 & L2**: `pytest` + Unicorn tests compare in-camera ARM LUT output against `tools/preview_lut.py` reference for both an **identity LUT** and a **nonlinear LUT** (verifying dimensions, stride, range, max RGB8 delta, stack & `R4–R11` preservation).
  - **L3**: Add `zfc-qemu/tests/verify_lut_qemu.py` executing cold-boot `WL.PAT` load with SD LUT data, asserting identity-vs-nonlinear pixel output delta on the processed buffer/frame, menu display sanity, `Z30_LAB_UNMODELED == 0`, and `Z30_COPY_REJECT == 0`.

### Milestone M3: Unified Integration, Docs Sync & Release Hygiene
- [ ] **M3.1 Combined `WL.PAT` / Mode Selection Verification**:
  - Ensure Phase 3B + Phase 3C can be built cleanly (combined or selectable via CLI without overlapping patch sites or memory exhaustion in DRAM pool/card patch space) and pass all 3 verification layers on the final binary.
- [ ] **M3.2 Documentation & Handoff Sync**:
  - Record exact SHA-256 hashes, file paths, commands run, and SD-card real-hardware test instructions in `HANDOFF.md`, `docs/PHASE3-MEDIA.md`, `docs/ROADMAP.md`, and `SESSION-HANDOFF-2026-12-10.md`.
- [ ] **M3.3 Git & Workspace Hygiene Check**:
  - Confirm `git -C /home/ptp/Projects/ZFC/zfc-qemu status --short` and `zfc-prism-main/` contain zero staged/tracked `.bin`, `.BIN`, `.bi`, `outputs/`, or `.local/` files, and run `integrations/zfc-qemu` patch export check if QEMU files changed.

---

## Stop / Escalation Conditions

These are the **only** conditions that pause work — everything else (offline static analysis, QEMU/Unicorn emulation, repo edits, tests, docs) should be done and completed directly without asking. Pause and ask the user only if one of the following actually occurs:
1. A feature requires re-flashing `EG198581.BIN` on the camera instead of loading solely via `A:\ZFC\WL.PAT`.
2. Calibration, axis sign/scale confirmation, or real-camera YCbCr/JPEG visual inspection requires real camera captures in `zfc-prism-main/outputs/phase3/camera-baseline/` after offline emulation passes.
3. A critical hardware register / DMA engine / peripheral behavior in Phase 3B or 3C cannot be determined statically from `inputs/Z_fc_0181.bin` or `outputs/diag/NORBOOT.BIN` without a new read-only hardware diagnostic probe.
4. Any verification layer fails twice on the same issue or requires modifying safety invariants in `AGENTS.md`.

---

## Progress Log

- **2026-12-11 (Pre-Goal-Mode Verified Baseline)**:
  - Resident `WLCP` v2 loader flashed on real Nikon Z fc C 1.81 via `EG198581.BIN` (`SHA-256 4e9abf07576c3547c634de0f5815df3b55b335523729310207d39a749225a8d7`).
  - Archived hardware diagnostic captures in `zfc-prism-main/outputs/diag/`: `WL.LOG` (`S=01`), `DIAG.TXT` (`IMU=01`, `IMU_WORD=00770001`, `CPU=00000002`, `DUMP=00020000`), `NORBOOT.BIN` (`131072` B, `SHA-256 4d560f9be5cd2ab4b9a2d2a61849fa18ac2a41edd6a7edc274177788e50d31d4`), `analysis.json`.
  - Phase 3B/3C host & ARM foundations established (`docs/PHASE3-MEDIA.md`, `src/media/samples.c`, `tools/embed_gyro.py`, `tools/preview_lut.py`, `diagnostics.py`, and QEMU trilingual C 1.81 baseline green).
  - Read-only fixed-offset verification on `outputs/diag/NORBOOT.BIN` confirmed all five M0.1 anchor offsets (`tests/test_diag_capture.py`: **13 passed**).
- **Prior task, recorded as baseline only**. From `zfc-prism-main`, `PATH="$PWD/.venv/bin:$PATH" python3 ../zfc-qemu/tools/build.py` and `python3 tools/verify_qemu_media.py` (ARM GCC on PATH) produced a standalone guest readback of four controlled gyro triples plus the held final sample. RGB24 input/identity SHA-256 `f526c550b493a04d59ec418376de2e51770635054929d178d005c2961f631bb9`, test output `901a6db47139247e3cd8723c135dde1d1149bbd9835a6601fc8aae722d002b54`, changed pixels 3059/3072, zero reference errors. QEMU SHA-256 `a077bc0cc6ee5d453ad8a0691fd08a3eea89ce3b77bbef6ec364ff1a0cc3ba4d`. Existing media tests (`.venv/bin/python -m pytest -q tests/test_media_thumb.py tests/test_phase3_media_files.py -k 'thumb or lut'`) gave **3 passed, 2 deselected**. Final binary's stock `tests/verify_firmware_update_qemu.py` passed three languages with both alert counts zero. Neither this bench nor the menu regression exercised a final WL.PAT. See `outputs/phase3/qemu-media/` in the main project.
- **2026-12-11 20:16 CST · M0 只读验收**。M0.1/M0.2 已登记五个锚点、向量表、EX 三处电源标记及两种字节序的 GPIO 搜索。文件名规则、尾部和按键对应为“只读范围已达上限 / 待补充”。真机恢复能力未验证。M0.3 的合成头测试与两份地址/恢复文档已完成。
  - 在 zfc-prism-main 执行 `.venv/bin/python -m zfc_prism analyze-nor --nor outputs/diag/NORBOOT.BIN --diag outputs/diag/DIAG.TXT > outputs/phase3/nor-analysis.json`，报告 SHA-256 为 `8623a067f92c099e4b6bafd63f86032385b7211bda75f58654c1f4c7a8782fd4`。归档输入保留原件。
  - `.venv/bin/pytest -v --ignore=tests/test_loader_unicorn.py` 实际 32 passed，含只读诊断 18 项、媒体 5 项。`.venv/bin/pytest -v tests/test_loader_unicorn.py -k 'crc32_matches_stdlib or target_address_whitelist or sections_and_check_relocs or apply_relocs_matches_python_reference or validate_all_branches'` 实际 5 passed、12 deselected。全量门禁保留未勾选，选跑未覆盖常驻固件重建及原厂更新器接受修改镜像等用例。日志在 `outputs/phase3/m0-*.log`。按只读硬件建模约定继续独立外设验证。

- **2026-12-11 20:20 CST · 六轴只读模型与媒体回归**。原厂 ACCEL_READ 取 0x68:0x1f 起六字节，PWR_MGMT0 的输入来自运行期表。模拟器已支持 12 字节 AX..GZ，保留旧六字节输入。M1.1 仍缺录制时配置和帧时钟。M1.2 两项原厂回归及独立客体通过，WLCP/telemetry 两项回归本轮未执行，整项未勾选。M1.3 至 M3 尚未验收。
  - 在 zfc-qemu 执行 `PATH="/home/ptp/Projects/ZFC/zfc-prism-main/.venv/bin:$PATH" python3 tools/build.py`，QEMU SHA-256 `30a68a3233818f1e157aff4607990fefeb0b1b2672d4853701fd588c5e8301cb`。在 zfc-prism-main 执行 `PATH=/tmp/zfc-media-utzROl50/arm/usr/bin:$PATH python3 tools/verify_qemu_media.py`，六轴四组加末条保持逐项相符，恒等表与测试表参考误差 0，改变 3059/3072，告警均 0。报告 SHA-256 `ea78d09fbf3e22ea5e64e072b0853bac50dad4bcecc16992062fd46163b37cfb`。
  - 为保留已有截图，在 `zfc-qemu/.local/icm6-stock-01fIfA/` 使用同一构建与原厂 EG 运行 `/home/ptp/Projects/ZFC/zfc-prism-main/.venv/bin/python tests/verify_firmware_update_qemu.py` 和 `/home/ptp/Projects/ZFC/zfc-prism-main/.venv/bin/python tests/verify.py`。三语画面两项告警均为零，零设备单核、辅助单核、辅助双核启动通过。该目录内 `.local/verify-firmware-update/summary.json` 的 SHA-256 为 `496e85bad99f3df5267a57492cd5fefe7123383ac5b28e689d3f254bd5acf8f6`。
  - QEMU 板级补丁已在上游基线 e365ac4e 上执行 `git apply --check` 及实际应用，重建的板级源文件逐字节一致。补丁 SHA-256 `a52d1102fb0c5279f788eeeeac43fa2b05a2c610121b444c54259bd121211512`。复核常驻与诊断卡 SHA-256 均与页首基线一致。
  - 门禁决定待确认。全量 pytest 包含针对改动固件的原厂更新接受路径验证，本次执行只读及独立仿真子集。若将 M0 验收改为只读测试集，需显式调整 GOAL 的全量门禁。B/C 最终卡包三层验收维持原标准。

- **2026-12-11 21:14 CST · M1.3 gyro 卡模块与 CLI 完成（L1+L2 通过；M1.3 未勾选，主机 JSONL 转换器待补）**。新增 `src/zfc_prism/loader/gyro_card.py`（`install_gyro_card`）与 CLI `build-gyro-card`：直接驱动 QEMU I²C 测试通道 `0x2C019000`（通道1，配 `ZFC_ICM42605_BUS=1`，避开固件通道0 `0x2C018000` 的驱动布局差异）；配置 `GYRO_CONFIG0(0x4F)=0x27`、`ACCEL_CONFIG0(0x50)=0x47`、`PWR_MGMT0(0x4E)=0x0F`，采样 8 次 `0x1F` 起 12 字节（accel+gyro，大端 int16），写 16 字节记录（u32 LE 单调序号 + 12B 原始 IMU）到 `A:\ZFC\GYRO.BIN`（严格 8.3）。新增 `tests/test_loader_unicorn.py::test_unicorn_gyro_card_module_captures_timestamped_samples` + `_install_icm_hooks`（UC_HOOK_MEM_WRITE/READ 模拟 QEMU I²C 测试通道）。
  - 真实产物：`.venv/bin/python -m zfc_prism build-gyro-card --firmware inputs/Z_fc_0181.bin --out outputs/card/ZFC/WL.PAT` → **784 字节，SHA-256 `97edd79c9f74b572e6496af6701bee62bbed5fef7449b1288d698fed461d906e`**，3 relocs、1 edit、init `0x128`。
  - L1：`unpack_wlcp` → tail **672 字节**，Capstone 反汇编 **235 指令、672/672 字节全覆盖**。L2：Unicorn 校验 8 条记录 `ts==序号`、IMU 载荷逐字节相符、config 事务 `[0x4F,0x27]/[0x50,0x47]/[0x4E,0x0F]`、`select_reg(0x1F)`、栈平衡与 R4-R11 保存。全量 `pytest -v` → **46 passed, 4 skipped**（4 skip = 缺 `arm-none-eabi-gcc`/`GYROFLOW_PROTO`+protobuf，与基线一致，无回归）。
  - 未完成（M1.3 后半 + M1.4）：① 主机侧 `GYRO.BIN`(16B 记录)→Gyroflow JSONL 转换器（供 `tools/embed_gyro.py` 嵌入 MOV；当前时间戳为单调序号而非微秒，依赖 M1.1 高分辨率时钟与真机帧率标定）；② L3 `zfc-qemu/tests/verify_gyro_qemu.py` 冷启动回归；③ 真机轴向/符号/尺度标定步骤写入 `docs/PHASE3-MEDIA.md`。
  - ⚠️ 本次 `build-gyro-card` 覆盖了 `outputs/card/ZFC/WL.PAT` 原诊断卡（旧 1004B SHA-256 `945d4acc...`），如需诊断卡须重跑 `build-diag-card`。

- **2026-12-11 21:32 CST · M1.2 验收**。同一构建 30a68a3233818f1e157aff4607990fefeb0b1b2672d4853701fd588c5e8301cb 已有 verify.py、verify_firmware_update_qemu.py 及六轴客体验证。本轮在 .local/gyro-compat-z6jut62s 内用主项目 .venv/bin/python 执行 tests/verify_wlcp_qemu.py 和 tests/verify_telemetry_qemu.py，两项 exit 0，四项 QEMU 回归齐全。
  - WLCP 与 telemetry 报告 SHA-256 分别为 b239b7edec238b83f2e390572f24324663730def9e11ce3306bd9bb0df515469、7ee498db00309a8feb916ec754eaab1a6ca11ebe180a7f1160b6ff422f070163。

- **2026-12-11 21:37 CST · M1.3 主机转换与 M1.4 启动采样门禁**。旧 784 B 卡与归档常驻的遥测横幅前置字节冲突。归档输入保留。在 zfc-prism-main 执行 `.venv/bin/python -m zfc_prism build-gyro-card --clocked --firmware inputs/Z_fc_0181.bin --out outputs/phase3/gyro-clocked/ZFC/WL.PAT` 生成 528 B，SHA-256 ed8faf8b11cd80690239e1c18b981e7eb2cab9e4c90763ee18a625745edc6e1b；同版无时钟构建为 512 B。
  - L1 三个基址 444/444 代码字节、153 指令；L2 两种卡各 4 种事务路径。主项目 `.venv/bin/pytest -v` 配本地 ARM GCC、MP4Box、protobuf、GYROFLOW_PROTO → **67 passed / 0 skipped**（媒体 5 项），日志 SHA-256 cdac0dff65c01da77db33ba80f8061dd582ded8d948c172db897a0c60a79ae16。仅勾选 M0 全量测试门禁；M0.1/.2 结构未知项仍保留。
  - `.venv/bin/python ../zfc-qemu/tests/verify_gyro_qemu.py --clocked`：3/3 语言、各 8 条六轴、递增微秒、S=01、两警告均 0。报告 .local/verify-gyro-_leg2n3h/summary.json，SHA-256 3e3f15b1a8ab751ec8f5f66e4f266119b9965f80e826a0b421b190fbce790150。无 --clocked 的 512 B 卡亦 3/3 通过。
  - `tools/gyro_to_jsonl.py` + `tools/embed_gyro.py`：2 帧合成 MOV 的 8 时间戳/48 轴值反解相符，outputs/phase3/gyro-clocked/modeled.mov SHA-256 399a75463ce3a93b113fb9d3cfdcc0dfa27bded3cb4f440868eafba42a207ccd。板级补丁在 e365ac4e 执行 git apply --check、实际应用与回归文件比对，SHA-256 c4193c451f95dae0e9d1227446875cd0afcf4962d61a0959eca1f97b8d00a15b。
  - M1.1 修正了 MRRC 计数器和两个 BL 的定位。§5.3 待实机录像期只读观测帧事件、IMU 新样本和停止边界；当前卡为启动时仿真台架。M1.1/.3/.4 整项及 M2/M3 保持开放。

- **2026-12-11 21:49 CST · M1.1 录像期只读诊断方案**。在 zfc-prism-main 执行 `.venv/bin/python ../zfc-qemu/tests/verify_movie_observer_qemu.py`，原厂冷启动阳性对照 1，三个候选及两个日志路径 0，告警 0；.local/movie-observer-onn6jznc/summary.json SHA-256 9dacce1cc23097d55565eb28d68880536f75a09cb519c5fae1b2c8cabe54552e。
  - `.venv/bin/pytest -q tests/test_movie_trace.py` → 8 passed / 0 skipped，含原厂 TRACE.BIN 写出指令配合成环形记录。主机检查器从 2 帧合成 MOV 输出 movie_only，报告 SHA-256 2217cfb5c1653f45b713110b4f66a044574ea13112d22799dda905c071357561。
  - 集成补丁 SHA-256 32c2c29b9f2a71ab6e5f5643daae5153b19f50b9f9bca23ff552744ec49f3128，经上游基线 git apply --check、实际应用及脚本比对。真机同期采集源尚未验证，M1.1 录像钩子维持未勾选。

- **2026-12-11 21:54 CST · M1.1 真机原片基线**。对桌面 ZFC_7900.MP4（SHA-256 87710b19dd0c10fa6773a4803788e584ca1cced3184d449bdbf6b207e7a25a72）运行 tools/check_movie_trace.py 与 ffprobe，NCTG Software 为 NIKON Z fc Ver.01.81。3840×2160，336 帧，335 个相邻 PTS 间隔均为 1001/30000 秒，视频时长 11.2112 秒。
  - avc1 / mp4a 两轨，movie_only；无同期机内事件计数。逐帧报告 outputs/phase3/movie-observer/87710b19dd0c10fa6773a4803788e584ca1cced3184d449bdbf6b207e7a25a72/movie-only.json，SHA-256 90c12f4741427788f25aaeeafe6526aed5d413cd6837ca4cae506e5226b8ad5f。

- **2026-12-11 22:08 CST · M1.1 原厂样本入口与逐帧离线回放**。tools/replay_movie_callbacks.py 用桌面原片验证单样本、每批 8 个样本均 336/336，容量拒绝 0；sample-replay.json SHA-256 e05b9b5240c206a1426dadf3bd9420a1290cbd73a390b6d9d3ff3046d76220f2。
  - tools/verify_qemu_movie_callbacks.py 正例 336 个一一对应；延迟反例第 169 帧 0 次/第 170 帧 2 次。两轮告警 0；.local/movie-callbacks-t4s8oev5/summary.json SHA-256 b11ee20f7f3ca8e96fece093f4920138c3c99c7d23866d607fdc52b3305e8f9e。
  - tests/probe_movie_service_qemu.py 原厂系统挂卡后命令 2、3 均返回，间隔 12.053301 客体秒，样本入口 0、SD 内容相同；.local/movie-service-7bsxu6xa/summary.json SHA-256 83cd360025ad424d491d6b09c3891d51728d594049ee82d9bf6756336f14a522。
  - pytest -q tests/test_movie_trace.py → 8 passed / 0 skipped；集成补丁在 e365ac4e 检查、应用并比对本轮两份脚本，SHA-256 33521f8598c0cd36451d780b3ba26ccee57bafbe820ccfb3ad4a4d5fc97ea34e。完整录像与上机门禁待验。

- **2026-12-11 22:15 CST · 按机主要求从录像观测转入 M2**。M1 状态、三份回放/整机报告及待验边界已汇入 HANDOFF.md 首节，M1.1 保持开放。
  - M2.1 定位 IMPJPGEN 索引 0x78、消息处理 0x1012575C、请求描述符来源。三条 ISP 函数在 Unicorn 各验证两个模拟寄存器组，单次参数长度 412/516/36 B。像素平面和取景参数构建器待查。
  - M2 RGB24 参考实现：23×17 合成 JPEG，恒等/非线性分别改变 0/391 像素，两者相对 FFmpeg 最大通道差 0。按 PHASE3-MEDIA.md 的定向 pytest 命令运行 → 18 passed / 0 skipped。outputs/phase3/photo-lut/verification.xml SHA-256 8b33fb919d46f100c4fafdd576bc13bd6f323fecaa0be44a04c1e2a0cca7e64a。

- **2026-12-11 22:34 CST · M2 读卡与 JPEG 配置边界**。tools/verify_photo_table_qemu.py 验证完整/缺失/长/短四次虚拟卡启动，14,739 B 色表逐字节一致；读卡子项已勾选。
  - tools/verify_photo_worker_qemu.py 同包 16,248 B，SHA-256 94631c3233f3a1b18c7fa0f0768a3113250bc760943b7820c81d6665c9ed6072。显式台架调用 8×4 双平面，恒等改变 0 分量、非线性改变 64 分量，最大误差 1。summary.json SHA-256 dc7e56b2116ec1b56ada31f3c04cd5d7e11c5473a94fc43429f130cdc13df8f2。
  - 同包三语菜单 S=01，三次两种告警均为 0。menus.json SHA-256 a44ecc3f05991701f3e09a5330c944dbeb5f456eae14e29febd8a893c9928790。pytest tests/test_photo_{table,isp,lut_frame}.py → 41 passed / 0 skipped，报告 SHA-256 0cf3ca45f7ec721755c8c580bdf529e9f118b62965f072dec8c73b0a5c9609a6。
  - tools/probe_qemu_photo_encoder.py 完整原厂系统首次配置写 0x24073000 即报告未建模；.local/jpeg-setup-kcffvmu9/summary.json SHA-256 0f423a6c283eef1b9675c1d9580ff8c593606ac639dfd76174eae4f46cc6060a。尚未接入原厂拍摄回调，无成片、未发布。

- **2026-12-12 · GitHub 进度归档检查**。补齐 QEMU 集成补丁中的三项已有回归脚本，在 e365ac4e 执行 git apply --check 并实际应用，17 个文件与工作区逐字节一致。补丁 SHA-256 f294dd6d955e27a31da29eeef04e02134df7196a5a3c93680168768c43315475。
  - 主项目定向复核 `pytest -q tests/test_movie_trace.py tests/test_photo_isp.py tests/test_photo_table.py -k 'not worker'`，26 passed / 8 deselected。照片 JPEG 实机门禁状态见 HANDOFF.md。
