# Z fc C 1.81 QEMU 移植

`zfc-c181.patch` 保存本项目使用的 QEMU 板级、SD、显示、菜单与原厂固件回归改动。上游基线为 WonderLantern/z30-qemu 的 `e365ac4ed21359c6f9fa4203efd41549cc0c0925`，沿用上游 GPL-2.0-or-later 许可。以下命令在本项目根目录执行。

```sh
git clone https://github.com/WonderLantern/z30-qemu ../zfc-qemu
git -C ../zfc-qemu switch --detach e365ac4ed21359c6f9fa4203efd41549cc0c0925
git -C ../zfc-qemu apply --check "$PWD/integrations/zfc-qemu/zfc-c181.patch"
git -C ../zfc-qemu apply "$PWD/integrations/zfc-qemu/zfc-c181.patch"
```

按上游说明准备构建依赖，自备 Z fc C 1.81 的原厂 EG 模块放在 `../zfc-qemu/.local/firmware/eg1985_018100.bi`，然后执行以下命令。

```sh
cd ../zfc-qemu
python3 tools/build.py
python3 tests/verify.py
python3 tests/verify_firmware_update_qemu.py
```

最后一项检查英语、简体中文、繁体中文的固件版本页面，输出截图和结果到 `.local/verify-firmware-update/`。

当前补丁还包含可选的 ICM-42605 三轴角速度及六轴同步寄存器读取模型。传感器输入格式、客体读回与同帧双 LUT 验证见 [B/C 实施记录](../../docs/PHASE3-MEDIA.md#icm-42605-客体读取与同帧双-lut2026-12-11)。

补丁包含三语 gyro 卡冷启动回归及共用的 FAT32/菜单测试工具。先在主项目生成对应卡包和准备归档常驻输入，再运行 [逐步复跑命令](../../docs/PHASE3-MEDIA.md#计时回读与-gyroflow-主机链路2026-12-11-2136-cst)。

本次归档还包含原有的探针、只读 NOR 诊断和遥测回归（`tests/verify_probe_qemu.py`、`tests/verify_nor_diag_qemu.py`、`tests/verify_telemetry_qemu.py`）。完整补丁已与本地 18 个 QEMU 源文件逐字节核对。

`tests/verify_lut_qemu.py` 使用相邻的 `zfc-prism-main` 工程，按[照片 LUT 复跑说明](../../docs/PHASE3-MEDIA.md#照片-lut-虚拟卡与-jpeg-设备边界)准备输入。JPEG 寄存器输入模型默认关闭。测试用合成平面和主机 FFmpeg 压缩，尚未模拟相机硬件编码完成事件。
