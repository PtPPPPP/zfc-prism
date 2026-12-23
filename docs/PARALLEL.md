# Codex 与 Antigravity 并行开发

两个编辑器分别打开自己的目录。Git 共用提交历史，各自拥有工作区、索引、分支、Python 环境和构建产物。切换目录前，先让原目录中正在运行的任务结束。

| 角色 | 目录 | 分支 | 本轮分工建议 |
| --- | --- | --- | --- |
| Codex | `/home/ptp/Projects/ZFC/zfc-prism-main` | `main` | JPEG、EXIF、回放、合并与装卡 |
| Antigravity | `/home/ptp/Projects/ZFC/zfc-prism-agy` | `agy/dev` | 取景和监看，新增逻辑优先放入单独的源文件 |

1. 开始前在各自目录执行 `git status -sb`。Antigravity 工作区干净时可执行 `git merge --ff-only main` 同步已合并的基线。
2. 可以同时编辑不同文件、构建和跑定向测试。涉及同一个菜单表、控件 ID、内存偏移、补丁地址或测试入口时，先确定由谁接线。两个目录仍共用相邻的 `zfc-qemu`，避免同时使用同名仿真目录。
3. Antigravity 在 `agy/dev` 提交源码、测试和文档，交接提交号与定向测试结果。Codex 在主目录执行 `git diff main...agy/dev --stat`，核对改动后合并。不要直接复制另一目录的 WL.PAT。
4. 合并后的最终包由主目录执行对应的 fast_gate。按用户装卡要求，主目录负责旧包隔离、写入、校验和卸载。另一个目录继续开发即可。

本地可用 `git worktree list` 查看目录和分支。新建工作目录不会自动启动另一个代理，也不会改变已打开的编辑器窗口。
