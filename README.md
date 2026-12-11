# zfc-prism

面向 **Nikon Z fc（固件 C 1.81 / EXPEED 6）** 的全源码固件研究、SD 卡动态加载底座（`WLCP` v2）与无真机三层验证工程。

> **安全红线与工程原则**：
> 1. **零黑盒 hex、零原厂固件字节**：本仓库不包含任何尼康原厂固件或提取数据；所有注入代码均由 Python + Keystone / `arm-none-eabi-gcc` 从可读源码实时构建。
> 2. **先安全网后改写**：未在 C 1.81 上只读证实关键符号及 `SAPP*.BIN` 恢复通道前，禁止向实体相机刷入未验证镜像。
> 3. **可拔卡回退架构**：采用类似 `wonder-lantern-z30` 的“常驻 Loader + SD 卡 `ZFC/WL.PATCH` 动态加载”设计，功能更新仅替换卡文件。

## 快速开始

### 1. 初始化环境（Windows / Python 3.12）

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

检查本地工具链状态：

```powershell
.venv\Scripts\python.exe -m zfc_prism verify-env
```

### 2. 运行无真机离线测试（无需官方固件）

```powershell
.venv\Scripts\python.exe -m pytest -v
```

涵盖：
- 纯标准库 Nikon legacy 容器 XOR 编解码与零样本恢复校验；
- 补丁门禁（输入 SHA-256、CRC-16 残差、区间零重叠、输出 SHA-256）；
- Keystone 汇编 + Capstone 反汇编回读门禁（含 Thumb/ARM 状态显式防错与短跳转溢出口径拦截）；
- `WLCP` v2 双基址自动重定位打包与解析；
- Unicorn ARM Thumb-2 CPU 指令级真机仿真（`crc32`、`sections`、`check_relocs`、`target`、`apply_relocs` 及栈平衡/寄存器守恒校验）。

### 3. 运行官方固件只读静态侦察（需自备底包）

将自行获得的官方 `Z_fc_0181.bin`（`35,578,974` B，SHA-256 `e4cd838a215c113659416983b31dbdba8896591caacf7309170d4cc3c60bd1b6`）放入 `inputs/Z_fc_0181.bin`，然后执行：

```powershell
.venv\Scripts\python.exe -m zfc_prism recon --firmware inputs/Z_fc_0181.bin --out outputs/recon.json
```

若使用零样本恢复模式（不依赖第三方 `tables.json`），或自带局部 `tables.json`，可通过 `--zero-samples` / `--tables` 指定。

### 4. 核对已导出的诊断文件

```sh
python -m zfc_prism analyze-nor --nor outputs/diag/NORBOOT.BIN --diag outputs/diag/DIAG.TXT
```

报告给出文件大小、SHA-256 和空白状态，核对日志的写入长度、两个起始字和 IMU 选择值。退出码 0 表示所提供的数据通过检查，1 表示字段缺失或不一致，2 表示文件读取或格式错误。省略 `--diag` 时只分析转储。文件来源仍需结合采集记录确认。

## 文档索引

- [开发路线图 (Phase 0 ~ Phase 3)](docs/ROADMAP.md)
- [Z fc C 1.81 地址与符号表](docs/ZFC-C181-ADDRESS-MAP.md)
- [NOR 引导区只读探测与 SAPP 救砖规划](docs/SAPP-RECOVERY-PLAN.md)
- [zfc-qemu 移植与多语言固件页回归方案](docs/QEMU-PORTING-PLAN.md)
- [复现 Z fc QEMU 移植与原厂菜单回归](integrations/zfc-qemu/README.md)
