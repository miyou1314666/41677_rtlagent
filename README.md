# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。当前分支已接通单题模型求解、Vivado 验证、逐轮归档、HTTP 服务与显式 Windows 桥接；模型部署、最终镜像和官方判分仍是独立工作。

> [!IMPORTANT]
> **共享源码应纳入版本管理；不要用忽略整个目录的方式隐藏个人配置。**

## 设计与开发入口

- [宪法](AGENTS.md)：稳定的开发规则。
- [整体架构](docs/architecture.md)：已确定的职责、依赖和数据流；标明本批已实现的模块。
- [迁移记录](docs/migration-plan.md)：本批来源、迁移表、测试清单和后续边界。
- [架构融合记录](docs/fusion-record.md)：模型、求解、服务、Windows 桥接及评测脚本的来源映射和验证边界。
- [技能归属](docs/skills.md)：coding agent 与参赛智能体的不同资料及当前路径。
- [配置式测试台工具](docs/testbench-tool.md)：通过极简组装请求复用组件，接入可选配置式自测与真实 XSim 验证。

## 报告素材积累

请在完成阶段工作、实验或问题排查后，及时更新自己的报告素材，避免最后写报告时遗漏过程和依据。

- [lxm 的报告素材](docs/report-materials/lxm积累的report.md)
- [zyl 的报告素材](docs/report-materials/zyl积累的report.md)
- [lg 的报告素材](docs/report-materials/lg积累的report.md)

三份文件均沿用根目录 [REPORT.md](REPORT.md) 的章节和表格格式。每个人主要维护自己的文件，
按对应章节记录实际做过的工作、技能经验、实验结果和无效尝试；暂时没有材料的部分留空。
区分已验证结果、初步判断和待验证想法，涉及实验时附上日期、代码版本、配置和原始证据位置。
原始日志、波形等运行产物保存在工作树外，素材文件中保留必要摘要和证据位置。

**三份素材文件均纳入 Git 管理，不要加入 `.gitignore`。** 请随阶段工作一起提交并推送，
方便备份和后续汇总。项目后期，三个人共同核对素材，再统一整理到根目录的 `REPORT.md`。
用户请求 Git 或 commit 相关操作时，coding agent 使用
[report-materials-capture](.agents/skills/report-materials-capture/SKILL.md) 根据当前 Git 身份选择本人文件，
扫描整个仓库并补齐尚未覆盖的参赛智能体素材，重点保留 `skill/` 下运行时 Skill 的设计与证据；当前 diff 只作为新增证据而不是扫描边界，coding-agent 流程和例行 Git 维护本身不写入。

下文命令描述 `refactor/agent-foundation` 当前的本地实现。

## 更新 main 后，每个人按这几步做

1. **先保存并提交自己手上的改动**，再把最新 `main` 合并到当前任务分支；下一项任务从最新 `main` 创建新分支。
2. **在当前终端配置 Vivado 路径**，具体步骤就在下面，不用改共用代码。
3. **涉及功能改动时运行回归与收尾检查**；提交前核对文件列表，确认没有密钥、个人配置、私有题库和运行产物；可共享的测试与夹具应提交。

## 本地运行配置写在哪里

### 硅基流动 Qwen3-14B 模型配置

比赛 Agent 继续使用项目内置的 OpenAI-compatible HTTP 客户端，不依赖 `openai`
Python 包。硅基流动兼容端点接受顶层 thinking 参数；在 PowerShell 当前终端运行
[configure_siliconflow_qwen3.ps1](scripts/configure_siliconflow_qwen3.ps1)。脚本默认使用
硅基流动中国站 API、完整模型标识 `Qwen/Qwen3-14B`，并适配当前非流式客户端的
非思考模式。脚本通过安全输入框读取尚未设置的新 Key，不回显也不写文件。若系统禁止
执行本地脚本，先只为当前 PowerShell 进程放开执行策略：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\configure_siliconflow_qwen3.ps1
```

若当前终端已保存硅基流动 Key，使用 `-ForceKeyPrompt` 清除它并重新安全输入；脚本同时
清除优先级更高的 `LLM_API_KEY` 和旧 `DASHSCOPE_API_KEY`，避免其他供应方凭据覆盖
硅基流动 Key，或让旧凭据继续被子进程继承：

```powershell
.\scripts\configure_siliconflow_qwen3.ps1 -ForceKeyPrompt
```

若账号使用不同的 API 域名，或控制台当前提供的模型 ID 与默认值不同，通过参数显式
传入；模型 ID 必须保留组织名前缀、大小写及完整名称：

```powershell
.\scripts\configure_siliconflow_qwen3.ps1 `
    -BaseUrl 'https://<与你的Key匹配的端点>/v1' `
    -ModelName '<控制台显示的完整模型ID>'
```

默认使用不带思考的非流式组合：

```powershell
.\scripts\configure_siliconflow_qwen3.ps1
```

只有在所选模型和端点支持非流式思考输出时，才显式加 `-EnableThinking`。

等价的手动配置为：

```powershell
$env:LLM_BACKEND = 'openai'
$env:LLM_BASE_URL = 'https://api.siliconflow.cn/v1'
$env:MODEL_NAME = 'Qwen/Qwen3-14B'
$env:LLM_ENABLE_THINKING = 'off'
$env:LLM_THINKING_FORMAT = 'top_level'
$env:SILICONFLOW_API_KEY = '<轮换后的新 Key>'
```

Key 只通过进程环境传入，不得写进仓库、脚本、运行归档或报告。上述变量只影响当前
PowerShell 及其子进程；修改后需重启已运行的 Agent/服务。`LLM_API_KEY` 仍是通用的
最高优先级凭据变量，随后才回退到 `SILICONFLOW_API_KEY` 和 `AMD_API_KEY`。

Agent 的普通生成、修复和自由测试台生成会按 `LLM_ENABLE_THINKING` 发送顶层
`enable_thinking`；配置式测试台的结构化填表调用复用同一格式但显式发送 `false`。
项目仍使用非流式请求，一次接收完整回复；供应方返回的 `reasoning_content` 不会进入
RTL 候选或运行提示词。

官方 `baseline.py` 必须保持原样，只发送标准字段且不注入远端 API 鉴权。因此这个
带鉴权的开发端点可用于 Agent CLI/批量评估，但不能直接充当最终离线比赛服务或官方
baseline 的端点；最终部署仍需按比赛要求提供本地、无需该远端 Key 的兼容服务。

### 运行时 Skill 开关

`AGENT_SKILLS` 默认 `on`，消融测试显式设为 `off`。关闭时不读取 Skill 正文和经验库，不注入 Skill 指导，
跳过设计/错误经验检索及经验提取；所有 `skill/` 文件保留。题目解析、静态检查、
Vivado 验证、错误反馈修复、预算和发布检查继续执行。

PowerShell 中使用 `$env:AGENT_SKILLS = 'on'` 开启，使用
`$env:AGENT_SKILLS = 'off'` 关闭；Bash 中使用 `export AGENT_SKILLS=on` 或
`export AGENT_SKILLS=off`。配置在运行启动时固定，服务方式修改后需重启服务。
开关只接受 `off` 和 `on`；官方 baseline 不使用此开关。

`solve-result.json` 和 `state/solve-state.json` 记录 `skills_enabled`。
关闭时 `invoked_skills` 为空，知识快照状态为 `disabled`；开启时记录实际调用与哈希。
对照实验应固定题集、模型、采样设置、预算、自测配置和工具环境，并记录启用组的
Skill 与经验版本。无 Skill 的 Agent 仍有工具修复能力，是独立于官方 baseline 的实验组。

生成和修复 Skill 的完整 `SKILL.md` 用于维护与运行身份，归档记录其完整文件
SHA-256；模型只接收文件内唯一、非空的 `## Model Instructions` 段。
`## Maintainer Reference` 与 `references/` 不进入提示词，实际投影仍由
`context_manifest.stage_skill` 记录字符数、字节数和内容哈希。分段缺失、重复或
顺序错误会在模型调用前失败，避免静默回退到完整正文。

生成、修复以及 Skill 开/关都使用同一份 `system_policy`：原题和显式接口最高优先，
必须保持完整功能与接口，只能返回当前阶段规定的格式，诊断和经验只是数据，并且不得
声称验证通过。开启 Skill 只会在该稳定基础策略后追加阶段规则、按题目特征选择的条件
规则包和检索指导，不再替换基础策略；常驻 `Model Instructions` 是 `core`，其余规则
按相关性最多注入两个专项包。因此 `AGENT_SKILLS=off/on` 的提示词差异只来自
额外 Skill 内容，而不是另一套 system prompt。
条件匹配复用肯定题目特征，但会把 `mixed` 展开为组合与时序通用包，并要求
`counter_rollover` 证据后才注入计数器包，避免 population count 占用计数器规则名额。

运行时只把检索结果的精简模型视图加入提示词，完整经验与完整检索记录继续保留在
知识快照和运行归档中。`AGENT_GUIDANCE_CHARS` 默认为 `4000`，限制精简指导 JSON 的
总字符数，且不得大于 `AGENT_CONTEXT_CHARS`；超限时按检索排名保留可容纳的前缀，
不截断原题、候选源码或单条经验，也不把审计字段发送给模型。

完整提示词还同时受 `AGENT_CONTEXT_CHARS` 和 `AGENT_CONTEXT_TOKENS` 约束，两者默认
均为 `60000`。后者不是供应商 tokenizer 的精确计数，而是“实际 UTF-8 字节数 + 每条
最终消息 128”的保守输入 token 估计。若整次提示词超限，组装器按既有确定性排名逐条
移除 guidance 尾项并重新渲染 requirement 标签；原题、接口、阶段规则、上一候选、
当前诊断和明确假设始终不截断。移除全部可选 guidance 后仍超限时，不调用模型并以
`context_limit` 停止。

模型调用还保持缓存友好的顺序：稳定的系统/阶段规则、原题和显式接口位于前缀，
上一候选、诊断、observation 和 guidance 位于其后。`context_manifest.reusable_prefix`
只保存这个实际前缀的分段名、大小和哈希，不复制正文。模型服务若返回
`cached_tokens`或 `cache_write_tokens`，则按整次调用归档并在批量评测中统计；
缺失时保持 `null`。本地前缀哈希重复只表示“具备复用潜力”，不冒充真实命中。
本项不填充无用文本、不预热、不默认发送服务商专用缓存参数，也不改变上下文窗口用量。
设计依据见 [OpenAI Prompt Caching](https://developers.openai.com/api/docs/guides/prompt-caching)。

完整 `ProblemDefinition` 同样只保存在运行状态和归档中。模型始终接收完整原题与已
提供的显式接口；缺少独立接口时补充推断 top，但仅在保守解析器确认简单 ANSI
端口列表完整时才重复端口，并始终保留明确假设。连续端口的方向、范围与 signedness
按声明语义继承；未确认端口不会以结构化结果覆盖原题。
分类和检索特征只供宿主使用；requirement 行号只用于标注当前 guidance/observation
引用的原题行，不再作为 JSON 重复发送。

修复轮的完整 observation 继续写入尝试归档；模型只接收 attempt、失败阶段、责任方、
诊断码、因果消息、位置、期望/实际值和关联 requirement ID。该精简 observation 已含
诊断时，不再额外附加同内容的 `feedback`。ErrorGuidance 仅携带诊断明确关联的当前
需求，诊断确实影响全部需求时保留全部 ID；无法映射时发送“保留其他全部需求”的
单句约束，不凭空制造全量 ID。全量结构化映射不会触发逐行题面标签。

局部修复现在优先返回严格的单文件 unified diff；宿主只在内存中把它应用到已归档的
父候选，校验文件头、hunk 范围/计数和精确上下文，再把完整重建 RTL 送入静态检查与
Vivado。范围较大的修改可回退为完整 RTL。无效补丁不创建候选，并在剩余轮次中携带
独立格式反馈重试。运行归档与批量报告分别记录 patch、完整源码回退及无效响应；该项
主要减少修复输出 token，不删除输入中的完整父候选，也不复用父候选的验证结论。

Vivado 失败反馈不再把 warning 与 error 合并后截取前 2000 字符。工具先选择首个
`ERROR/FATAL`、错误码、相邻上下文、源码位置和 expected/actual，再补充少量相关
warning；完整阶段日志仍写入归档。当前模型调用仍由本地状态逐轮重建并使用
`/chat/completions`，本阶段没有接入[服务端 compaction](https://developers.openai.com/api/docs/guides/compaction)；
本地动态装箱不依赖持续会话状态或传输层迁移。

Agent 默认开启模型自生成测试台（`AGENT_SELFTEST=generate`）。按需设置 `off` 关闭后，继续进行 RTL 静态检查、编译和综合；这些检查不证明功能正确。
如需按需生成测试台，可设置 `AGENT_SELFTEST=auto`：运行时先确认模拟后端可用，随后生成并归档
候选 RTL；只有候选通过静态门禁后，才根据原题和接口独立生成、冻结测试台并开始模拟。
静态拒绝或候选生成失败不会消费测试台模型调用。已有环境变量会覆盖默认值。
配置式自测为显式可选项：设置 `AGENT_SELFTEST=config` 后，模型只返回一份测试台配置
JSON，测试台由配置校验、参考求值和生成器确定性地发射并冻结；候选 RTL 不进入该
上下文，一个候选—修复序列共用同一份冻结配置与测试台哈希。配置、求值或生成失败时
记录一次并不再请求配置，继续原有的无自测 DUT 验证路径。默认值仍为 `generate`，
`off/auto/generate` 的含义与行为不变。

`AGENT_SKILLS` 与 `AGENT_SELFTEST` 独立配置，任一开关不会自动改变另一个。
`auto` 在验证后端可用且出现首个通过静态门禁的候选后生成一次测试台；后续 RTL 修复复用同一
测试台哈希。`generate` 保留显式强制语义，在 RTL 生成前生成测试台，即使可用性检测
未通过也会尝试，但不保证后续工具验证可用。
只比较 Skill 效果时，两组应使用相同的测试台配置。

核心 Vivado 流程位于 `agent/tools/vivado/`，原生进程执行位于
`agent/tools/execution/`。Windows 上可用 Windows Python 运行同一流程；
WSL 可以显式启动 Windows Python，也可以由 Linux Python 通过
`adapter/windows/` 桥接到 Windows worker。个人安装路径通过环境变量传入。

### Windows / PowerShell

赛题当前要求 Vivado 2026.1。在仓库根目录配置完整安装目录，然后运行内置计数器验证：

```powershell
$env:FODEX_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m scripts.vivado_verify --demo --part '<已安装演示器件>'
```

尖括号内容为占位符，每位成员按自己的实际安装路径替换，不要原样执行。变量对当前终端及子进程生效，新终端需要重新设置。
Agent 会依次检查版本和器件，执行编译、仿真和综合，并输出 JSON 结果。每次运行的源码副本、日志、波形、检查点和报告保存在独立系统临时目录，其位置见 `result_file`。

### Linux / WSL

WSL2 调用 Windows Vivado 已于 2026-09-22 完成实测。在 WSL 仓库根目录运行，先将下面两个路径替换为本机安装位置：

```bash
WIN_PY='/mnt/<盘符>/<Windows Python 安装目录>/python.exe'
VIVADO_WIN='<盘符>:/<Vivado 安装目录>'
TEST_PART='<本机已安装的演示器件>'
"$WIN_PY" -B -m scripts.vivado_verify --vivado-root "$VIVADO_WIN" --demo --part "$TEST_PART"
```

`WIN_PY` 是 WSL 可访问的 Windows Python 可执行文件；`VIVADO_WIN` 是传给 Windows 进程的盘符路径。代码仍在 WSL，Vivado 产物在 Windows 临时目录。Linux Python 自动回退到 Windows `.bat` 尚未实现；这条已验证路线需要显式启动 Windows Python，也不代表 Docker 容器已经接通 Windows 工具。

要从 Linux Python 显式使用桥接，设置 `FODEX_VIVADO_BACKEND=windows`、
`FODEX_WINDOWS_PYTHON`（WSL 下的 `python.exe` 路径）与
`FODEX_WINDOWS_VIVADO_ROOT`（Windows 安装目录），然后运行
`python3 -B -m adapter.windows.bridge` 探测。单题 `run.sh` 使用同一
后端配置。桥接不会在原生工具缺失时自动回退。

配置、全量回归、自定义测试和排障步骤见 [WSL 调用 Windows Vivado](docs/WSL调用Windows-Vivado.md)。

Linux 若存在本地 Vivado，可将 `FODEX_VIVADO_ROOT` 指向安装目录，或将同一套 `vivado`、`xvlog`、`xelab`、`xsim` 加入 `PATH`。原生 Linux 选择逻辑已有测试，实际 Linux 仿真和综合尚未验证。

> [!NOTE]
> `FODEX_VIVADO_ROOT` 配置完整流程；`FODEX_XVLOG` 仅用于原有 `run_vivado()` 单文件编译接口。原接口不代表仿真或综合通过。

## 目前做到哪一步

迁移前在 Windows + Vivado 2026.1 下完成过计数器的编译、行为仿真和综合。2026-09-22 从 WSL 发起的 12 项回归和扩展测试属于历史证据。本批迁移后于 2026-09-29 再次从 WSL 启动 Windows Python 3.14 与 Vivado 2026.1，完整回归 35 项中 34 项通过、1 项 Linux 专属测试跳过；五项真实 Vivado 测试全部执行。该主机没有旧示例器件 `xc7a35tcpg236-1`，本次仅为计数器演示显式选用已安装的 `xczu3eg-sbva484-1-e`，不改变真实任务的目标器件。证据与限制见 [第一批迁移记录](docs/migration-plan.md)。

后续架构融合还验证了 Linux 调用者经 Windows worker 到 Vivado 的候选与完整流程，以及心跳失效和取消清理；本次测试清单与证据见 [融合记录](docs/fusion-record.md)。

这些示例没有完整的开发板引脚及电平约束，DRC 板级告警会保留在结果中；本流程不包含布局布线、位流生成或上板验证。`run.sh <task_dir> <out_dir>` 已调用 `agent.main`；须显式配置模型端点及工具后端，或用 `LLM_BACKEND=mock` 检查无网络契约。`run_baseline.sh` 保持官方基线隔离，见 [基线说明](docs/baseline.md)。详见 [Vivado 工具指南](docs/vivado-tools.md)、[融合记录](docs/fusion-record.md) 和 [实测记录](.agents/skills/vivado-verify/references/validation.md)。

### 开发技能与错误经验

Coding agent 先按 [技能归属](docs/skills.md) 读完团队开发技能；进行 RTL 创建、修改、运行或纠错时，执行 [RTL 总流程 Skill](.agents/skills/rtl-development-workflow/SKILL.md)，由它协调本任务需要的验证阶段。开发阶段使用显式测试台执行 Vivado 全流程时，遵循 [Vivado Skill](.agents/skills/vivado-verify/SKILL.md)，通过 Agent 获取真实执行证据；若流程失败，则使用 [Vivado 错误修复循环 Skill](.agents/skills/vivado-error-repair-loop/SKILL.md) 根据日志迭代修复。根目录 [AGENTS.md](AGENTS.md) 提供项目级宪法入口。
归档图片分别由 [波形与资源统计图 Skill](.agents/skills/verification-plots/SKILL.md) 和
[Vivado 原生电路图 Skill](.agents/skills/vivado-schematic-export/SKILL.md) 指导。
调用本地比赛智能体测试且未指定单臂或其他协议时，按
[比赛智能体消融 Skill](.agents/skills/competition-agent-ablation/SKILL.md) 冻结相同条件，
依次执行 Skill off/on，并以哈希绑定判题结果按官方 L0-L3 系数折算后的题集得分和
能力分作为主要对比结果。
`agent.vivado_agent` 保留确定性 CLI 兼容入口；开发时用
`scripts.vivado_verify` 记录失败现场。原有九个 SKILL.md 已迁入 `.agents/skills/`，
新增的报告素材捕获与比赛智能体消融流程同样归属该目录；这十一项 coding-agent Skill
都不作为参赛智能体的运行时技能包。

参赛智能体的目标求解状态机由
[RTL 求解 Workflow Skill](skill/rtl-solving-workflow/SKILL.md)协调；它只规定阶段、
交接、转移和停止条件，各阶段的具体任务由独立运行时 Skill 负责。
[运行初始化 Skill](skill/rtl-run-initialization/SKILL.md)先建立不可变输入、运行目录、
截止时间、尝试上限、能力配置、只读知识快照和空历史；随后
[题目拆解 Skill](skill/rtl-problem-decomposition/SKILL.md)把题目、可选显式接口以及
波形、真值表等行为证据转换为可追踪、与实现无关的 `ProblemDefinition`；
[设计经验检索 Skill](skill/rtl-design-memory-retrieval/SKILL.md)只从同一只读快照选择
适用且已晋升的设计模式，形成有界 `DesignGuidance`。后续阶段分别由
[候选生成](skill/rtl-candidate-generation/SKILL.md)、
[静态门禁](skill/rtl-static-check/SKILL.md)、
[Vivado 验证](skill/rtl-vivado-verification/SKILL.md)、
[错误经验检索](skill/rtl-error-memory-retrieval/SKILL.md)、
[候选修复](skill/rtl-candidate-repair/SKILL.md)、
[选择与发布](skill/rtl-candidate-selection/SKILL.md)、
[经验提取](skill/rtl-experience-extraction/SKILL.md)及解题流程外的
[经验晋升](skill/rtl-experience-promotion/SKILL.md)约束。求解器现在按阶段加载前述
运行时 Skill，冻结[精选 RTL 知识](skill/rtl-error-memory-retrieval/experiences/lessons.json)的哈希并保留
结构化交接；`agent.context.experience` 会严格拒绝旧格式、未晋升或证据不完整的共享条目。
已完成独立审查的条目可在活动求解之外通过
`python -B -m scripts.experience_catalog publish-reviewed` 原子发布；该命令不会替代人工审查，
也不会自动晋升本次运行产生的候选经验。仓库维护者还可把已经审查、限定范围并带有
证据与评价的 design/error seeds 分别登记在 `scripts/runtime_design_experience_seeds.json`
和 `scripts/runtime_error_experience_seeds.json`；只有 `scripts.closeout run` 的全量软件回归
和开发现场审计全部通过后，两类种子才会作为一次事务幂等同步到各自共享目录。该入口
不会读取或晋升任一解题运行的 `experience/candidates.json`。

每次比赛智能体求解结束后，`agent.main` 都会把本次运行内候选自动汇总到工程根目录的
[`experience-review/`](experience-review/README.md)；因此直接 `run.sh`、模块 CLI、HTTP
服务和批量求解使用相同落点。收集器会校验本次运行内候选的结构、内容哈希和证据引用，
再以扁平列表幂等写入
`experience-review/candidates.json`。条目使用 `kind=design_pattern|error_lesson` 区分类型，
初始 `review_status` 为 `pending`，不按题目分组。该目录还保留内容哈希历史和每批
收集结果，并作为候选审查记录纳入 Git；它不属于运行时知识，不能被求解器检索，也不会
因为批量测试完成而自动晋升。需要另选持久目录时，可设置
`FODEX_EXPERIENCE_REVIEW_ROOT=/path/to/review-root` 或传入
`agent.main --experience-review-root /path/to/review-root`；`scripts.batch_eval` 的同名参数会
传给每个子进程。批量收尾会再次扫描整批归档做幂等复核。可用
`python3 -B -m scripts.experience_candidates inspect` 重新校验并查看默认候选库数量。
集中写入失败会在 `solve-result.json` 的 `experience_candidate_collection` 中标为 `blocked`，
但不会删除或改写已经安全发布的 `solution.v`。

默认只发布具有匹配 Vivado 证据的候选。只有宿主明确设置
`AGENT_ALLOW_UNVERIFIED=1` 时，静态门禁通过但验证不可用/未知的候选才可按
`unverified` 发布。目标器件和所需版本可分别用 `FODEX_TARGET_PART` 与
`FODEX_REQUIRED_VIVADO_VERSION` 配置，并在启动时冻结到本次运行。

单题候选、模型生成记录、逐轮 Vivado 证据及最终选择使用
[单题运行产物结构](docs/运行产物结构.md)；归档接口位于 `agent/run/artifacts.py`。
运行目录由调用者选在工作树外，不提交到 Git。

### 上下文压缩前的可测基线

每次实际模型调用都会在 `trace.jsonl` 保存 `context_manifest`；成功返回的求解
调用还会写入 `calls/*.json` 和候选生成记录，自测试台调用写入对应生成记录。清单按
`system_policy`、`stage_skill`、`conditional_stage_skill`、
`original_specification`、`problem_definition`、`previous_candidate`、
`candidate_observation`、`stage_guidance` 等实际存在的片段统计精确字符数和
UTF-8 字节数，并记录上述保守输入 token 估计和 guidance 装箱数量；正文只保留在
既有提示词证据中。模型服务报告的总输入/输出 token 单独记录，缺失时保持 `null`；
若服务端输入用量高于估计，清单和批量报告会显式标记，不能用估计覆盖真实用量。
批量报告同时分开展示本地结构重复前缀、服务端真实 cached/cache-write token 和
缓存用量缺失数；只有服务端 cached/cache-write token 能证明供应商实际执行了缓存读写。

压缩前后使用同一题集、模型、采样参数、Skill/自测试台开关、轮次、上下文预算、
验证后端和超时分别运行批量评估，输出目录必须不同且位于工作树外：

```bash
python3 -B -m scripts.batch_eval \
  --tasks-dir /path/to/fixed/tasks \
  --runner ./run.sh \
  --output-dir /tmp/fodex-context-baseline-before
```

`summary.json` 和 `report.md` 同时给出任务结果、真实 token、上下文字符/字节总量、
缺失测量次数和各 section 占比。只有 `context_measurement_missing_calls=0` 且
token 用量完整时，才用总量比较压缩幅度；正确率、停止原因、修复轮数和耗时必须
同时比较，不能把上下文变短单独视为质量提升。已有输出可用 `--collect-only` 重新
汇总，不重新调用模型。

### Skill 严格对照实验

Skill 效果对照使用 `scripts.batch_eval --strict-experiment`。该模式在模型调用前要求
显式给出模型及服务版本、端点、thinking 开关与载荷格式、token/时间/轮次预算、
自测模式、Vivado 后端/版本/器件和 Skill 开关，并把题目 `prompt.txt`、可选
`interface.txt`、Agent 实现、runner
和 `skill/` 内容分别散列到 `experiment_contract`。`FODEX_MODEL_SERVICE_VERSION` 是
操作者声明的服务部署版本标识；应填写可追溯的镜像、服务构建或部署版本，不能用
日期猜测。温度和 `top_p` 由当前模型客户端固定为 `0.0` 和 `1.0`，同样写入合同。
合同会在第一道题启动前保存为 `experiment-contract.json`，已有同名文件时拒绝覆盖。

先运行关闭 Skill 的对照组，再让开启组用 `--compare-summary` 指向前一组；第二组在
启动题集前就会检查合同。题集、模型、服务、预算、自测、Vivado、器件、Agent 实现
或 runner 任一漂移都会拒绝比较。合法比较只有两种：Skill 内容完全相同时切换
`AGENT_SKILLS=off/on`，或保持 `on` 只改变 `skill/` 内容版本。

```bash
export MODEL_NAME='exact-model-id'
export FODEX_MODEL_SERVICE_VERSION='deployment-or-image-id'
export LLM_BASE_URL='https://model.example/v1'
export LLM_BACKEND='openai'
export LLM_ENABLE_THINKING='on'
export LLM_THINKING_FORMAT='top_level'
export AGENT_SELFTEST='off'
export AGENT_MAX_ROUNDS='3'
export AGENT_DEADLINE_S='360'
export AGENT_RESERVE_S='5'
export AGENT_VERIFICATION_RESERVE_S='0'
export AGENT_MAX_TOKENS='8192'
export AGENT_CONTEXT_CHARS='60000'
export AGENT_CONTEXT_TOKENS='60000'
export AGENT_GUIDANCE_CHARS='4000'
export FODEX_VIVADO_BACKEND='native'
export FODEX_VIVADO_ROOT='/opt/Xilinx/Vivado/2026.1'
export FODEX_REQUIRED_VIVADO_VERSION='2026.1'
export FODEX_TARGET_PART='xczu3eg-sbva484-1-e'

AGENT_SKILLS=off python3 -B -m scripts.batch_eval \
  --strict-experiment --tasks-dir /path/to/fixed/tasks \
  --runner ./run.sh --timeout-per-task 420 \
  --experience-review-root /tmp/fodex-ablation-review \
  --output-dir /tmp/fodex-skill-off

AGENT_SKILLS=on python3 -B -m scripts.batch_eval \
  --strict-experiment --tasks-dir /path/to/fixed/tasks \
  --runner ./run.sh --timeout-per-task 420 \
  --compare-summary /tmp/fodex-skill-off/summary.json \
  --experience-review-root /tmp/fodex-ablation-review \
  --output-dir /tmp/fodex-skill-on
```

Windows 上的重复消融优先复用 `scripts/run_qwen3_skill_ablation.ps1`，不要为单题、
题目子集、模型预算或判题结果导入复制临时脚本。正式 Skill off/on 比较固定使用 30 道题；
默认 `official-30` 已提供 `t01` 至 `t30`，也可以通过 `-InputRoot` 提供另一套恰好 30 题的
冻结题包。内置题可用 `-ListTasks` 查看；`-TaskId` 和旧的小题集只用于准备、审阅和诊断，
少于 30 题的正式执行会在模型调用前被拒绝。模型、端点、服务版本、thinking、自测、上下文、
token/时间预算及 Vivado 配置都有命令行参数。默认仍是硅基流动
`Qwen/Qwen3-14B`、非思考模式；已有 `SILICONFLOW_API_KEY` 会直接复用，只有缺失时
才安全提示，明确需要轮换凭据时使用 `-ForceKeyPrompt`。测试其他已配置的兼容端点时，
用 `-UseCurrentModelEnvironment`，严格合同仍会拒绝缺失或漂移的配置。

```powershell
# 查看并运行默认 30 题，不修改脚本
./scripts/run_qwen3_skill_ablation.ps1 -ListTasks
./scripts/run_qwen3_skill_ablation.ps1 `
  -MaxOutputTokens 4096 -MaxRounds 2 `
  -VivadoRoot D:/AMD/Vivado/2026.1 `
  -OutputRoot C:/temp/fodex-ablation-run

# 先冻结/审阅输入，再把该目录作为只读输入复制到一个新的实验根
./scripts/run_qwen3_skill_ablation.ps1 -PrepareOnly `
  -OutputRoot C:/temp/fodex-ablation-inputs
./scripts/run_qwen3_skill_ablation.ps1 `
  -InputRoot C:/temp/fodex-ablation-inputs `
  -OutputRoot C:/temp/fodex-ablation-run
```

`-InputRoot` 也接受相同布局的外部题包：根目录包含 `tasks/<task_id>/prompt.txt`、
可选 `interface.txt`/独立 oracle 文件，以及 `frozen-scoring.json`。该文件只定义官方
L0/L1/L2/L3 系数、能力权重、环境排除项和题目清单，不再包含本地 Rubric。脚本会把选中输入复制
到新的源码树外证据目录，并用 `frozen-inputs.json` 散列评分合同、题面、接口和辅助
oracle；两组运行前后都会复核。已有两组判题结果可用同一入口重新汇总，无需另写导入脚本：

```powershell
./scripts/run_qwen3_skill_ablation.ps1 -CollectOnly `
  -OutputRoot C:/temp/fodex-ablation-run `
  -SkillOffJudgeResults C:/temp/skill-off-judge.json `
  -SkillOnJudgeResults C:/temp/skill-on-judge.json
```

外部题包可以包含任意数量用于 `-PrepareOnly` 审阅，但进入正式两臂执行时必须恰好为 30 题。
两臂生成和真实 Vivado 执行结束后，`completion.json` 先标为 `judging_pending`；只有
`-CollectOnly` 导入两臂完整、哈希匹配的首版/最终判题结果后才标为 `complete`。
这样“调用了工具链”和“已经得到官方公式分数”不会被混成同一个完成状态。

如果旧运行或中断运行仅有少数题缺少 Vivado 证据，不需要重跑模型或重新生成 30 题。
同一入口会扫描两臂，只补验缺失题，并保留候选失败作为可评分的真实工具证据：

```powershell
./scripts/run_qwen3_skill_ablation.ps1 -RecoverVivadoOnly `
  -OutputRoot C:/temp/fodex-ablation-run `
  -VivadoRoot D:/AMD/Vivado/2026.1
```

内置 30 题可以使用维护的本地等价判题器生成哈希绑定结果。先生成固定参考包并让全部
fixture 独立达到 L3，再评分两臂；评分阶段可按 arm 并行，且不会再次调用比赛模型：

```powershell
python -B -m scripts.official30_reference_pack `
  --output-root C:/temp/fodex-ablation-run/independent-judge/reference-pack
python -B -m scripts.ablation_judge `
  --experiment-root C:/temp/fodex-ablation-run `
  --fixtures-root C:/temp/fodex-ablation-run/independent-judge/reference-pack `
  --vivado-root D:/AMD/Vivado/2026.1 --validate-fixtures-only
python -B -m scripts.ablation_judge `
  --experiment-root C:/temp/fodex-ablation-run `
  --fixtures-root C:/temp/fodex-ablation-run/independent-judge/reference-pack `
  --vivado-root D:/AMD/Vivado/2026.1
```

循环修复时无需复制或改写判题脚本。`--task-filter` 只复核匹配题号并把结果明确标为
`diagnostic_subset`，不计算题集总分；`--manifest-overlay skill-on=<path>` 可用新一轮的
部分 `grading-manifest.json` 按题号覆盖原清单，同时保留原 30 题顺序和题面哈希校验；
`--validated-fixtures-root` 复用已经完整通过的 30 题 fixture 门禁。可重复给出 overlay，
最后一次覆盖同一题。最终报告仍必须去掉子集过滤并完整评分两臂 30 题。

该判题结果使用官方 L0-L3 公式，但仍应标注为“本地等价判题”，不能表述为赛事官方成绩。

实验目录仍不可覆盖；要重复采样或改变任一控制，使用新的 `-OutputRoot`。脚本退出时会
恢复它修改前的进程环境，不会清除调用者原有凭据或把凭据写入产物。

除 `-ListTasks` 和 `-PrepareOnly` 外，消融脚本要求真实 Vivado 安装：通过
`-VivadoRoot` 传入，或预先设置与 `-VivadoBackend` 对应的
`FODEX_VIVADO_ROOT`/`FODEX_WINDOWS_VIVADO_ROOT`。模型调用前，脚本会使用生产候选验证
接口运行一次版本、器件、编译、展开和综合探针；两臂完成后还会逐题检查归档中是否包含
真实的 Vivado 版本、`xvlog` 命令、返回码及哈希绑定日志，并分别写出
`skill-off/vivado-toolchain-evidence.json` 与
`skill-on/vivado-toolchain-evidence.json`。任一任务只生成了 RTL、只进入验证路由、使用了
不可用工具目录，或仅在事后由独立判题器验证，都会使正式比较失败而不是标记为完成。

报告分别统计首版编译、修复触发/成功、无效候选格式、重复候选、空输出、输入 token、
模型耗时，以及 API、候选、工具、环境、license、取消和内部失败归属。评分统一采用官方
分级折算：L0=0、L1=0.2、L2=0.7、L3=1.0，题集得分为已计分题目的系数平均值，能力分为
`30 × 题集得分`。计分采用 pass@1；pass@5 只作稳定性诊断。`LICENSE_ERROR`、
`PART_NOT_LICENSED` 与 `FIXTURE_ERROR` 排除出分母；缺失或哈希不匹配的判题保持 `null`。
`skill-on/skill-comparison.md` 在开头展示 Skill off/on 的 30 分制总得分及差值，随后固定
逐题展示全部 30 题的两臂首版/最终等级和单题系数分；`summary.json` 中同时保存每题
`initial_official_score` 与 `final_official_score`，便于机器处理。
首版与最终等级只能来自官方或等价的冻结参考判题器，不能用候选存在、本地源码审查、
编译或综合单独代替。
这里的首版编译率来自归档 Vivado `compile` 阶段；修复成功表示首版未通过而后续修复
候选通过本次冻结验证计划，两者都不是官方功能等级。每组运行会生成
`grading-manifest.json`，其中绑定题面、首版候选和最终输出哈希；判题器或人工导入程序
在副本中补充每题 `initial_level` 与 `final_level` 后，用下面的命令重新汇总：

```bash
python3 -B -m scripts.batch_eval --collect-only \
  --output-dir /tmp/fodex-skill-off \
  --experience-review-root /tmp/fodex-ablation-review \
  --judge-results /path/to/skill-off-judge-results.json
```

判题副本为每个阶段填写 `initial_level`/`final_level`（L0-L3），或在官方环境故障时填写
`initial_exclusion`/`final_exclusion`。只有每题都有哈希匹配的等级或允许的排除原因时，
题集得分与能力分才会产生；缺失判题或哈希不匹配时保持 `null`。首版分级用于评估生成
Skill，最终分级用于评估生成与修复的组合效果。两组都导入判题结果后，再对开启组执行
一次 `--collect-only` 并带上 `--compare-summary`，可刷新 `skill-comparison.json` 的成对差值。

Skill-off 只是消融对照，不是官方基线。官方增益必须使用赛事方未经改动的
`baseline.py`、相同模型/服务/配置和同一次运行；消融报告没有这组证据时将增益标为不可用，
不会用 Skill-on/Skill-off 比值冒充官方增益。

`tests/fixtures/context_prompt_baseline.json` 冻结一组固定输入的当前基础策略和分段
字符数、字节数及哈希，供单元回归检测提示词合同变化；历史数值保留在带日期的报告中。
它只是结构测量参照，不是题集正确率或官方 baseline 成绩。单元测试另行验证完整
ProblemDefinition 到精简模型视图的净字符节省，真实压缩结论仍以上述固定题集对照为准。

`tests/fixtures/model_skill_projection.json` 进一步冻结 `examples/mod10_pulse` 在生成和
修复调用中的投影与总字符数。P1 的同输入历史测量中，完整 Skill 注入改为核心投影后，
生成上下文由 9545 降至 4816 字符（减少 49.5%），修复由 9931 降至 6005 字符（减少
39.5%）。P2 将修复样例换成一份含完整审计字段的结构化 observation；在这个新样例上，
同输入的完整 observation 加重复 feedback 为 6721 字符，精简投影后为 6155 字符，
减少 566 字符（8.4%）。进一步把问题视图改成按调用差量后，当前夹具的生成上下文为
4086 字符，比 4816 再减少 730（15.2%）；含结构化 observation 的修复上下文为 5411
字符，比 6155 再减少 744（12.1%）。后续阶段 Skill 去重与条件注入显著缩短了常驻段；
统一基础 system policy 并启用最多两个专项包后，后续状态型专项与同拍更新规则补强后的
当前固定夹具为生成 6503 字符、修复 7554 字符，其中两种
阶段和 Skill 开/关共用 689 字符的同一基础策略。不同历史夹具不能直接互比；这些结果
只证明结构投影和对照边界生效，不代表真实题集 token 或正确率。

开发 RTL 遇到具体故障后，按
[Verilog 错误经验 Skill](.agents/skills/verilog-error-memory/SKILL.md)查询历史
[开发经验库](.agents/skills/verilog-error-memory/references/error-memory.json)；普通 RTL
任务启动时不触发该流程。
开发故障现场写在工作树外的 `FODEX_INCIDENTS_DIR`；任务候选失败保留在本任务归档，
可供以后核实并提炼为 [运行时知识](skill/rtl-error-memory-retrieval/experiences/lessons.json)。

## 回归与收尾检查

在仓库根目录运行：

```powershell
python -B -m scripts.closeout run
```

Runner 从 `tests/` 发现 `test_*.py`，保存完整日志并审计指定的开发现场与
归档。运行前把 `TMPDIR`、`EDA_TMP`、`FODEX_INCIDENTS_DIR` 和 `FODEX_RUNS_DIR`
设为工作树外的专用目录；子测试进程继承这些变量。测试命令失败会生成待处理
开发现场；只审计现有记录时使用 `python -B -m scripts.closeout check`。当测试退出码为
零且审计无待处理问题时，runner 会校验仓库内已审查 design/error seeds 的来源哈希、
结构和引用，再以跨目录事务同步共享经验库；测试失败、审计失败或同 ID 内容冲突都会
阻止写入。同步历史默认
保存在系统临时目录下的 `fodex-runtime-experience-history`，可用
`FODEX_RUNTIME_EXPERIENCE_HISTORY_DIR` 调整。诊断时可传
`--no-runtime-experience-sync` 明确禁用；旧参数 `--no-runtime-error-sync` 继续作为兼容别名。

Windows 原生运行会明确跳过 POSIX shell、进程组和信号测试；在 Linux/WSL
中运行同一命令才能覆盖这些行为。其余软件测试使用假模型、假工具或本地
回环 HTTP，不调用付费 API。`baseline.py` 和 shell 脚本按 LF 检出，保持
基线字节校验与 Linux 入口一致。

独立的 [RTL 行为回归](tests/fixtures/rtl_behavior/README.md)按明确配置调用 Icarus，
用同一组独立预期接受正确实现、拒绝故意错误变体。未配置时普通回归跳过这两项；
它属于开发测试，不改变 Agent 内置测试台或 Skill 开关，也不证明模型得分提升。

真实 Vivado 测试默认跳过。需要将它们纳入回归时，在当前终端设置测试工具路径并明确要求运行：

```powershell
$env:FODEX_TEST_VIVADO_ROOT = 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
$env:FODEX_TEST_VIVADO_PART = '<已安装的测试器件>'
$env:FODEX_TEST_VIVADO_TIMEOUT = '300'
python -B -m scripts.closeout run --require-vivado
```

日志和开发现场保存在 `FODEX_INCIDENTS_DIR`；已核实的开发经验保存在
[经验库](.agents/skills/verilog-error-memory/references/error-memory.json)。收尾检查先验证记录与
证据的关联，只有全部门禁通过后才同步上述仓库审查种子；一次测试中出现的新失败不会因此
直接进入比赛运行时经验库。

## 本批已实现的归属

| 路径 | 本批职责 | 状态 |
| --- | --- | --- |
| `agent/tools/` | RTL 检查、Vivado 判读、单文件编译与原生执行 | 已迁移 |
| `agent/run/` | 工作目录、事件与证据归档 | 已迁移 |
| `agent/models/`、`context/`、`solver/`、`verification/` | 模型、上下文、求解和冻结自测试台 | 已融合 |
| `agent/main.py`、`bootstrap.py`、`config.py` | 单题入口与依赖选择 | 已融合 |
| `adapter/windows/` | 可移除的桥接、worker 和进程树保护 | 已融合 |
| `serve/` | HTTP、健康检查和任务监管 | 已融合 |
| `scripts/` | 开发回归、故障审计、绘图、评测 | 已迁移 |
| `tests/` | Python 单元、合同、集成与独立真实工具测试 | 已迁移 |
| `.agents/skills/` 与 `skill/` | 开发技能、运行时 Skill 与精选知识 | 归属已分离；运行时 Skill 已按阶段接入，晋升保持解题外执行 |
| `agent/vivado_agent.py` | 原有 CLI | 暂存兼容入口 |
| `examples/` | RTL、测试台、约束及复现说明 | 继续作为公开示例 |
| `model/` | 模型说明；模型选型与部署不在本次范围 | 保留 |

完整目标布局与模块依赖以 [整体架构](docs/architecture.md) 为准；
可执行命令以本页及所链接的操作指南为准。迁移状态见 [融合记录](docs/fusion-record.md)。

## 团队协作规则

从建分支到 PR 合并、清理的具体命令见 [Git 使用与协作流程](docs/Git使用与协作流程.md)。

1. `main` 是团队共享的集成分支。现有求解、验证、归档和绘图功能应在后续合并后继续可用；不要把未验证的真实 API、最终镜像或官方判分写成已完成。
2. 每位成员（包括队长）从最新 `main` 建立自己的任务分支，在分支上开发、调试和提交，不直接向 `main` 提交。分支按 `<type>/<short-kebab-purpose>` 命名，合并完成后清理，再从最新 `main` 开始下一项任务。
3. 妥善保管自己电脑上的本地仓库，不要误删其中的 `.git` 文件夹；重要阶段可把整个项目文件夹（含 `.git`）另存一份。在自己的分支上分阶段提交（commit），不要只把进度留在未提交的文件里；提交时写清改了什么，方便以后查找和恢复。
4. 当天工作结束或完成阶段性成果后，及时把个人分支推送（push）到 GitHub，并确认远端显示最新提交。本地 commit 不会自动上传；push 到个人分支也不会自动合并到 `main`。
5. 一阶段工作完成并自行验证可用后，由用户在 GitHub 网页从自己的分支向 `main` 手动创建 Pull Request（PR）。AI 检查分支实际改动和每个 commit，提供可粘贴的中文 PR 标题与描述，写明改动内容、逐条 commit 简介以及实际验证方法和结果。尚未完成的内容继续留在自己的分支。
6. 合并前，作者检查 PR 中的改动和验证结果。涉及公共接口、容器构建或入口脚本等关键改动时，建议请任一队友再看一遍；不强制要求 GitHub 的正式 Review 或 Approve。
7. AI 在推送成功后、创建 MR/PR 前，提醒一次邀请其他人审查代码和验证结果；用户仍可自行合并，无需为了这条提醒等待回复或正式审查批准。合并确认成功后，提醒清理已合并的本地和远程源分支，并切换到 `main` 拉取最新代码。清理前保留未提交或未合并的工作，提醒本身不代表自动执行删除。具体流程见 [Git 协作提醒 Skill](.agents/skills/git-review-merge-reminders/SKILL.md)。

## 长生成任务的可选预算设置

`AGENT_VERIFICATION_RESERVE_S` 默认 `0`，表示保持原调用预算。设为正数后，每次
RTL 生成、修复或内置自测台生成的调用超时上限为当前剩余工作时间减去该预留；时间不足时不发起调用，
记录 `verification_budget_reserved`。它与最终保存预留 `AGENT_RESERVE_S` 独立，
不会延长总截止时间，也不保证模型能在预算内给出答案。示例：360 秒总预算、
5 秒保存预留、100 秒验证预留时，初次模型调用最多约 255 秒。后端必须遵守调用
超时约定，外层总截止机制仍需要保留；不能把缩短等待当作解题成功。
自测生成预算不足时，`selftest` 记录为 `budget_reserved`，不会绕过自测改做
DUT-only 验证；后续发布仍遵循原有已验证或显式允许未验证的策略。

内置 OpenAI 兼容客户端增加两个显式可选参数：

- `LLM_ENABLE_THINKING=true|false`：沿用 main 的 `chat_template_kwargs.enable_thinking` 请求格式。
- `LLM_THINKING_BUDGET`：正整数，传递顶层 `thinking_budget`，要求前者为 `true`。

未设置时不发送这些字段；设置后不会修改 `AGENT_MAX_TOKENS`。后端是否支持、
允许的预算范围及是否要求流式返回，必须按实际模型验证。当前内置客户端仍采用
非流式调用；只支持流式思考的服务不能直接使用 `true` 模式。不要自动重试不支持
的参数或静默切换配置。外部注入的实验模型客户端需自行适配，不会自动获得这些设置。
配置在启动时读取，修改后须重新启动。正式比较时将实际设置记录到实验配置。

参考：[硅基流动 Chat Completions API](https://docs.siliconflow.cn/docs/api/chat-completions-post)
和[推理模型参数](https://docs.siliconflow.cn/docs/userguide/capabilities/reasoning)。
模型可用性与参数范围可能调整，应以当前模型广场和 API 文档为准。
