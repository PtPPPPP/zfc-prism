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
- [x] **M1.1 Static analysis & address mapping of `ICM-42605` and movie frame/clock hooks in stock EG (`inputs/Z_fc_0181.bin`)** *(offline disassembly complete; physical movie ISR/ODR readout pending camera capture)*:
  - Disassembled `ACCEL_READ` (`0x1021911C`), `ICM_WRITE_REG` (`0x10219212`), `IMU_INIT` (`0x1021959C..0x1021975E`), `I2C_CHECK`/`I2C_XFER` (`0x101DCF30`/`0x101DCFAC`), `I2C_LL_XFER` (`0x1007F6F8`): `[0xC1807DDC]==1` selects `0x68`, `rx_len=6` stops at `0x24`, stock init never writes `0x4F` (`GYRO_CONFIG0`).
  - Verified EG VAs & instruction bytes in `docs/ZFC-C181-ADDRESS-MAP.md`: `CLOCK_US` (`0x101D6708`, `CNTPCT/48`), `MOVIE_REC_RESET_SITE` (`0x102874D4`, 10 B), `MP4_SAMPLE_ENTRY` (`0x10449D06`, 12 B), `MP4_HEADER_BUILDER+8` (`0x102EC940`, 12 B), and `PAGE` (`0x104D030C`).
- [x] **M1.2 Add controllable `ICM-42605` I²C (`0x68`) emulation to `zfc-qemu`**:
  - Extend `zfc-qemu/qemu/nikon-z30-display.c` so `I2C 0x68` register writes (config) and multi-byte reads (`0x1F..0x2A`) return deterministic simulated stationary & axis-rotation values instead of NACKing.
  - Ensure `zfc-qemu` builds cleanly and existing regressions (`verify.py`, `verify_firmware_update_qemu.py`, `verify_wlcp_qemu.py`, `verify_telemetry_qemu.py`) stay green.
- [x] **M1.3 Implement Phase 3B `WLCP` v2 card module & host pipeline** *(card build + host `gyro_to_jsonl.py` offline complete; real-hardware `GYRO.TS6` capture + `MP4Box` MOV muxing pending physical SD/camera)*:
  - Implemented `G1` (`src/media/gyro_rec.c`, `src/zfc_prism/loader/gyro_rec.py`, `tools/build_gyro_rec.py`, CLI `build-gyro-rec`): arms on start/first frame, buffers 64-bit `CNTPCT/48` microsecond + 12 B `ICM-42605` 20 B `GYRO.TS6` records in private DRAM (up to 4,096 records, zero SD I/O while recording), and exports `GYRO.TS6`/`GYRO.INF`/`WL.LOG` on Firmware Version page (`0x104D030C`).
  - [x] Convert indexed GYRO.BIN or clocked GYRO.TS6 to JSONL and verify MOV packet readback on a synthetic clip.
  - [x] Add CLI builder command (`build-gyro-card` for startup burst + `build-gyro-rec` for `G1` recording-lifecycle capture).
- [ ] **M1.4 Full 3-Layer Verification of the final `WL.PAT`** *(L1/L2/L3 offline emulation passed; real-hardware calibration capture & physical camera movie test pending SD card)*:
  - [x] **L1**: `build_gyro_rec.py` + `unpack_wlcp` + Capstone full disassembly + 3-base relocations (`outputs/phase3/gyro-rec/G1.wlcp` = `86,092` B, SHA-256 `4e734236d2ffd3774f45379e5a73831509a22e747bb49a6294378943197ebdbb`).
  - [x] **L2**: `tests/test_gyro_rec.py` (5/5) + `test_media_thumb.py` (2/2) + `test_gyro_to_jsonl.py` (9/9) + `test_movie_trace.py` (8/8) + `test_lut_combo.py` (3/3) + `test_phase3_media_files.py` (1/3 passed, 2 `test_gyro_mov_round_trip` skipped without `MP4Box`/`GYROFLOW_PROTO`).
  - [x] **L3**: `tools/verify_gyro_rec_qemu.py` cold-boot QEMU regression (`idle` `ER=0x47310000`, `recording-lifecycle` `ER=0x4731100C`, 240 B `GYRO.TS6` -> 12 JSONL samples, `Z30_LAB_UNMODELED == 0`, `Z30_COPY_REJECT == 0`) + `zfc-qemu/tests/verify_gyro_qemu.py --clocked` green.
  - [x] Document hardware calibration capture steps (stationary + yaw/pitch/roll sequence) cleanly in `docs/PHASE3-MEDIA.md`.

### Milestone M2: Phase 3C — In-Camera 3D LUT (`photo-lut`)
- [ ] **M2.1 Static analysis & address mapping of Z fc C 1.81 Still & Liveview LUT hooks**:
  - [x] Phase 4 离线决策子项。SIMD 许可、任务切换、7912 访存、M 双表面与 L 专用池和所有权评估完成。主图真机功能未验。
  - [x] DMA640 v3 离线子项。4 行宽读条带、65³、超时双日志、ROM 别名核对及三层离线门禁完成。
  - [x] DMA640 v3 首张 640×424 实拍发布。DSC_7912 的双日志、图层、青橙效果及耗时核对通过。未处理 L 主图。
  - [x] NV65 整数热循环、误差评估、CPU640 隔离构建与小尺寸 DMA 预案。未部署，待审核。真机 CPU 时间与 DMA 证据仍缺，按用户要求暂缓大图池。
  - [x] 离线副本和重试子项。已验证单次私有处理、多次提交、误用拒绝和两个通用池的模拟容量。未验证真机副本可见性、归还或时延。
  - [x] JP5 色卡与主图原片逐点复核，亮度与色度均通过全范围 NV16 判据。IMPJPGCO 合成完成事件验证一次准备、多次提交。独占时段与缓存同步待验。
  - [x] JP5 首次实机网格与原片逐点核对，支持 NV16 排列、全范围亮度。色度范围及可写时段待验证。
  - [x] 第四版实机单拍，四组 surface / IMPJPGCO 参数配对与相机文件中的四幅 JPEG 尺寸核对。仅覆盖本次设置，尚未确认内存像素排列、色彩范围、缓存同步和可写时段。
  - [x] 独立 JPEG 参数观测卡离线验收。P3 宽高与 EXIF 选择、原厂消息重试、只读记录及版本页导出已用合成输入验证。真机像素和同步另验。
  - Locate and document in `docs/ZFC-C181-ADDRESS-MAP.md` and `docs/PHASE3-MEDIA.md`:
    1. Still pre-JPEG encoding YCbCr/frame callback site (`IMPIIP` / `IMPMIPU`), including exact pixel format (`YCbCr` subsampling/range), dimensions, line stride, buffer addresses, and lifecycle;
    2. Liveview frontend ISP `LVIIP` parameter builder feeding `0x1011D68C` (`0x20383900`), `0x1011DAD8` (`0x20385134`), `0x1011DF14` (`0x20381F90`) for 60fps `MP01` approximation.
      - [x] Mapped `LVIIP`/`LVMIPU` builder chain (`0x1009DFC4 -> 0x100AA6E8 -> 0x100AADD6 -> 0x100C9092 -> 0x1011D44C/0x1011D8FA/0x1011DE20`) and `lut_payload=[hl_params+0x360]` offsets in `docs/ZFC-C181-ADDRESS-MAP.md`, verified across bank 0/1 in `tests/test_photo_isp.py`.
      - [x] Implemented `LV1` (`src/media/lv_lut.c`, `src/zfc_prism/loader/lv_lut.py`, `tools/build_lv_lut.py`, `tools/fit_liveview_lut.py`) redirecting transient `mipu_desc` Gamma/Tone/Hue pointers from `A:\ZFC\LVLUT.BIN` (`5,120` B) and dumping stock references to `A:\ZFC\LVREF.BIN` (`4,096` B); passed Unicorn bank 0/1 MMIO tests and QEMU cold-boot (`ER=0x4C562000`/`0x4C561001`). Offline verified; hardware `LVREF.BIN` capture pending.
- [ ] **M2.2 Implement Phase 3C `WLCP` v2 card module**:
  - Support loading a strict 8.3 LUT data table from SD card (e.g. `A:\ZFC\LUT.BIN` / `LUT.YF4` / `LUT.MP1`), safely skipping transformation with clean logging if absent.
    - [x] 独立读卡组件只接受 14,739 B 的 LUT.BIN，完整、缺失、过短、过长均已在虚拟卡冷启动回读验证。状态字区分未启用原因；完整成片路径另行验收。
    - [x] Added Adobe `.cube` to `NV65` direct compiler (`tools/nv65_table.py --cube`) verified byte-exact on 17³ identity/nonlinear and within error <= 2 on 33³ in `tests/test_cube_nv65.py`.
  - Implement in-camera LUT processing hook(s) using Keystone Thumb-2/ARM and expose via CLI (`build-lut-card` or unified card builder).
    - [x] Implemented `M9` (`src/media/m9.c`, `src/zfc_prism/loader/m9.py`, `tools/build_m9.py`, `tools/read_m9.py`) supporting unlimited M-size shots, runtime `A:\ZFC\LUT65.BIN` (`1,099,012` B) loading, Pool 9 slot rotation, `event_bits & 1`, and 256-sample `M9.BIN` audit; passed Unicorn (`tests/test_m9.py`) and QEMU cold-boot (`tools/verify_m9_qemu.py`). Offline verified only (real camera pending).
    - [x] Unified `M9 + LV1` combo card (`src/zfc_prism/loader/lut_combo.py`, `tools/build_lut_combo.py`) & `python -m zfc_prism build-lut-card` CLI (`combo` | `m9` | `lv1`, optional `--cube` + `--no-lvlut`), passed Unicorn (`tests/test_lut_combo.py`, `ER=0x434C1202`/`0x434C1102`) & QEMU cold-boot (`tools/verify_lut_combo_qemu.py`). Offline verified only.
- [ ] **M2.3 Full 3-Layer Verification of the final `WL.PAT`**:
  - [x] 合成输入子项。原厂消息重复提交验证，QEMU 配置与启动，主机 JPEG 编码与虚拟 FAT 回读，三语菜单和模块散列核对。未覆盖实机快门和硬件编码。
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
- **2026-12-12 12:12 CST · M2 JPEG 输入与虚拟卡回读**。python3 tools/build.py 重建 QEMU。主项目 .venv/bin/python ../zfc-qemu/tests/verify_lut_qemu.py → 45 passed / 0 skipped，3 组对照、3 次合成输入和三语菜单通过。
  - 实验模块 16,248 B，SHA-256 94631c3233f3a1b18c7fa0f0768a3113250bc760943b7820c81d6665c9ed6072。正常启动均 S=01，未建模及复制拒绝为零。主机 FFmpeg 编码，恒等与缺表字节相同，非线性解码最大差 82。
  - .local/photo-worker-0ur_vt4m/evidence.json SHA-256 50004551c0aad51e3e01a2c538aae87a6ae56223f1bd26a90040f7fd96909786。git apply --check 后还原 18 文件一致，补丁 SHA-256 1152185be3c39b0c13090823ea48e4e9e0bad7656cef6dfa317ecfc53bf32147。
  - 模拟消息重复启动时仅准备一次。仍需真机平面格式、同步及所有权证据，无快门回调和硬件成片验证，未发布。

- **2026-12-12 12:16 CST · M2 上游复用核对**。用 `.venv/bin/python` 与 hashlib 只读核对 PuzzleFF/zfc-patchkit@35983cf8 的 patches/zfc-v2.json，原厂及常驻各 48/48 项匹配，42 项在代码窗口内。配方 SHA-256 为 e80525a209ec26c3c9d6eeeda844a6f8fab994fb014d8178a82010a8b4fe27a5。
  - outputs/phase3/patchkit-35983cf8-windows.json 的 SHA-256 为 8f4fc98e90615c0d5cb124e32a068519cb4e66dddf8e5e43451a2a0cb0101e72。地址表已登记 P1–P9。仅文件核对，未改 EG 或卡包，M2 验收状态不变。

- **2026-12-12 12:26 CST · M2.1 诊断子项**。独立 outputs/phase3/photo-observer/card/ZFC/WL.PAT 1,868 B，SHA-256 c23ea408d10bac8d800d90b625a0f4aec77729a54558fde986fd78490d971109。WLCP、重定位与两段代码 388/388 B 解码通过。
  - `.venv/bin/pytest -q tests/test_photo_observer.py tests/test_photo_isp.py::test_stock_jpeg_request_lifetime` 25 passed / 0 skipped，补充尺寸表后定向复测 3 passed / 0 skipped（同组）。原厂重试两次只观测一次。
  - `.venv/bin/python tools/verify_photo_observer_qemu.py` 五次冷启动成功，三语各两条，空白无文件，独立 LUT 改变 0/64 字节，观测器改变 0。两类告警全零。photo-observer-e8vfa70c/summary.json SHA-256 e9487f94a10587782c30ee78cdb18fdeccc1f5409e2750fc1dad264569f47ab9。
  - `tools/check_photo_observer.py` 合成 JPEG 尺寸比对通过。zip 解包单文件与冷启动输入相同。待机主回传一张原始 JPEG 与 JPGOBS.BIN、WL.LOG。无实机观测结果，M2 整项开放。

- **2026-12-12 12:39 CST · M2.1 JPO2**。首版真机卡 S=01，进版本页后无 JPGOBS.BIN。ffprobe 读 DSC_7901.JPG 为 5568×3712，SHA-256 4e2783f30f1361b604da7226e78e3f29418a1660a463fd4c03622898aefda7ba。未确认缺文件原因。
  - 第二版增加输入表面、EXIF 宽度、空记录导出与 ER 提示。四段 770/770 B 解码。`.venv/bin/pytest -q tests/test_photo_observer.py tests/test_photo_isp.py::test_stock_jpeg_request_lifetime` 27 passed / 0 skipped。
  - `.venv/bin/python tools/verify_photo_observer_qemu.py` 五次模拟冷启动两类告警均零，三语各 6 条，空记录 16 B，独立 LUT 改变 0/64 字节。photo-observer-9mpb3hnh/summary.json SHA-256 300fb956ea41fc4d5a6988ff9043a37f82091c8b0455b123ef82f34b509a79d9。
  - 机主授权替换卡上 ZFC/WL.PAT，sync 后读回 2,332 B，SHA-256 c8acd659e4d284e924de785b3b9bf0fdc04c89c86c850d34b808d5fba50cf1b7。原片和日志不变。文件管理器占用，未强制卸载，待第二版实机回传。

- **2026-12-12 12:48 CST · M2.1 分文件回读**。实机第二版 ER 4A320407，但 JPGOBS.BIN 为 16 B 零记录，原因未明。DSC_7902.JPG SHA-256 5df7e179ace908e552d1c460db2e70a991c6a05df71e15aa37dc989e996b9811。
  - 第三版四段 1,062/1,062 B 解码。`.venv/bin/pytest -q tests/test_photo_observer.py tests/test_photo_isp.py::test_stock_jpeg_request_lifetime` 37 passed / 0 skipped，含先空后七条及多次进页。
  - `.venv/bin/python tools/verify_photo_observer_qemu.py` 五次冷启动各 S=01、两告警零，三语 4A370906、空白 4A300900、独立 LUT 0/64 字节。photo-observer-s5h8kh_3/summary.json SHA-256 f030d92bee086c0cc9161e9dac808e402eb144e4984ed41e16f2fdb0b890d319。
  - 机主授权替换 WL.PAT，sync 后读回 3,936 B，SHA-256 9b8c3b22070ee7789b634d9a2652b127346c9d21e0b5630c597cf04c50189e15。原片、诊断与日志一致，udisksctl unmount 成功。待第三版实机数据。

- **2026-12-12 12:52 CST · M2.1 第三版实机首轮**。B0F F3 S2 C01，ER 4A300900。check_photo_observer.py 读 JP3_00.BIN 为 16 B、0 条、lost=false。DSC_7903.JPG SHA-256 2429bdc0d11cd4a633cc7e05428b55c175774d97652a2e0e814169ba596687a5。卡包与已验第三版相同。
  - `tools/verify_photo_observer_qemu.py` 新增的 run(revisit=True) 单独定向运行 1/1 通过，简中同次启动先零后七条合成事件，FAT 回读 16 B 和 296 B，两类告警零。photo-revisit-psmz0ocm/summary.json SHA-256 569ff3c2cbb8acbf90cfe3b3fa798df778b9855e386b64dabab44704705f1284。
  - 实机是否先拍后加载未知。卡未改动，udisksctl unmount 成功，待一次先确认版本页再拍摄的同次开机对照。

- **2026-12-12 13:02 CST · M2.1 双路径**。第三版实机 ER 4A360815。check_photo_observer.py --recover-er 4A360815 从零计数头的 856 B 文件解析出 21 条未校验候选，JP3_15.BIN SHA-256 4dc9eea2992a0417109e46610c4cd7af082248d6a6c3e92e70ada79f194996dc。
  - 新增 IMPJPGCO 观测和空记录隔离。修正静态测试对跳转字面量对齐的假设。五段代码 1,236/1,236 B 覆盖。`.venv/bin/pytest -q tests/test_photo_observer.py tests/test_photo_observer_recovery.py tests/test_photo_isp.py::test_stock_jpeg_request_lifetime` 52 passed / 0 skipped。Unicorn 候选参数回放 24/24。
  - `.venv/bin/python tools/verify_photo_observer_qemu.py` 六次冷启动 S=01、两类告警零，三语各 8 条，重复进页 0→9，独立 LUT 改变 0/64 字节。photo-observer-fc49nv6e/summary.json SHA-256 d947863431992d3528eff9ba944b47ddcd38c9cb17de4b18ced5adb46df4a9ad。
  - 机主授权替换后同步，卡上读回 4,292 B，SHA-256 dda372929151c97527db6293b3b18f65e125169d3dba3d9938f5a217803944f3。原片和诊断文件未变，udisksctl unmount 成功。第四版未实机验证。

- **2026-12-12 13:06 CST · M2.1 第四版实机单拍**。WL B15 F3 S2 C01，ER 4A4E090B P4 T2。check_photo_observer.py 严格解析 JP4_0B.BIN 456 B、11 条、无丢失标记，SHA-256 eef17989ccb8044986cee8bd4b82c63ab2964698c4ac5770f9d3aeb73826e514。
  - DSC_7907.JPG SHA-256 bd4d40da4e5a26f0ea05d7d9a327aae978dc946253c35cba725582de13db2e13。Pillow 按 MPO 和 JPEG 解码 4 幅图，4/4 输入与 IMPJPGCO 匹配。verified-pairs.json SHA-256 0deb45a74748e09b39c0dbd243e6ff7a03215b2a8b2379812cc34fbcde01b68f。
  - pytest 定向 test_unicorn_resident_telemetry_banner_hook 及 test_unicorn_inittask_stub_waits_for_sd_mount_then_loads，2 passed / 0 skipped。卡未改动。M2.1 整项仍开放。

### 2026-12-12 13:17 CST · M2.1 JP5 主图稀疏采样，待真机
- `.venv/bin/pytest -q tests/test_photo_samples.py tests/test_photo_observer.py` 65 通过、0 跳过。第四版哈希不变，第五版通过 CRC、Capstone、重定位、寄存器、192 次半字读取及错误路径检查。
- `.venv/bin/python tools/verify_photo_samples_qemu.py` 合成输入 6/6 冷启动，三语、空记录、重复进页、独立 LUT 对照 0/64，未建模和拒绝均为 0。报告 SHA-256 `ffaad444041947c06fe360d49ccca8b35c8816a76f5812223e6c903af4b166db`。
- 卡上 WL.PAT 2192 B，回读 SHA-256 `2473c99ba768bf9a59b828d994ecef2bce7b1a47ed7016fdcb0feecb849ed827`。旧日志、原片不变，已卸载。待 JP5_01.BIN 与同一张原片确认布局和范围。

### 2026-12-12 13:21 CST · M2.1 第五版真机 7908
- ER 4A580901，JP5_01.BIN 440 B，SHA-256 `d92c3ba072e262916688e72109f798deaa19d08642f33c1dc197f075c12fc236`。DSC_7908.JPG SHA-256 `fe9573f3acd073a524d8a9f7a05e5a8921f664a9a9457cf3c7fb8085519cda28`。
- `tools/check_photo_samples.py` 返回 1，亮度全范围，排列 CbCr 4:2:2，色度范围分差 0.455，待色卡复测。未改卡。
- `pytest -q tests/test_photo_samples.py tests/test_photo_lut_frame.py` 28 通过、0 跳过。Unicorn 样本副本恒等 / 非线性改变 0 / 312 B。色卡理想合成输入的范围分差 6.185。

### 2026-12-12 13:27 CST · M2.1 第五版色卡实机 7909
- ER 4A580901，JP5_01.BIN 440 B，SHA-256 `664e11549c40b1af60231d1db6775a0c3930c9d9e4f6f13f3a964dbc10f4521d`。DSC_7909.JPG SHA-256 `9533d3e686f3822a01d81da594c5bc42e99d17c840ce17690f48f46535d3bbf5`。
- `tools/check_photo_samples.py` 返回 0，支持全范围 NV16，色度分差 3.586。未改卡。
- `pytest -q tests/test_photo_{samples,co_lifecycle,lut_frame}.py tests/test_photo_observer.py::test_surface_message_routing` 37 通过、0 跳过。色卡样本副本恒等 / 非线性改变 0 / 347 B，模拟事件覆盖 1–3 次提交及提前通知。

### 2026-12-12 13:38 CST · M2.1 独立副本和模拟内存
- `pytest -q tests/test_photo_{stage,table,co_lifecycle,lut_frame}.py` 65 项及新增 `test_preview_size` 6 项均通过，0 跳过。160×120、640×424 合成输入逐字节一致。已核对重试三次、提前通知以及源平面零写入。
- `tools/verify_photo_stage_qemu.py` 6/6 冷启动，非线性 347/384 B、恒等及缺表 0 B，三语正常，告警 0。离线模块 16660 B，SHA-256 `bec475357614906c496e92f8f4fd657b6961e88cb9516361bfd45773ed3c7687`，无实机挂钩或装卡。
- `tools/verify_photo_mmu_qemu.py` 核对 41 个区段、两池分配。报告 SHA-256 `cfcdd75ea66e5b2a76a6042c2ad07e885c5e64304e36705047f28be6c034d567`。`tools/profile_photo_stage.py` 指令计数外推 L 约 61.3 亿次，尚无真机耗时。

### 2026-12-12 13:57 CST · M2 离线 NV65 与 CPU640
- `tools/lut_hotspots.py`、`nv65_table.py --fixtures`、`nv65_verify.py` 实测 296.41 → 29.00 次/像素。524 B 核心 SHA-256 `1ab8479db255e022f2657babd19692189b5714e826fd70f8ba838a1383a00abf`。非线性表绝对误差最大 2、P99 为 1。
- `pytest` 定向 71+23 项无跳过。`verify_photo_stage_qemu.py` 6 次冷启动通过，`nv65_stale.py` 合成单行异常 16/16 命中。
- `verify_lut_bench.py` 三语超时、`verify_lut_bench_control.py` 合成成功、`nv65_crosscheck.py` 抽检一致。CPU640 1100792 B，SHA-256 `998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254`。待审核，未写卡，实机耗时及 DMA 未验证。

### 2026-12-12 14:24 CST · M2 CPU640 独立卡
- 机主指定 CPU640。配置本地 ARM 工具链后 `.venv/bin/pytest -q tests/test_nv65_bench.py` 21 通过、0 跳过。核对既有 QEMU 三语保护路径及合成成功报告，哈希与 manifest 相符。
- 32 GB FAT32（5C19-1C12）仅写 ZFC/WL.PAT。sync -f、udisksctl 卸载及只读重挂、cmp 和 sha256sum 核对 1,100,792 B，SHA-256 `998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254`。已卸载。
- 未改第五版卡，待本次 WL、ER 与 LBCPU.BIN。真机时延及 DMA 未验证。

### 2026-12-12 14:29 CST · CPU640 首次上机未挂卡
- 机主报告 32 GB 卡无法访问、机内无法格式化，WL B0A F0 S0 C00，ER 00000000 P0 T0。未进入测速，耗时无数据。
- UDisks2 Filesystem.Check 返回 true。只读挂载 5C19-1C12，仅 ZFC/WL.PAT，1,100,792 B，sha256sum 998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254。无 WL.LOG 或 LBCPU.BIN，已卸载。未修复或重格式化。

### 2026-12-12 15:55 CST · M2 CPU640 换卡对照
- 机主指定 64 GB NIKON Z FC（5AD1-6B03）。原 exFAT 分区无 ZFC 目录，保留原片与分区，未格式化。沿用已通过 21 项测试与 QEMU 冷启动的 CPU640。
- 写入 ZFC/WL.PAT，sync -f 后 dd iflag=direct | sha256sum 回读 1,100,792 B，SHA-256 998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254。写入期间未见新增 I/O 错误。待实机 WL、ER 和 LBCPU.BIN。

### 2026-12-12 15:57 CST · M2 CPU640 首次实机执行
- 64 GB 5AD1-6B03，机主屏显 WL B1B F4 S2 C01 ER 6F000004 P4 T2。WL.LOG 为 S=01，未生成 LBCPU.BIN。归档 outputs/phase3/camera-baseline/cpu640-20261212-1557。
- sha256sum 回读 WL.PAT 1,100,792 B，998f10e27aef52472aa046760215b820f0538c29efb4e27b6476472a90c78254。定向 pytest -q 'tests/test_nv65_bench.py::test_record[timeout]' 1 通过，0 跳过。
- 处理块后触达预算，含准备的累计时间也会触发。无纯处理耗时、完成行数或 Clean 数据。未改卡，未放宽预算。

### 2026-12-12 16:14 CST · CPU640 v2 独立诊断
- build_lut_v2.py 生成 1,102,576 B，SHA-256 0f408f30ab692381ef970ef6edb8d26068b9c73206e74f6bfb7ed2bbc86c4120。定向 pytest（CPU640-V2-REVIEW.md）71+23+24 通过，无跳过。
- verify_photo_stage_qemu.py 6/6，verify_lut_v2_qemu.py 5/5。受控成功和第四组 72 行超时均回读双日志，三语默认时钟验证退出。QEMU 报告 SHA-256 709d4640f29256363a85612d674cda438e9cdf4f1a9f0aa273a099e9d9ead0c5。
- package_lut_v2.py 核验 CPU640-v2-review.zip，SHA-256 ffe2584d599435be68b63b4cf6b8a48056c7e5da2067b591b5335308c2fcaadb。机主随后授权 64 GB 卡 5AD1-6B03 装卡。归档 v1 与 S=05 旧日志，sync、直接读回、只读重挂 cmp 和 sha256sum 一致，已卸载。
- 未改 JP5 或常驻，尚无 v2 真机计时，继续暂缓 DMA 与大图池。

### 2026-12-12 16:17 CST · CPU640 v2 首次真机双日志
- 64 GB exFAT，WL B1F F4 S2 C01 ER 6F20004A P4 T2。输出归档于 outputs/phase3/camera-baseline/cpu640-v2-20261212-1617。LBCPU.BIN SHA-256 b1f4ca4e12d55d72f3b1bebf74e89d82c494ec3ebb5da06d50c511fcfab15508，WL.LOG 73e9fb4ff900c592e00e88212155a013715b6a3c27c14761f720282e0ff1b2ff。
- tools/read_lut_v2.py LBCPU.BIN --log WL.LOG 校验通过。完成 120/56/288/64 行，含准备的计时区 75050 µs，随机惩罚 5.5361/5.7030 倍。卡未改动，已卸载。
- 归档 footprint.py 重放固定种子，640 随机涉及 16986 条节点行，平滑 1 条。建议 33³ 对照，未确认 DVFS、页属性或实际缺失率。未启用真实 DMA。

### 2026-12-12 16:38 CST · M2 CPU640 v3 离线审核
- nv33_table.py --fixtures、nv33_verify.py、nv33_crosscheck.py 核对 65³、33³ 硬截断及外推。选择硬截断，35.00 对 29.00 指令/像素，非线性最大 4，恒等误差 0。accuracy.json SHA-256 487202c93a77c4ff18f690c53d2ed99ee13d393b68f0131ff7c4ec059103d18d。
- 独立副本 pytest -v 309 通过，0 跳过。verify_photo_stage_qemu.py 6/6、verify_lut_v2_qemu.py 5/5、verify_lut_v3_qemu.py 5/5。人工超时 72 行，后续三组完整，双日志与退出通过。v3 QEMU 报告 SHA-256 c22d3b31a800aa132553faef5e6105858b06f8e48f99b44eacf569d5a82e248b。
- build_lut_v3.py 输出 1,289,648 B，SHA-256 800f14173ecd4fead682fce6c9d9e522338f4a0973a7af408d4575956ddd043a。package_lut_v3.py 核验 CPU640-v3-review.zip SHA-256 0e99166a988660ce9f8aebe55107e3296a6b5c7cf3d8e661864c354e10e9fa17。
- 等待机主审核。未写实体卡，v2 归档哈希一致，未接 DMA 或专用池。待同轮真机对照按 2–3 秒产品门槛决策。

### 2026-12-12 18:26 CST · CPU640 v3 获授权装卡
- 64 GB exFAT 5AD1-6B03，v2 模块与双日志已核验并归档于 outputs/phase3/camera-baseline/cpu640-before-v3-20261212-182630。卡上旧日志保留为 WL.V2 和 LBCPU.V2。
- 复核审核 ZIP、unpack_wlcp 与原 309 项测试、5 次 v3 冷启动记录。ZFC/WL.PAT 1,289,648 B，sync -f、dd iflag=direct | cmp、只读重挂 cmp 及 sha256sum 一致，800f14173ecd4fead682fce6c9d9e522338f4a0973a7af408d4575956ddd043a。已卸载。
- 待机主首次实机运行 v3 回传 WL、ER、LBCPU.BIN 与 WL.LOG。未改常驻、照片或原审核压缩包。

### 2026-12-12 18:28 CST · CPU640 v3 首次机内七组对照
- WL B15 F4 S2 C01 ER 6B030000 P4 T2。归档 outputs/phase3/camera-baseline/cpu640-v3-20261212-1828。LBCPU.BIN SHA-256 9254e2e6cab37cc16685026dd5b42d5cb10777dfb9ab3abbde67900a353c595b，WL.LOG 95f960fc531eb38665884e2215fbe2a896b3ef2340717e2bc696ff402b8933b2。
- tools/read_lut_v3.py LBCPU.BIN --log WL.LOG --hardware 通过。7/7 组完整、签名一致，45750 µs。实拍切片 65³ 2797 µs、33³ 3285 µs，外推 3.010915 / 3.536237 s。result.json SHA-256 fccd1dc50a5b0c41e6505b88325b1f4345c7077f58b368904993f6a91d98d848。
- 建议优先复测 65³，未达规格锁定条件，未启用 JPEG DMA。核对模块与审核包相同，64 GB 卡已卸载。

### 2026-12-12 18:48 CST · DMA640 离线审核候选
- 隔离 pytest 309 passed，verify_photo_stage_qemu、verify_lut_v2_qemu、verify_lut_v3_qemu 共 16/16。test_dma640 新 36 项，复核旧 28 项。verify_dma640_qemu 与 verify_dma640_nomem 4/4，含合成超时、槽不足及分配失败。
- build_dma640、dma640_trace、package_dma640 完成。WLCP 1643732 B，SHA-256 faaafaf7ea64504518cf39ac9d54ae69603ddab95cf19f4dc8f4c9ce14e9d953。
- DMA640-review.zip SHA-256 22d3f1f0164ac0f58b8cc22577e03017163e37436ec7a0307729292a707058e1。未改实卡、常驻或 v2/v3 归档。v3 实机归档 1/3，待补测及审核，硬件可见性未验证。

### 2026-12-12 18:51 CST · v3 真机 2/3
- read_lut_v3.py --log WL.LOG --hardware 与 sha256sum -c 通过。7/7，ER 6B030000，LBCPU.BIN SHA-256 2f5a1cf8fadee08f4a3051cc04444ce2177c038dd911ebf74d87cbb96859d056。
- 65³ / 33³ 照片切片 2797 / 4211 µs。卡已卸载，待第 3 次，未装 DMA640。

### 2026-12-12 18:53 CST · CPU640 v3 三次实机归档完成
- read_lut_v3.py --log WL.LOG --hardware 复核 3/3，21/21 组，零超时。第 3 次 LBCPU.BIN SHA-256 8cdaa983f9faabeb906a4a15be897d48e8d2ca1befd8c7b7740c468bb32266df。
- 照片切片 65³ / 33³ 中位数 2797 / 3493 µs，最慢 3405 / 4211 µs。卡已卸载。DMA640 仍待机主审核，未部署。

### 2026-12-12 18:58 CST · DMA640 已批准部署，待一张原始 JPEG
- 复核 read_lut_v3.py 三次归档 21/21、审核 ZIP 清单与门禁。仅写 64 GB 5AD1-6B03，旧日志改为 .V3，直接及重挂只读校验 WL.PAT 1643732 B SHA-256 faaafaf7ea64504518cf39ac9d54ae69603ddab95cf19f4dc8f4c9ce14e9d953，已安全卸载。
- collect_dma640.py 历史 DSC_7907 阴性对照与 3 个模拟记录校验通过。基准 LUT/Clean 39531/297 µs。未验证硬件 DMA，未改正式卡、常驻或审核包。

### 2026-12-12 19:02 CST · DMA640 首拍超时回退
- collect_dma640.py、sha256sum -c、FFmpeg / Pillow 核验 DSC_7910.JPG，4/4 流解码。DMA640.BIN SHA-256 b2120ba7c267e812f2cdd108f9d29d7b056452ac2ca2e19665f65fc295622b43。
- ER 64000003。预填 5005 µs、128 行 LUT 76940 µs、最终 Clean 未执行。原图回退，DMA 尚未验证。只读回卡，已卸载。

### 2026-12-12 19:15 CST · DMA640 v2 离线门禁完成，待审核
- 隔离 pytest 345 passed，旧 QEMU 20/20。test_dma640_v2 与 reader 40+25 passed，verify_dma640_v2_qemu / nomem / mmu 共 5/5。verify_dma640_v2_lines 覆盖 8480/8480。
- build_dma640_v2 与 package_dma640_v2 完成，WLCP 1686072 B SHA-256 7f0df64be747cb37aa09285ffeaaeb8ed16db1de47252c23925ddf6a3d89bb6e。
- DMA640-v2-review.zip SHA-256 8b1bb5bf332e8d48dd959afa5591e689b3af9a9968ad3b29a66e52d8ca3779ff。解压回读及历史哈希通过，未改卡。未验证真机时延、缓存属性或 JPEG DMA。

### 2026-12-12 19:19 CST · DMA640 v2 机主批准部署
- 已核对审批 ZIP、三层门禁和 v1 归档，仅写 5AD1-6B03。WL.PAT 1686072 B SHA-256 7f0df64be747cb37aa09285ffeaaeb8ed16db1de47252c23925ddf6a3d89bb6e，直接及只读重挂校验通过，已卸载。
- 旧日志隔离，基线清单 601 张。collect.py 解析三种模拟记录通过，待实机原片、WL.LOG、DMA640.BIN。

### 2026-12-12 19:24 CST · DMA640 v2 单张实拍通过
- collect.py、FFmpeg、sha256sum -c 及 QEMU 页表复核。DSC_7911.JPG SHA-256 4d98fb8a6d0e034da33c91e428dc2ea35d7428d1a170dd72768901e90d85195a。4/4 流解码，640×424 逐字节匹配，双日志一致。
- 14.101 ms，探针 12.036 ms，B 9871/256 µs，C 137.5 ns/px。原图字节读取为主要嫌疑，未确认真机页表。卡已卸载，未更改模块。

### 2026-12-12 19:38 CST · DMA640 v3 离线审核
- build_dma640_v3、dma640_v3_mmu、replay_dma640_v3 通过。WLCP 1,650,296 B SHA-256 f88a499bf19b23165fc4ad132b7c8d3847474c75476956db604a99302fb4d066。旧片离线回放 542,720 B 一致。
- 隔离 pytest -v 逐项日志和 XML 均为 475 通过，0 跳过，15 警告，完整报告生成后外壳 143。旧 QEMU 25/25、基础 4 脚本、v3 qemu/mmu/nomem 5/5。合成计时与画面，非实拍。
- package_dma640_v3、unzip、sha256sum -c 通过。DMA640-v3-review.zip SHA-256 7791ff2a295bdb9f5244bbad54949993ede63b279ac8a654e550568e8b06c1c9。未装卡。待机主审核及首张原片和双日志。

### 2026-12-12 19:57 CST · DMA640 v3 机主批准部署
- 核验获批 ZIP、25 项清单、unpack_wlcp、三层证据及历史基线。仅部署到 64 GB exFAT 5AD1-6B03。ZFC/WL.PAT 1,650,296 B，SHA-256 f88a499bf19b23165fc4ad132b7c8d3847474c75476956db604a99302fb4d066。
- sync -f、dd iflag=direct、cmp、只读重挂 sha256sum 一致，已卸载。旧模块及日志保留为 WL.D2P、DMA640.V2 和 WL.D2。602 张照片清单未变。
- outputs/phase3/dma640-v3/deployment-20261212-195601-Bfdb/collect.py 合成日志 3/3。待回卡实拍验片、分项测速和方案判断，别名仍禁用。

### 2026-12-12 20:01 CST · DMA640 v3 首张实拍发布
- collect.py、cmp、sha256sum -c、quality.py 和 FFmpeg 4/4 流通过。DSC_7912.JPG SHA-256 7b20e9ebd8bb73a5f52b7d5a4bb762cf44df6713f17678f280d644fdf6be2a21。
- ER 64030001，双日志一致，4/4 基准，424/424 行，60,980 µs。LDMIA 两行对照 32.03×，L 外推 4.534 s。保持现有模块，暂不启用缓存别名。只读回卡后已卸载。

### 2026-12-12 20:14 CST · Phase 4 离线评估
- phase4_access、phase4_footprint、phase4_surface 完成。原厂函数 4/4 组合通过，M 存在 4176 双步幅与 0xB58000 UV 间距组合。
- phase4_boot、phase4_task、phase4_pool 三次无卡 QEMU 无未建模或拒绝告警。模拟栈 6144 B，池 1 的 23,791,615 B 申请成功。6 项 JSON 校验通过，SHA256SUMS 的 SHA-256 f9b4d92b01c9be7467f840dc16dac32e975e6a87fc2d30c44f0c558149fa98db。
- docs/PHASE4-SCALE-AND-SIMD-EVAL.md 推荐 M 私有副本优先，L 专用池次之。未改汇编、卡或模块。未执行新实拍。

### 2026-12-12 20:38 CST · Phase 4.1 PROBE-ML 离线审核
- build_probe_ml.py 与隔离 pytest -v 完成，496 通过含 21 专项，零跳过。6,416 B WLCP SHA-256 32c9f2c7a2aff01fdd34638e946828d6232684a12d3e5d24dde041ae99152426。
- verify_probe_ml_{qemu,mmu,nomem}.py 共 5 次冷启动通过，旧 QEMU 4+11 组退出 0。两池 237 段 NC。未取得真机余量或耗时。
- package_probe_ml.py、sha256sum -c、解压和解析三组模拟日志通过。ZIP SHA-256 9e7cf5d23db0200ee058d0945b61c54a343e38cb14cd8bc85e5f51ca5ac77181。仅待审，未写卡。

### 2026-12-12 20:44 CST · PROBE-ML 批准部署
- 仅 64 GB exFAT 5AD1-6B03，17 项清单与三层证据通过。WL.PAT 6416 B，直接与只读重挂 SHA-256 32c9f2c7a2aff01fdd34638e946828d6232684a12d3e5d24dde041ae99152426，已卸载。
- 旧版和双日志另存 WL.D3P、WL.D3、DMA640.V3。新目录 outputs/phase4/probe-ml/deployment-20261212-204110-ksmy。wait_check.py 五组原厂调用重放通过，超时为模拟。待同次开机 M/L 回卡。

### 2026-12-12 20:51 CST · PROBE-ML 回卡，部分证据
- 只读差分 DSC_7913–7915 与双日志，sha256sum -c 5/5，已卸载。ER 4D4C0008，read_probe_ml.py 严格拒绝零头，未改原件。第 5 行全零，未取得本次 L 主图计数。
- analyze_capture.py 复核行 1/2/3/6，其中 1、6 受约束恢复。partial.json SHA-256 fc930b49baa3d6653ddffce81f392f1de25340ff0891b2ca9bdde963f1fef9c6。M 双步幅 4224、跨度 32428032、29358 µs，池 8/9 各闲 2。
- docs/PHASE4-ML-PROBE-CAPTURE.md 已验 12 条链接。先解决导出完整性，M 优先研究池 8，未生成新卡包。

### 2026-12-12 21:14 CST · Phase 4.2 M8 v1 离线审核
- build_m8.py、隔离 pytest -v 515 通过，零跳过，19 项新增。M8-v1.wlcp 1358180 B SHA-256 e380724817f0e0875547831fd7ffd7c21a70009d8deca098fa3eec7ff7589a9b。
- verify_m8_{qemu,mmu,nomem}.py 4 组混合及 MMU、OOM 冷启动通过。既有 18 组返回 0。二进制 1424 条 Clean 行覆盖。失去完成凭据时须隔离，未实测耗时和硬件可见性。
- package_m8.py、sha256sum -c、解压 22 项及 4 组双日志和文本复解析通过。ZIP SHA-256 3758e4ecdef05fab3ae4a7dbec0fc602e0b9a9171a4af71e4f9bb534b5e77b4e。未部署。

### 2026-12-12 21:37 CST · M8 v1 获批部署，第二轮待首轮验收
- 仅 64 GB 5AD1-6B03。ZIP 与 22 项清单、三层证据通过。直接读取及只读重挂核对 WL.PAT 1358180 B，SHA-256 e380724817f0e0875547831fd7ffd7c21a70009d8deca098fa3eec7ff7589a9b。已同步卸载。
- outputs/phase4/m8-v1/deployment-20261212-213730-Sypt 保存 verified.json、清单与 606 张 JPG 基线。首轮 M、L 回卡后跑 tools/read_m8.py，耗时、池 8、日志和成片验收通过前不快拍。

### 2026-12-12 21:48 CST · M8 v1 首轮实拍验收
- 只读归档 DSC_7916/7917 和双日志，sha256sum -c 4/4。M8.BIN SHA-256 f556f8009551937973a74fd031105bd6a71652a85cc4a4bac48061ec8585becd。
- primary.py 调用 tools/read_m8.py，保留原状态 8。diagnose.py 核对 11,136 对零差异，M 提交前 2.331 s，池 8 已还，八条记录完整。replay.py 两条合成分支 2/2 确认 v1 极性误报。
- docs/PHASE4-M8-V1-ROUND1.md 记录证据。测试卡已卸载，放行同版第二轮 M 快速双拍，L 继续只读。

### 2026-12-12 22:00 CST · M8 v1 第二轮双拍通过，v2 仅方案
- 只读回卡 7918–7920 及双日志，sha256sum -c 5/5，直接回读相符，已卸载。M8.BIN SHA-256 3681b125aeaca0d962e9852e438ba29b837f3566ab0f20cd25f15f58f3484d13。
- tools/read_m8.py、analyze.py 核对 7919 青橙、7920 原色，7918 独立存档。passthrough.py 模拟 2/2，reuse.py 两轮 22,272 对零差异。
- docs/PHASE4-M8-V1-ROUND2.md 与 docs/PHASE4-M8-V2-PLAN.md 完成。未构建、改写或部署新模块。

### 2026-12-12 22:17 CST · M8 v2 离线审核，未装卡
- build_m8.py、隔离 pytest -v 529 通过零跳过（M8 33），既有 18 脚本和本版 7 次 QEMU 冷启动通过。审核报告 docs/PHASE4-M8-V2-REVIEW.md。
- M8-v2.wlcp 1385516 B SHA-256 61e802bac8a841d4635d91d072879b45b0aaffa1834fbc0a1a31c5314d4c2698。package_m8.py 后 ZIP SHA-256 434557dbcf9e15f1c4f249877a8862f2fdab5fed4625f59632f36872676a7d7e。
- 解压清单 26/26，read_m8.py 重放 5 组 v2 及两轮 v1 通过。等亮度实验 0% 命中增加 5.17% 动态指令，未合入。无 v2 真机结论。

### 2026-12-14 20:59 CST · M2.1 Liveview ISP 链路 + M2.2 `.cube` -> `NV65` 离线编译
- 新增 `tests/test_photo_isp.py`（`LVIIP`/`LVMIPU` 全链 Unicorn bank 0/1）及 `tools/nv65_table.py --cube`（`tests/test_cube_nv65.py`）。
- 未修改冻结中的 `m8.c`、`m8.py` 与 `outputs/phase4/m8-v2/`（ZIP SHA-256 保持 `434557db...`）。
- 联合运行 `test_photo_isp.py test_cube_nv65.py test_nv65_bench.py test_m8.py`：63 passed, 0 failed, 0 skipped。

### 2026-12-14 21:50 CST · M8 v2 首次真机实拍通过（DSC_7947 / DSC_7948）
- 屏显 `WL B33 F4 S2 C01 ER 4D381008 P4 T2`；`M8.BIN` (`7012bbf4...`, 104,448 B) + `WL.LOG` (`cd9dd97a...`, 906 B) + `DSC_7947.JPG` (`51a5763e...`) + `DSC_7948.JPG` (`33ccd115...`) 归档至 `outputs/phase4/camera-baseline/m8-v2-r1-20261214/`。
- `read_m8.py` 退出 0：`DSC_7947` 抽样 `0/11,136` 错误，`jpeg_mae=0.296`，`mae_against_source=10.736`，`codec_valid=1 / codec_status=0 / codec_bytes=3,293,330`，Pool 8 `2->1->2` 平衡。
- 全帧 `2,643.8 ms`（搬运 `400.7` / LUT `2,003.1` / 写回 `215.3` / 抽样 `23.6 ms`，余量 `836.1 ms`）；四等分均衡但各段峰值达 2–4 ms，定位总耗时中约 `0.64 s` 为均匀 RTOS 抢占。
- 第 2 张 `DSC_7948` 干净透传（`redirected=0`、`codec_status=0`、`codec_bytes=3,145,556`）；同时捕获 `seq 5..8` 出现 `event_bits=3` (`bit0|bit1`) 硬件标志与 Pool 8 `free=1/reclaim=2`。

### 2026-12-14 22:14 CST · Task A：M9 多张连拍 + SD 动态 `LUT65.BIN` 离线门禁全过
- 新增 `m9.c` / `m9.py` / `build_m9.py` / `read_m9.py`（未改冻结 `M8 v2`）：启动读取 `A:\ZFC\LUT65.BIN`（`1,099,012` B），支持连续多张 M 照（Pool 9 三槽位轮换）与 `event_bits & 1`，导出 4,096 B `M9.BIN` 与 `WL.LOG`。
- `M9.wlcp` `1,186,668` B（SHA-256 `53d0a104884598fa022ccc6b85512f4b404d949c327a70feefcf11669615f70b`），双基址编译零差异、零 VFP/NEON/aeabi，17 处重定位通过。
- 联合 `pytest` 45/45 通过零跳过；`verify_m9_qemu.py` 冷启动两场景通过（`no-lut` `ER=0x4D392000`、`multi-cube` `ER=0x4D391002`，256/256 样本零误差、`unmodeled=0`、`copy_reject=0`）。仅离线仿真验证，待实机测试。

### 2026-12-14 22:20 CST · Task B：LV1 实时取景 LVIIP 参数重定向与参考导出
- 新增 `lv_lut.c` / `lv_lut.py` / `build_lv_lut.py` / `fit_liveview_lut.py`：在 `0x100AA71A` 仅重定向瞬态 `mipu_desc` 指针至 `A:\ZFC\LVLUT.BIN`（`5,120` B），不改动原厂 `hl_params`，并导出 `4,096` B `A:\ZFC\LVREF.BIN`。
- `LV1.wlcp` `17,640` B（SHA-256 `cf32601558163b8f9dfc922e0f0c9bcb981157b6ed8229b8c03c377dc07ed79e`），双基址一致、零 VFP/NEON/aeabi，9 处重定位通过。
- 联合 `pytest` 49/49 通过零跳过；`verify_lv_lut_qemu.py` 冷启动两场景通过（`ER=0x4C562000`/`0x4C561001`、`unmodeled=0`、`copy_reject=0`）。仅离线验证，寄存器位打包精度待真机 `LVREF.BIN` 实采核校。

### 2026-12-17 02:09 CST · 合一 M9+LV1 统一卡模块与 `build-lut-card` CLI
- 新增 `lut_combo.py` / `build_lut_combo.py` / `cli.py build-lut-card`：合并 `M9 + LV1`（6 处互不重叠 Hook，共享版本页导出 `M9.BIN` + `LVREF.BIN` 与单次 `WL.LOG` 追加）。
- `COMBO.wlcp` `1,204,228` B（SHA-256 `ca3da5489ad5f8263223250f6fa0de4b872981bbe66e55c6d347f0002746242e`），25 处重定位、2 项 `on_load` 通过。
- 联合 `pytest` 52/52 通过零跳过（`test_lut_combo.py` 等 6 套）；`verify_lut_combo_qemu.py` 两场景通过（`ER=0x434C1202`/`0x434C1102`，256/256 精确，`unmodeled=0`/`copy_reject=0`）。仅离线验证。

### 2026-12-17 02:21 CST · M1 Phase 3B 录像生命周期陀螺仪卡 `G1` 离线门禁全过
- 补全 `M1.1` 静态坐标（`0x10219212`/`0x101DCF30`/`0x101DCFAC`/`0x102874D4`/`0x10449D06`/`0x102EC940`），新增 [gyro_rec.c](zfc-prism-main/src/media/gyro_rec.c)（1,976 B Thumb-2）、[gyro_rec.py](zfc-prism-main/src/zfc_prism/loader/gyro_rec.py)、[build_gyro_rec.py](zfc-prism-main/tools/build_gyro_rec.py) 与 `zfc_prism build-gyro-rec`。
- `G1.wlcp` `86,092` B（SHA-256 `4e734236d2ffd3774f45379e5a73831509a22e747bb49a6294378943197ebdbb`），13 重定位、4 编辑位、1 `on_load`，双基址编译一致、零 VFP/div/`__aeabi`。
- L2 `test_gyro_rec.py` 5/5（含原厂 `0x102DF20C -> 0x10449D06` 透明挂钩与 `GYRO.TS6 -> gyro_to_jsonl.py`），联合 `pytest` **28 passed, 2 skipped**（仅缺 `MP4Box`/`GYROFLOW_PROTO` 跳过 MOV 封装）。
- L3 `verify_gyro_rec_qemu.py` 双场景通过（`idle` `0x47310000`、`recording-lifecycle` `0x4731100C`、240 B `GYRO.TS6` -> 12 JSONL、`unmodeled=0`/`copy_reject=0`），`verify_gyro_qemu.py --clocked` 退出 0。仅离线仿真，真机录像标定待 SD 卡。
