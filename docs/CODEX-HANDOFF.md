# Nikon Z fc C 1.81 · XPAN 遮罩角标可见性与诊断自动导出（待写卡）
启动只读本页。主仓库 `zfc-prism-main`，模拟器位于相邻 `zfc-qemu`。

## 2026-12-29 · `hw-test-6` 取证 + 角标遮罩修复 + 后台空闲自动导出
- **`hw-test-6`（SD `5AD1-6B03` 归档于 `outputs/phase4/live-photo/hw-test-6/`）**：运行 `6df8241f`，`WL.LOG=S=01`，`DSC_8190..8191.JPG` 为有效 `5568×2048` XPAN JPEG，`LPV.BIN mode=2`、`VIEWCFG.BIN mask=1 (XPAN)`，无 `LVP_*.JPG`，`LPLOG.BIN`/`VIEWLOG.BIN` 因需手动进菜单导出仍停留在 12-28。
- **两项根因修复**：
  1. **画幅遮罩隐藏角标**：`view_mask_overlay` 先在 `y=0..107` 绘 `0xb8000000`，导致位于顶部的 `lp_osd`/`pc_icon`（仅覆写 `0`/旧色）在 XPAN 等遮罩下完全不绘制；改为允许覆写 `0xb8000000` 并清除回 `0`（不触碰邻近遮罩像素，保留局部 `<40 KiB` 清洗）。
  2. **空闲自动导出 + `w[27..30]` 遥测**：`lp_tick` 仅在完全空闲且卡已挂载时自动写入 `A:\ZFC\LPLOG.BIN`（开机首次 + `trace_head` 变更节流 ≥2 s）与 `with-full` 128 B EVF `VIEWLOG.BIN`（`evf_calls` 变更节流 ≥5 s）；`LPLOG.BIN` 补写 `w[27]=lp_blocked`、`w[28]=LP_NOW`、`w[29]=keys|vk|ui|busy`、`w[30]=exported_seq`，`tools/zfc_check.py` 同步解码。
- **冻结哈希**：`M17_CURRENT=3b6a40a5…`（`m17` `39,508` B）；`FROZEN[0]=630bb1b4…` 与 `FROZEN[1]=84c8f042…` 未变。
- **验证（0 跳过、`WL.LOG=S=01`、`unmodeled=copy_reject=0`）**：离线/USB `70/70`；`m15` `202,764` B（`20`+`1`）；`m17` `39,508` B / 合包 `593,736` B（`37`+`3/3`）；`batch3` `142,472` B / 合包 `620,632` B（`8`+`3/3`）；`live-photo` `39,996` B / **全合包 `661,720` B、`92` 编辑、SHA-256 `c1bb4587243e9721c2fb24c587d932960a95b1ed5d64972937453d5bb2834232`**（`48`+`20 subtests`+`4/4`、`kernel_bytes=13,336 <= 16,384`、`m17_mutex_verified: true`）；`fn-lut`（`87`+`7`）；`m18` `87,160` B / 合包 `564,600` B（`16`+`2/2`）。**`camera_verified: false`**。

## 2026-12-28 · PR #1 (`a05e2ca`) 拉取、审核与全门禁通过（未写卡）
- 已快进拉取 PR #1（取景切屏重校 + RGB 直方图增量行同步、NP3 静态表隔离 + 缺 HS01 恢复、Live Photo 非 IDR 首帧裁剪 + 菜单互斥/失败文案/导出重试、`tools/zfc_check{,_gui}.py` 与 USB 回放增强）。审阅无代码缺陷；`STATUS_LABELS` 12/13 中文在库，「Not ready」因缺「绪」自动回退 ASCII。
- 同步冻结哈希：`tools/build_m17.py` `FROZEN[0]=630bb1b4…`（`fn-lut` `477,456` B），`tools/build_batch3.py` `M17_CURRENT=aea88708…`（`m17` `39,492` B），`FROZEN[1]=84c8f042…` 未变。
- **验证**（全部 0 跳过、`WL.LOG=S=01`、`unmodeled=copy_reject=0`）：PR #1 离线测试 **80/80**；`m15` `202,764` B（`20`+`1`）；`m17` `39,492` B / 合包 `593,736` B（`36`+`3/3`）；`batch3` `142,472` B / 合包 `620,632` B（`8`+`3/3`）；`live-photo` `39,544` B / **最终全合包 `661,268` B、`92` 编辑、SHA-256 `6df8241fedc604796c0bd2bbaeaab0a41f8eff77577cd6b7aafcbb7ff57ceafa`**（`46`+`20 subtests`+`4/4`、`m17_mutex_verified: true`）；`fn-lut`（`87`+`7`）；`m18` `87,160` B / 合包 `564,600` B（`16`+`2/2`）。
- `tools/zfc_check.py` 与 `tools/usb_hw_test.py --analyze-dir` 已在真实归档 `hw-test-3`/`hw-test-4` 冒烟通过。**未写卡，`camera_verified: false`**；插入 SD `5AD1-6B03` 后即可部署 `outputs/phase4/live-photo/with-full/WL.PAT`。

## 2026-12-27 · 六项修复与写卡（main · `0b4179f`，基线 `49041a9`）
- **最新卡状态** 21:55 从 `1fb577d` 重写同一份已验证全合包。只读重挂后 `ZFC` 下 167 个文件全部校验通过，已安全卸载。`WL.33P` 与当前包相同，回退到修复前请用 `WL.32P`。写前副本及清单见 `outputs/phase4/live-photo/redeploy-1fb577d-20261227-215530/`。
- 新全合包 `outputs/phase4/live-photo/with-full/WL.PAT`，659,184 B，92 处编辑，SHA-256 `c7577c5bd333f189ddfa47ffd0bfa174129fab30ae191f315197a8486726226f`。测试卡 `5AD1-6B03` 旧包 `WL.32P`，五份诊断隔离为 `*.32L`，无旧 WL.LOG。只读重挂后 166 个文件哈希及新旧包 cmp 通过，已卸载。归档见 `outputs/phase4/live-photo/before-six-fixes-49041a9/`。
- [Live Photo](LIVE-PHOTO.md) 增加 DMA 全范围检查、独占创建、超时后台恢复、探测写入失败处理。NP3 选择与写表共用非阻塞锁，争用时保留原选择。[M15](M15-VIEW.md) 静止边带分批检查、监看图按行清洗。
- `fast_gate.py` 六个目标均通过。live-photo 46 项及 20 个子测试、4 次冷启动，另有 M15 20、fn-lut 87、M17 36、M18 16（3 条警告）、Batch 3 8，均无跳过。全合包通过静态检查、Unicorn 与 QEMU，`WL.LOG=S=01`，`unmodeled=copy_reject=0`。文件独占创建在模拟 FAT32 上验证，实机 exFAT 待验。
- **实机复测顺序** 先用 XPAN 切换 LCD/EVF，开关直方图，切换 NP3 后连续半按，记录遮罩、卡顿或灰屏。再关闭 M17 第 1 档，开启实况拍摄两次，检查两份新文件和旧照片均可读。若提示重启，先导出日志。
- **取证** 在「状态 → 导出数据」后留存 `WL.LOG`、`VIEWLOG.BIN` 和 `LPLOG.BIN`。EVF 遮罩路径有调用时 VIEWLOG 应为 128 B。下一次部署前归档新日志，保留 `WL.32P` 和 `*.32L`。

## 2026-12-27 · USB-C 实机半自动测试工具（供 Codex 共用）
- 新增无损 `libgphoto2` 实机测试套件（纯标准库 Python、零第三方依赖，不删卡内文件、不发未文档化指令）：[USB-HW-TEST.md](USB-HW-TEST.md)、`tools/usb_hw_probe.c`（`-Wall -Werror -std=c11`）、`tools/usb_hw_test.py`、`tests/test_usb_hw_test.py`（离线 3/3 通过）。
- **实机验证**（直连 Nikon Z fc `V1.81` `04b0:044f`，当前卡包 `c7577c5b…` / `9ce2213`）：
  - `hw-test-2`（20 LV + 5 AF + `DSC_8183..8184.JPG`）：基线 LV 中位 `24.6 ms` / p95 `34.9 ms`，AF 期间中位 `22.3 ms` / 最大 `34.1 ms`；色度 `73.89→71.84`（`af_grey_drops_gt30pct: []`）。
  - `hw-test-2-repro`（15 LV + 3/3 AF `rc=0` + `DSC_8185.JPG`）：基线中位 `24.8 ms` / AF 中位 `24.2 ms`；色度 `43.11→43.15`（0 灰屏）。
  - `DSC_8178..8185.JPG` 均为有效 `5568×2048` XPAN `mjpeg`/`yuvj422p`（`motion_photo_or_seft=false`）；Nikon MTP/PTP 隐藏 `ZFC/`（`zfc_dir_visible_over_ptp: false`）。
- **Codex 命令**：`.venv/bin/python tools/usb_hw_test.py --out-dir outputs/phase4/live-photo/usb-test --lv-frames 15 --af-cycles 3 --capture 1`。EVF 肉眼观感与 `ZFC/VIEWLOG.BIN`/`LPLOG.BIN` 仍需人眼/直读 SD 卡。

## 2026-12-27 · `hw-test-1` 取证 + `fix/m15-evf-perf` / `fix/perf-livephoto-m17` 合并
- **`hw-test-1` 只读取证**（`outputs/phase4/live-photo/hw-test-1/`）：`WL.LOG=S=01`、`LPV.BIN mode=0`、无 `WL_LIVE.YUV`/`LVP_*.JPG`（`DSC_8170..8177.JPG` 全为 `5568×2048` 普通 XPAN JPEG）；`VIEWLOG.BIN` 为 12-24 旧导出（`seen_screens=0x1`, `last_fb=0x35a5f200`, `render_calls=122`, `fail_stage=0`）；当时 `PRECFG.BIN mode=1`、`FXCFG.BIN np3=4` (`pale-tale`)。
- **合并修复**（`30ee767` + `1ec06f9`）：
  1. **卡顿根治**：移除 `pc_icon`/`lp_osd`/`b3_overlay` 及 M15 遮罩无条件 `0x1044DDF2(0)` 3 MiB 刷缓存，改脏跳过 + 局部 `0x1002C1E4`（`<40 KiB`）；兼容实机缓存 LCD FB `0x35a5f200`；LCD/EVF 统一用 `0x20144000` 并只看 `+0x1200` bit 0。
  2. **M17 预拍摄热路径**：`pc_keys` 仅变更写 `sw0`、`mode<2` 立即快退；`pc_enter`/`pc_intercept`/`pc_leave` 无活跃任务直接返回；`last_sig[2]` 移至 `struct batch` 末尾保持 `nroi@1344`。
  3. **半按变灰修复**：`photo_fx.py` 对 `MIPU_APPLY!=0` 执行 `cbnz r4, mipu_skip`；`cloud_np3.c` 加 `box->busy` 防重入、60 Hz 局部提交增量跳过未变块，并在写入/恢复后调用 `MIPU_LATCH(0x1011BD12)`。
  4. **诊断导出**：新增只读 `A:\ZFC\LPLOG.BIN`（2,176 B，`LPL1` 魔数，挂「状态 → 导出数据」，0 热路径开销）；`VIEWLOG.BIN` 有 EVF 遮罩提交时扩至 128 B。
- **最终全合包**：`outputs/phase4/live-photo/with-full/WL.PAT`（**`658,416` B**，**`92` 编辑**，SHA-256 `14ae3f06e3474fc5875ffdb280a79b1ec07949b2e278bbb2368a9c7fa3da649b`）；独立包 `38,840` B（`11476dff…`）。
- **验证**（全部 0 跳过、`WL.LOG=S=01`、`unmodeled=copy_reject=0`）：`m15` `201,820` B（L2 `19` + QEMU `1`）；`m17` `39,460` B / 合包 `592,520` B（`36` + `3/3`）；`batch3` `142,456` B / 合包 `619,160` B（`8` + `3/3`）；`live-photo`（`39` + `14 subtests` + `4/4`、`m17_mutex_verified: true`）；`fn-lut` `476,240` B（`86` + `7`）；`m18` `87,160` B（`84c8f042…` 不变，`16` + `2/2`）。**`camera_verified: false`**。

## 2026-12-27 · M15 画幅/EVF 修复合并 + Live Photo 全合包（Phase 2）
- 合并 `fix/m15-aspect-evf` (`aaa456f`) 与 `feat/live-photo` (`3cd268f`) 至 `main`；修正 M15 新增 5 处挂点后的编辑数断言（`fn-lut` `68→73`、`m18` `70→75`、`m17` `70→75`、`batch3` `75→80`）及 `FROZEN[0]` (`498a50c2…`)；`m18`/`m17`/`batch3` 独立包哈希不变。
- Live Photo 接入共享 `LEAVE@0x100A6F10`、`OSD@0x1032402E`（LCD 14×14 图标 `(70, 41)`）及「扩展功能 → 拍摄选项 → 实况照片」（第 7 行，`0x245A`，`LPV.BIN` 32 B 持久化，与 M17 预拍摄双向互斥）。见 [LIVE-PHOTO.md](LIVE-PHOTO.md)。
- **最终全合包**：`outputs/phase4/live-photo/with-full/WL.PAT`（**`656,360` B**，**`92` 编辑**，SHA-256 `73867e1523e8e4fb5abb584d511864eaad00b4d6829e9b07eec749cbeb6e25eb`）；独立包 `38,116` B（`c4f77b25…`）。
- **验证**：`m15` `201,716` B（`e6e827a1…`，L2 `19` + QEMU）；`live-photo` L2 `38 passed, 14 subtests passed` + QEMU `4/4`（`lp-cap-off/on` 0 缺字、`m17_mutex_verified: true`）；`batch3` L2 `8` + QEMU `3/3`；`fn-lut` `85` / `m18` `16` / `m17` `35` 全部 0 跳过通过。**未装卡，`camera_verified: false`**。

## 2026-12-26 · Batch 3 人像、对焦与暗光取景
- [Batch 3 锚点、哈希与边界](BATCH3-PORTRAIT-AF.md)。独立 `142,308` B（17 编辑，SHA-256 `e0a456c3d053633541ae463e5d4300cc43397fe3bf9298af98705f0afc1508b9`），全合包 `616,324` B（79 编辑，SHA-256 `c08953cdfc5cd81b1a53cb82bd38e2392d56b36dac9ee204cfb83a94c2a146e0`）。0 VFP、0 `bic sp`、0 重叠、0 缺字。
- 审查修复：ROI 改走 `POOL_ALLOC` 动态 544 KiB（`WL.PAT` 瘦身 262 KiB，覆盖 600×600 大特写）；`b3_latch` 遍历最多 32 条主体筛 4 张人脸、锁存窗口放宽至 3 s；`b3_star` 同时允许 LCD/EVF；`b3_action` 写失败回滚 RAM 并对开关/限位行显示「未保存」。
- `fast_gate.py batch3` **8 通过、0 跳过**（1.12s），QEMU 冷启动 3/3 均 `S=01`、`unmodeled=copy_reject=0`。`fn-lut`（78）/ `m18`（16）/ `m17`（35）冻结回归哈希未变。
- `B3CFG.BIN` 32 B / `FLOCK.BIN` 268 B 默认关闭。`focus-lock` 缺真实镜头协议（恒显示「未识别镜头」透传），**未装卡，`camera_verified: false`**。

## 2026-12-26 · M17 预拍摄与 NEF XMP 裁切
- [M17 锚点、哈希与边界](M17-PRECAPTURE.md) 独立 39,152 B / 合包 589,108 B。失租保留旧槽登记，当前 JPEG 回原厂。修正 LCD 切档和 info 窗口。DX 裁切与颗粒共享 CRD。
- `fast_gate.py m17` 35 通过、0 跳过，QEMU 3/3。Unicorn 实跑私有 SDK 与 78/79，3/5 档乱序回写通过。QEMU 模拟采集接口，半按缓存、松手取消、归还通过。
- `PRECFG.BIN` 32 B 默认关闭。仅离线注入调度、准入、卡代次及曝光 owner/ID。实机缺少已证实的数据源，3/5 档保持原厂，未装卡，`camera_verified: false`。

## 2026-12-26 · M18 Gyroflow 与视频曲线
- [M18 构建、锚点、哈希与仿真范围](M18-GYRO.md)。独立包 87,160 B，组合包 560,228 B。两处新增钩子与 Fn 68 处编辑零重叠。0 VFP、0 `bic sp`。
- `fast_gate.py m18` 16 项通过、0 跳过，两次 QEMU 冷启动各回读 24 帧、160 个合成 IMU 样本。原厂文件服务执行改名、追加、删临时文件。FIFO 与录像事件由测试注入。Fn 回归 78 项通过，哈希不变。
- 四份主机预设与 PC 效果图在 `outputs/phase4/m18/`。未装卡。曝光走 NCTG。真机轴向、K/R、吞吐、回放、防抖与视频色彩待验。

## 2026-12-26 · 照片 Fn 与双拨盘
- 从 `20c7313` 合入 Codex 后端 `fc4f8cc` 和 Antigravity 条带 `7bdbe63`。见 [功能与证据范围](FN-LUT.md) 和 [第三方许可](../THIRD_PARTY_NOTICES.md)。后续由 Antigravity 规划，Codex 执行、验证、交接和推送。
- 通过「扩展功能 → 照片色彩 → Fn 风格快调」分配。保留原厂 f2，锁定不启用未验证的 15 个 f2 窗口。已按 `NEXT-PLAN.md` 及 GPT 审查修复 State 9 路由（`0x10303246`）、消除全部 `bic sp, sp, #7`、Row 1/轮询完成刷新、`assign_request` 锁超时清理与磁盘尽力恢复、`FNPREV` 双写失败保留原 `r->previous`。合计 **68 处编辑、612 处尾部重定位**。
- 复核 `386c38c` 后修复主图队列并发。用发布序号和原子比较交换防止旧调用误清同地址新记录。入队、出队、旧表复用扫描共享非阻塞保护，争用时放弃本次处理。满队列重复消息只更新原槽。新增 5 项回归，覆盖指定交错、回绕和竞争，未验证真机双核时序。
- `/usr/bin/python3 tools/fast_gate.py fn-lut` 通过。**78 项通过，0 跳过**（8.75s）。三次 QEMU 冷启动、7 场景、11 张菜单截图，WL.LOG 以 S=01 开头，unmodeled=0，copy_reject=0。
- 同一份 `outputs/phase4/fn-lut/WL.PAT` **473,084 B**，SHA-256 `f3ec0a1e9a5e932f3ba6a340a3ccb1215e01a4b8e0a12b4c331538b24b4779a8`。不装卡。
- 仿真用合成表、注入的 State 9 与按住位（`fn_inputs=injected`，`fn_property_restore=simulated`，`native_fn_events_verified=false`，`lcd_evf_pixels_verified=false`）。部分预览元数据仍由夹具设置。原生事件到条带的完整链路、LCD/EVF 像素、实体按键与真机连拍时序尚未验收。

## 2026-12-23 · 拍摄选项
- [Batch 1 使用说明与 14 处钩子](BATCH1-CAPTURE.md) · [来源与许可证](../THIRD_PARTY_NOTICES.md)。完整保留 M16，新增「扩展功能 → 拍摄选项」第六行，页面 966。右键循环，左键返回。简中用中文，繁中与英文系统用英文。
- 七行依次为视频码率、慢动作时间、视频旋转、NEF 压缩、LCD 红光显示、MTP 文件加速、对焦框颜色。首次启动保持原设置。独立配置 `A:\ZFC\CAPCFG.BIN` 32 B，长度、校验值或范围错误时整组回退。
- **最终文件** `outputs/phase4/batch1/WL.PAT`，444,180 B，SHA-256 `6204e92e0d720b8cde92d4ff20412df4ab649aa94ae05b151aa5a86edb099b25`。只在忽略目录生成。GitHub 仅收源码、测试、文档和许可。
- **验证** `/usr/bin/python3 tools/fast_gate.py batch1` 通过。静态检查共 52 处编辑、551 项尾部重定位。Batch 1、M16、M15 定向测试 44 通过，0 跳过。QEMU 4 场景通过，11 张界面截图，WL.LOG 以 S=01 开头，unmodeled=0，copy_reject=0。第二次冷启动恢复七项选择。
- 模拟 4K 请求核对标准 144/120 与均衡 168/140 Mbps，慢动作 180 → 300 秒。Z fc 普通时长表为 1,799 秒，按 5 倍慢放选择 5 分钟档，保留普通录像上限。MTP 加速只作用于对象属性列表枚举。
- 源码入口 `src/zfc_prism/loader/capture_*.py`、`src/media/capture_options.h`、`zfc_menu.c`。构建与验证在 `tools/build_batch1.py`、`tests/test_batch1.py`、`tools/verify_batch1_qemu.py`。迭代可加 `--skip-qemu`，交付前跑完整门禁。
- **下一步** 等用户明确要求部署后，再归档测试卡 `5AD1-6B03` 的原卡包与日志、保留用户文件及全部 LUT/NP3/配置，写入已验证包，核对 SHA-256 与 cmp，安全卸载。不得访问 `/dev/sdb1`，不得写 NOR 或重刷常驻包。
- **待实机** 先抽检 M16，再核对照片 NEF 解码与大小、竖拍左右方向、LCD 红光与 EVF 切换、AF 颜色、MTP 枚举、长录分卷和回放。模拟器截图不证明实际面板颜色，配置读取不证明编码器吞吐量。

## 开发约定

- 上游 `.local/wonder-lantern-z30` 为只读克隆，提交 `697a78a`。先读相应源码及全部钩子，再按 C 1.81 重定位，保留 SPDX、版权和许可，整批验证。禁止提交固件、二进制、提取表、原照片、outputs 或 .local。
- 旧版交接全文保存在 Git 提交 `2d20e94`。M14.1 普通照片声音已经用户确认，M13 机内换档实测通过。实机数据与离线测试分开记录。

## M16 Batch 2 · 2026-12-23 统一照片效果条带 + 创意色彩 NP3，已写卡卸载
- **产物**：`outputs/phase4/m16/WL.PAT`（**`438,128` B**，SHA-256 `e9ade53e2130a1f4578424d9701923b19dc7353c6af47da91fbab5437f4aa638`）。
- **验证**：`/usr/bin/python3 tools/fast_gate.py m16` **L0+L1+L2+L3 全通**（`unmodeled=0`、`copy_reject=0`、6 屏严格无缺字、`FXCFG.BIN` 持久化）；`fast_gate.py m15 --skip-qemu` 字节级不变（`199,172` B、`b6e820813ba77daa27731fe63fa51fa229fb0fe6d213e3e6d73ce6b034b7af6f`）；`tools/pc_sim_m16.py --yf4 outputs/phase4/m16/np3/B01.YF4` 已生成 3×3 效果图与 MIPU 审计报告。**尚待真机 2 分钟抽检。**
- **SD 卡 `5AD1-6B03`（`/dev/sda1`）状态**：已部署并安全卸载；旧包备份 `ZFC/WL.28P` / `ZFC/WL.28L`，本地归档 `outputs/phase4/m16/before-m16/`；已写入 8 个 1 KiB Direct-ISP `.YF4` 预设至 `ZFC/NP3/B01..B08.YF4`（`filmic`, `japanesque-fil`, `air-green`, `pale-tale`, `vintage-flash`, `cafe-cat`, `teal-orange`, `vibrant-2383`）；22 项用户文件/目录校验无损。
- **关键修复**：
  1. `src/media/photo_fx.h` + `src/zfc_prism/loader/photo_fx.py`：`cfg_wire[32]`（`sizeof(fx_state)=320`）+ 64B 对齐，修复保存配置时越界清零 `np3_box->slot/gen`。
  2. `src/zfc_prism/platform/fonts.py` + `tests/test_m16.py::test_m16_hans_font_coverage`：静态解析 `HANS_FONT=2`（`0x107D4788`, 849 字形），替换缺字 `云胶颗粒样橙`；`zfc_menu.c` 中动态 ASCII 槽位改走 `put_ascii_p` + 清 `wide_mask`（修复 `'/Y/j/q/w`）。
- **文档与工具**：[M16-BATCH2.md](M16-BATCH2.md) · [PC-TESTING-GUIDE.md](PC-TESTING-GUIDE.md) · `tools/{convert_np3.py,pc_sim_m16.py,deploy_sd.py}`。

## M15.2g · 2026-12-23 回放全链路与实时 OSD 提交修复，已写卡卸载
- 修复 M15.2f 实测无效的 4 个根因：补挂普通拍照文件索引 `0x102B0454`；挂齐 5 处回放预览/SOF/缓冲钩子（`0x1033FB00`/`0x1033FB80`/`0x1033F85A`/`0x1034448C`/`0x10344A48`）放行并正确缩放裁切 `MP[1]`/`MP[2]`（跳过 RAW 与原生 1:1）；EVF 不再调用恒返回 `720×480` 的 `0x1044B652`，`0xC2017738` 取消 `sw==cw && sh==ch` 并限 `ry1<=484`；移除失活 `0x1032A56C`，改为包裹 LCD/EVF 同步 OSD 提交 `0x1032402E` 后执行 `view_mask_overlay`。见 [M15-VIEW](M15-VIEW.md)。
- `fast_gate.py m15` 三层全通（L2 `tests/test_m15.py` 12 项 + L3 QEMU）。`199,172` B，SHA-256 `b6e820813ba77daa27731fe63fa51fa229fb0fe6d213e3e6d73ce6b034b7af6f`。旧包 `WL.27P`，旧日志 `WL.27L`。待实机复测相册尺寸/比例与 LCD/EVF 取景框。

## 2. EXPEED 6 Hardware Constraints & Revised Roadmap (M15–M19)
- **Full roadmap**: [ROADMAP.md](ROADMAP.md). Build every new feature against the actual hardware engine:
  - **CPU ceiling**: dual-core `CA7` (`0x105B6996`), `SMP T-Kernel 1.00.01`, `CP10/11` VFP/NEON disabled at `0x10035724` (76 B switch frame). Real-HW 20.7 MP scalar 65³ LUT = `2.03 s` (~10 Mpx/s). **No CPU per-pixel loops for 30/60fps video or liveview.**
  - **GPU / Liveview**: `GEVG_GP/PPF/PSC` (OpenVG 1.1 / GLES) + cached preview alias `0x34000000 -> 0xCEA00000` (100 MiB). Use for **M15.2** true RGB histogram, Waveform, False Color, XPAN masks, and **M16** `Fn+Dial` floating bar.
  - **ISP / Video color**: dual `MIPU_0/1` (0-CPU 3×3 CMAT + 412B Gamma + 516B Tone + 36B Hue/Sat). Extend to **M18** video (Flat-Pro / pseudo N-Log / film curves, 0 frame drops).
  - **Pools / RAM (2 GiB, MMU `0x10030000`)**: config-2 table `0x11687144` = `1,056.9 MiB` (`Pool 0 = 812.06 MiB` cached = 163×4.98 MiB; `Pool 8/9 = 118.27 MiB` each). **M17** uses variable-block `Pool 16` for 3/5 pre-release JPEGs (500 ms).
  - **Video / IMU**: `H264` table `0x10717144` (max 144/120 Mbps, no H.265/10-bit); `1800s` & `180000 ms @ 0x102A0470` limits; TDK `ICM-42605` 6-axis IMU (gyro + FIFO unused by stock) for **M18** Gyroflow `meta/gyrf` + `[eVR]` (`0x102436C1`).
  - **M19 (independent research)**: `IIP` hardware filters (20.7 MP in tens of ms), `BCM4345C0` 5GHz/`PTPIP`, in-body eVR.
- **Hard non-goals**: no CPU real-time video 3D LUT, no 10-bit/H.265, no mechanical IBIS, no custom microcode for `A926`/`DSP_0..2`/`TL4_0..1`.
- **Menu notes**: free IDs above `0x2459`, free pages `968..973`. Keep `put_ascii_auto()`, `lbl_wide_mask`/`val_wide_mask`, unique leaf `title_id`, and `no_jump_tables=True` (zero `.rodata` in `zfc_menu.c`).
