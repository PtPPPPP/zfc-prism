<p align="center">
  <img src="docs/assets/header.svg" width="100%" alt="zfc-prism · Nikon Z fc C 1.81 · EXPEED 6">
</p>

<p align="center">
  <a href="#功能一览">功能一览</a> ·
  <a href="docs/PHASE4-M8-V1-ROUND2.md">实拍记录</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="integrations/zfc-qemu/README.md">QEMU 指南</a> ·
  <a href="docs/troubleshooting/README.md">卡点与解决方案</a> ·
  <a href="#开发文档">开发文档</a>
</p>

# zfc-prism

**给 Nikon Z fc 的 JPEG 直出套上 3D LUT，在录像时记录六轴运动数据。** zfc-prism 是为 **Z fc C 1.81（EXPEED 6）** 开发的开源固件扩展项目。照片调色已有实拍结果，录像采样和实时取景调色仍在模拟器中验证。

在[一次双拍测试](docs/PHASE4-M8-V1-ROUND2.md)中，第一张 **4176 × 2784** 的 M 尺寸 JPEG 主图在机内完成了青橙调色，处理耗时约 **2.99 秒**。当时的实验版每次开机只处理首张符合条件的 M 尺寸照片，第二张按设计保留原色。

> [!WARNING]
> 项目处于实验阶段，仅适用于上述机型和固件。**原厂相机无法直接从 SD 卡加载本项目的扩展。** 安装常驻加载器涉及修改固件，可能导致相机无法启动。Z fc 的紧急恢复流程尚未经实机验证。想先试试调色，可以直接在[电脑上预览 LUT](#在电脑上预览-lut)。

## 功能一览

| 功能 | 验证进度 | 已验证的范围 |
| --- | --- | --- |
| [照片 3D LUT](docs/PHASE4-M8-V1-ROUND2.md) | **真机实拍** | M8 在 JPEG 编码前应用 65³ 色表。已验证 M 尺寸首张主图，L 尺寸和持续拍摄仍待验证。 |
| [JPEG 内嵌预览](docs/DMA640-V3-HARDWARE-7912.md) | **真机实拍** | 单独给文件中的 640 × 424 预览图调色。此实验未处理 L 尺寸主图。 |
| [SD 卡加载器](src/zfc_prism/loader/card_loader.py) | **真机运行** | 已从卡上加载诊断模块、写回日志，并确认机身的 ICM-42605 六轴传感器配置。 |
| [多张照片调色](src/zfc_prism/loader/m9.py) | 离线仿真 | M9 从卡上读取色表，模拟处理多张 M 尺寸照片。实机速度和连续出片仍待测。 |
| [实时取景调色](src/zfc_prism/loader/lv_lut.py) | 离线仿真 | LV1 通过取景曲线近似照片 LUT，取景与成片的色差仍待实测。 |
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
- **项目进度** · [路线图](docs/ROADMAP.md) · [开发交接记录](HANDOFF.md)

## 致谢与许可

SD 卡扩展的设计参考了 [Wonder Lantern Z30](https://github.com/WonderLantern/wonder-lantern-z30)。两个项目面向不同机型，固件和卡文件不能混用。

本项目采用 [GNU GPL v3](LICENSE) 许可，由社区独立开发，与尼康官方无关。
