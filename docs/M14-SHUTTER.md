# M14 · 快门声音

适用机型为 Nikon Z fc C 1.81，需已有 WLCP v2 加载器。M13 的第八标签页和照片色彩直达行保持不变。

## 使用

1. 插卡启动，进入「扩展功能 → 快门声音」。首次默认关闭，音量 100%。
2. 在「声音」行按右键或 OK，依次切换关闭、原声、SHUTTER.WAV、1、2、3、4。「原声」使用机内音频资源 18，关闭时不添加播放任务。
3. 在「音量」行按右键或 OK，以 25% 为步长循环切换 25% 至 200%。增益只作用于 WAV，高音量时会限幅。先用 50% 或 100% 试听。
4. 在「播放」行按 OK 试听。M14.1 选中有效 WAV 后，普通照片和静音照片都会触发。电子前帘或机械快门的物理声仍会存在。只想听 WAV 可开启机身「静音拍摄」。关闭时不附加声音，选择原声或文件无效时普通照片保留机械声，静音照片使用原厂音频资源。录像不触发。播放期间的重复触发会跳过，以免声音堆叠。
5. 「重新加载」从卡上重读当前文件。选中 WAV 时，值栏显示「已加载」或「原声」。文件缺失、过长、头部损坏或分配失败时退回机内声音。配置写入或回读失败时显示「未保存」。

卡上文件放在 `ZFC/SHUTTER.WAV`、`ZFC/SHUTTER/1.WAV` 至 `4.WAV`。仅接受标准 44 字节 RIFF/WAVE 头、单声道 8000 Hz 有符号 16 位小端 PCM，非空且不超过 1.08 秒，不带附加块。构建时生成五个原创合成示例，安装时保留已有用户文件。配置 `ZFC/SNDCFG.BIN` 为 16 字节，小端 SND1、选择序号、增益分子和校验。配置与 LUT 设置独立。

## 开发与验证

在项目根目录运行 `/usr/bin/python3 tools/fast_gate.py m14`，产物位于 `outputs/phase4/m14/`。仅测试声音逻辑时可加 `--skip-qemu`。代码分为 [音频入口](../src/zfc_prism/loader/shutter_sound.py)、[PCM 与配置](../src/media/shutter_sound.h)、[原生菜单](../src/media/zfc_menu.c)。

- 页 962，根入口 0x241B，四行 0x241C–0x241F，独立标题 0x2420。原厂字体缺“厂”，故用“原声”。
- 在 0x100725CA 保留 0x04190004 通知后检查 0x188C 和 0x046C。后者来自静音拍摄页 0xA9 的两个原厂选项。0x1007277C 为通知基值字面量。
- 发往 0x10096D38 的请求号为 0x0418001E。0x04180022 和 0x04180023 分别为开始和完成通知。只在资源号、回调及忙标志匹配且存在有效 PCM 时替换 0x1006BE2A 配置与 0x1006BDDC 数据。格式 0x01010502，48 kHz 双声道。单声道样本复制到左右声道，各重复六次。
- 设计参考 Wonder Lantern Z30 的 [使用说明](https://github.com/WonderLantern/wonder-lantern-z30/blob/main/docs/shutter-sound.md)、[菜单](https://github.com/WonderLantern/wonder-lantern-z30/blob/main/src/z30_extensions/features/sound/shutter_sound.py) 和 [音频流程](https://github.com/WonderLantern/wonder-lantern-z30/blob/main/src/z30_extensions/features/sound/audio.py)。地址和调用点按 Z fc C 1.81 单独确定。
- Unicorn 检查通知、触发条件、PCM、饱和、错误长度、队列失败、回调及配置恢复。QEMU 使用模拟 SD、原厂菜单和文件接口，模拟音频队列接受与完成。实际扬声器音色、音量、触发时机、连拍体验及断电配置恢复需上机确认。


## M14.1 · 8129–8131 拍照无声

卡上仅有启动标志 S=01，SNDCFG.BIN 对应 2.WAV、100%，文件有效。三张实拍 Nikon MakerNotes 均为 SilentPhotography Off、Auto (Electronic Front Curtain)，机械快门计数 18532–18534。旧触发条件要求 0x046C 等于 1，普通拍照会提前返回。新版取消有效 WAV 对该值的依赖，保留照片模式和忙状态判断，不修改相机设置。

拍照后重进「扩展功能 → 快门声音」或「状态」再取卡。SNDDIAG.BIN 按小端 16 个 32 位数记录 SND1、拍照通知数、最后模式、静音开关、拍照入队数、拒绝数、格式调用数、数据调用数、开始回调数、完成回调数、最后错误、正在播放、拍照时槽位编码、PCM 字节数、忙时跳过数、最后原厂忙标志。播放相关回调也会计入试听。断电前未进页面不会写入。仅运行此次增量验证可用 `/usr/bin/python3 tools/fast_gate.py m14-shot`。
