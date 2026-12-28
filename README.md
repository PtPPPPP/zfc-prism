<p align="center">
  <img src="docs/assets/header.svg" width="100%" alt="zfc-prism · Nikon Z fc C 1.81 · EXPEED 6">
</p>

<p align="center">
  <a href="#功能一览">功能一览</a> ·
  <a href="docs/MENU-ROADMAP.md">机身菜单与功能规划</a> ·
  <a href="docs/ROADMAP.md">M15–M18 开发路线</a> ·
  <a href="docs/OFFLINE-CHECK.md">取景与实况离线排查</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="integrations/zfc-qemu/README.md">QEMU 指南</a> ·
  <a href="docs/troubleshooting/README.md">卡点与解决方案</a> ·
  <a href="#开发文档">开发文档</a>
</p>

# zfc-prism

**在 Nikon Z fc 上切换八档 3D LUT，直接拍出调色后的 JPEG。** zfc-prism 面向 **Z fc C 1.81（EXPEED 6）**。照片直出和机内换档已有实拍记录，新版实时取景校色待机身复测。录像六轴采样目前通过模拟输入验证。

[M10 v3 双拍](docs/troubleshooting/003-pool-return.md)中，8108、8109 两张都应用了 LUT。后续[全分辨率实拍](docs/troubleshooting/006-jpeg-playback.md)中，8115 的 5568 × 3712 主图和三张内嵌预览都呈黑白。M13 已在真机通过第八标签页和照片拍摄菜单直达行换档。M14 在「扩展功能」下加入[快门声音](docs/M14-SHUTTER.md)，支持 WAV 试听、重载和独立音量。M14.1 已确认拍照时可播放声音。[M15 取景显示](docs/M15-VIEW.md)首包已装卡，待实测。详见[技术路线与验收标准](docs/ROADMAP.md)。

> [!WARNING]
> 项目处于实验阶段，仅适用于上述机型和固件。**原厂相机无法直接从 SD 卡加载本项目的扩展。** 安装常驻加载器涉及修改固件，可能导致相机无法启动。Z fc 的紧急恢复流程尚未经实机验证。想先试试调色，可以直接在[电脑上预览 LUT](#在电脑上预览-lut)。

## 功能一览

| 功能 | 验证进度 | 已验证的范围 |
| --- | --- | --- |
| [照片 3D LUT](docs/troubleshooting/006-jpeg-playback.md) | **真机实拍** | M、L 尺寸主图均有成功样片。L 尺寸已验证到 5568 × 3712。 |
| [JPEG 内嵌预览](docs/troubleshooting/008-8117-preview-retry.md) | **真机实拍** | 8118 的三张预览与主图一致。8117 的预览偏暖，仍需逐拍日志确认重试时的处理结果。 |
| [SD 卡加载器](src/zfc_prism/loader/card_loader.py) | **真机运行** | 已从卡上加载诊断模块、写回日志，并确认机身的 ICM-42605 六轴传感器配置。 |
| [连续拍摄](docs/troubleshooting/003-pool-return.md) | **真机双拍** | 8108 使用池 8，8109 使用池 16，处理耗时分别为 2.351 秒和 1.823 秒。长序列稳定性待测。 |
| [机内换档](docs/troubleshooting/004-lut-keys.md) | **真机操作** | 在「扩展功能 → 照片色彩」切换八档，00 恢复原色。取景开关可独立切换。 |
| [实时取景调色](docs/M12-HANDOFF.md) | 机身采样与离线标定 | 已根据机身记录拟合 3×3 矩阵和 33 点饱和度曲线。新版已装卡，取景色彩与成片的一致性待实测。 |
| [照片效果与 NP3](docs/M16-BATCH2.md) | 离线仿真 | LUT 强度、柔焦、颗粒、日期和创意色彩。M16 已装卡，待实测。 |
| [拍摄选项](docs/BATCH1-CAPTURE.md) | 离线仿真 | 视频码率、慢动作、旋转元数据、NEF 压缩、LCD 红光、MTP 文件列表和对焦框颜色。默认保持原设置。 |
| [录像运动数据](docs/PHASE3-MEDIA.md) | 离线仿真 | G1 记录带时间戳的六轴模拟样本。电脑端可转换为 JSONL 并封装进 MOV，供 Gyroflow 使用。传感器轴向、比例系数和视频同步仍待真机校准。 |

## 扩展怎么加载

常驻加载器留在机身里，功能模块放在 SD 卡上。已安装兼容加载器的测试机可以通过更换卡文件来更新功能，无需为每次实验重刷固件。

| 位置 | 用途 |
| --- | --- |
| 机身内的 WLCP v2 加载器 | 开机时读取卡文件，检查完整性和版本匹配，再把模块加载到内存。 |
| `ZFC/WL.PAT` | 当前功能模块。Z fc 使用 **8.3 短文件名**，扩展名是 `.PAT`。 |
| `ZFC/WL.LOG` | 加载日志。`S=01` 表示加载成功，调色或采样是否成功还要核对各模块的输出。 |

## 快速开始

前两步只需要电脑和 **Python 3.10+**，无需相机、SD 卡或尼康固件。在仓库根目录运行以下命令。

### 1. 安装开发环境

**Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

### 2. 跑一组离线测试

```sh
python -m zfc_prism verify-env
python -m pytest -q tests/test_wlcp.py tests/test_gyro_to_jsonl.py
```

这组测试用合成数据检查卡文件的打包、重定位和损坏检测，以及六轴样本的时间戳和单位转换。看到 `11 passed` 即表示这组测试通过。环境检查提示缺少 ARM 交叉编译器或 WSL 时，仍可运行这组测试。

### 在电脑上预览 LUT

安装 FFmpeg，把自己的照片和 `.cube` 色表放在当前目录。将下面的输入文件名换成实际文件名，输出文件需使用新名字。

```sh
python tools/preview_lut.py render photo.jpg look.cube preview.png
```

打开 `preview.png` 即可查看调色效果，原图保持不变。这个预览使用 FFmpeg 的四面体插值，机内 JPEG 和实时取景的颜色可能有所不同。

<details>
<summary><strong>进阶 · 只读分析自备固件与诊断文件</strong></summary>

仓库不分发尼康固件。将自行取得的 Z fc C 1.81 官方文件放在 `inputs/Z_fc_0181.bin`，大小为 35,578,974 字节，SHA-256 为 `e4cd838a215c113659416983b31dbdba8896591caacf7309170d4cc3c60bd1b6`。

```sh
python -m zfc_prism recon --firmware inputs/Z_fc_0181.bin --out outputs/recon.json
```

如需指定零样本或查找表文件，可给 `recon` 添加 `--zero-samples` 或 `--tables` 参数。

已有诊断归档时，可核对转储大小、散列、起始字和 IMU 配置。省略 `--diag` 可单独分析转储。

```sh
python -m zfc_prism analyze-nor --nor outputs/diag/NORBOOT.BIN --diag outputs/diag/DIAG.TXT
```

`analyze-nor` 退出码为 `0` 表示检查通过，`1` 表示数据缺失或不一致，`2` 表示读取或格式错误。

</details>

## 开发文档

每个准备上机的 `WL.PAT` 都要用同一份文件完成三层离线验证，并记录大小和 SHA-256。先用 Capstone 检查指令、重定位和校验值，再用 Unicorn 执行模块并核对输出和寄存器，最后在 QEMU 中从虚拟 SD 卡冷启动，检查菜单、日志和功能输出。

- **照片与录像** · [媒体实验记录](docs/PHASE3-MEDIA.md) · [LUT 预览工具](tools/preview_lut.py) · [六轴数据转换](tools/gyro_to_jsonl.py) · [MOV 封装](tools/embed_gyro.py)
- **模拟器** · [复现三语菜单回归](integrations/zfc-qemu/README.md) · [移植说明](docs/QEMU-PORTING-PLAN.md)
- **固件研究** · [C 1.81 地址与符号表](docs/ZFC-C181-ADDRESS-MAP.md) · [NOR 引导区只读研究](docs/SAPP-RECOVERY-PLAN.md)
- **项目进度** · [路线图](docs/ROADMAP.md) · [当前开发交接](docs/CODEX-HANDOFF.md) · [早期记录](HANDOFF.md)

## 开发复盘与提速策略（对照 Wonder Lantern Z30）

对照 [Wonder Lantern Z30](https://github.com/WonderLantern/wonder-lantern-z30)（同为 EXPEED 6 平台），截至 2026-12-23，本项目在功能覆盖和迭代速度上明显落后。复盘定位出 **4 个直接根因**：

1. **未先对照 Z30 源码一次性映射完整钩子清单**：单个功能拆开盲摸试错，例如 M15.2 的画幅裁切、EXIF、相册回放与 EVF 叠加先后历经 7 轮插拔卡迭代，才在 M15.2g 补齐回放 5 处钩子与 LCD/EVF 提交入口。
2. **早期自我设限“完全独立重写”，重复造轮子**：照片统一条带管线、回放/裁切协同、柔焦/颗粒/水印及 IMU/FIFO 采集等通用逻辑没有直接参考已成熟实现。
3. **开发拆得过碎、过程开销过高**：大量微版本碎片（`v1/v2/v3`、`a–g`）、单点装卡和冗长过程文档，让物理插拔卡往返成为最大进度瓶颈。
4. **优先级倒置**：过早死磕受 Z fc 独有 EVF 影响最重的实时 OSD 叠加层，而未先整批收割高复用功能。

### 落地的提速方案

1. **按开源协议做代码级对照移植**：已将 `WonderLantern/wonder-lantern-z30` 只读克隆至 Git 忽略目录 `.local/wonder-lantern-z30/`，严格核对并遵守各文件对应协议（保留版权、署名与许可证文本），直接对照其架构、算法与完整钩子清单移植并重定位到 Z fc C 1.81，仅补齐 Z fc 独有的 **EVF 与实体拨盘**差异。
2. **整批开发、整批验证、整批上机**：停掉只挂一半钩子的微版本拆分与冗余过程文档；开工前先一次找齐整批全部固件钩子，离线跑通 `tools/fast_gate.py` 三层验证后一次性交付实测。
3. **当前优先批次（第二批 · 照片特效统一条带）**：对照 Z30 `features/photo/pipeline.py` 与 `modules/`，将现有双核照片管线升级为单次条带管线，一次性接齐 **LUT 强度（0–100%）+ 16 槽 + 黑柔/白柔（Soft Focus）+ 胶片颗粒（Film Grain）+ 日期水印（Date Stamp）+ 云创色彩（NP3 Direct-ISP）**；随后再整批推进第一批速胜项（视频码率/慢动作解锁、视频旋转元数据、NEF 压缩菜单、夜间红光、MTP 加速、对焦框颜色）。

## 致谢与许可

SD 卡扩展与照片/显示管线设计参考并对照移植自 [Wonder Lantern Z30](https://github.com/WonderLantern/wonder-lantern-z30)（两个项目面向不同机型，固件和卡文件不能混用）。按其 `THIRD_PARTY_NOTICES.md` 与文件头声明：其通用源码采用 **MIT License**；照片管线、柔焦、胶片颗粒、日期水印与云创色彩运行时等文件采用 **Wonder Lantern Community License**（免费使用、修改与分发，禁止收费分发，公开衍生版需保留同许可源码与版权声明）；`cloud_np3` 的离线 Flexible Color 白盒引擎及参数资产采用 **MIT Non-Commercial License**（仅限非商业用途）。

本仓库原有代码采用 [GNU GPL v3](LICENSE) 许可，引入或移植的外部文件均须保留原始 SPDX 标识、版权与许可证文本；本项目由社区独立开发，与尼康官方无关。
