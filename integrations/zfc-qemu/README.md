# Z fc C 1.81 QEMU 移植

`zfc-c181.patch` 保存本项目使用的 QEMU 板级、SD、显示、菜单与回归改动，沿用上游 GPL-2.0-or-later 许可。2026-12-17 从 GitHub 重新克隆验证时，补丁覆盖 9 个修改文件和 9 个新增脚本。还原后的全部 52 个源码、测试和项目文件与本地内容和执行权限一致。

## 换机还原（Ubuntu）

先按 [交接文档的环境准备步骤](../../HANDOFF.md#二原生-ubuntu-接续环境准备) 安装依赖。主项目目录需命名为 `zfc-prism-main`，部分 QEMU 回归会按这个名称查找相邻工程。以下命令在该目录根部执行，要求同级的 `zfc-qemu` 尚不存在。

```sh
echo '1152185be3c39b0c13090823ea48e4e9e0bad7656cef6dfa317ecfc53bf32147  integrations/zfc-qemu/zfc-c181.patch' | sha256sum -c -
git clone https://github.com/WonderLantern/z30-qemu ../zfc-qemu
git -C ../zfc-qemu switch --detach e365ac4ed21359c6f9fa4203efd41549cc0c0925
git -C ../zfc-qemu apply --check "$PWD/integrations/zfc-qemu/zfc-c181.patch"
git -C ../zfc-qemu apply "$PWD/integrations/zfc-qemu/zfc-c181.patch"
git -C ../zfc-qemu apply --reverse --check "$PWD/integrations/zfc-qemu/zfc-c181.patch"
```

最后一条只检查补丁能否反向应用。还原后 `git status --short` 会列出修改和未跟踪的新增脚本，这是应用补丁后的正常状态。

## 准备本地输入并验证

自备官方 C 1.81 容器 `inputs/Z_fc_0181.bin`。下面使用项目已有的只读解析器核对容器与 EG 指纹，提取到 QEMU 忽略目录。若已从旧电脑复制原厂 EG，跳过 Python 提取步骤，直接从 `cd ../zfc-qemu` 开始。

```sh
.venv/bin/python - <<'PY'
from pathlib import Path
from zfc_prism.container import extract_eg_from_container

eg = extract_eg_from_container(Path("inputs/Z_fc_0181.bin").read_bytes())
dest = Path("../zfc-qemu/.local/firmware/eg1985_018100.bi")
dest.parent.mkdir(parents=True, exist_ok=True)
with dest.open("xb") as output:
    output.write(eg)
PY
```

```sh
cd ../zfc-qemu
echo 'cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3  .local/firmware/eg1985_018100.bi' | sha256sum -c -
export PATH="$PWD/../zfc-prism-main/.venv/bin:$PATH"
python3 tools/build.py
python3 tests/verify.py
python3 tests/verify_firmware_update_qemu.py
```

构建器会下载并按 SHA-256 校验 QEMU 10.2.4 源码。已有上游源码包时可给构建命令追加 `--archive /path/to/qemu-10.2.4.tar.xz`。启动结果见 `.local/verification.json`，英语、简体中文、繁体中文的固件版本页面截图和统计见 `.local/verify-firmware-update/`。

GitHub 提供源码与补丁。若要恢复原有实验记录，请单独迁移主项目的 `outputs/` 和 QEMU 的 `.local/` 中需要留存的真机采集、卡包及报告。请在复跑前备份旧报告，部分测试会重建同名目录。虚拟环境和 `.build/` 可在新机重建。

## 其他回归

当前补丁还包含可选的 ICM-42605 三轴角速度及六轴同步寄存器读取模型。传感器输入格式、客体读回与同帧双 LUT 验证见 [B/C 实施记录](../../docs/PHASE3-MEDIA.md#icm-42605-客体读取与同帧双-lut2026-12-11)。

补丁包含三语 gyro 卡冷启动回归及共用的 FAT32/菜单测试工具。先在主项目生成对应卡包和准备归档常驻输入，再运行 [逐步复跑命令](../../docs/PHASE3-MEDIA.md#计时回读与-gyroflow-主机链路2026-12-11-2136-cst)。

本次归档还包含原有的探针、只读 NOR 诊断和遥测回归（`tests/verify_probe_qemu.py`、`tests/verify_nor_diag_qemu.py`、`tests/verify_telemetry_qemu.py`）。完整补丁已与本地 18 个 QEMU 源文件逐字节核对。

`tests/verify_lut_qemu.py` 使用相邻的 `zfc-prism-main` 工程，按[照片 LUT 复跑说明](../../docs/PHASE3-MEDIA.md#照片-lut-虚拟卡与-jpeg-设备边界)准备输入。JPEG 寄存器输入模型默认关闭。测试用合成平面和主机 FFmpeg 压缩，尚未模拟相机硬件编码完成事件。
