# M10 交接文档（2026-12-19 · M10 v3 已部署待连拍验收 → 下一站 M11）

新对话直接读本文件即可接手；禁止改 NOR Flash 或常驻 `EG198581.BIN`，禁止触碰 `/dev/sdb1`（`6233-6561`），禁止 push `zfc-qemu`（上游 `WonderLantern/z30-qemu`），严禁将 `.bin/.BIN/.bi/.wlcp/.pat/.PAT/.jpg/.JPG/.zip/.elf`、`outputs/`、`.local/` 提交到 git。

## 1. 当前状态与卡内文件
- **代码仓库**：`/home/ptp/Projects/ZFC/zfc-prism-main`（`main` 分支，`origin` = `PtPPPPP/zfc-prism`）。
- **已部署构建（M10 v3）**：`outputs/phase4/m10/M10.wlcp` == `outputs/phase4/m10/cli/ZFC/WL.PAT` = `2,057,296` B，SHA-256 `0ef7913002b17d1a1807607fe6ca9feb09b5caaeb620049ea67b9f3e5cdb4a55`。
- **测试 SD 卡**：`/dev/sda1`（exFAT `NIKON Z FC`，UUID `5AD1-6B03`），**已校验并安全卸载**（见 `outputs/phase4/m10/deployment-v3-20261219/verified.json`）。
  - `ZFC/WL.PAT` = M10 v3（`0ef79130...`）；`ZFC/LUT65.BIN` = `1,099,012` B（`eb11869541f228725fd4d9ef63e4003bfdad1064b0db664016060fc5463ac3bd`，源 `test_warm33.cube`）。
  - 旧版已隔离：`WL.V2P`/`M9.V2`/`WL.L2`（v2 `46673548...`）、`WL.M10`/`M9.V1`/`WL.L10`（v1 `69576c4b...`）、`WL.M2P`/`M8.V2`/`WL.M2`（M8 v2）。
  - `DCIM` 基线 `793` 文件，无残留 `WL.LOG`/`M9.BIN`。
- **M10 v3 离线门禁（精简到位）**：
  - L1 静态：build + CLI `cmp` 一致，`m9_call-10000.elf` 含 3× 偶数地址 ARM `blx 0x10035e48`。
  - L2 定向 pytest：`13 passed`（含并发借走 Pool 8 `error=2` 不误隔离、`640×424` 缩略图过滤、双拍切换 Pool 16 发布）。
  - L3 QEMU 五场景（`outputs/phase4/m10/qemu-complete.json`）：`no-lut` `0x4d392000`，其余 4 场景均 `0x4d391002`、`2/2` 发布、`Pool 8 (3->2->3)` + `Pool 16 (6->5->6)`、`pri=[(0,40),(0,0)]`、`copy_reject=0`、`unmodeled=0`。

## 2. 真机演进记录（均已只读归档至 `outputs/phase4/camera-baseline/`）
| 版本 | SHA-256 | 实拍与归档 | 关键结论 |
|---|---|---|---|
| M10 v1 | `69576c4b...` | 阶段 A `m10-r1-20261219/`（`DSC_8102.JPG`） | L 全尺寸单张首通：`ER 4D391001`，双核 `1872/1840` 行，`1.856 s`（余量 `1.62 s`），`0/256` 失配，Pool 8 `2->1->2` |
| M10 v1 | `69576c4b...` | 阶段 B `m10-r2-double-reboot-20261219/`（`DSC_8103/8104`） | 两张 L 均完成且套用 LUT（`mae_lut=1.16/1.10`），随后卡顿并被 `DEBUGWDG` 重启 |
| M10 v2 | `46673548...` | `m10-v2-r1-20261219/`（`DSC_8105/8106/8107`） | `WORK_PRI=40` 后**零卡顿零重启**；`DSC_8105` 单张 `ER 4D391001`；双拍间隔 `0.63 s`，第 1 张 `DSC_8106` `2.289 s` 套 LUT 成功（`mae_lut=0.86`），但并发借 Pool 8 令 `returned=1 != before=2` 触发 `error=2` 误隔离，第 2 张 `DSC_8107` 透传（`ER 4D391801`，`status=9`） |
| M10 v3 | `0ef79130...` | 已装卡待测 | `src/media/m9.c`（`#ifdef M10`）：隔离判据改 `error & ~2u`；`src/media/m10.h`：4 槽队列过滤缩略图 + 每张独立 `x->start = a` 与 `< 8 s` 队列年龄 |

## 3. 已核实固件常量（Z fc C 1.81，避免重复反汇编）
- **看门狗与优先级**：`DEBUGWDG` 双核签到任务与 supervisor 均优先级 `39`（`0x27`，状态 `0xC18FAF60`，MMIO `0x0426C000`）；`EXMCUSRV` CPU0 `30`；`STOMAIN` `32`；`CARDSRV` `34`；`FILESRV`/`CARDPS0` CPU1 `28`；`IMPJPGEN` CPU1 `16`。
- **ARM `chg_pri`**：`0x10035E48`（**ARM 模式，切勿 `| 1u`**），`chg_pri(0, 40)` 降级、`chg_pri(0, 0)` 恢复。
- **MMU（ROM 表 `0x10030000`）**：WLCP DRAM `0xC2D00000..0xC2F00000` = `0x14426`（Shareable Inner WB-WA，SCU 维护一致）；Pool 16/8/9 = `0x14422`（Normal NC Shareable，无别名）。
- **Pool 16（`0xC1DBC4E0`）**：表 `@ 0x11687764`，`0x107e8000`（264 MiB，最多 6 块 × `0x276c000`）。
- **注**：相机 SD 文件 mtime 比 EXIF 快 +8h。校验照片是否套 LUT 可用 `/usr/bin/python3` 比较 `mpo[0]` 缩略到 `1620×1080` 与 `mpo[2]` 原色 vs `apply_cube(mpo[2])`（已套 ≈ `0.86–1.16`，未套原色 ≈ `0.80`）。

## 4. 协作原则（重要）
- **保留真安全门禁**（L1 静态 / L2 定向 Unicorn / L3 QEMU），**不要过度验证、不要过度防御**：改小逻辑不必反复跑 3.5 分钟全量 pytest、重复冷启动 MMU 查表或打审核 ZIP。
- 日常离线开发/测试/文档直接推进，不要为常规操作停下来求批准。

## 5. 新对话任务顺序
1. **读回 M10 v3 真机双拍**：机主连拍两张 L（或 L+L/M+M）后进版本页看 `ER`（预期 `4D391002`）并插卡，只读归档 `WL.LOG`/`M9.BIN`/新 `DSC_*.JPG`，确认 `read_m9.py` 退出 0、第 2 张走 `Pool 16` 或 `Pool 8` 且均已套 LUT（`error=0` 或仅 `error=2` 且不隔离）。
2. **立即推进 M11（用户已问过“为什么没办法选择 LUT”）**：
   - 在相机菜单/版本页或按键入口做**多槽位 LUT 选择器**（严格 8.3 文件名，例如 `LUT01.BIN..LUT08.BIN` + 原厂无滤镜直出）。
   - 合入 **M10 + LV1 60fps 实时取景预览组合**（对齐 `Z30-COMPARISON.md` #14），复用现有 `src/media/lv_lut.c` 与 `src/zfc_prism/loader/lut_combo.py`。

## 6. 常用构建/验证命令
```sh
cd /home/ptp/Projects/ZFC/zfc-prism-main
export PATH="$PWD/../zfc-qemu/.local/photo-toolchain/usr/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src:$PWD/tools:$PWD/.venv/lib/python3.12/site-packages"
/usr/bin/python3 tools/build_m9.py --m10
/usr/bin/python3 -m zfc_prism build-lut-card --mode m10 --cube ../zfc-qemu/.local/m9-qemu-3wwy74yr/test_warm33.cube --out outputs/phase4/m10/cli
/usr/bin/python3 -m pytest -q tests/test_m9.py tests/test_lut_combo.py tests/test_cube_nv65.py::test_pack_cube_33_cli_and_nv65_accuracy
PYTHONPATH="$PWD/src:$PWD/tools:/usr/lib/python3/dist-packages" python3 tools/verify_m9_qemu.py --m10
```
