# 来源与提炼边界

本目录是对内部 Trylo CLI 设计思路的独立教学实现，不是逐行复制，也不作为 Trylo CLI 的替代运行时。

提炼日期：2026-09-19

## 参考源文件

| Trylo 文件 | SHA256 | 在教学版中保留的思想 |
| --- | --- | --- |
| `src/internal/loop/runner.ts` | `F49009DF9FF41EA53326DC1864EC77EA1F4616EBE165940A80AFA7601EFE0600` | 主循环拥有终态和迭代顺序 |
| `src/internal/domain/iteration.ts` | `3084AC91BCF153D1DBD2654AB076033DEE9148C50070914BC9CDFA698162DB3D` | 预算与结束条件有唯一决策点 |
| `src/internal/loop/tool-execution.ts` | `2FD55F4F118A645C86A132374CF7882370E4E639F6775F2962B78EF17A6D472E` | 工具结果和错误统一翻译 |
| `src/internal/loop/request.ts` | `A5664A2B5384C55FE2E480F2CB1C9AA154852AAA8CB71D280646C5B6702465F7` | 上下文和工具说明在请求边界汇合 |
| `src/internal/ports/provider.ts` | `2F24C564D41F6E718B653C2B4F530077049631FB4D5B44DB9E58797818F83BD6` | 模型实现藏在 Provider 端口后面 |
| `src/internal/ports/tools.ts` | `07B90FFA98D42F1A1E9BD6ED4938FF692A0B265CAEF9C67B0339C8C29CBCB8B3` | result error cancelled unknown 四种工具结果 |
| `src/internal/loop/doom-loop.ts` | `04656AE15AABDBDB23AED86078C91463A28AC9F700C379B3F8ACF56E29843D07` | 连续重复动作需要保护 |
| `src/internal/loop/transcript-messages.ts` | `862F6BD183759DACC38D949D375D10F93902925E3D721FDC1000B693054DE853` | 工具反馈必须进入下一轮模型上下文 |

源代码位置：`D:\CC\trylo\new trylo cli`

## 有意省略的内容

- 多 Provider 流式事件解析；
- 权限审批和 Sandbox；
- Session 恢复和 Journal 持久化；
- Learning Control Board；
- Desktop 协议和 UI 映射；
- 多 Agent 与工具发现。

这些内容不影响新人理解 RTL Agent 的第一个可运行闭环，过早加入反而会遮住主线。
