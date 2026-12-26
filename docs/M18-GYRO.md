# M18 · Z fc C 1.81 离线 Gyroflow 轨道与视频曲线

基线 `cc1264a`。仅离线验证，`camera_verified: false`。上游 Z30 `697a78a` 的 MIT 代码和版权见 [第三方声明](../THIRD_PARTY_NOTICES.md)。

## 构建与结果

运行 `/usr/bin/python3 tools/fast_gate.py m18` 构建两包、跑 Unicorn、PC 对比和两次 QEMU 冷启动。构建器 `tools/build_m18.py` 默认独立，`--with-fn-lut` 生成组合包，`--both` 生成两包。使用项目 ARM GCC、binutils、ffmpeg、ffprobe、protoc、Python protobuf 和本地只读 Z30 解析器。协议文件由 `GYROFLOW_PROTO` 指定，默认 `outputs/phase3/lut-bench-v3/gyroflow.proto`。QEMU 使用既有 `.local/verify-telemetry/eg1985_018100_telemetry.bi` 缓存。

| outputs/phase4/m18 下的产物 | 字节 | 编辑 | SHA-256 |
| --- | ---: | ---: | --- |
| WL.PAT | 87,160 | 2 | `84c8f04294b9d3f8a2bbdc9ff02120e4e3318c4f0f4904b7df1e030267632e74` |
| with-fn-lut/WL.PAT | 560,228 | 70 | `bce04c8669aad808a17a19c4040c2202f2180674e5a6b3481d2409bae5fe1cdd` |

- L1 检查原厂窗口、双基址链接、WLCP CRC 和重定位。软浮点 libgcc 与内核一起反汇编。0 VFP、0 `bic sp`、0 独立数据段依赖，两个窗口与 68 处 Fn 编辑均无交集。
- L2 16 项通过，0 跳过。合成 29.97、59.94、119.88 fps 及 119.88→29.97 慢动作，覆盖静止零偏、8°/s 转动、丢包、NACK、分段、4 GiB 边界、卡满与短读。检查回调栈与 R4–R11。上游 `imu_embedding_track.py` 和 `gyroflow.proto` 读遥测，ffprobe 解码原视频。原片前缀逐字节一致。
- L3 两包各一次辅助冷启动。虚拟 FAT 上原厂 FS_RAW 完成改名、追加和删除。每包 S=01、24 帧、160 个 IMU 样本、unmodeled=copy_reject=0。TRACE6 经 G1 从 QEMU I²C 直读，测试端模拟 FIFO 寄存器、时钟、加速度读取、MOVFS 和帧事件。组合包另注入 LV 描述符并截获 CMAT、RGB65 写入与恢复。详见 `qemu.json`。
- `/usr/bin/python3 tools/fast_gate.py fn-lut --skip-qemu` 78 项通过，0 跳过，原包哈希不变。

## 对接细节

- WLCP v2 分配 64 KiB 独立状态区（64 字节对齐），通过 `plan.on_load` 发布。IMU 入口 `0x10219842` 用 10 字节容纳对齐的跳板，成功时重放 `0x1021984A` 的 LDR 后返回 `0x1021984C`。帧入口 `0x1015D40A` 保留原厂条件和调用，按 REC_COUNT 变化入环。
- `0x1028A10A` 起复制 0x2D48 字节到 `0xC29014F0+0xC8`，首帧时间在副本 +0x1758。周期字段为 `[[IMU_ROOT+4]+0x1A8]+0x20`。焦距显示路径 `0x10329B14` 从 `0xC2016C84+0x370` 取 0.1 mm 单位数。META_TV 未确认，曝光仅用 NCTG，缺失则省略。
- 原厂 `0x105939E0..0x10593A1C` 证明 op10 是 seek32，读用 op8 `0x102C644A`。op13 创建、op14 改名。用 op11 `0x102C64D6` 获取长度，fd 在 r0，64 位偏移在 r2:r3，栈上传 whence 和位置指针。只读、原位更新、创建截断分别用 0、2、0x301。
- 两周期路径相同才记录。只写同目录 `.~GY`，200 Hz、8 字节 FIFO、复用原厂加速度。零偏来自本段或当前会话。收尾追加 64 位 mdat 和含原轨道及 meta/gpmd GyroflowTelemetry 的第二份 moov。成功删除临时文件，失败保留。已有尾部至少 8 字节且还能覆写时转为 free，短于 8 字节或介质拒绝覆写时无法保证修复。诊断仅由 `A:\WL-GLOG.ON` 开启，长文件名报告在真机文件系统的支持情况待核实。

## 视频预设与实机边界

`np3/V01..V04.YF4` 每份 1 KiB，依次为 Flat-Pro、Pseudo-Log、Cine-709、Mono-Cine。V 编号用于主机区分，组合包沿用 M16 的 B01..B16 槽位。RGB65 优先，TONE17 回退。PC 合成图和参数见 `video_preview.png`、`video_report.json`。Unicorn 覆盖五处 LV 调用及完整快照恢复。未启用隐藏 N-Log 属性或机内 gyro-evr。

待实机标定 XYZ 轴向、符号、比例、4K/1080p 的延迟 K 与读出时间 R，核对真实 200 Hz FIFO 吞吐、分段时序、焦距与曝光、机内回放、Gyroflow 防抖效果及视频色彩。当前时间常量沿用 Z30，模拟结果不证明真机时序或画质。
