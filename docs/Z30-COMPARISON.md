# Z fc 与 Wonder Lantern Z30 功能对照

> 本文保留 12 月 19 日历史快照。当前请看[机身功能与菜单路线图](MENU-ROADMAP.md)。新核对的 Z30 构建增加星光视图实验项，云创色彩与照片 LUT 已改为互斥。Z fc 的全分辨率、双拍与换档进展见[影像路线图](ROADMAP.md)。

2026-12-19 复核。Z fc C 1.81 的基线是 `8a69b21` 和本次新增的 [M9 自适应查表实验](M9-ADAPTIVE.md)。对方按 [v0.8.2 构建清单](https://github.com/WonderLantern/wonder-lantern-z30/blob/v0.8.2/src/z30_extensions/build.py) 和 [2026-12-18 主线 94a8521 的构建清单](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/build.py) 分开统计。

**目前 Z fc 没有超过 Z30。** 发布版 full 有 24 项，主线增加星空红光后有 25 项。另列 3 个实验选项。云创色彩在相机上独立控制，按构建预设计数时并入照片 LUT，验收时需单独测。参考仓库的实机状态来自[作者说明](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/README.md)，其中也有待验证功能。

## 逐项核对

“待做”表示在本项目公开的构建入口、实现和测试中没有找到对等成品。原厂有相关能力时，仍需核对扩展带来的区别。表中每行对应一个主线 full 预设。

| # | Z30 预设 | Z fc 现状及对等验收要求 |
|---|---|---|
| 1 | custom-disp | 待做。逐页配置水平仪和亮度、RGB 示波器，分别测 EVF 和 LCD |
| 2 | red-night | 待做。夜间红光覆盖取景、菜单、回放，退出后恢复 |
| 3 | m900 | 原厂已支持。M 档、d5 开启、快门拨盘 1/3STEP 可选 900 秒。[尼康手册](https://onlinemanual.nikonimglib.com/zfc/zh-cn/06-01.html) |
| 4 | shutter-sound | 待做。自定义声音、预听、音量、记忆 |
| 5 | mtp-fast | 待做。同一设备比较 MTP 查询耗时，逐项核对返回数据 |
| 6 | video-rot | 待做。录制开始锁定方向，核对旋转元数据和机内播放 |
| 7 | bitrate-slowmo-uncap | 待做。码率档位和记忆、慢动作时长分别验片。Z30 [慢动作上限为 25 分钟](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/docs/bitrate-slowmo-uncap.md)，125 分钟是另一层限制 |
| 8 | aspect-profiles | 待做。六种画幅覆盖取景、JPEG、RAW 裁切描述与回放 |
| 9 | photo-zebra | 待做。照片高光斑马纹、阈值、快捷切换，成片无叠加 |
| 10 | imenu-page2 | 待做。两页共 24 个可编辑位置，触控与按键都要测 |
| 11 | wifi-5ghz | 原厂频段随销售地区变化。先核实本机支持，不能据 Z30 配置推定覆盖。[尼康规格](https://onlinemanual.nikonimglib.com/zfc/zh-cn/15-08.html) |
| 12 | skin-soften | 待做。人脸定位、边缘保护、无脸跳过 |
| 13 | soft-focus | 待做。白柔与黑柔分级，和 LUT 叠加测试 |
| 14 | photo-lut | 部分。M8 已实拍 M 主图，M9 多张和 LV1 预览仅仿真。仍缺 L、16 槽、强度、机身快捷切换、NP3、持续拍摄与实机预览校色 |
| 15 | film-grain | 待做。两种颗粒风格、强度和 NEF 的 XMP 兼容 |
| 16 | date-stamp | 待做。日期格式、颜色、方向及光晕 |
| 17 | portrait-ui | 待做。竖拍取景、i 菜单、触控热区随方向同步 |
| 18 | gyro-evr | 部分。G1 离线六轴采集、主机封装。仍缺真机时间轴、机内写轨、防抖、镜头 VR 协作和 AF 框映射 |
| 19 | 3d-tracking | 待做。半按与 OK 跟踪交给人物、动物识别。对方也区分研究版与正式版验证 |
| 20 | af-frame-colour | 待做。按对焦状态和模式着色。对方 README 标为待实机 |
| 21 | af-tracker | 待做。无主体识别时 AF-C 跟随和失败回退。对方待实机 |
| 22 | focus-lock | 待做。每镜头远近限、距离标尺、不报告距离的镜头回退。对方待实机 |
| 23 | iso-double-click | 待适配。Z fc 有独立 ISO 拨盘，优先评估可配置 Fn 手势，保留拨盘语义。[相机控制](https://onlinemanual.nikonimglib.com/zfc/zh-cn/02-02.html) |
| 24 | focal-length | 待做。CPU 镜头焦距常显及变焦刷新 |
| 25 | nef-menu | 待做。压缩方式与原厂 12/14 位深分开检验，核对原片、机内回放与电脑解码 |

三个实验预设为电量百分比、网络任务优先级、AF 任务优先级。对方的 [Mod 说明](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/docs/mod-groups.md) 把最后一项列为仅闪存构建。Z fc 保持 SD 扩展边界，不能据此声称三项已具备。两个旧显示预设和两个固定 NEF 预设已有对应菜单，另有三个兼容别名，均不重复计分。研究目录里的预拍、超采样等也不按已交付功能计。

## 最有用的设计经验

- **直出与预览分开验收。** [照片处理](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/features/photo/photo_lut.py) 用全表，取景近似拟合。[云创色彩](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/docs/cloud-color.md) 用独立的 1 KiB 硬件参数。两者可叠加，但预览未必呈现叠加结果。Z fc 要用同场景色卡分别测主图、嵌入预览和取景。
- **同一张照片只搬一次。** [Z30 条带处理](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/features/photo/pipeline.py) 把柔焦、LUT、颗粒依次放进同一条带。Z fc 可先沿用私有输入输出，再研究条带并行。源图所有权、缓存属性和第二核心任务时序未确认前保留原厂源图。
- **视频帧与传感器分开计时。** [Z30 现行实现](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/src/z30_extensions/features/gyro/evr.py) 让原厂 IMU 任务管理总线，FIFO 与帧时间、曝光和焦距分别记录。G1 仍在录像回调取样，4096 条容量与默认仿真总线都需重新验证。旧版独立 IMU 教程与当前组合入口有差异。
- **把可用性作为验收条件。** [Z30 发布说明](https://github.com/WonderLantern/wonder-lantern-z30/releases/tag/v0.8.2) 涵盖打包、短文件名、快捷菜单和状态页。Z fc 已有命令行、校验与三语版本页，仍缺可视化选配、冲突提示、配置持久化、槽位管理和拍摄失败提示。SDK、模拟器、测试数不计入机身功能总数。
- **跨机型复用边界。** 复用设计和测量方法。机型专用地址、池编号和文件路径按 Z fc 自身实证处理。本次实验独立编写，没有导入对方固件、载荷或 LUT 资源。仓库有[逐文件许可清单](https://github.com/WonderLantern/wonder-lantern-z30/blob/94a8521f4cf4a4263b77a634b16e45dd25a438ad/THIRD_PARTY_NOTICES.md)。

## 超越基线的候选功能

建议用两列统计“用户能完成的任务”和“由项目新增的任务”。原厂 900 秒只计前者。正式功能、实验功能、电脑端工具分别比较。在相同真机验收口径下覆盖上述能力，再增加以下独立任务。它们都是建议，尚未实现。

1. EVF 与 LCD 分别保存显示方案，眼感应切换时自动切换工具和布局。
2. 曝光拨盘与实际生效参数冲突时提示原因，覆盖自动 ISO、曝光补偿和 1/3STEP。
3. 一次拍摄保留原色 JPEG 和风格 JPEG，验证配对、空间不足和断电行为。
4. 同场景多风格包围拍摄，按用户顺序切换配方并记录缺失项。
5. 可导出每张照片的色彩配方与实际应用结果，追踪缺表、超时、资源不足导致的原色照片。
6. 机内对同一张已拍照片切换多种风格预览，并另存选定结果，原文件保持不变。

近期先把第 14 项做稳定。将第 5 个候选功能与多张验收结合，重点统计用户按下快门后有多少张真正应用了 LUT。不可只统计进入处理函数的照片。
