# Windows 原生 Trylo 连接层

本次扩展仅新增 `integration/trylo/` 独立 Python 包与 `tests/trylo/` 软件测试。
参赛版 `agent/`、`serve/`、`skill/`、根目录配置和启动脚本保持原样。

## 责任与依赖

演示副本根目录 `AGENTS.md` 的 Trylo Workspace Routing 段负责对话侧路由：
RTL 题目先发现并调用 Fodex MCP 工具，普通聊天和连接器开发不进入求解。
Trylo 的工作区指令加载器优先读取 AGENTS.md，不会合并同目录的 CLAUDE.md；
因此规则直接放在副本现有入口，原宪法正文保留。Fodex 引擎使用自身的
`agent/context/prompts.py` 系统提示，不读取这段工作区路由。
这是模型遵循的调用规则，并非宿主程序强制分发；实际调用仍需在桌面对话验证。
`E:\Fodex-final` 的提交版及引擎源码保持不变。

Trylo 经 MCP stdio 调用连接器，连接器拥有 SQLite 任务索引、幂等 nonce、
独立调度器和结果归档。MCP server 仅处理交互；后台调度器不依附对话的生命周期。
连接器不导入 `agent`、`adapter` 或测试模块，通过配置的 Windows Python 从 Fodex
根目录执行现有 `python -B -m agent.main --input ... --output ... --experience-review-root ...`。
生成、检查、反馈修复和候选选择仍归原引擎。

Windows 后端在进程挂起时将其加入 KILL_ON_JOB_CLOSE Job Object，再恢复执行。
后代进程自动继承该 Job。超时和取消终止整个 Job，清理后查询活动进程数；调度器
异常退出时 Job 句柄关闭也会终止后代。无法确认清理时保留证据并阻止同一运行根继续调度。
这与原 WSL 包装方案分开，不在求解器中增加第二套工具实现。

## 配置与数据

连接器配置模板位于 `integration/trylo/config/`，支持相对于配置文件的路径和环境变量。
Windows 模板显式以相对路径指向当前副本；安装后的包不按安装位置猜测引擎根。
Python 默认复用连接器解释器，也可显式配置 `engine_python`。
`engine` Poetry extra 对应原 requirements 的五项固定依赖，不改根目录依赖文件。
Windows 模板的模型名和地址必须按用户服务填写；配置不接受 API key。
凭据仅从启动调度器的终端环境继承，不写入配置快照、MCP 注册或结果文件。

运行目录与结果目录必须在源码树外且互不包含。题目、快照、SQLite、经验候选、
EDA scratch 和归档全部写入这些外部目录。CLI 禁止写 Python bytecode。
Mock 与 Windows 为显式后端；Mock 仅验证通信。任务 completed 只表示进程退出码为 0，
功能正确性与官方等级不从该状态推断。

复用来源为本机已有 Fodex_Trylo 连接器的任务、队列和归档模块；WSL supervisor、
个人配置、网关、密钥、虚拟环境、任务数据库与运行日志未迁入。
根目录开发规则、原 Git 忽略和演示交接 README 的整理仍留到后续。

## 首次配置与密钥入口

根目录 `Start-Fodex-Trylo.cmd` 调用 PowerShell 引导脚本和标准库 Tk 窗口，
不要求队友预先安装 Poetry。窗口发现或选择 Python、Vivado 与 Trylo 安装路径，
填写模型地址、模型名与兼容模式。检查后复用已有完整环境，或在 Windows 用户目录
创建独立虚拟环境，以 pip 调用本项目的 Poetry 构建后端安装 `engine` extra。
该首次安装方式是交付入口的例外；开发依赖定义仍以 pyproject.toml 为准。

每个工作区的非敏感设置、配置快照、服务记录、运行数据和结果写入
`%LOCALAPPDATA%/FodexTrylo/<工作区标识>/`。个人 MCP 注册由 Trylo 自带 CLI 写入
当前工作区 `.trylo/mcp-servers.json`；新增的 `.trylo/.gitignore` 只忽略该本机注册文件，
不修改参赛版根目录 .gitignore 或 AGENTS.md。已有无关注册不删除；旧 Fodex 注册在
替换前备份到用户目录。注册后在隔离工作区只检查本连接器的三个工具。

启动时，窗口通过匿名 stdin 管道把用户输入的密钥交给独立 Windows 服务进程。
Windows 服务使用同一 Python 环境的 pythonw.exe，保留管道通信，避免虚拟环境
python.exe 启动器为实际解释器创建可见控制台；原求解解释器配置保持不变。
该进程同时拥有回环网关与串行调度器，不依附 MCP 对话。Qwen 模式复用原预算参数
转换，OpenAI 模式原样转发请求；原 Fodex 请求代码保持不变。网关使用随机回环端口，
引擎通过仅在进程环境中的临时令牌认证；上游密钥只存在网关内存，不进入命令行、
配置文件、MCP 注册或任务快照。服务关闭或电脑重启后需重新输入密钥。

MCP 在接受新任务时重新读取连接配置并冻结到该任务，允许网关重启更换回环端口；
既有任务不改变输入或配置，不自动重跑。修改运行根要求重新连接 MCP。
停止服务等待当前任务自然结束，未知清理状态或中断任务仍阻止自动重启。

## 首次工具调用的按需启动

配置窗口在服务启动成功并完成待启动任务交接后自动关闭，仅销毁 GUI，不停止独立服务。
仅保存 MCP 配置或启动失败时保留窗口。手动打开配置窗口可使用根目录
`Start-Fodex-Trylo.vbs`，其隐藏启动 PowerShell，再由 pythonw 打开 GUI；
旧 CMD 入口转交同一 VBS，但双击 CMD 时 Windows 仍可能短暂显示控制台。

首次配置会安装当前用户、Limited 权限、仅按需执行的 Windows 计划任务。
没有登录或定时触发，不保存密码，不启动模型。任务只运行本副本的配置窗口，
由 Windows 启动，属于独立于 MCP 会话的生命周期；不修改 Trylo、MCP SDK 或其 Job 限制。
工作区与用户共同确定任务名称；重复激活采用 IgnoreNew，窗口另用命名互斥量保证单实例。
再次请求会唤起同一窗口。已有不同命令、提权或周期触发的同名任务不会被覆盖或调用。

`auto_setup=true` 时，仅 `fodex_submit` 触发该流程；初始化、列举工具、健康查询和普通
聊天不弹窗。服务未就绪时，原题、nonce、标题和求解时限原样保存到用户目录的
startup.sqlite3，不进入求解队列。MCP 立即返回稳定的待启动 job_id 和 awaiting_setup，
后续仍通过 `fodex_status` 查询，避免人工输入时间占用一次 MCP 调用或造成重新投题。
等待人工配置不消耗求解预算，正式提交后才开始原 deadline_s 的计时。

用户输入密钥并启动后，窗口恢复待启动请求；状态查询也可恢复同一交接。SQLite 事务与
原队列的唯一 nonce 共同避免并发和中断重复提交。对外 job_id 保持不变，engine_job_id
仅作为底层任务索引附带返回。旧任务仍遵循原队列和恢复边界；取消或关闭窗口将未提交的
请求标记为 startup_cancelled，不执行题目。按需任务未安装等情况返回 startup_unavailable，
不退化为未授权的进程逃逸或自动重投。独立窗口入口仍用于首次安装和故障恢复。

自动启动为连接器控制，不改变求解配置身份；auto_setup 不纳入 nonce 的求解指纹。
手动配置和未启用此功能的既有调用方式保持原来的提交与查询路径。

## 验证边界

软件检查覆盖原题保真、幂等、串行队列、配置冻结、归档，以及实际 Windows 进程树的
正常退出、超时、取消和所有者退出清理。用模拟引擎验证 CLI 参数和进程边界；
真实模型、Vivado、Trylo 桌面对话须单独配置并验收。
