# M9 自适应查表实验

2026-12-19 · Nikon Z fc C 1.81 · 仅离线。适用范围为 M 尺寸 4176×2784、双步幅 4224 的 NV16 主图。CLI 的 `--mode m9 --adaptive` 单独启用。未更改默认 M9、M9 + LV1 组合版的行为或常驻固件。没有向实体卡部署。

## 问题分解

- **能否调色。** [M8 v2 实拍](../outputs/phase4/camera-baseline/m8-v2-r1-20261214/result.json) 首张成功，逐对核对 11,136 组零差异。2,643,801 µs 内，LUT 占 2,003,145 µs，约 75.8%，复制和写回共 615,993 µs。
- **能否每张都调色。** [M8](../src/media/m8.c) 明确只接收首次合格事件。[M9](../src/media/m9.c) 接受池 9 的三个源槽，输出仍须在池 8 借块并至少留一块空闲。M8 v1 第二轮和 v2 第一轮日志中，两次双拍都出现首张池 8 空闲 2、第二张空闲 1。相同状态下新旧 M9 都会原色透传。不能据此推断真机 M9 的第二张必然遇到同一状态，也不能直接删除余量检查。
- **能否做 L 主图。** M9 当前仅接收 M。L 仍需新的几何、可借块、缓存同步、归还及截止时间证据。本改动不会打开 L 路径。

## 从 Z30 借鉴了什么

[Z30 主图处理](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/features/photo/photo_lut.py) 把插值前移，展开约 64 MiB 完整表后逐像素直接查值，配合图像池借还、双核分块和缓存管理。其[实拍记录](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/docs/photo-lut-82.md)给出特定 L 图热表主图 263–268 ms，三张全按至保存返回平均 907.7 ms。与 M8 不同分辨率、场景、计时边界，不应直接相除。

Z fc 的 WLCP 主体上限为 2 MiB。该限制约束模块自身，不能据此断言机身绝对没有 64 MiB 连续内存。已知两次 M 主图事件的池 1 最大可用块约 24.88 MiB。当前还没有可跨拍摄及模式切换安全持有的大表内存证据。

先用 [4 MiB 固定区间实验](../tools/bench_nv65_window.py) 验证精确还原，随后改为逐张选色。正式候选的处理流程如下。

1. 仍读取 1,099,012 字节的 LUT65.BIN。核对每个四面体插值偏移，拒绝长度正确但头部异常的表，导出 BAD_HEADER。没有为节点内容引入新的完整性格式。
2. 获得独占处理权和私有输出块后，从每 96 行的中间取一行 UV，共 29 行、60,552 对。只读原图，不额外读取 SD 卡。直方图和索引复用 128 KiB。
3. 按频次选最多 704 组 Cb/Cr，预先计算各自 256 个 Y 值的四节点整数和，共占最多 704 KiB。保留原算法的亮度取整和双像素色度合并。表随每次合格拍摄重建。并列时按色度编码顺序选择。
4. 预计覆盖率低于 35% 时沿用整个原始循环。这个阈值是离线选取的保守起点。其他场景逐对查索引，未命中时直接运行原四面体插值。索引建立及展开耗时计入 lut_us，截止检查包含建表时间。未调整原 3.48 秒提交截止线。
5. 工作区和 LUT 共 1,920 KiB，随卡模块分配。没有向原厂拍摄池额外借块。新增索引和表增大卡文件及开机加载负担。缺表、低池余量、提交未完成时保留原有跳过或隔离行为。

[建表代码](../src/media/m9_adaptive.h) · [Thumb 查表路径](../src/media/nv65.S) · [多张提交](../src/media/m9.c) · [构建参数](../tools/build_m9.py)

## 同一候选的证据

[CLI 文件](../outputs/phase4/m9-adaptive/cli/ZFC/WL.PAT) 与 [静态验证输入](../outputs/phase4/m9-adaptive/M9.wlcp) 共 2,054,196 字节，逐字节一致。SHA-256 为 `91ae6bd15cea188b260bccb21794757589952fd3956e9d5fe6fb0ec79790a8bb`。仅供本地研究。旧 M9 为 `53d0a104884598fa022ccc6b85512f4b404d949c327a70feefcf11669615f70b`。

| 检查 | 结论 |
|---|---|
| [静态](../outputs/phase4/m9-adaptive/static.json) | 双地址编译相同，完整反汇编，WLCP 解包和 CRC，17 处重定位，3 个基址 |
| [Unicorn](../outputs/phase4/m9-adaptive/unicorn.log) | 原版与候选共 6 项通过。全 M 帧逐字节比较、热色和随机色、源图写保护、短长表、损坏偏移、低池余量、恢复和丢失完成事件。另 2 项 CLI 与 cube 测试通过 |
| [QEMU](../outputs/phase4/m9-adaptive/qemu.json) | 英文缺表原色，简中非线性、繁中恒等各两张模拟 M 主图，后两组各 256 对零差异。三组菜单画面不同，两类告警均为零。虚拟卡 WL.PAT 逐字节核对通过，导出后 WL.LOG 为 128 字节，首行 S=01 加 CRLF，随后有 M91 摘要 |
| [实拍稀疏样本离线回放](../outputs/phase4/m9-adaptive/replay.json) | 三组真实 M8 记录合计 33,408 对，原内核和候选均与归档输出逐字节相符。没有在相机上运行候选 |

回放将每张原始稀疏样本的偶数行循环铺为模拟调查行，奇数行留作独立命中率统计。原版循环每对 58 条指令，命中 26 条，未命中 62 条。以奇数行命中率估计全帧循环总数，再加入 Unicorn 基本块统计的建表指令。独立回放只覆盖颜色计算，未计入条带搬运、系统抢占和实际访存等待。

| 归档 | 展开行 | 留出样本命中率 | 建表指令 | 估算建表加查表指令变化 |
|---|---:|---:|---:|---:|
| M8 v1 第一次 | 704 | 90.34% | 4,724,700 | −47.77% |
| M8 v1 第二次 | 704 | 72.76% | 4,730,332 | −36.86% |
| M8 v2 第一次 | 364 | 97.54% | 3,361,727 | −52.65% |

**这不是相机实测速率。** 采样行可能刚好落在背景或条纹上，最坏会选错颜色，多付建表和查索引成本。即使整帧退回旧循环也有调查开销。三次存档均使用同一风格，不能代表全部画面。QEMU 使用模拟时钟、人工输入及编码完成事件，不测真实快门和硬件 JPEG 时延。现有 M9 日志提供整个 LUT 阶段的用时，未记录真机命中率。

## 离线复现

在项目根目录使用已有本地 ARM 工具链、虚拟环境和系统 NumPy。下面命令只在本机生成离线构建与报告。复现回放还需要本机已有的三份 M8 日志和 M8 v2 模块。

```sh
export PATH="$PWD/../zfc-qemu/.local/photo-toolchain/usr/bin:$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src:/usr/lib/python3/dist-packages"
python tools/build_m9.py --adaptive
python -m zfc_prism build-lut-card --mode m9 --adaptive \
  --firmware ../zfc-qemu/.local/firmware/eg1985_018100.bi \
  --out-dir outputs/phase4/m9-adaptive/cli/ZFC
cmp outputs/phase4/m9-adaptive/{M9.wlcp,cli/ZFC/WL.PAT}
python -m pytest -q tests/test_m9.py
python tools/replay_m9_adaptive.py
python tools/verify_m9_qemu.py --adaptive
```

可用原有 `--cube` 参数生成配套色表。组合卡和单独 LV1 不启用这个选项。后续实机对照应固定光线、卡、拍摄模式和 LUT，比较原 M9 与候选，对普通、细节丰富、高饱和画面分别统计冷启动、处理用时 P50/P95、原色跳过数、原片数量与池归还。单张、快速双拍和切换模式分开统计。

[Z30 全功能对照](Z30-COMPARISON.md)
