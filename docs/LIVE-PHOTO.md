# Live Photo Port — Nikon Z fc C 1.81 (`feat/live-photo`, Phase 1 Standalone)

For the current offline changes, see [取景和实况照片离线排查](OFFLINE-CHECK.md).
The merger now trims leading predicted frames when the encoder's first usable IDR
differs from the estimated GOP boundary. The suffix must still have at least ten
frames. LPL1 event 8 records the trim count in its last argument. Event 16
reports that no IDR left a long enough suffix. These changes have only been
exercised with synthetic input and are separate from the earlier builds below.

SPDX-License-Identifier: MIT
Derived from `WonderLantern/wonder-lantern-z30` (`research/live_photo/live_photo.c`, `features/research/live_photo.py`, `tests/test_live_photo.py`, MIT) and `WonderLantern/wonder-lantern-z5` Live Photo design (MIT). See [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

> **Verification Status**: **`camera_verified: false`** — all L0/L1/L2/L3 results below are offline static, Unicorn, and `zfc-qemu` checks. No real-camera capture or SD deployment has been performed yet.

---

## 2026-12-27 · DMA、文件和 Profile 3 故障恢复

- ID1D 仅接收完整帧槽，ID2E 检查头部、各编码单元和对齐后的整个拷贝区间，异常范围拒绝 DMA。仅测试模式检查帧布局、分配、DMA、打开、写入长度和关闭结果，写入或关闭失败会尝试删除不完整的探测文件。
- 通过 C 1.81 FS_RAW 的 `0x101` 直接创建 LVP 文件，仅收到 `0x80000002` 时递增编号，最多换 20 个名字。QEMU 临时 FAT32 盘实测同名创建被拒且原内容保留。模拟读打开失败、写满、关闭错误等情况。实机 exFAT 待测。
- Profile 3 最多连续等待 1.5 秒以取得 300 ms 空闲窗口，超时交回后台。曝光期间禁止释放。编码器停机等待 15 秒后保留回调和内存，后台继续等待确认，超时的片段放弃合成。退出尚未完成时禁止切换模式，避免 M17 同时启动。长期未恢复时提示重启。
- Unicorn 使用合成图像和编码事件，并加载最终全合包的重定位字节执行拍摄和重名保存。QEMU 另行验证原厂创建行为、冷启动、菜单与持久化。真机录制和归还时序仍待验证。

## 1. Profile 3 Dynamic `ID34` Discovery (C 1.81)

In the static Profile 3 pool table `0x116872B4` (80 entries, base `[desc+0x10]`, size `[desc+0x04]`):

- `ID 0x1D` = `0xEDE3B000..0xEEE5A800` (`5 * 0x339800` B, 1080p source ring)
- `ID 0x2E` = `0xF0C63400..0xFCC63400` (`192 MiB`, H.264 bitstream ring)
- `ID 0x34` = **`NULL`** (NOT statically assigned on Z fc C 1.81)

Disassembly of pool switch `0x1013FC92` → `0x1013F740` (called at `0x1013FD20`) proves that on Profile 3 entry C 1.81 dynamically leases **`0x7C00000` B (124 MiB)** from variable-block **Pool 16 (`0xD4E00000..0xE55E8000`)** via `0x100CC1EE`, storing the lease handle at **`P3_HANDLE = 0xC18C7FD0`**:

| Dynamic Pool | Descriptor | Flags | Size | Base |
| --- | --- | --- | --- | --- |
| `ID 0x34` | `0xC18C80E8` | `0x8` | `0x2400000` (36 MiB) | `POOL_BASE(0x34) = alloc_base` |
| `ID 0x30` | `0xC18C8100` | `0x68` | `0x5800000` (88 MiB) | `POOL_BASE(0x30) = alloc_base + 0x2400000` |

- Stock movie setup `0x102AA6AA` reserves `[0x000000..0x8FF000)` inside `ID34` (`0x2FD000 + 0x5FA000 + 0x8000 < 0x900000`).
- Live Photo's 9 staging slots sit at `ID34 + 0x900000 + stage * 0x2FE000`, covering `[0x900000..0x23EE000)` with **`0x12000` (72 KiB)** margin before `ID30`.
- Profile 3 exit `0x10140190` unregisters `0x34`/`0x30`, zeroes their bases, frees `P3_HANDLE` (`0xC18C7FD0`), and zeroes `P3_HANDLE`.
- Runtime guard `lp_id34_valid(s->id34)` requires 256-byte alignment and `[id34, id34 + 0x2400000] ⊆ [0xD4E00000, 0xE55E8000]`, plus `(id2e & 255) == 0`; invalid bases refuse the session with `LP_R_ENTER` and cleanly exit Profile 3.

---

## 2. Verified C 1.81 Hook Table & SHA-256 Windows

All 9 hooks execute stock C 1.81 instructions unless armed by an active session. Full 30-window SHA-256 verification lives in [`src/zfc_prism/loader/live_photo.py`](../src/zfc_prism/loader/live_photo.py).

| Hook | Address | Len | Original Bytes (hex) | Window SHA-256 (`start`, `len`) | C 1.81 Note |
| --- | --- | --- | --- | --- | --- |
| `GATE` | `0x100994CC` | 10 | `d5f84401ac30fff7f5fe` | `0x100994CC` (`0x18`): `d16e46996e3b5641...21f90c35` | Forces `r0=1` when `armed` |
| `COL1` | `0x1009AE44` | 10 | `90f8d4104846fff719fe` | `0x1009AE44` (`0x10`): `f12638172a5f8e85...1117a72d` | **`mov r0, r9`** (NOT Z30's `r10`) |
| `COL2` | `0x1009AFAA` | 10 | `90f8d4104846fff766fd` | `0x1009AFAA` (`0x10`): `5f1f39d47e0854d1...2631808a` | **`mov r0, r9`** (NOT Z30's `r10`) |
| `COL3` | `0x1009EBC0` | 12 | `90f8d420d4f8480147f05afd` | `0x1009EBC0` (`0x10`): `c4c0c6cd3d6d7137...e00d33ed` | `ldr.w r0,[r4,#0x148]; bl 0x100E6680` |
| `FRAME` | `0x10144D0C` | 12 | `adf8108040f23840adf81200` | `0x10144CAC` (`0x74`): `b87ae255c401a38a...c1d1f694` | `1920x1080` → `1632x1088` (pitch `1664`, `uv-y=0x226500`) |
| `ENCODER` | `0x102C759E` | 10 | `40f2807e40f2384303e0` | `0x102C756E` (`0x42`): `93dd6105727e5cb2...40522864` | `1920x1080` → `1632x1088` while `square` |
| `TIMER` | `0x102C77C8` | 10 | `404840f6b83146f71bf9` | `0x102C77C2` (`0x16`): `50465fe026c2b9c1...d34f4de7` | `0xC1D6F704`: `3000` → `500` ms via `0x1020DA08` |
| `QUEUE` | `0x100EDC2C` | 10 | `70b5002914d000240be0` | `0x100EDC2C` (`0x32`): `54398ab7e6179cff...511d0db6` | Observes completed 1080p slots |
| `LEAVE` | `0x100A6F10` | 10 | `e74821466a69401c9047` | `0x100A6F10` (`0x18`): `4817683e214c9719...a03a33c7` | Standalone only; Phase 2 chains via `precapture.py` |

*(Full 64-hex digests are enforced at build/check time by `live_photo.check(stock)`.)*

---

## 3. Verified C 1.81 RAM Globals & Entrypoints

### RAM Globals (`src/media/live_photo.h`)

| Symbol | Address | Notes |
| --- | --- | --- |
| `LP_NOW` | `0xC18EBB60` | `tk_get_otm` operating ms (low 32 bits) |
| `LP_PROFILE` | `0xC265D2E4` | Current memory profile byte (`2` = photo, `3` = movie) |
| `LP_POOL_BASE(id)` | `0xC265D1A4 + id*4` | Pool base array |
| `LP_P3_HANDLE` | `0xC18C7FD0` | Dynamic P3 Pool 16 lease handle (`0xC18C7FC8 + 8`) |
| `LP_PHASE` | `0xC18A9E01` | CaptureService phase (`+0x01`, `9` = live view idle) |
| `LP_KEEP_P3` | `0xC18A9E2E` | CaptureService P3 lock (`+0x2E`) |
| `LP_PENDING` | `0xC18AA618` | `CAP (0xC18AA5D8) + 0x40` |
| `LP_FILE_SLOT` | `0xC18895C0` | Two words checked for active file task |
| `LP_CAPSVC_QUEUE` | `0xC239CA24` | CaptureService work queue |
| `LP_CAPSVC_FLAG` | `0xC239C9F0` | Event object (`CAPSVC_QUEUE - 0x34`) |
| `LP_ENC` | `0xC180888C` | `+0` state, `+4` event obj, `+8/+0xC` callbacks |
| `LP_ENC_ACK` | `0xC1D6F6E8` | Raw event flag handle at `+0` |
| `LP_UI_PHASE` | `0xC1823D37` | `1` or `2` = UI service active |
| `LP_VIEW_KIND` | `0xC182CF20` | `0`, `0x12`, `0x15` = photo live view |
| `LP_OVERLAY_BUSY0/1` | `0xC2016B20` / `0xC2016B14` | Widgets `0x2D` / `0x2A` |

### Firmware Entrypoints

- **ARM mode (no `| 1u`)**: `copy = 0x101989BC`, `clean = 0x1002C1E4`, `invalidate = 0x1002C20C`.
- **Thumb mode (`| 1u`)**:
  - OS / memory: `sleep = 0x10217026`, `attr = 0x101875D2`, `keys_ptr = 0x101F2CEC`, `zero = 0x1019890C`, `heap = 0x1020DA74`, `release = 0x1020DA86`, `dma = 0x101E072E`, `card_ready = 0x10198112`, `task_create = 0x10216F52`, `task_start = 0x101989A2`.
  - Events: `event_set = 0x101989A8` (`+0x20` wrapper for `CAPSVC_FLAG` and `WORD(ENC+4)`), `event_wait = 0x10198B82` (raw handle at `+0`, `ENC_ACK`), `event_clear = 0x10198B3E` (raw handle at `+0`, `ENC_ACK`).
  - CaptureService / P3: `p3_init_req = 0x10150EDA`, `p3_check = 0x10140356`, `p3_commit = 0x101403C2`, `p3_leave = 0x10162FC8`, `capsvc_push = 0x1006E334`.
  - H.264 encoder: `clk_on = 0x10514E58`, `clk_off = 0x10514ED6`, wrappers `0x102BA478/7C/80/8C/90/94`.
  - File / DCF: `file_open = 0x102C63D4`, `file_close = 0x102C63FE`, `file_read = 0x102C644A`, `file_write = 0x102C647A`, `file_seek = 0x102C64A8`, `file_delete = 0x10337270`, `dcf_from_id = 0x10459E20`, `dcf_get_path = 0x1045A182` (`+0x6C`), `dcf_release = 0x10459B00`.

---

## 4. Safety, Persistence & UX Constraints

- **Modes**: `OFF (0)` / `PROBE (1)` (read-only capture to `A:\WL_LIVE.YUV`, `0x339800` B + `fps10`) / `LIVE (2)`.
- **Config persistence (`A:\ZFC\LPV.BIN`)**: 32-byte 8.3 wire format `{0x3150564C, mode, 0,0,0,0,0, ~(magic+mode)}`. Corrupt magic/reserved/checksum falls back to `OFF`. Write failure rolls back RAM `mode`.
- **M17 mutual exclusion**: `pre_mode_ptr` checked in `lp_init`, `lp_select_internal`, and `lp_blocked` (bit 13, returning `LP_R_NOT_READY`).
- **Encoder & Profile 3 guards**: Never closes encoder below state `6` before stop confirmation (`0x420B0001`); never leaves Profile 3 while encoder is open or `LP_PHASE != 9`; retries failed P3 exits in-session (10×) and between presses (up to 30×).
- **File safety**: Never overwrites existing `LVP_nnnn.JPG` (increments up to 20×); deletes partial `LVP_nnnn.JPG` on write/close failure via `0x10337270`; preserves non-blank EXIF `UserComment` and writes `ASCII\0\0\0oplus_8388608` only when blank.
- **PIC constraints**: Zero float/VFP, zero `bic sp`, zero `.rodata/.data/.bss/.got`, state `<= 24576` B (64-byte aligned, `offsetof(cfg) == 64`), verified position-independent across two link bases (`0x10000` and `0x31234000`).

---

## 5. Phase 1 Standalone Verification Results (Offline Only)

Artifact: `outputs/phase4/live-photo/WL.PAT` (ignored, not committed)
- **Bytes**: `37,796`
- **SHA-256**: `e5f05e7be9b6d3fbb323add9623ac84d6afac323bba25fc2606d97c7dfabce30`
- **Revision**: `bd1bd8e481e3b323cced85b3758ed669f8f62c393a7c9737c26668d676438ce7`

| Layer | Command | Result |
| --- | --- | --- |
| L0/L1 (static) | `tools/build_live_photo.py` | `kernel_bytes=11138`, `instructions=3903`, `edit_count=9`, `relocations=24`, `vfp=0`, `bic_sp=0`, `overlap=0`, `shared_phase2=["LEAVE@0x100a6f10"]` |
| L2 (Unicorn + `ffmpeg`/`ffprobe`) | `pytest -v tests/test_live_photo.py` | **`36 passed, 14 subtests passed in 6.38s`**, `0 skipped`, `0 failed` |
| L3 (`zfc-qemu` cold boot) | `tools/verify_live_photo_qemu.py` | **`passed: true`** (`outputs/phase4/live-photo/qemu.json`):<br>• `clean`: `base=0xc2ba0000`, `state=0xc2ba2bc0`, `patched_sites=9`, `mode=0`, `installed=0`, `status=0`, `icon=0`, `WL.LOG=S=01`, `unmodeled=0`, `copy_reject=0`<br>• `restore`: `base=0xc2ba0000`, `state=0xc2ba2bc0`, `patched_sites=9`, `mode=2`, `installed=2` (`"WL-LPV"` started), `status=1`, `icon=1`, `WL.LOG=S=01`, `unmodeled=0`, `copy_reject=0`<br>• `corrupt`: `base=0xc2ba0000`, `state=0xc2ba2bc0`, `patched_sites=9`, `mode=0`, `installed=0`, `status=0`, `icon=0`, `WL.LOG=S=01`, `unmodeled=0`, `copy_reject=0` |

Note: L2 tests generate synthetic H.264/JPEG media via `ffmpeg` and verify `1632x1088` framing, `rotation=90`, exact `framemd5` parity against the raw H.264 stream, lossless JPEG pixel parity, Motion Photo XMP, Samsung `MotionPhoto_Data`/`SEFT` trailer, `UserComment` blank-overwrite & non-blank-preserve, 24 fps cadence, `LPV.BIN` persistence/rollback, M17 mutex, Pool 16 `ID34` bounds, all 9 hook replays, stock `0x10144CAC` frame descriptor replay, and full ABI (`SP` + `R4–R11`) preservation.

---

## 6. Phase 2 Integration Results (Merged into `main`, Offline Only)

- **Menu**: `扩展功能 → 拍摄选项` (`CAP_PAGE`, page `966`) Row 7 **`实况照片`** (`0x245A`, cycles `关闭 → 仅测试 → 开启`, persisted to `A:\ZFC\LPV.BIN`; shows `重启相机` if `lp_status == 3`).
- **M17 mutual exclusion**: `ROOT_PAGE` Row 6 (`预拍摄`) is blocked while Live Photo mode is non-zero; Live Photo `lp_init`, `lp_select`, and `lp_blocked` (bit 13) refuse activation while M17 mode is non-zero. Boot order loads `PRECFG.BIN` before `LPV.BIN`.
- **Shared hooks**:
  - `LEAVE@0x100A6F10` chained ahead of `pc_leave` inside `src/zfc_prism/loader/precapture.py`.
  - `OSD@0x1032402E` calls `lp_osd(state)` inside `src/zfc_prism/loader/view_assist.py` (LCD-only 14×14 concentric badge at `(70, 41)`, zero overlap with `pc_icon` at `(44..63, 42..53)`).
- **Phase 2 artifacts** (`camera_verified: false`):
  - Standalone `outputs/phase4/live-photo/WL.PAT`: **`38,116` B**, `9` edits, SHA-256 `c4f77b253db340f8a597ab71cd3241410f931bf3d72ecc1babbf9e38edcfb5df`.
  - Full all-in-one combo `outputs/phase4/live-photo/with-full/WL.PAT`: **`656,360` B**, **`92` edits** (`73` Fn + `2` M18 + `5` M17 + `4` Batch 3 + `8` Live Photo), SHA-256 `73867e1523e8e4fb5abb584d511864eaad00b4d6829e9b07eec749cbeb6e25eb`.
- **Phase 2 verification**:
  - `fast_gate.py live-photo --skip-qemu`: **`38 passed, 14 subtests passed in 6.54s`**, `0 skipped` (incl. `lp_osd` badge/cleanup and chained `LEAVE`).
  - `verify_live_photo_qemu.py`: **4/4 cold boots passed** (`clean`, `restore`, `corrupt`, `full`), all `WL.LOG="S=01"`, `unmodeled=0`, `copy_reject=0`, `lp-cap-off.png`/`lp-cap-on.png` strict 0 missing glyphs, `LPV.BIN` persisted, `m17_mutex_verified: true`.
  - `fast_gate.py m15 --skip-qemu` + `verify_m15_qemu.py`: `201,716` B, `19 passed`, QEMU `S=01` / `unmodeled=0` / `copy_reject=0`.
  - `fast_gate.py batch3`: standalone `142,308` B (unchanged `e0a456c3…`), `8 passed`, QEMU 3/3; combo `617,944` B (`bf85ffb9…`).
  - Baseline/frozen regressions: `fn-lut` `475,600` B / `73` edits (`498a50c2…`, `85 passed`); `m18` standalone `87,160` B (unchanged `84c8f042…`, `16 passed`); `m17` standalone `39,152` B (unchanged `630692c6…`, `35 passed`).

## 2026-12-27 · `hw-test-1` 实机取证与联合性能优化

### `hw-test-1` 只读取证（SD `5AD1-6B03`）
- `WL.LOG`：`S=01\r\n`（2026-12-28 03:43:57 相机时钟）。
- `LPV.BIN`：`mode=0`（关闭，03:44:17）；卡上无 `WL_LIVE.YUV` 与 `DCIM/**/LVP_*.JPG`。
- `DSC_8170.JPG`–`DSC_8177.JPG`（03:44:21–03:45:58）：全部为普通 `5568×2048` XPAN `mjpeg` / `yuvj422p` 照片，无 MotionPhoto XMP 或 SEFT 尾部。
- `VIEWLOG.BIN`（96 B，2026-12-24 03:21 旧导出）：`seen_screens=0x1`（仅 LCD，无 EVF 记录）、`fail_stage=0`、`crop_hits=15`、`last_canvas=720x480`、`last_fb=0x35a5f200`、`render_calls=122`、`scope_hits=59`、`plane_misses=0`。
- 当时配置：`PRECFG.BIN mode=1`、`FXCFG.BIN np3=4`（`pale-tale`）、`B3CFG.BIN skin=2, tracking=1, focus=0, star=0`、`VIEWCFG.BIN focal=2, scope=1, mask=1, hist=2`。

### `LPLOG.BIN` 只读诊断导出（2,176 B）
在「状态 → 导出数据」（及进入状态页时）调用 `lp_export(state, log_path)` 写入 `A:\ZFC\LPLOG.BIN`，使用临时 `lp_heap(2176 + 64)`，零常驻 RAM、零实时热路径开销：

| 字偏移（`uint32_t`） | 字节偏移 | 含义 |
| --- | --- | --- |
| `0..2` | `0..11` | `magic=0x314C504C` (`"LPL1"`), `version=1`, `bytes=2176` |
| `3..10` | `12..43` | `mode`, `installed`, `step`, `result`, `hold`, `owned`, `sessions`, `saved` |
| `11..19` | `44..79` | `fps10`, `id1d`, `id2e`, `id34`, `fed`, `real`, `au_count`, `copy_errors`, `error` |
| `20..26` | `80..107` | `status`, `pre_active`, `head_seq`, `trace_count (<=64)`, `profile\|phase<<8\|keep_p3<<16\|enc<<24`, `osd_fb[0]`, `osd_draws` |
| `31` | `124..127` | 校验和：`h = h * 33 ^ w[i]`（跳过 `i==31`） |
| `32..543` | `128..2175` | 按时间顺序排列的最近 64 条 `trace[]` 记录（每条 8×`uint32_t` = 32 B） |

### 联合修复与验证结果
- **OSD 刷缓存与实机 FB**：`lp_osd`（及 `pc_icon`、`b3_overlay`）移除 `0x1044DDF2(0)` 3 MiB D-cache 整刷，改为双缓冲脏跳过 + 局部 `<40 KiB` ARM `0x1002C1E4` 清洗；兼容实机缓存 LCD 地址 `0x35a5f200`；LCD/EVF 门控统一只看 `+0x1200` bit 0。
- **M17 预拍摄**：`pc_keys` 仅变更写 `sw0` 且 `mode<2` 立即快退；`pc_enter`/`pc_intercept`/`pc_leave` 无活跃任务直接返回。
- **半按变灰（NP3/MIPU）**：`photo_fx.py` 对 `0x100C9092` 非零返回执行 `cbnz r4, mipu_skip`；`cloud_np3.c` 增加 `box->busy` 并发保护、60 Hz 局部提交增量跳过未变块，并在写入/恢复后调用 `MIPU_LATCH (0x1011BD12)`。
- **最终全合包**：`outputs/phase4/live-photo/with-full/WL.PAT` **`658,416` B**、`92` 编辑、SHA-256 `14ae3f06e3474fc5875ffdb280a79b1ec07949b2e278bbb2368a9c7fa3da649b`（独立包 `38,840` B、`11476dff…`）。
- **验证**：`fast_gate.py live-photo` L2 `39 passed, 14 subtests passed`、L3 QEMU `4/4`（`WL.LOG=S=01`、`unmodeled=copy_reject=0`、`m17_mutex_verified: true`）；`m15` / `m17` / `batch3` / `fn-lut` / `m18` 全 L1+L2+L3 通过（0 跳过）。**`camera_verified: false`**。

## 2026-12-29 · XPAN 遮罩角标可见性与后台空闲自动导出

- **角标可见性修复**：在 `OSD@0x1032402E` 链上 `view_mask_overlay` 先绘制 `0xb8000000` 遮罩覆盖 LCD `y=0..107`。`lp_osd`（`(70..83, 41..54)`）与 `pc_icon`（`(44..63, 42..53)`）现将 `0xb8000000` 视为可覆写背景，关闭时仅将本图标像素清回 `0`（由下次 `view_mask_overlay` 自动补回遮罩），保留局部 `<40 KiB` 清洗与零 `0x1044DDF2` 策略。
- **后台空闲自动导出**：`lp_tick` 仅在完全空闲（`!owned && !step && !(keys & (HALF|FULL)) && LP_PHASE==9 && !FILE_SLOT[0..1] && !LP_PENDING && card_mounted`）时自动写入 `A:\ZFC\LPLOG.BIN`（开机首次及 `trace_head[1]` 变更节流 ≥2,000 ms）；在 `with-full` 组合包中（通过 `view_ptr` 与 `view_export_fn` 接线并在 `lp_init` 跨 `lp_zero` 保留），当 `view->evf_calls`（偏移 `152`）增加时节流 ≥5,000 ms 自动导出 128 B EVF `VIEWLOG.BIN`。
- **`LPLOG.BIN` 新增只读遥测字（包含于 `w[31]` 校验和）**：
  - `w[27]`：当前 `lp_blocked(s)` 位图
  - `w[28]`：`LP_NOW`（运行毫秒低 32 位）
  - `w[29]`：`lp_keys() | (LP_VIEW_KIND << 8) | (LP_UI_PHASE << 16) | ((LP_OVERLAY_BUSY0 != 0) << 24) | ((LP_OVERLAY_BUSY1 != 0) << 25)`
  - `w[30]`：`exported_seq`
  - `tools/zfc_check.py` 已兼容旧日志（`w[27..30]==0`）与新遥测解码。
- **最终产物**：`outputs/phase4/live-photo/with-full/WL.PAT` **`661,720` B**、`92` 编辑、`kernel_bytes=13,336`、SHA-256 `c1bb4587243e9721c2fb24c587d932960a95b1ed5d64972937453d5bb2834232`（独立包 `39,996` B、`2112aceb…`）。**`camera_verified: false`**。
