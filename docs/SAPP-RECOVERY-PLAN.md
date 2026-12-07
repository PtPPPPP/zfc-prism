# Z fc NOR 引导区只读探测与 SAPP 救砖规划

> 参考基线：`WonderLantern/wonder-lantern-z30/docs/nor-dump.md`、`WonderLantern/z30-sapp`、`WonderLantern/z5-sapp-rescue`。

## 1. 为什么必须先补齐 SAPP 路径

Z fc 的固件刷写涉及主控芯片片外 NOR 闪存中的 `eg` 分区（USB/PTP 协议栈亦运行在 `eg` 内）。一旦实验性固件在启动早期导致崩溃或无法进入「设定菜单 → 固件版本」，常规 USB 与菜单回退均会失效。

在同代 EXPEED 6 机型（Z5 C 1.50 已故意造砖并实测恢复；Z30 已转储并逆出触发位）上，出厂 NOR BootLoader（`0x10000000..0x1001FFFF`）均保留了一条不依赖主固件的恢复通路：
- 若复位时检测到特定按键组合（由电源/协处理器 EX 拉起特定 SoC GPIO），BootLoader 会直接从卡槽加载 `A:\SAPP*.BIN` 到内存执行。

## 2. Z fc 必须先只读查清的四个问题

1. **MMU 恒等/别名窗口核对**：确认 Z fc 运行时读取 `VA 0x10000000..0x1001FFFF` 是否同样映射到真实 NOR 引导区拷贝（无任何写操作）。
2. **引导区只读转储**：通过基于 `WLCP` 的只读 `nor_dump` 卡模块（仿 `wl-z30` `0x9FF7 ReadTrace`，仅读 `0x10000000..0x1001FFFF` 128 KiB），离线核对 BootLoader 字符串（如 `DSC BootLoader` / `SAPP`）与 16 字节尾部校验结构（`"SAPP"`、加载地址、Device ID、Model ID）。
3. **触发 GPIO 位与 EX 协同**：检查 Z fc 引导区检查的 GPIO 寄存器位（对照 Z5/Z30 的 `0x0428201C` bit 9），并在 `Z_fc_0181.bin` 的 EX 模块中静态核对对应物理按键组合。
4. **砖机状态下的电源/按键时序**（借鉴 `z5-sapp-rescue` 实测教训）：确认供电唤醒与按住组合键的先后顺序，避免在未触发 BootLoader 前耗尽电池或误判无响应。

## 3. 安全硬约束（借鉴 `z30-sapp` / `z5-sapp-rescue`）

- 任何 NOR 探测阶段**严禁包含闪存擦除/写入命令**；只读窗口必须硬编码地址边界检查。
- 未来若实现 Z fc `SAPP*.BIN` 恢复工具：
  - 引导区 `0x10000000..0x1001FFFF` 设为绝对不可擦写禁区；
  - 采用两步主动确认 + 逐块差异比对 + 逐字读回校验；
  - 必须先在 Unicorn 中使用虚拟 NOR 闪存行为模型与随机按键序列模糊测试通过。
