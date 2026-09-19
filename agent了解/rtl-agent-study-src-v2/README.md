# RTL Agent Study V2

这是按照《RTL Agent 前置知识学习手册》重新提炼的一套教学代码。它不是完整 Agent 框架，目标是让队员用最少代码看懂 RTL Agent 的主闭环。

## 这版保留了什么

- Agent Loop：模型提出动作，工具返回反馈，系统决定是否继续；
- Tool Calling：模型只能调用白名单里的 `verify_rtl`；
- Structured Feedback：编译、仿真、综合和失败类型使用固定字段；
- Retry：有最大轮数和连续重复调用保护；
- Context Management：模型只看到当前 RTL、最新验证和最近两条摘要；
- Skill：根据结构化失败类型选择 FPGA 调试经验；
- Completion Gate：模型不能自己宣布通过；
- Baseline：相同模型只生成一次，不使用工具和重试。

真实 Provider 的流式协议、日志持久化、权限审批和 Vivado 进程隔离没有塞进这一版。它们很重要，但不是理解第一个闭环的前置条件。

## 运行方法

```powershell
npm test
npm run demo
```

项目没有第三方运行时依赖，只需要 Node.js 20 或更高版本。

## 推荐阅读顺序

1. `src/demo.mjs`：先看 baseline 和 Agent 怎么启动；
2. `src/core/agent-loop.mjs`：沿着四道关卡看完整循环；
3. `src/adapters/fake-vivado.mjs`：理解工具成功与 RTL 通过的区别；
4. `src/core/context.mjs`：理解模型该记住什么；
5. `src/skills/rtl-skills.mjs`：理解 FPGA 经验怎样成为 Skill；
6. `src/core/rtl-evidence.mjs`：理解为什么模型不能自证成功；
7. `test/rtl-agent.test.mjs`：从测试反看系统必须守住哪些规则。

更详细的对应关系见 `docs/代码导读.md`。
