import { createHash } from "node:crypto";

/**
 * 验证报告必须绑定到具体 RTL 内容。否则旧版本曾经通过一次，就可能被错误地拿来证明新版本。
 */
export function rtlHash(code) {
  return createHash("sha256").update(code, "utf8").digest("hex");
}

/**
 * 模型的 finish 只是一份结束申请。这里找到“当前 RTL 的最新通过报告”以后，任务才算完成。
 *
 * @param {{currentRtl: string|null, verifications: readonly import("./contracts.mjs").VerificationReport[]}} state
 */
export function checkRtlCompletion(state) {
  if (state.currentRtl === null) {
    return { ok: false, reason: "no_rtl_candidate" };
  }

  const latest = state.verifications.at(-1);
  if (latest === undefined) {
    return { ok: false, reason: "no_verification_report" };
  }
  if (latest.codeHash !== rtlHash(state.currentRtl)) {
    return { ok: false, reason: "verification_is_for_old_rtl" };
  }
  return latest.overall === "passed"
    ? { ok: true }
    : { ok: false, reason: "latest_verification_failed" };
}
