# M12 交接文档（2026-12-22 · 真机 LVR2 标定 `cmat_flags=9` 已过 3 层门禁并装卡）

> **执行纪律**：开局只读本文件或 `M11-HANDOFF.md`；本地改代码、跑 `tools/fast_gate.py`、跑 Unicorn/QEMU 全部预授权。**唯一硬件红线**：禁止写/擦 NOR（`0x10000000..0x1001FFFF`），禁止重刷 `EG198581.BIN`。

## 1. 真机 `LVR2` `LVREF.BIN` 标定结论（`m12-r3-20261222`，1,039 commits）
- `LVR.12`（315 commits）、`LVR.13`（645 commits）、`LVREF.BIN`（79 commits）合计 **1,039** 次提交，`desc_seen_offsets` 均含 `0x54`、`0xa8`；`gamma_slots_seen == 0`、`tone_slots_seen == 0`、`tone17_seen == 0`、`hue_seen == 1`、`cmat_seen == commits`。
- `desc+0xA8`（`0x20381F90`，36 B）仍为 33 点 `u8` 饱和度曲线：`[128]*9 + [124,120,...,32] + [0,0,0]`。
- `desc+0x54+0x00`（`slot0_0x00`）在三份记录中**逐字节一致**，确认为 **Q10 定点 3×3 矩阵**：`[[1004, 13, 7], [5, 1024, -5], [2, 16, 1006]]`（每行和均为 `1024`）。
- `slot1_0x14` 与 `slot2_0x88` 为色差/旋转矩阵，当前仅启用 `slot0` 合成（`cmat_flags = 1 | 8 = 9`）。

## 2. 为什么将 `ALS + full chroma33` 升级为 `PureM + residual chroma33`
- 硬件实际实时取景链路只有 `CMAT` + `chroma33`（无 1D gamma/tone 槽激活）；旧 ALS 拟合把部分对比度吸收进了不存在的 1D 曲线，再叠加全量 `chroma33` 会导致重复增饱和或色偏（如 `VELVIA` `chroma33=125.73`、`WARM33` 仿真 MAE `0.0363`）。
- 新策略（`tools/fit_liveview_lut.py`：`fit_cmat_direct` + `_fit_chroma33(..., pre_cmat=m_eff)`）：在 `cmat_flags & 1` 时直接拟合纯线性 3×3 `PureM`（无虚拟 1D 曲线），再对 `M_eff` 后的残余饱和度拟合 `chroma33`，彻底消除双重饱和并大幅降低色偏。
- `src/zfc_prism/cli.py`：`--cmat-flags` 默认改为 `None`，当 `--lv-version 2` 且 `--lv-ref` 验证 `cmat_seen > 0` 时自动启用 `9`。

## 3. 8 预设硬件仿真精度（`LVL2` `cmat_flags=9` vs `cmat_flags=0`）
| 槽位 | 预设名 | 原色 MAE | `cmat_flags=0` MAE | **`cmat_flags=9` `hw_lv_mae`** | `chroma33` 均值 (旧→新) |
|---|---|---:|---:|---:|---:|
| 01 | `晴日暖光` (`WARM33`) | 0.0438 | 0.0404 | **0.0103** | 91.58 → **94.21** |
| 02 | `琥珀负片` (`CLASSIC NEG`) | 0.0389 | 0.0385 | **0.0326** | 88.82 → **92.94** |
| 03 | `柔光人像` (`PORTRA 400`) | 0.0248 | 0.0220 | **0.0197** | 83.79 → **90.85** |
| 04 | `深红正片` (`KODACHROME`) | 0.0503 | 0.0400 | **0.0345** | 103.39 → **91.52** |
| 05 | `冷暖电影` (`TEAL ORANGE`) | 0.0481 | 0.0312 | **0.0272** | 110.85 → **98.39** |
| 06 | `明艳风光` (`VELVIA`) | 0.0809 | 0.0279 | **0.0281** | 125.73 → **100.45** |
| 07 | `硬调黑白` (`TRI-X BW`) | 0.2278 | 0.0494 | **0.0454** | 0.00 → **0.00** |
| 08 | `轻柔淡彩` (`MATTE FILM`) | 0.0631 | 0.0204 | **0.0193** | 66.30 → **91.27** |

## 4. 离线验证与装卡状态（待真机复测取景色彩与 `cmat_applied`）
- **门禁**：`/usr/bin/python3 tools/fast_gate.py m11` ✅ L1/L2/L3 全绿（4 QEMU 场景：`m11-en` / `m11-zh_hans` / `m11-zh_hant` 均 `lv_ref_captured=15`、`lv_cmat_seen=1`、**`lv_cmat_applied=1`**、`copy_reject=0`、`unmodeled=0`；`m11-slot0-off` `ER=0x434c0000`）。
- **目视**：`m11-qemu-8qwy0nb5/m11-en/m11-en-slot2.png`（`LT 02 琥珀负片 [LV]`）与 `m11-en-slot2-lvoff.png`（`[--]`）清晰无残影。
- **装卡包**：`outputs/phase4/m11/m12-cmat9/cli/`，`WL.PAT` **`2,086,312` B**，SHA-256 `8dd65f7bae751387c88305299414fd348bc85086361a2570c6e58b84cfedd1ce`（与 `M11.wlcp` `cmp` 一致），8 份 `LVL01..08.BIN` 均 `cmat_flags=9` / `mode=direct` / `cmat_verified=True`。
- **测试卡 `5AD1-6B03`**：已写入 18 文件并保留用户 `LUTCFG.BIN`（槽位 `06` + LV 开启），`DCIM` `804 → 804`，旧文件隔离为 `*.14`（`WL.14P`、`LV01..08.14` 等），校验见 `outputs/phase4/m11/m12-cmat9/verified.json`，已安全卸载。
- **真机下一步**：开机对比 `01/05/06/07/08` 实时取景色偏与饱和度；实拍 `00` 与 `05`/`06` 后**务必重进「设定菜单 → 固件版本」再关机**，确认 `LVREF.BIN` 的 `cmat_applied > 0` 与 `M9.BIN` 逐拍日志。
