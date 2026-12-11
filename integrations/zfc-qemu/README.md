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
