# 经验候选审查目录

这是每次比赛智能体求解结束后默认写入的统一候选审查目录。直接 `run.sh`、模块 CLI、
HTTP 服务和批量求解都通过 `agent.main` 的同一 post-solve 边界写入。它位于 Fodex 工程
根目录并纳入 Git 管理，但不是比赛智能体源码、运行时 Skill 或已晋升共享经验库。

目录包含或会在任一 Agent 求解结束后更新：

- `candidates.json`：不按题目分组的扁平候选列表，以 `kind` 区分
  `design_pattern` 与 `error_lesson`；
- `history/`：候选目录发生更新时保存的内容哈希快照；
- `collection-results/`：每次单题收集或批量复核的来源和计数；
- `.candidates.lock`：并发写入使用的稳定锁文件。

本目录没有忽略规则；候选目录、历史快照和批次收集结果都应随审查状态提交到 Git。
运行内 `experience/candidates.json` 和其引用的尝试、观察仍是权威证据；这里的
`review_status=pending` 只表示等待审查，不代表经验已经验证或晋升。提交前仍需检查
候选内容和 provenance，不得提交凭据或私有题库。provenance 使用运行 ID 和运行内相对
路径，不把本机运行根绝对路径写入版本化候选库；原始运行证据仍需单独妥善保留。

默认路径可通过 `--experience-review-root` 或
`FODEX_EXPERIENCE_REVIEW_ROOT` 覆盖。可运行以下命令检查默认候选库：

```bash
python3 -B -m scripts.experience_candidates inspect
```
