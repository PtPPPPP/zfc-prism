# AGENTS.md — `zfc-prism-main` Local Entrypoint

Before starting any task in this repository, read the workspace-level agent instructions and active goal specification:
1. `/home/ptp/Projects/ZFC/AGENTS.md`
2. `/home/ptp/Projects/ZFC/GOAL.md`

> **Offline work is not hardware work.** Read-only analysis, source/docs/tests edits, `pytest`, and QEMU/Unicorn regressions are zero-risk to the camera — do them directly without asking. Pause only for the escalation triggers in `/home/ptp/Projects/ZFC/AGENTS.md` §5.

Quick local commands:
- Run Python/Unicorn tests:
  ```bash
  .venv/bin/pytest -v
  ```
- Inspect archived real-hardware NOR dump:
  ```bash
  .venv/bin/python -m zfc_prism analyze-nor --nor outputs/diag/NORBOOT.BIN --diag outputs/diag/DIAG.TXT
  ```
- Run QEMU Layer 3 regressions (requires `/home/ptp/Projects/ZFC/zfc-qemu`):
  ```bash
  (cd ../zfc-qemu && /home/ptp/Projects/ZFC/zfc-prism-main/.venv/bin/python tests/verify_wlcp_qemu.py)
  ```
