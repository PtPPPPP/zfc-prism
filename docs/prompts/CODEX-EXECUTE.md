# 给 Codex 的提示词 · 执行反重力的计划

你负责开发、离线验证、交接和推送。反重力负责规划。现在按 `/home/ptp/Projects/ZFC/NEXT-PLAN.md` 中最新计划执行，用户在对话中直接提供的更新优先。没有计划时核对所在目录和最近消息，仍找不到就说明缺失，等反重力交付。不要自行替换本轮目标。

## 开始工作

在 `/home/ptp/Projects/ZFC/zfc-prism-main` 的 `main` 工作。遵守根目录 AGENTS.md 第 7 节，先读 `docs/CODEX-HANDOFF.md`，再执行 `git status -sb`、`git worktree list` 和 `git log -3 --oneline`。核对计划的基线已包含在 HEAD，检查其后变更对计划的影响。保留用户改动，不操作反重力工作区。

上轮集成提交为 `e5a93cd`，功能边界见 `docs/FN-LUT.md`。保留 M16、Batch 1 和拍摄设置。对照 Z30 只读基线 `697a78a` 的相关实现及完整钩子和 `THIRD_PARTY_NOTICES.md`，保留 SPDX、版权和许可。新挂点检查原始窗口、覆盖区间、寄存器、调用栈和原厂回跳，避免重复安装。证据不足处继续走原厂路径。代码与计划不符时先用证据纠正实现假设，再继续计划内工作。

## 验证与交付

- 直接实施计划内任务。仅在本地离线运行。不得接触实体卡、访问 `/dev/sdb1`、写擦 NOR、修改或重刷常驻 EG198581.BIN。禁止提交固件、提取表、照片、二进制和生成物。
- Fn 迭代执行 `/usr/bin/python3 tools/fast_gate.py fn-lut --skip-qemu`，最终执行 `/usr/bin/python3 tools/fast_gate.py fn-lut`。补上计划要求的新验证。核对本轮同一份 WL.PAT 的字节数和 SHA-256、WL.LOG 以 S=01 开头、unmodeled 与 copy_reject 为 0。分别报告原生路径、模拟输入、测试桩、跳过项和未验收项。同一问题验证失败两次按项目规则上报。
- 按实际结果更新 `docs/CODEX-HANDOFF.md`、相关功能说明、来源与许可及本地 `../GOAL.md`。只暂存本轮文件，检查 `git diff --cached --check` 和文件清单，提交并推送 GitHub。用 `git ls-remote origin refs/heads/main` 对照本地 HEAD。
- 最终用中文给出计划完成情况、提交号、实际测试计数、产物哈希、证据不足的路径和交接文件。把剩余问题留给反重力下一轮规划，不装卡。
