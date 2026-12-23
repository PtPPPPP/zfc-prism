# M16 · 第二批：照片效果统一条带与创意色彩（NP3 Direct-ISP）

> **状态（2026-12-23）**：已完成 **L0 字体校验 + L1 静态审计 + L2 Unicorn 字节级一致 + L2 PC 视觉/MIPU 仿真 + L3 QEMU 冷启动**，并已写入测试 SD 卡 `5AD1-6B03`（`/dev/sda1`）后安全卸载。**尚未完成实机快门验收**（见下方 2 分钟实测清单）。

## 交付产物

| 项目 | 值 |
| --- | --- |
| 模块 | `outputs/phase4/m16/WL.PAT` |
| 大小 | `438,128` B |
| SHA-256 | `e9ade53e2130a1f4578424d9701923b19dc7353c6af47da91fbab5437f4aa638` |
| 卡上旧包备份 | `ZFC/WL.28P` / `ZFC/WL.28L`（M15.2g） |
| 本地归档 | `outputs/phase4/m16/before-m16/` |
| M15.2g 回归 | 字节级不变（`199,172` B，`b6e820813ba77daa27731fe63fa51fa229fb0fe6d213e3e6d73ce6b034b7af6f`） |
| 创意色彩预设 | `ZFC/NP3/B01.YF4 .. B08.YF4`（1,024 B/个，共 8 个：`filmic`, `japanesque-fil`, `air-green`, `pale-tale`, `vintage-flash`, `cafe-cat`, `teal-orange`, `vibrant-2383`） |

## 功能清单

1. **Photo LUT 强度调节**（`PHOTO_LUT 960` 第 2 行）：`100% / 75% / 50% / 25%` 整数线性混合（零浮点、零除法）。
2. **柔焦滤镜 Soft Focus**（`FX_PAGE 964`）：`关闭 / 白柔 / 黑柔` × `弱 / 中 / 强`，启动时通过 `POOL_ALLOC` 动态申请 `196 KiB` 64B 对齐 `soft_scratch`。
3. **电影噪点 Film Grain**（`FX_PAGE 964`）：`关闭 / FUJI400 / HP5`，强度 `1..6`，支持 ARMv7 SIMD 实时条带与 **NEF XMP 写入**（`crd:GrainAmount / GrainSize / GrainFrequency`）。
4. **日期水印 Date Stamp**（`FX_PAGE 964`）：5 种复古石英格式（`'YY MM DD`、`YMD HH:MM`、`MM DD 'YY`、`DD MM 'YY`、`DD HH:MM`）、4 色 × 无光/辉光共 8 种样式，自动读取实拍时间、横竖拍方向与 M15 画幅比例裁切区域。
5. **创意色彩 Cloud Color NP3**（`PHOTO_LUT 960` 第 4 行 → `NP3_PAGE 965`）：扫描 `A:\ZFC\NP3\B01..16.YF4`（1 KiB Direct-ISP），在 Liveview 与拍照双链路直接合成 `CMAT` / `RGB65`（或 `TONE17`）/ `Y2C` / `HSL`，开启时自动将优化校准 `0x0526` 锁定为「标准（`1`）」并与 Photo LUT 互斥，关闭后恢复原厂优化校准与 MIPU 表。

## 已验证 Z fc C 1.81 固件锚点

- `ENCODE_GATEWAY = 0x10096F7E`（10 B，`RESUME = 0x10096F88`）；拍照调用点 `lr = 0x100A621A/388/5C4/732/8CE + 5`
- 拍摄信息指针 `[ctx + 0x3A4]`：`DATE_OFFSET = 0x261C`，`ORIENTATION_OFFSET = 0x260D`（均比 Z30 偏移 `-8` B）
- NEF XMP `CRD_SITE = 0x101B806E`（12 B 窗口，`RESUME = 0x101B807A`），`CRD_CLOSE = 0x101B81CC`，`CRD_APPEND = 0x101B8088`，`CRD_ELEMENT = 0x101B809A`
- `MIPU_APPLY = 0x100C9092`（12 B，`RESUME = 0x100C909E`）：
  - LV 调用点：`0x100C9784/8BE/8CE/C9A/CAE + 5`
  - Still 调用点：`0x100C9730/84E/864/876 + 5`
  - 写入函数：`CMAT=0x1011D39C`、`TONE=0x1011D44C`、`RGB65=0x1011D63A`、`HSL=0x1011D7AC`、`Y2C=0x1011D8FA`
- 优化校准属性键：`0x0526`（`PROP_GET = 0x1045D964`，`PROP_SET = 0x1045D970`）

## 菜单结构与持久化

- `ROOT_PAGE (955)`：状态 / 照片色彩 / 快门声音 / 取景显示 / **照片效果**
- `PHOTO_LUT_PAGE (960)`：色彩预设 / **强度** / 实时取景 / **创意色彩** / 导出数据
- `FX_PAGE (964)`：柔焦风格 / 柔焦强度 / 电影噪点 / 噪点强度 / 噪点写NEF / 日期水印 / 水印风格
- `NP3_PAGE (965)`：可滚动 17 槽选择器（`00 OFF` + `B01..16.YF4`）
- 配置文件：`A:\ZFC\FXCFG.BIN`（64 B，magic `0x31435846` = `FXC1`，版本 `1`，`w[2..10]` 为 9 项参数，`w[15]` 为校验和）

## 离线已发现并修复的关键 Bug

1. **`fx_state->cfg_wire` 越界覆盖 `np3_box`**：`cfg_wire` 在 `fx_state+192` 处向上 64B 对齐后会越过旧的 `sizeof=256` 边界覆盖 `np3_box+0..52`，导致保存配置后 `np3_box->slot` 与 `gen` 被清零。已将 `cfg_wire` 扩展为 `cfg_wire[32]`（`sizeof(fx_state)=320`）并在 `photo_fx.py` 按 64B 对齐分配。
2. **原厂 `HANS_FONT=2` 缺字**：`云/胶/颗/粒/样/橙` 以及 ASCII 中的 `'/Y/j/q/w` 缺失。已新增静态校验器 `src/zfc_prism/platform/fonts.py` 并将中文替换为已验证字形（`创意色彩` / `电影噪点` / `噪点强度` / `噪点写NEF` / `水印风格` / `琥珀`）；所有纯 ASCII 动态单元格改为 `put_ascii_p` + 清除 `lbl_wide_mask`/`val_wide_mask`，彻底杜绝 `●` 缺字框。

## 实机 2 分钟最小验收清单

1. **开机与菜单**：插入 SD 卡开机，进第 8 个标签 `扩展功能` → `状态` 应显示 `已加载` / `M16`，无缺字方块。
2. **创意色彩 NP3**：`照片色彩` → `创意色彩` → 选 `01 filmic`（或 `02 japanesque-fil`），观察取景实时色彩变化且 `色彩预设` 自动回 `00 原片`；切回 `00 OFF` 后恢复原厂色彩。
3. **照片效果组合**：`照片效果` 设 `白柔/中`、`FUJI400/4`、`噪点写NEF 开启`、`日期水印 'YY MM DD`、`琥珀+光`，拍 1 张 JPG+NEF（可顺便试拍一张竖拍），回看 JPG 检查高光柔焦、噪点、日期方向与位置，电脑打开 NEF 检查 XMP 是否含 `crd:GrainAmount`。
4. **回传日志（如有异常）**：再次进入 `扩展功能` → `状态` 导出，带回 `ZFC/WL.LOG`、`ZFC/M9.BIN`、`ZFC/FXCFG.BIN`。
