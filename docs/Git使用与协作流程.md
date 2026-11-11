# Git 使用与协作流程

本文适用于本项目的代码、文档、配置和 RTL 改动。除首次克隆外，命令均在仓库根目录执行，Windows PowerShell 与 Linux/WSL 终端均可使用。WSL 环境的 Git 安装步骤见[开发环境安装说明](开发环境安装说明.md#9-git-基础配置)；实际分支与提交规范以 [Git 分支与提交 Skill](../.agents/skills/git-commit-conventions/SKILL.md) 为准，个人素材填充以 [报告素材捕获 Skill](../.agents/skills/report-materials-capture/SKILL.md) 为准，PR 交接以 [Git 评审与合并 Skill](../.agents/skills/git-review-merge-reminders/SKILL.md) 为准。

架构与迁移依据见 [整体架构](architecture.md) 和 [迁移计划](migration-plan.md)。共同文件的修改顺序在任务之间协调；评审针对具体提交，新增提交需复查其差异。

日常流程：**更新 `main` → 创建任务分支 → 修改和验证 → 分任务提交 → 推送分支 → 用户在 GitHub 网页手动创建 PR → 审查与合并 → 清理分支并更新 `main`**。

## 首次使用

安装 Git 后，检查版本并设置提交身份；姓名可以使用团队约定的姓名或 GitHub 用户名，邮箱使用自己希望关联到 GitHub 的地址：

```sh
git --version
git config --global user.name "你的姓名或 GitHub 用户名"
git config --global user.email "你的 GitHub 邮箱"
```

在准备存放仓库的目录克隆项目，然后进入仓库：

```sh
git clone https://github.com/miyou1314666/Fodex.git
cd Fodex
git status -sb
```

WSL 开发时建议把仓库放在 Linux 文件系统中，后续命令也在 WSL 终端运行；Windows 原生开发则在 PowerShell 中运行，不要交替用两套 Git 操作同一工作目录。

## 1. 开始前确认

在仓库目录查看当前分支、改动和远端：

```sh
git branch --show-current
git status -sb
git remote -v
```

`main` 是团队共享的集成分支；开发和提交都在任务分支进行。已有未提交改动时，先弄清它们属于哪个任务，保存后再切换分支或同步代码。不要为了执行下面的示例命令丢弃改动。

提交前检查是否夹带密钥、个人 Vivado 路径、私有题库、日志或运行产物。软件测试与可共享夹具应随实现提交。`adapter/` 中的共用代码需要正常提交，不要忽略整个目录。

## 2. 从最新 main 创建任务分支

确认工作区没有未提交改动后执行：

```sh
git fetch origin
git switch main
git pull --ff-only origin main
git switch -c docs/add-git-workflow-guide
```

将示例分支名替换为本次任务名称。命名格式为 `<type>/<short-kebab-purpose>`：小写英文、数字和连字符，`/` 前为类型。一个分支对应一个主要交付目标，不直接在 `main` 上提交。详细命名要求见 [Git 分支与提交 Skill](../.agents/skills/git-commit-conventions/SKILL.md#分支命名)。

### 分支与提交类型

分支和提交只使用以下类型，并选择最能说明变更目的的一项。分支类型由主要交付目标决定；分支内的单个提交可以使用其他更准确的类型。

| 类型 | 适用范围 |
| --- | --- |
| `feat` | 新增功能、能力、接口或可观察行为 |
| `fix` | 修复错误、异常行为或失败流程 |
| `docs` | 只修改文档、注释或示例说明 |
| `refactor` | 不改变预期行为的代码重构 |
| `test` | 只新增或调整测试、测试平台、夹具或覆盖率 |
| `perf` | 改善性能、时序、资源、面积或运行效率 |
| `build` | 修改依赖、构建脚本、工具链、打包或工程配置 |
| `ci` | 修改持续集成、持续交付或自动化流水线 |
| `style` | 只调整格式、排版或代码风格，不改变含义 |
| `chore` | 其他仓库维护；已有更具体类型时不得使用 |
| `revert` | 撤销一个已有提交或一组明确的历史改动 |

如果 `git pull --ff-only` 提示本地 `main` 与远端分叉，先查看原因并处理本地提交，不要改用强制重置或强制推送。

## 3. 修改、验证和提交

开发过程中随时检查改动：

```sh
git status -sb
git diff
git diff --cached
```

先按实际改动拆分提交：一个 commit 对应一个不能再安全拆分、可独立理解与检查的最小完整功能单元。同一文件的不同目的应按 hunk 拆分，同一功能直接需要的实现、测试和合同文档应同组；详细判定方法以 [Git 分支与提交 Skill](../.agents/skills/git-commit-conventions/SKILL.md#提交拆分) 为准。验证按任务执行，尤其 RTL 改动要遵循项目的 [RTL 总流程 Skill](../.agents/skills/rtl-development-workflow/SKILL.md)，并保存真实结果。

当用户请求 Git、commit、暂存、推送或分支操作时，coding agent 执行报告素材检查。它根据当前 Git 身份只选择本人的 `docs/report-materials/` 文件，枚举整个仓库并将参赛智能体的架构、运行时 Skill、实验、失败或取舍与已有报告逐项比对，再补齐有证据的缺口。当前 diff 和分支 commits 只是优先检查的证据，不是扫描边界；`.agents/skills/` 下的 coding-agent 流程和例行 Git 维护本身不写入报告。只读 Git 请求仍不落盘，身份无法唯一匹配时不猜测。

逐个选择属于当前提交的文件，复核暂存区后提交。以下以更新本文档为例，实际操作时替换文件路径：

```sh
git add docs/Git使用与协作流程.md
git diff --cached
git commit
git status -sb
```

`git commit` 打开编辑器后，按以下格式填写标题和正文，并将占位语替换为本次提交的真实内容：

```text
docs/git-workflow: 补充团队 Git 使用与协作流程

原因：<为什么需要本次改动>
改动：<本次提交的实际内容及影响>
验证：<实际执行的检查及结果；未执行则写明原因>
```

需要只暂存一个文件中的部分改动时，可使用 `git add -p`。不要习惯性执行 `git add .`，以免夹带无关文件。提交标题格式为 `<type>/<short-kebab-scope>: <中文描述>`；内容要与本次 commit 实际改动一致。每次提交的中文正文都要按“原因、改动、验证”三项填写；未执行的检查应说明原因，不得写成已通过。

## 4. 任务分支同步 main

开发期间如果 `main` 更新，先处理好本分支未提交改动，再执行：

```sh
git fetch origin
git merge origin/main
```

发生冲突时，查看 `git status`，逐个编辑冲突文件并复核结果，然后 `git add <已解决的文件>`、`git commit` 完成合并。不能确认如何解决时，保留现场并协调；需要放弃本次尚未完成的合并，可在确认没有要保留的冲突处理结果后使用 `git merge --abort`。同步后重新运行受影响的验证。

## 5. 推送任务分支

首次推送，把示例分支名换成当前分支名：

```sh
git push -u origin docs/add-git-workflow-guide
git status -sb
```

后续新增 commit 使用 `git push`。检查命令是否成功，并到 GitHub 确认远端分支显示最新提交。本地 commit 不会自动上传，推送分支也不会自动合入 `main`。推送失败时先看具体报错；如果远端分支已有新提交，先获取并处理差异，不要直接强制推送。

## 6. 准备并在网页创建 PR

一阶段工作完成且已验证后，AI 根据当前分支相对目标分支的实际差异和**每个新增 commit**生成中文 PR 标题与描述。准备时可使用以下命令核对，它们不修改工作区文件；`origin/main` 是默认目标分支，实际目标不同则替换：

```sh
git fetch origin
git log --reverse --oneline origin/main..HEAD
git diff --stat origin/main...HEAD
git diff origin/main...HEAD
git status -sb
```

`...` 比较以共同祖先为起点的改动，适合查看 PR 引入的内容。AI 还要核对每个 commit 的实际内容、工作区和远端跟踪状态；未提交或未推送的改动不能当作 PR 已包含的内容。验证结果只写实际执行的命令与结果。

PR 标题填写中文概括，例如“补充团队 Git 使用与协作流程”。PR 描述可按下面的结构填写，**每个 commit 都单独列出短哈希和中文简介**：

```markdown
## 改动概要
- <本分支完成的主要内容与影响范围>

## 提交简介
- `<短哈希 1>`：<该 commit 的实际改动>
- `<短哈希 2>`：<该 commit 的实际改动>

## 验证
- `<实际执行的命令>`：<实际结果>
- 未执行的检查：<说明原因；没有则删除此行>
```

推送成功后、创建 PR 前，AI 会提醒一次邀请其他团队成员审查改动和验证结果；这是建议，不要求等待回复或正式批准，用户仍可自行合并。

**PR 必须由用户在 GitHub 网页手动创建。**在仓库的 Pull requests 页面选择新建 PR，确认目标分支为 `main`、来源分支为自己的任务分支，粘贴 AI 准备的中文标题与描述，检查提交和文件差异后提交。AI 不通过 CLI、API 或浏览器自动化代建 PR。GitHub 的网页步骤见[官方创建 PR 说明](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request)。

## 7. 审查、合并与后续提交

作者在网页检查 PR 的改动和验证结果；涉及公共接口、容器构建或入口脚本时，建议请队友再看一遍。若审查后继续修改，在同一任务分支提交并推送，随后核对 PR 描述仍覆盖全部 commit 和最新验证结果。合并须遵守仓库权限与分支保护规则，用户可自行合并。

只有 GitHub 明确显示已合并，或有其他可核实的合并证据，才视为合并完成；PR 被关闭不等于已合并。

## 8. 合并后清理并开始下一项工作

确认 PR 已合并、源分支没有未提交或尚未合并的新工作后，再更新本地 `main`：

```sh
git switch main
git pull --ff-only origin main
```

如需清理已合并的本地任务分支，使用 `git branch -d <任务分支名>`。如果 Git 提示分支未完全合并，先核对 PR 的合并方式和剩余差异，不要用 `-D` 绕过检查。远端源分支如未由 GitHub 自动删除，可在确认没有其他工作依赖它后，在 GitHub PR 页面删除，或执行 `git push origin --delete <任务分支名>`。最后可运行 `git fetch --prune origin` 更新远端分支列表。不要删除 `main` 或丢弃未合并工作。

下一项任务再从最新 `main` 创建新的任务分支，不继续复用已合并分支。

## 常见情况

| 情况 | 处理方式 |
| --- | --- |
| 切换分支或拉取更新时提示工作区有改动 | 先用 `git status`、`git diff` 查明改动，保存到合适的任务分支后再操作。 |
| 不小心在 `main` 上改了文件，但尚未提交 | 保留改动，先确认任务分支不存在，再用 `git switch -c <新分支名>` 将当前改动带到任务分支。 |
| 推送被拒绝 | 先检查远端分支是否有其他提交，获取并合并后再推送；不要直接使用 `--force`。 |
| PR 显示了意料之外的文件或 commit | 检查目标/来源分支是否选对，再对照 `git log origin/main..HEAD` 和 `git diff origin/main...HEAD`；修正后重新核对 PR 描述。 |
