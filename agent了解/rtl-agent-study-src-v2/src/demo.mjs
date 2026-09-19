import { createFakeVivado } from "./adapters/fake-vivado.mjs";
import { createTeachingModel } from "./adapters/scripted-model.mjs";
import { runRtlAgent } from "./core/agent-loop.mjs";
import { runBaseline } from "./core/baseline.mjs";
import { checkRtlCompletion } from "./core/rtl-evidence.mjs";
import { chooseRtlSkill } from "./skills/rtl-skills.mjs";

const problem = "实现 top 模块 要求 y 等于 a AND b";
const model = createTeachingModel();

// 同一个教学模型先裸跑一次，再接入 Agent。这样差异只来自工具、反馈和循环。
const baseline = await runBaseline(model, problem);
const agent = await runRtlAgent(
  {
    model,
    tools: createFakeVivado(),
    chooseSkill: chooseRtlSkill,
    completionGate: checkRtlCompletion,
  },
  { problem, maxIterations: 6 },
);

console.log(
  JSON.stringify(
    {
      baseline,
      agent: {
        terminal: agent.terminal,
        iterations: agent.iterations,
        verificationPath: agent.verifications.map((report) => ({
          overall: report.overall,
          failureType: report.failureType,
          diagnostics: report.diagnostics,
        })),
        currentRtl: agent.currentRtl,
        usage: agent.usage,
      },
    },
    null,
    2,
  ),
);
