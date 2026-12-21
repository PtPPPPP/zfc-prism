# M12 交接文档（2026-12-21 · LV2 3×3 CMAT + TONE17 + 真机校准 chroma33 已过离线 3 层门禁）

> **执行纪律**：开局**只读本文件**；本地改代码、跑 `tools/fast_gate.py`、跑 Unicorn/QEMU 全部预授权。**唯一硬件红线**：禁止写/擦 NOR（`0x10000000..0x1001FFFF`），禁止重刷 `EG198581.BIN`。

## 1. 真机 `LVREF.BIN` 关键发现（`m11-v1-r1` / `m11-v2-r1`，459 commits）
- `gamma_slots_seen == 0`、`tone_slots_seen == 0`、**`hue_seen == 1`**（`applied_frames=67`）。
- `desc+0xA8`（`0x20381F90`，36 B）真机原厂实值为：`[128]*9 + [124,120,116,...,32] + [0,0,0]` —— 实为 **33 点 `u8` 饱和度增益/高光滚降曲线**（`128 = 1.0×`，后 3 B 为填充），与 `0x101E6D20` 反汇编一致，不是 18 扇区 `(dh, ds)`。
- **M11 v2.1 现状**：测试卡 `5AD1-6B03` 仍运行 M11 v2.1（`37198a8a...`）；**M12 尚未写卡，也未推 GitHub**。

## 2. M12 (`LV2`) 架构与已验证地址
- **兼容设计**：`LVLUT_BYTES=5120`、`LVREF_BYTES=4096` 不变；`lv_box` 前 13 字（`lut_status=0`、`writer=48`）不变，`m11_sel.c` 零改动；`lv_init()` 同时接受 `LVL1` 与 `LVL2`；`fit_liveview_lut.inspect_ref()` 同时支持 `LVR1` 与 `LVR2`。
- **`lv_box` 新布局**：`lut=2048`、`ref_wire=7680`、`readback=11776`、`text=15872`、`sizeof=16384`（见 `src/media/lv_lut.c` / `src/zfc_prism/loader/lv_lut.py`）。
- **新增已核实硬件矩阵/曲线槽**（`0x100A9580` / `0x100C9092` / `0x100C9E3A`）：
  - `desc+0x54`（176 B）：3 组有符号 3×3 矩阵（`+0x00` 13-bit → `0x20380B00`、`+0x14` 12-bit → `0x20380B64`、`+0x88` 13-bit → `0x20380B94`）；`cmat_flags` 支持直写（bits 0..2）与定点合成 `M_out = (M_lut * M_stock) >> cmat_shift`（bit 3）。
  - `desc+0xC0`（2×68 B = 17 字 → `0x20381F00`/`0x20381F48`）与 `desc+0x88`（516 B → `0x203842C0`）。
  - `LVR2` 自动扫描 `mipu_desc[0x00..0xCC]` 活跃位图（`desc_seen_offsets`）并只读捕获 `stock_cmat` / `stock_tone17` / `stock_t88`。

## 3. 8 预设实时取景拟合精度（1D 曲线 vs M12 3×3 CMAT）
| 槽位 | 预设名 | 原色 MAE | 1D MAE | **M12 CMAT MAE** | `chroma33` 均值 (原厂 95.3) |
|---|---|---:|---:|---:|---:|
| 01 | `WARM33` | 0.0438 | 0.0199 | **0.0022** | 91.58 |
| 02 | `CLASSIC NEG` | 0.0389 | 0.0270 | **0.0060** | 88.82 |
| 03 | `PORTRA 400` | 0.0248 | 0.0170 | **0.0019** | 83.79 |
| 04 | `KODACHROME` | 0.0503 | 0.0073 | **0.0039** | 103.39 |
| 05 | `TEAL ORANGE` | 0.0481 | 0.0238 | **0.0089** | 110.85 |
| 06 | `VELVIA` | 0.0809 | 0.0480 | **0.0126** | 125.73 |
| 07 | `TRI-X BW` | 0.2278 | 0.2470 | **0.0012** | **0.00** |
| 08 | `MATTE FILM` | 0.0631 | 0.0423 | **0.0039** | 66.30 |

## 4. 离线验证结果（真机待测）
- **M11+M12 (`WL.PAT`)**：`outputs/phase4/m11/M11.wlcp` = `cli/WL.PAT`（`cmp` 一致），**`2,083,944` B**，SHA-256 `6404ec7a5254958cc3dc78b5e23eb7d34c14b797c69d8e36e9fb375a46b53751`。
- **Combo+M12**：`1,206,708` B，SHA-256 `87d11b784b4d614205d16652acef42a2ac3ff07287d548b68164321491ddb1d0`。
- **`fast_gate.py m11`**：✅ L1/L2/L3 全绿（4 场景 `ER=0x434c1302`/`0x434c0000`、`lv_ref_captured=15`、`lv_cmat_seen=1`、`desc_seen_offsets` 含 `0x54`、`m11k_events=26`、`copy_reject=0`、`unmodeled=0`）。
- **`fast_gate.py combo --skip-qemu`**：✅ L1/L2 全绿；Unicorn `test_lv_v2_cmat_compose_and_tone17_isp_mmio[0/1]` 实证 `M_lut * M_stock >> 10` 与 `TONE17` 精确落盘 ISP 寄存器且 `lv_hook` 零污染原厂缓冲。
- CLI 新增：`--lv-version {1,2}`（`m11` 默认 `2`，且 `cmat_flags=0` 保守关闭待真机标定）、`--lv-ref <LVREF.BIN>`、`--cmat-flags <mask>`。

## 5. 后续取景标定（当前交接以 M11-HANDOFF.md 为准）
1. 已部署含 JPEG 预览修复的 LVL2 版，保留 `cmat_flags=0`。新实拍归档在 `outputs/phase4/camera-baseline/m12-r2-20261221/`。取景效果待单独验证。
2. 进固件版本页导回 `LVR2` 版 `LVREF.BIN`，执行：
   `python3 tools/fit_liveview_lut.py --inspect outputs/.../LVREF.BIN`
   确认 `desc_seen_offsets`、`stock_cmat_matrices` 的真实定点缩放（Q8/Q9/Q10/Q11）与 `stock_tone17_u32`。
3. 确认缩放后，用 `--lv-ref LVREF.BIN --cmat-flags <1|2|4|8>` 重建 `LVL01..08.BIN`，启用真机 3×3 `CMAT` 合成预览，实现 **所见即所得**。
