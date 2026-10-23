"""Bounded competition RTL workflow with stage-selected runtime Skills."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import difflib
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Callable

from agent.context.experience import DEFAULT_CATALOGS, catalog_snapshot
from agent.context.guidance import DEFAULT_GUIDANCE_CONTEXT_CHARS
from agent.context.prompts import build_messages
from agent.context.observation import model_observation_view, model_previous_repair_view, model_slang_warnings
from agent.context.runtime_skills import RuntimeSkillCatalog, select_model_instructions
from agent.models.base import Model, ModelError
from agent.run.artifacts import RunArtifacts
from agent.run.context_metrics import ContextBudgetExceeded, with_reported_usage
from agent.run.events import Events
from agent.run.workspace import Workspace
from agent.solver.candidates import CandidateExtraction, extract_candidate
from agent.solver import routing
from agent.solver.requirements import bind_observation_requirements
from agent.solver.selection import (complete_plan_stages, fallback_rank,
                                    known_candidate_failure, retained_plan_passed)
from agent.solver.stages import (affected_requirement_ids, decompose_problem,
                                 design_guidance, error_guidance, extract_experience,
                                 static_observation, verification_observation)
from agent.verification.base import ToolResult
from agent.verification.rtl import review_semantics, review_text
from agent.verification.repair import DECLARATION_REPAIR_VERSION, repair_candidate_declarations

# Runtime policy, separate from the pure source-repair tool.
REPAIR_COMPILE_TIMEOUT_CAP_S = 45.0
INTERFACE_DIAGNOSTIC_ESTIMATE_S = 70.0


@dataclass(frozen=True)
class Limits:
    rounds: int = 3
    deadline_s: float = 900
    reserve_s: float = 5
    max_tokens: int = 20480
    context_chars: int = 60_000
    context_tokens: int = 60_000
    guidance_chars: int = DEFAULT_GUIDANCE_CONTEXT_CHARS
    initial_timeout_s: float = 0
    verification_reserve_s: float = 0
    verification_timeout_s: float = 0
    decode_tokens_per_s: float = 0
    prefill_allowance_s: float = 0
    model_context_tokens: int = 0
    repair_compile_timeout_s: float = 0
    repair_other_timeout_s: float = 0
    repair_verification_reserve_s: float = 30
    initial_thinking_budget: int | None = None
    repair_thinking_budget: int | None = None
    dynamic_budget: bool = False
    min_thinking_budget_tokens: int = 1024
    initial_output_tokens: int = 8192
    repair_output_growth: float = 1.25
    repair_output_margin: int = 512

    def __post_init__(self):
        if type(self.dynamic_budget) is not bool:
            raise ValueError("dynamic_budget must be a boolean")
        if (type(self.initial_output_tokens) is not int or self.initial_output_tokens <= 0
                or type(self.repair_output_margin) is not int or self.repair_output_margin < 0
                or not math.isfinite(self.repair_output_growth) or self.repair_output_growth < 1):
            raise ValueError("Invalid complete-code output reservation")
        if self.dynamic_budget and (self.decode_tokens_per_s <= 0 or self.model_context_tokens <= 0):
            raise ValueError("Dynamic budget requires a generation rate and model context capacity")
        if (type(self.min_thinking_budget_tokens) is not int
                or not 1 <= self.min_thinking_budget_tokens <= 16384):
            raise ValueError("Minimum thinking budget must be an integer between 1 and 16384")
        for budget in (self.initial_thinking_budget, self.repair_thinking_budget):
            if budget is not None and (type(budget) is not int or budget <= 0):
                raise ValueError("Thinking budget requires a positive integer")
        for value in (self.repair_compile_timeout_s, self.repair_other_timeout_s,
                      self.repair_verification_reserve_s, self.initial_timeout_s,
                      self.verification_timeout_s, self.prefill_allowance_s):
            if not math.isfinite(value) or not 0 <= value <= 3600:
                raise ValueError("Phase budgets must be finite and between 0 and 3600 seconds")
        if not math.isfinite(self.decode_tokens_per_s) or not 0 <= self.decode_tokens_per_s <= 10000:
            raise ValueError('Decode rate must be finite and between 0 and 10000 tokens/s')
        if type(self.model_context_tokens) is not int or not 0 <= self.model_context_tokens <= 1000000:
            raise ValueError('Model context must be a nonnegative integer token count')
        if not 1 <= self.rounds <= 4:
            raise ValueError("Use one generation plus at most three repair attempts")
        if not 0 <= self.reserve_s < self.deadline_s <= 3600:
            raise ValueError("Require 0 <= reserve < deadline <= 3600 seconds")
        if (not math.isfinite(self.verification_reserve_s)
                or self.verification_reserve_s < 0
                or (not self.dynamic_budget and self.verification_reserve_s >= self.deadline_s - self.reserve_s)):
            raise ValueError("Verification reserve must fit inside the work deadline")
        if (not 1 <= self.max_tokens <= 32768
                or not 1000 <= self.context_chars <= 200_000
                or not 1000 <= self.context_tokens <= 1_000_000
                or not 1 <= self.guidance_chars <= self.context_chars):
            raise ValueError("Invalid model output or context budget")

    def output_tokens_for(self, timeout_s: float, estimated_input_tokens: int,
                          *, measured_rate: float | None = None) -> int:
        """A conservative request allowance, never a prediction of correctness."""
        tokens = self.model_context_tokens if self.dynamic_budget else self.max_tokens
        rate = measured_rate if self.dynamic_budget and measured_rate is not None else self.decode_tokens_per_s
        if rate:
            tokens = min(tokens, math.floor(max(timeout_s - self.prefill_allowance_s, 0)
                                            * rate))
        if self.model_context_tokens:
            tokens = min(tokens, self.model_context_tokens - estimated_input_tokens)
        return max(tokens, 0)

    def reserve_output_tokens(self, code_tokens: int | None) -> int:
        return (self.initial_output_tokens if code_tokens is None else
                math.ceil(code_tokens * self.repair_output_growth + self.repair_output_margin))


class Runtime:
    """Inject model/tool capabilities while the host enforces stage transitions."""

    def __init__(self, model: Model, verifier: Callable[..., ToolResult], limits: Limits,
                 *, skills_enabled: bool = True,
                 token_counter=None,
                 availability=None, skill_catalog: RuntimeSkillCatalog | None = None,
                 knowledge_catalog: Path | tuple[Path, ...] = DEFAULT_CATALOGS,
                 allow_unverified: bool = True,
                 verifier_identity: str = "injected-verifier",
                 interface_diagnoser: Callable[..., ToolResult] | None = None,
                 source_checker: Callable[..., ToolResult] | None = None):
        self.model, self.verifier, self.limits = model, verifier, limits
        self.token_counter = token_counter
        if not isinstance(skills_enabled, bool):
            raise ValueError("skills_enabled must be a boolean")
        self.skills_enabled = skills_enabled
        self.availability = availability or (lambda: ToolResult("unavailable", "No verification backend configured"))
        self.skill_catalog = skill_catalog or RuntimeSkillCatalog()
        self.knowledge_catalog = (tuple(Path(path) for path in knowledge_catalog)
                                  if isinstance(knowledge_catalog, tuple)
                                  else Path(knowledge_catalog))
        self.allow_unverified = bool(allow_unverified)
        self.verifier_identity = verifier_identity
        self.interface_diagnoser = interface_diagnoser
        self.source_checker = source_checker

    @staticmethod
    def _validate_routes() -> None:
        """Keep route metadata aligned with the component that executes it."""
        for stage, route in routing.ROUTES.items():
            expected = (
                "model" if stage in ("candidate_generation", "candidate_repair") else
                "external" if stage == "experience_promotion" else "host")
            if route.execution != expected:
                raise ValueError(
                    f"Invalid execution for {stage}: expected {expected}, "
                    f"got {route.execution}")

    def _initial_state(self, *, prompt: str, interface: str, archive: RunArtifacts,
                       snapshot: dict, invoked: list[dict[str, str]],
                       hard_deadline: float, work_deadline: float,
                       remaining: Callable[[], float]) -> tuple[dict, list[dict], str | None]:
        sources = [
            {"kind": "problem", "present": True,
             "content_hash": "sha256:" + hashlib.sha256(prompt.encode()).hexdigest(),
             "archive_ref": "task.json#problem"},
            {"kind": "interface", "present": bool(interface),
             "content_hash": "sha256:" + hashlib.sha256(interface.encode()).hexdigest(),
             "archive_ref": "task.json#interface" if interface else None},
        ]
        state = {"schema_version": 1, "status": "ready", "phase": "initialized",
                 "run": {"run_id": archive.path.name, "phase": "initialized",
                         "external_metadata": {}},
                 "sources": sources,
                 "time_budget": {"clock": "monotonic",
                                 "started_at_audit": datetime.now(timezone.utc).isoformat(),
                                 "hard_deadline": hard_deadline,
                                 "publication_reserve": self.limits.reserve_s,
                                 "work_deadline": work_deadline,
                                 "remaining_work_budget": max(remaining(), 0)},
                 "limits": {"max_generation_attempts": self.limits.rounds,
                            "max_repair_attempts": self.limits.rounds - 1,
                            "max_total_candidates": self.limits.rounds,
                            "max_guidance_context_chars": self.limits.guidance_chars,
                            "max_estimated_context_tokens": self.limits.context_tokens,
                            "generation_budget": {
                                "dynamic_budget": self.limits.dynamic_budget,
                                "initial_output_tokens": self.limits.initial_output_tokens,
                                "repair_output_growth": self.limits.repair_output_growth,
                                "repair_output_margin": self.limits.repair_output_margin,
                                "initial_timeout_s": self.limits.initial_timeout_s,
                                "verification_reserve_s": self.limits.verification_reserve_s,
                                "verification_timeout_s": self.limits.verification_timeout_s,
                                "repair_compile_timeout_s": self.limits.repair_compile_timeout_s,
                                "repair_other_timeout_s": self.limits.repair_other_timeout_s,
                                "repair_verification_reserve_s": self.limits.repair_verification_reserve_s,
                                "max_output_tokens": (None if self.limits.dynamic_budget
                                                      else self.limits.max_tokens),
                                "decode_tokens_per_s": self.limits.decode_tokens_per_s,
                                "prefill_allowance_s": self.limits.prefill_allowance_s,
                                "model_context_tokens": self.limits.model_context_tokens}},
                 "publication_policy": {"allow_unverified": self.allow_unverified},
                 "capabilities": {"model": {"identity": self.model.name,
                                             "profile": "temperature-0"},
                                  "verifier": {"identity": self.verifier_identity,
                                               "availability": "configured",
                                               "stages": ["preflight", "compile", "elaborate",
                                                          "synthesize"]}},
                 "storage": {"run_root_ref": str(archive.path)}, "knowledge": snapshot,
                 "attempts": [], "observations": [], "retrieved_memory_ids": [],
                 "skills_enabled": self.skills_enabled,
                 "invoked_skills": [item["name"] for item in invoked],
                 "selection": None, "initialization_failures": []}
        stop = None
        if snapshot.get("failure"):
            state["status"] = "blocked"
            state["initialization_failures"].append(
                {"kind": "knowledge", "diagnostic": snapshot["failure"]})
        if not isinstance(prompt, str) or not prompt.strip():
            state["status"] = "blocked"
            state["initialization_failures"].append(
                {"kind": "input", "diagnostic": "Problem input is empty"})
            stop = "input_blocked"
        if not isinstance(self.verifier_identity, str) or not self.verifier_identity.strip():
            state["status"] = "blocked"
            state["initialization_failures"].append(
                {"kind": "configuration", "diagnostic": "Verifier identity is missing"})
            stop = "configuration_blocked"
        if remaining() <= 0:
            state["status"] = "blocked"
            state["initialization_failures"].append(
                {"kind": "deadline", "diagnostic": "No positive work budget"})
            stop = "deadline"
        return state, sources, stop


    def _retained_selections(self, archive: RunArtifacts, *,
                              selected_number: int | None = None) -> tuple[dict, dict, dict]:
        """Read immutable run evidence; cancellation never starts new verification."""
        candidates, static, observations = {}, {}, {}
        for attempt in archive.summary["attempts"]:
            number = attempt["number"]
            if selected_number is not None and number != selected_number:
                continue
            evidence = archive.validate_stage_evidence(
                number, require_static=False,
                require_verification=attempt.get("verification_observation") is not None,
                include_verification=True)
            static_observation = evidence.get("static_observation", {})
            observation = evidence.get("verification_observation", {})
            if "static_observation" in evidence:
                static[number] = static_observation
            if "verification_observation" in evidence:
                observations[number] = observation
            plan_path = archive.path / attempt["directory"] / "verification-plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else {}
            report = evidence.get("verification_report", {})
            verified = retained_plan_passed(static_observation, observation, report, plan)
            rank = fallback_rank(number, static_observation, observation, report, plan)
            candidates[number] = {"verified": verified, "rank": (2, *rank[1:]) if verified else rank}
        return candidates, static, observations

    def recover_publication(self, *, archive: RunArtifacts, output: Workspace) -> dict | None:
        """Finish publication after a caught cancellation, using retained data only."""
        if not archive.summary["attempts"]:
            return None
        record_path = archive.path / "final/selection-record.json"
        number = archive.summary["selected_attempt"]
        candidates, static, observations = self._retained_selections(archive, selected_number=number)
        if record_path.is_file():
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if number not in candidates:
                raise ValueError("Publication record has no selected candidate")
            verified = candidates[number]["verified"]
            source = archive.attempt_path(number).read_bytes().decode("utf-8")
            digest = "sha256:" + hashlib.sha256(source.encode()).hexdigest()
            if (record.get("status") != "published"
                    or record.get("selected_attempt_id") != f"attempt_{number:03d}"
                    or record.get("selected_candidate_hash") != digest
                    or record.get("selection", {}).get("required_plan_complete") is not verified
                    or record.get("selection", {}).get("unverified_publication") is not (not verified)
                    or record.get("selection", {}).get("verification_status") != (
                        "passed_recorded_scope" if verified else "unverified")
                    or record.get("publication", {}).get("output_ref") != "solution.v"
                    or record.get("publication", {}).get("output_hash") != digest
                    or (not verified and not self.allow_unverified)):
                raise ValueError("Publication record conflicts with retained candidate evidence")
            archive.validate_final_selection(number, verified=verified)
            output.write("solution.v", source)
            return record

        if number is None:
            eligible = [item for item in candidates
                        if self.allow_unverified or candidates[item]["verified"]]
            number = max(eligible, key=lambda item: candidates[item]["rank"]) if eligible else None
        if number is None:
            return None
        if number not in candidates or (not self.allow_unverified and not candidates[number]["verified"]):
            raise ValueError("Interrupted export cannot be resumed under the publication policy")
        state_path = archive.path / "state/solve-state.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        return self._publish_selection(
            selected_number=number, selected_verified=candidates[number]["verified"],
            observations=observations, static_observations=static,
            archive=archive, output=output, stop="cancelled", snapshot=state.get("knowledge", {}),
            invoked=[{"name": name} for name in state.get("invoked_skills", [])],
            retrieved_memory_ids=state.get("retrieved_memory_ids", []),
            verification=observations.get(number, {}).get("outcome", "not_run"), resume=True,
            fallback_rank_value=candidates[number]["rank"])[-1]

    def _publish_selection(
            self, *, selected_number: int | None, selected_verified: bool,
            observations: dict[int, dict],
            static_observations: dict[int, dict], archive: RunArtifacts,
            output: Workspace, stop: str, snapshot: dict,
            invoked: list[dict[str, str]], retrieved_memory_ids: list[str],
            verification: str, context_failure: dict | None = None,
            resume: bool = False, fallback_rank_value: tuple | None = None
            ) -> tuple[int | None, str, str, bool, dict]:
        best_rank = fallback_rank_value if not selected_verified else None
        if selected_number is None and self.allow_unverified:
            # The archive already owns every complete candidate. Derive the best
            # fallback at the single publication boundary; do not maintain a
            # second candidate queue that could disagree with the repair loop.
            candidates, static_observations, observations = self._retained_selections(archive)
            if candidates:
                selected_number = max(candidates, key=lambda number: candidates[number]["rank"])
                selected_verified = candidates[selected_number]["verified"]
                best_rank = None if selected_verified else candidates[selected_number]["rank"]
        selected = ""
        verification_status = "none"
        unverified_publication = False
        if selected_number is not None:
            archive.validate_stage_evidence(
                selected_number, require_static=selected_verified,
                require_verification=selected_number in observations)
            selected = archive.attempt_path(selected_number).read_bytes().decode("utf-8")
            if selected_verified:
                archive.select_final(
                    selected_number,
                    resume=resume,
                    acceptance_note=("Selected after the configured Vivado plan passed; "
                                     "scope remains recorded"))
                verification_status = "passed_recorded_scope"
            else:
                archive.select_unverified(
                    selected_number, allow_unverified=True, best_effort=True, resume=resume,
                    acceptance_note=("Best available complete candidate at solve termination; "
                                     "static and tool outcomes remain recorded, not verified"))
                verification_status = "unverified"
                unverified_publication = True
                verification = observations.get(selected_number, {}).get("outcome", "not_run")
        rejected = []
        for item in archive.summary["attempts"]:
            if item["number"] == selected_number:
                continue
            reasons = []
            static_status = static_observations.get(item["number"], {}).get("status")
            vivado_status = observations.get(item["number"], {}).get("outcome")
            if static_status and static_status != "passed":
                reasons.append("static_" + static_status)
            if vivado_status and vivado_status != "passed":
                reasons.append("verification_" + vivado_status)
            rejected.append({"attempt_id": item["attempt_id"],
                             "reason_codes": reasons or ["not_selected"]})
        selection = {
            "schema_version": 1,
            "status": "published" if selected_number is not None else "published_empty",
            "selected_attempt_id": (f"attempt_{selected_number:03d}"
                                    if selected_number is not None else None),
            "selected_candidate_hash": (
                "sha256:" + archive.summary["attempts"][selected_number - 1]["candidate_hash"]
                if selected_number is not None else None),
            "selection": {
                "eligible": selected_number is not None,
                "verification_status": verification_status,
                "required_plan_complete": selected_verified,
                "unverified_publication": unverified_publication,
                "known_candidate_failure": known_candidate_failure(
                    static_observations.get(selected_number, {}) if selected_number is not None else {},
                    observations.get(selected_number, {}) if selected_number is not None else {}),
                "fallback_rank": list(best_rank) if best_rank is not None else None,
                "ranking_basis": (["configured plan passed"] if selected_verified else
                                  ["static passed without known candidate failure",
                                   "matching successful stage prefix", "newer candidate"]
                                  if selected_number else []),
                "requirement_coverage": [],
                "verification_scope": (
                    observations.get(selected_number, {}).get("scope", {}).get("established", [])
                    if selected_number else []),
                "unverified_scope": (
                    observations.get(selected_number, {}).get("scope", {}).get(
                        "not_established", []) if selected_number else []),
            },
            "rejected_attempts": rejected, "solve_stop_reason": stop,
            "knowledge_snapshot_id": snapshot.get("snapshot_id"),
            "invoked_skill_ids": [item["name"] for item in invoked],
            "retrieved_memory_ids": retrieved_memory_ids,
            "publication": {
                "output_ref": "solution.v",
                "output_hash": "sha256:" + hashlib.sha256(selected.encode()).hexdigest(),
                "archive_record_ref": "final/selection.json" if selected_number else None,
            },
            "failure": context_failure,
        }
        archive.record_selection(selection)
        # The record is recoverable intent until the external hash matches it.
        output.write("solution.v", selected)
        return selected_number, selected, verification, unverified_publication, selection

    def _build_experience_record(
            self, *, should_extract: bool, after_selection: str, problem: dict,
            archive: RunArtifacts, observations: dict[int, dict],
            static_observations: dict[int, dict], selected_number: int | None,
            selected_verified: bool, selected: str, retrieved_memory_ids: list[str],
            state: dict, use_stage: Callable[[str], object],
            persist_state: Callable[[dict], None], events: Events) -> dict:
        experience = []
        extraction_status = "skipped"
        extraction_failure = None
        if should_extract:
            try:
                use_stage("experience_extraction")
                persist_state(state)
                experience = extract_experience(
                    problem=problem or {}, attempts=archive.summary["attempts"],
                    observations=observations, selected_number=selected_number,
                    selected_verified=selected_verified, selected_source=selected,
                    retrieved_memory_ids=retrieved_memory_ids,
                    static_observations=static_observations)
                extraction_status = "extracted" if experience else "empty"
            except Exception as exc:
                extraction_status = "failed"
                extraction_failure = {
                    "kind": "extraction_error", "exception_type": type(exc).__name__}
                events.emit("experience_extraction", "failed", **extraction_failure)
        candidate_payload = json.dumps(
            experience, sort_keys=True, separators=(",", ":")).encode()
        extraction = {
            "schema_version": 1, "status": extraction_status,
            "run_id": archive.path.name,
            "selection_ref": "final/selection-record.json",
            "policy_version": "runtime-skill-v1", "candidates": experience,
            "storage_ref": "experience/candidates.json",
            "content_hash": "sha256:" + hashlib.sha256(candidate_payload).hexdigest(),
            "failure": extraction_failure,
            "disposition": (
                "Skills disabled" if not self.skills_enabled else
                "Extraction failed; published solution retained" if extraction_failure else
                "Extraction skipped by route" if after_selection == "complete" else
                "No remaining extraction budget" if extraction_status == "skipped" else
                "Sanitized candidate retained for out-of-band review" if experience else
                "No sanitized reusable claim met the strict evidence-chain threshold"),
        }
        archive.write_record("experience/candidates.json", extraction)
        return extraction

    def _retrieve_error_guidance(
            self, observation: dict, *, attempt: int, problem: dict, catalog: dict,
            snapshot: dict, state: dict, archive: RunArtifacts,
            persist_state: Callable[[dict], None]) -> dict:
        guidance = error_guidance(
            observation, problem, catalog, snapshot,
            max_context_chars=self.limits.guidance_chars)
        guidance["observation_ref"] = observation["archive_ref"]
        state["retrieved_memory_ids"].extend(
            memory_id for item in guidance["guidance"]
            for memory_id in item.get("memory_ids", []))
        archive.write_record(
            f"attempts/attempt_{attempt:03d}/retrieval/error-guidance.json", guidance)
        persist_state(state)
        return guidance

    def _verification_plan(self, *, attempt_record: dict, digest: str, top: str,
                           allow_latches: bool,
                           remaining_s: float, diagnostic_only: bool = False) -> dict:
        plan = {
            "schema_version": 1, "attempt_id": attempt_record["attempt_id"],
            "candidate_hash": "sha256:" + digest, "verifier": self.verifier_identity,
            "top": top,
            "stages": ["preflight", "compile", "elaborate", "synthesize"],
            "allow_latches": allow_latches,
            "total_timeout": max(remaining_s, 0),
        }
        if diagnostic_only:
            plan.update(purpose="interface_diagnostics", stages=["preflight", "compile", "elaborate"],
                        allow_latches=False)
        plan_digest = hashlib.sha256(json.dumps(
            plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        plan["plan_id"] = "sha256:" + plan_digest[:16]
        return plan

    @staticmethod
    def _retain_verification_result(result: ToolResult, *, verification_plan: dict,
                                    attempt: int, attempt_record: dict,
                                    archive: RunArtifacts
                                    ) -> tuple[ToolResult, dict | None, str | None]:
        if result.status == "passed" and not result.evidence.get("report"):
            result = ToolResult(
                "unknown", "Verifier returned passed without retained structured evidence")
        report = result.evidence.get("report")
        verification_ref = None
        diagnostic_only = verification_plan.get("purpose") == "interface_diagnostics"
        if diagnostic_only and result.status == "passed":
            raise ValueError("Interface diagnostics cannot grant verification success")
        if diagnostic_only and result.status == "failed" and not report:
            result = ToolResult("unknown", "Interface diagnostic failure lacks retained evidence")
        if report:
            # Preserve the existing full-verification call contract. Only the
            # partial diagnostic path needs the new archive scope argument.
            verification_ref = (archive.add_vivado_result(attempt, report, diagnostic_only=True)
                                if diagnostic_only else archive.add_vivado_result(attempt, report))
            archived_verification = attempt_record["verification"]
            complete_stage_evidence = complete_plan_stages(report, verification_plan)
            if result.status in ("passed", "failed") and not archived_verification["source_match"]:
                result = ToolResult(
                    "unknown", "Verifier report lacks retained candidate input identity",
                    evidence=result.evidence)
            elif result.status == "passed" and not (
                    archived_verification["success"]
                    and archived_verification["source_match"]
                    and complete_stage_evidence):
                result = ToolResult(
                    "unknown", "Verifier pass conflicts with retained source or stage evidence",
                    evidence=result.evidence)
            elif result.status != "passed" and archived_verification["success"]:
                result = ToolResult(
                    "unknown", "Verifier outcome conflicts with a successful retained report",
                    evidence=result.evidence)
            elif diagnostic_only and result.status == "failed" and not (
                    report.get("status") == "failed" and report.get("stages")
                    and report["stages"][-1].get("name") in ("compile", "elaborate")
                    and report["stages"][-1].get("success") is False):
                result = ToolResult("unknown", "Diagnostic failure lacks a failed compilation stage",
                                    evidence=result.evidence)
        return result, report, verification_ref

    def solve(self, *, prompt: str, interface: str, output: Workspace,
              events: Events, archive: RunArtifacts,
              hard_deadline: float | None = None) -> dict:
        started = time.monotonic()
        hard_deadline = (started + self.limits.deadline_s if hard_deadline is None
                         else min(hard_deadline, started + self.limits.deadline_s))
        work_deadline = hard_deadline - self.limits.reserve_s
        initial_deadline = (min(work_deadline, started + self.limits.initial_timeout_s)
                            if self.limits.initial_timeout_s else work_deadline)
        self._validate_routes()
        candidate = ""
        feedback = ""
        response_feedback = ""
        rejected_response = ""
        rtl_draft = ""
        duplicate_count = 0
        duplicate_feedback = None
        stop = "round_limit"
        verification = "not_run"
        selected_number = None
        selected_verified = False
        last_verification_elapsed = 0.0
        measured_check_elapsed = 0.0
        model_calls = 0
        measured_tokens = 0
        measured_seconds = 0.0
        invoked: list[dict[str, str]] = []
        observations: dict[int, dict] = {}
        static_observations: dict[int, dict] = {}
        observed: set[str] = set()
        parent_attempt = None
        current_guidance: dict = {}
        repair_observation = None
        warning_review_used = False
        domain_rule_packs: tuple[tuple[str, str], ...] = ()
        context_failure = None

        def remaining(hard=False):
            return (hard_deadline if hard else work_deadline) - time.monotonic()

        def model_budget():
            return remaining() - self.limits.verification_reserve_s


        state = None

        def advance(stage, result=None, round_number=0, *, allowed=None):
            target = routing.next_stage(stage, result, round_number=round_number,
                                        round_limit=self.limits.rounds, remaining_s=remaining(),
                                        skills_enabled=self.skills_enabled)
            if allowed is not None and target not in allowed:
                raise ValueError(f"Unsupported transition from {stage} to {target}")
            return target

        def use_stage(stage, *, execution=None):
            route = routing.ROUTES[stage]
            if route.execution == "external":
                raise ValueError("Experience promotion runs outside the solve loop")
            if state is not None:
                state["phase"] = stage
            if not self.skills_enabled:
                # 只记录宿主阶段，不读取 Skill 文件，也不记录为 Skill 调用。
                events.emit("solver_stage", "entered", phase=stage, execution=execution or route.execution)
                return None
            skill = self.skill_catalog.load(route.skill)
            identity = skill.identity()
            if not any(item["name"] == skill.name for item in invoked):
                invoked.append(identity)
            events.emit("runtime_skill", "invoked", **identity,
                        phase=stage, execution=execution or route.execution)
            return skill

        def persist_state(state):
            state["run"]["phase"] = state.get("phase", state["run"]["phase"])
            state["time_budget"]["remaining_work_budget"] = max(remaining(), 0)
            state["attempts"] = [item["attempt_id"] for item in archive.summary["attempts"]]
            state["observations"] = [
                {"attempt_id": f"attempt_{number:03d}",
                 "static": static_observations.get(number, {}).get("status"),
                 "verification": observations.get(number, {}).get("outcome")}
                for number in range(1, len(archive.summary["attempts"]) + 1)
            ]
            state["invoked_skills"] = [item["name"] for item in invoked]
            archive.write_record("state/solve-state.json", state)

        coordinator = use_stage("solving_workflow")
        use_stage(advance("solving_workflow", allowed=("initialized",)))
        try:
            if self.skills_enabled:
                catalog, snapshot = catalog_snapshot(self.knowledge_catalog)
            else:
                catalog = {"lessons": []}
                snapshot = {"status": "disabled", "snapshot_id": None,
                            "catalog_hash": None, "empty": True}
        except (OSError, ValueError, TypeError) as exc:
            catalog = {"lessons": []}
            snapshot = {"snapshot_id": "unavailable", "catalog_hash": None, "empty": True,
                        "failure": type(exc).__name__}
            stop = "knowledge_unavailable"
        state, sources, initial_stop = self._initial_state(
            prompt=prompt, interface=interface, archive=archive, snapshot=snapshot,
            invoked=invoked, hard_deadline=hard_deadline, work_deadline=work_deadline,
            remaining=remaining)
        if initial_stop is not None:
            stop = initial_stop
        persist_state(state)
        events.emit("agent", "started", model=self.model.name,
                    limits=asdict(self.limits), skills_enabled=self.skills_enabled,
                    allow_unverified=self.allow_unverified,
                    verifier_identity=self.verifier_identity,
                    workflow_skill=coordinator.sha256 if coordinator else None)

        problem: dict = {}
        guidance = None
        generation_next = None
        initialization_next = advance("initialized", state,
                                      allowed=("problem_decomposition", "candidate_selection"))
        if initialization_next == "problem_decomposition":
            use_stage(initialization_next)
            problem = decompose_problem(prompt, interface)
            archive.write_record("state/problem-definition.json", problem)
            persist_state(state)
            problem_next = advance("problem_decomposition", problem,
                                   allowed=("design_memory_retrieval", "candidate_generation", "candidate_selection"))
            if problem_next == "candidate_selection":
                stop = "problem_blocked"
            elif problem_next == "candidate_generation":
                generation_next = problem_next
            else:
                use_stage(problem_next)
                guidance = design_guidance(
                    problem, catalog, snapshot,
                    max_context_chars=self.limits.guidance_chars)
                archive.write_record("state/design-guidance.json", guidance)
                state["retrieved_memory_ids"].extend(
                    memory_id for item in guidance["guidance"] for memory_id in item["memory_ids"])
                persist_state(state)
                generation_next = advance("design_memory_retrieval", guidance,
                                          allowed=("candidate_generation", "candidate_selection"))
                if generation_next == "candidate_selection":
                    stop = "design_guidance_unavailable"
        elif state["status"] == "ready":
            stop = "initialization_routed_to_selection"

        top = problem["design_top"]["name"] if generation_next == "candidate_generation" else ""
        runnable = bool(top and state["status"] == "ready")
        rounds = range(1, self.limits.rounds + 1) if runnable else ()
        for round_number in rounds:
            if remaining() <= 0:
                stop = "deadline"
                break
            code_stage = generation_next
            tool_repair = None
            parent_record = None
            repair_probe = None
            probe_ref = None
            extraction_ref = None
            if parent_attempt is not None:
                if not repair_observation or not routing.can_repair(
                        repair_observation, round_number=round_number - 1,
                        round_limit=self.limits.rounds, remaining_s=remaining()):
                    stop = "repair_blocked"
                    break
                else:
                    code_stage = "candidate_repair"
                if self.skills_enabled and not repair_observation.get("warning_review_codes"):
                    if not current_guidance:
                        stop = "error_guidance_unavailable"
                        break
                    code_stage = advance("error_memory_retrieval", current_guidance,
                                         allowed=("candidate_repair", "candidate_selection"))
                    if code_stage == "candidate_selection":
                        stop = "error_guidance_unavailable"
                        break
                parent_record = archive.summary["attempts"][parent_attempt - 1]
                if (repair_observation.get("attempt_id") != parent_record["attempt_id"]
                        or repair_observation.get("candidate_hash") != "sha256:" + parent_record["candidate_hash"]
                        or (self.skills_enabled and not repair_observation.get("warning_review_codes") and (
                            current_guidance.get("attempt_id") != parent_record["attempt_id"]
                            or current_guidance.get("observation_ref") != repair_observation.get("archive_ref")))):
                    raise ValueError("Repair handoff does not identify the failed candidate")
                archive.validate_stage_evidence(parent_attempt,
                                                require_verification=parent_attempt in observations)
                candidate = archive.attempt_path(parent_attempt).read_bytes().decode("utf-8")
                if not rtl_draft:
                    tool_repair = repair_candidate_declarations(candidate, repair_observation, top=top)
                    repair_probe = {
                        "method": "declaration_tool", "version": DECLARATION_REPAIR_VERSION,
                        "parent_attempt_id": repair_observation["attempt_id"],
                        "parent_hash": repair_observation["candidate_hash"],
                        "observation_ref": repair_observation["archive_ref"],
                        "status": "proposed" if tool_repair.source is not None else "unsupported",
                        "reason": tool_repair.reason, "edits": list(tool_repair.edits)}
                    probe_ref = f"repairs/{round_number:03d}-declarations.json"
                    archive.write_record(probe_ref, repair_probe)
                    events.emit("repair_declarations", "result", round=round_number,
                                execution="host", status=repair_probe["status"], evidence_ref=probe_ref)
            tool_used = tool_repair is not None and tool_repair.source is not None
            stage_skill = use_stage(code_stage, execution="host" if tool_used else None)
            stage_name = stage_skill.name if stage_skill else code_stage
            if stage_skill is not None and stage_skill.name == "rtl-candidate-generation":
                domain_rule_packs = stage_skill.conditional_rule_packs
            persist_state(state)
            active_guidance = guidance if parent_attempt is None else current_guidance
            lesson_ids = [memory_id for item in (active_guidance or {}).get("guidance", [])
                          for memory_id in item.get("memory_ids", [])]
            events.emit("lessons", "result", round=round_number, ids=lesson_ids)
            repair_call = parent_attempt is not None
            if tool_repair is not None and tool_repair.source is not None:
                assert repair_probe is not None and probe_ref is not None
                assert repair_observation is not None
                if remaining() <= 0:
                    stop = "deadline"
                    break
                if (self.limits.dynamic_budget and remaining() < max(
                        self.limits.verification_reserve_s, measured_check_elapsed)):
                    stop = "repair_budget_exhausted"
                    events.emit("repair_declarations", "skipped", round=round_number,
                                reason=stop, remaining_s=remaining(),
                                verification_reserve_s=max(
                                    self.limits.verification_reserve_s, measured_check_elapsed))
                    break
                extracted = CandidateExtraction(tool_repair.source, "tool_repair")
                response_chars = 0
                guidance_ids = []
                generation_record = {
                    "model_name": "not-invoked", "model_version": "not-invoked",
                    "parameters": {}, "method": "declaration_tool",
                    "tool_version": repair_probe["version"], "response_chars": 0,
                    "prompt_ref": repair_observation["archive_ref"],
                    "repair_evidence_ref": probe_ref}
            else:
                stage_instructions, skill_projection = (select_model_instructions(
                    stage_skill, problem, prompt=prompt, interface=interface,
                    observation=repair_observation)
                    if stage_skill is not None else ("", None))
                call_timeout = model_budget()
                verification_reserve = self.limits.verification_reserve_s
                if self.limits.dynamic_budget:
                    verification_reserve = max(verification_reserve, measured_check_elapsed)
                    call_timeout = remaining() - verification_reserve
                if parent_attempt is None and not self.limits.dynamic_budget:
                    # Invalid-format retries share the original first-candidate
                    # deadline; a retry cannot buy another full initial phase.
                    call_timeout = min(call_timeout, initial_deadline - time.monotonic())
                if call_timeout <= 0 and not self.limits.dynamic_budget:
                    stop = "verification_budget_reserved"
                    events.emit("llm", "skipped", round=round_number, stage=stage_name,
                                reason=stop, remaining_s=remaining(),
                                verification_reserve_s=self.limits.verification_reserve_s)
                    break
                if parent_attempt is not None and not self.limits.dynamic_budget:
                    assert repair_observation is not None
                    verification_reserve = max(
                        self.limits.verification_reserve_s,
                        self.limits.repair_verification_reserve_s,
                        last_verification_elapsed)
                    call_budget = remaining() - verification_reserve
                    if call_budget <= 0:
                        stop = "repair_budget_exhausted"
                        break
                    failed_stage = next((stage.get("name") for stage in
                                         repair_observation.get("stages", [])
                                         if stage.get("outcome") == "failed"),
                                        "static" if "gates" in repair_observation else "unknown")
                    cap = (self.limits.repair_compile_timeout_s
                           if failed_stage in ("compile", "static")
                           else self.limits.repair_other_timeout_s)
                    call_timeout = min(call_budget, cap) if cap else call_budget
                planned_call_deadline = time.monotonic() + call_timeout
                output_reserve = 0
                if self.limits.dynamic_budget:
                    code_tokens = None
                    if parent_attempt is not None:
                        code_tokens = (self.token_counter.count_text(candidate) if self.token_counter
                                       else len(candidate.encode("utf-8")))
                    output_reserve = self.limits.reserve_output_tokens(code_tokens)
                try:
                    previous_repair = None
                    if parent_record is not None and parent_record.get("parent_attempt_id"):
                        previous = next(item for item in archive.summary["attempts"]
                                        if item["attempt_id"] == parent_record["parent_attempt_id"])
                        number = previous["number"]
                        evidence = archive.validate_stage_evidence(
                            number, require_verification=number in observations)
                        key = ("verification_observation" if number in observations
                               else "static_observation")
                        previous_repair = model_previous_repair_view(parent_record, {
                            **evidence[key], "archive_ref": previous[key]["path"],
                        }, current_observation=repair_observation)
                    prompt_bundle = build_messages(
                        prompt, interface, candidate, feedback,
                        self.limits.context_chars,
                        stage_instructions=stage_instructions,
                        conditional_rule_packs=(domain_rule_packs
                                                if stage_skill is not None else ()),
                        stage_policy_complete=stage_skill is not None,
                        repair_response=parent_attempt is not None,
                        response_feedback=response_feedback,
                        rejected_response=rejected_response,
                        rtl_draft=rtl_draft,
                        duplicate_feedback=duplicate_feedback,
                        max_context_tokens=self.limits.context_tokens,
                        model_context_tokens=self.limits.model_context_tokens,
                        reserved_output_tokens=(output_reserve if self.limits.dynamic_budget else
                                                self.limits.output_tokens_for(call_timeout, 0)),
                        token_counter=self.token_counter,
                        problem_definition=problem if self.skills_enabled else None,
                        guidance=active_guidance if self.skills_enabled else None,
                        observation=repair_observation,
                        previous_repair=previous_repair,
                    )
                except ContextBudgetExceeded as exc:
                    events.emit("llm_context", "rejected", round=round_number,
                                stage=stage_name, context_manifest=exc.manifest,
                                parent_attempt_id=(f"attempt_{parent_attempt:03d}"
                                                   if parent_attempt is not None else None))
                    stop = "context_limit"
                    break
                except ValueError as exc:
                    context_failure = {
                        "kind": "context_contract_error", "owner": "agent",
                        "phase": "context_assembly", "stage": code_stage,
                        "round": round_number, "exception_type": type(exc).__name__,
                        "parent_attempt_id": (f"attempt_{parent_attempt:03d}"
                                              if parent_attempt is not None else None),
                        "observation_ref": (repair_observation or {}).get("archive_ref"),
                    }
                    events.emit("llm_context", "failed", **context_failure, error=str(exc))
                    context_failure["event_seq"] = events.sequence
                    state["failure"] = context_failure
                    stop = "context_contract_error"
                    break
                context = prompt_bundle.messages
                prompt_manifest = prompt_bundle.manifest
                if remaining() <= 0:
                    stop = "deadline"
                    break
                if skill_projection is not None:
                    events.emit("skill_projection", "selected", round=round_number,
                                stage=code_stage, **skill_projection)
                budget_deadline = min(work_deadline - verification_reserve,
                                      planned_call_deadline)
                call_deadline = work_deadline if self.limits.dynamic_budget else budget_deadline
                call_started = time.monotonic()
                actual_timeout = call_deadline - call_started
                if actual_timeout <= 0:
                    stop = "deadline"
                    break
                generation_rate = (measured_tokens / measured_seconds if measured_seconds
                                   else self.limits.decode_tokens_per_s)
                if self.limits.dynamic_budget and model_calls:
                    output_seconds = output_reserve / generation_rate
                    thinking_seconds = (0 if getattr(self.model, 'enable_thinking', None) is False
                                        else self.limits.min_thinking_budget_tokens / generation_rate)
                    required_seconds = (self.limits.prefill_allowance_s + output_seconds
                                        + thinking_seconds + verification_reserve)
                    # remaining() already excludes the final publication reserve.
                    if actual_timeout < required_seconds:
                        stop = 'repair_budget_exhausted'
                        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                                    reason=stop, remaining_s=actual_timeout,
                                    output_estimate_s=output_seconds,
                                    verification_reserve_s=verification_reserve,
                                    required_s=required_seconds)
                        break
                estimated_tokens = self.limits.output_tokens_for(
                    budget_deadline - call_started, prompt_manifest['estimated_input_tokens'],
                    measured_rate=generation_rate)
                call_max_tokens = (max(self.limits.model_context_tokens
                                       - prompt_manifest['estimated_input_tokens'], 0)
                                   if self.limits.dynamic_budget else estimated_tokens)
                if call_max_tokens <= 0:
                    stop = 'generation_budget_exhausted'
                    events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                                reason=stop, timeout_s=actual_timeout,
                                prefill_allowance_s=self.limits.prefill_allowance_s,
                                model_context_tokens=self.limits.model_context_tokens)
                    break
                if self.limits.dynamic_budget:
                    thinking_budget = (None if getattr(self.model, 'enable_thinking', None) is False
                                       else min(max(estimated_tokens - output_reserve, 0), 16384))
                    if (thinking_budget is not None
                            and thinking_budget < self.limits.min_thinking_budget_tokens):
                        stop = 'thinking_budget_insufficient'
                        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                                    reason=stop, thinking_budget=thinking_budget,
                                    min_thinking_budget_tokens=self.limits.min_thinking_budget_tokens)
                        break
                else:
                    thinking_budget = (self.limits.initial_thinking_budget if parent_attempt is None
                                       else self.limits.repair_thinking_budget)
                if self.limits.dynamic_budget:
                    prompt_manifest['generation_budget'] = {
                        'output_reserved_tokens': output_reserve,
                        'thinking_budget': thinking_budget,
                        'max_tokens': call_max_tokens,
                        'timeout_s': actual_timeout,
                        'estimated_generation_s': max(budget_deadline - call_started, 0),
                        'estimated_generation_tokens': estimated_tokens,
                        'decode_tokens_per_s': generation_rate,
                    }
                    events.emit('llm_budget', 'allocated', round=round_number,
                                **prompt_manifest['generation_budget'])
                events.emit("llm", "started", round=round_number, stage=stage_name,
                            timeout_s=actual_timeout,
                            verification_reserve_s=verification_reserve,
                            parent_attempt_id=(f"attempt_{parent_attempt:03d}"
                                               if parent_attempt is not None else None),
                            context_manifest=prompt_manifest)
                try:
                    generation_options = {}
                    if thinking_budget is not None:
                        generation_options["thinking_budget"] = thinking_budget
                    actual_timeout = call_deadline - time.monotonic()
                    if actual_timeout <= 0:
                        stop = "deadline"
                        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                                    reason=stop, remaining_s=actual_timeout)
                        break
                    model_calls += 1
                    reply = self.model.complete(context, timeout=actual_timeout,
                                                max_tokens=call_max_tokens,
                                                **generation_options)
                except ModelError as exc:
                    events.emit("llm", "result", round=round_number, rc=1,
                                excerpt=str(exc), stage=stage_name,
                                exception_type=type(exc).__name__,
                                elapsed_s=time.monotonic() - call_started,
                                timeout_s=actual_timeout, max_tokens=call_max_tokens,
                                context_manifest=prompt_manifest)
                    stop = "model_error"
                    break
                call_elapsed = time.monotonic() - call_started
                if (self.limits.dynamic_budget and type(reply.tokens_out) is int
                        and reply.tokens_out > 0 and call_elapsed > 0):
                    # Completion usage includes thinking; do not add it twice.
                    measured_tokens += reply.tokens_out
                    measured_seconds += call_elapsed
                measured_context = with_reported_usage(
                    prompt_manifest, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
                    cached_tokens_in=reply.cached_tokens_in,
                    cache_write_tokens_in=reply.cache_write_tokens_in)
                events.emit("llm", "result", round=round_number, rc=0, model=reply.model,
                            tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
                            cached_tokens_in=reply.cached_tokens_in,
                            cache_write_tokens_in=reply.cache_write_tokens_in,
                            finish_reason=reply.finish_reason,
                            reasoning_tokens=reply.reasoning_tokens,
                            max_tokens=call_max_tokens, timeout_s=actual_timeout,
                            elapsed_s=call_elapsed, stage=stage_name,
                            context_manifest=measured_context)
                archive.write_record(f"calls/{round_number:03d}.json",
                                     {"messages": context, "response": asdict(reply),
                                      "context_manifest": measured_context,
                                      "stage": code_stage, "timeout_s": actual_timeout,
                                      "max_tokens": call_max_tokens,
                                      "skills_enabled": self.skills_enabled,
                                      "stage_skill": stage_skill.identity() if stage_skill else None,
                                      "skill_projection": skill_projection})
                if reply.finish_reason not in ("stop", "length"):
                    stop = "incomplete_generation"
                    break
                extracted = extract_candidate(reply.content)
                if reply.finish_reason == "length" and (extracted.source or extracted.draft):
                    # Closed module boundaries do not establish that a truncated
                    # answer contains all required units. Ask for a full answer.
                    extracted = CandidateExtraction(
                        "", extracted.response_format, status="partial",
                        draft=extracted.source or extracted.draft,
                        reason="The model output was truncated (finish_reason=length); "
                               "return the complete RTL, including every required module.")
                extraction_ref = archive.write_record(
                    f"extractions/{round_number:03d}.json", asdict(extracted))
                if extracted.status != "complete":
                    duplicate_feedback = None
                    response_feedback = extracted.reason
                    rtl_draft = extracted.draft
                    rejected_response = "" if rtl_draft else reply.content
                    events.emit(
                        "extract_rtl", "result", round=round_number, rc=1,
                        stage=stage_name, repair=repair_call,
                        response_format=extracted.response_format,
                        extraction_status=extracted.status, extraction_ref=extraction_ref,
                        response_chars=len(reply.content), candidate_chars=None,
                        draft_chars=len(rtl_draft), reason=extracted.reason,
                        rejection=response_feedback)
                    if reply.finish_reason == "length" and not rtl_draft:
                        stop = "incomplete_generation"
                        break
                    if self.model.name == "mock-contract-only":
                        stop = "mock_contract_only"
                        break
                    continue
                generation_record = {"model_name": reply.model,
                                     "model_version": "provider-unspecified",
                                     "parameters": {"temperature": 0.0,
                                                    "max_tokens": call_max_tokens,
                                                    "timeout_s": actual_timeout},
                                     "response_chars": len(reply.content),
                                     "context_manifest": measured_context,
                                     "prompt": json.dumps(context, ensure_ascii=False),
                                     "method": "model"}
                response_chars = len(reply.content)
                guidance_ids = list(prompt_bundle.guidance_ids)
            candidate = extracted.source
            response_feedback = ""
            rejected_response = ""
            rtl_draft = ""
            duplicate_feedback = None
            events.emit(
                "extract_rtl", "result", round=round_number, rc=0,
                stage=stage_name, repair=repair_call,
                response_format=extracted.response_format,
                extraction_status=extracted.status, extraction_ref=extraction_ref,
                draft_chars=0, reason=extracted.reason,
                response_chars=response_chars, candidate_chars=len(candidate))
            digest = hashlib.sha256(candidate.encode()).hexdigest()
            if digest in observed:
                duplicate_count += 1
                repeated_record = next(item for item in archive.summary["attempts"]
                                       if item["candidate_hash"] == digest)
                retry_duplicate = (duplicate_count == 1 and parent_attempt is not None
                                   and round_number < self.limits.rounds
                                   and not (repair_observation or {}).get("warning_review_codes"))
                events.emit("candidate_duplicate", "result", round=round_number,
                            sha256=digest, duplicate_count=duplicate_count,
                            repeated_attempt_id=repeated_record["attempt_id"],
                            parent_attempt_id=(f"attempt_{parent_attempt:03d}"
                                               if parent_attempt is not None else None),
                            retry=retry_duplicate,
                            observation_ref=(repair_observation or {}).get("archive_ref"))
                if not retry_duplicate:
                    stop = "repeated_candidate"
                    break
                assert parent_record is not None and repair_observation is not None
                duplicate_feedback = {
                    "parent_attempt_id": parent_record["attempt_id"],
                    "parent_candidate_hash": "sha256:" + parent_record["candidate_hash"],
                    "repeated_attempt_id": repeated_record["attempt_id"],
                    "repeated_candidate_hash": "sha256:" + digest,
                    "observation_ref": repair_observation["archive_ref"],
                }
                # The next round reloads the failed parent and its original observation.
                # This retry consumes the existing round budget, never a new allowance.
                continue
            observed.add(digest)
            staging = output.write("candidate.sv", candidate)
            basis = {"source_hashes": [item["content_hash"] for item in sources],
                     "problem_definition_ref": "state/problem-definition.json",
                     "assumption_ids": [item["id"] for item in problem.get("ambiguities", [])
                                        if item.get("assumption")],
                     "guidance_ids": guidance_ids}
            repair_record = None
            if parent_attempt is not None:
                assert repair_observation is not None
                next_attempt = len(archive.summary["attempts"]) + 1
                parent_code = archive.attempt_path(parent_attempt).read_bytes().decode("utf-8")
                source_diff = "".join(difflib.unified_diff(
                    parent_code.splitlines(keepends=True), candidate.splitlines(keepends=True),
                    fromfile=f"attempt_{parent_attempt:03d}", tofile=f"attempt_{next_attempt:03d}",
                    n=2))
                repair_record = {
                    "observation_ref": (observations.get(parent_attempt) or
                                        static_observations.get(parent_attempt, {})).get("archive_ref"),
                    "repair_index": round_number - 1,
                    "method": "declaration_tool" if tool_used else "model",
                    "response_format": extracted.response_format,
                    "affected_requirement_ids": affected_requirement_ids(
                        repair_observation, problem),
                    "change_summary": source_diff[:8000],
                    "change_summary_truncated": len(source_diff) > 8000,
                }
            attempt = archive.add_attempt(
                rtl=[staging], parent_attempt=parent_attempt,
                origin="repair" if parent_attempt is not None else "initial_generation",
                basis=basis,
                repair=repair_record,
                generation={**generation_record,
                            "response_format": extracted.response_format,
                            "reconstructed_candidate_chars": len(candidate)})
            attempt_record = archive.summary["attempts"][attempt - 1]
            if attempt_record["candidate_hash"] != digest:
                raise ValueError("Archived candidate hash differs from generated RTL")
            archived_source = archive.attempt_path(attempt)
            events.emit("archive", "result", round=round_number, attempt=attempt,
                        sha256=digest)
            persist_state(state)

            candidate_handoff = json.loads(
                (archive.path / attempt_record["directory"] / "candidate-attempt.json").read_text(
                    encoding="utf-8"))
            candidate_next = advance(code_stage, candidate_handoff)
            if candidate_next == "candidate_selection":
                stop = "candidate_routed_to_selection"
                break
            if candidate_next != "static_check":
                raise ValueError(f"Unsupported transition from {code_stage} to {candidate_next}")
            use_stage(candidate_next)
            static_started = time.monotonic()
            archived_code = archived_source.read_bytes().decode("utf-8")
            (standalone, interface_result, arithmetic_result,
             counter_result) = review_text(
                archived_code, prompt, interface, top,
                features=problem.get("retrieval_features", []))
            semantic_results = ()
            if standalone.status != "failed":
                source_result = None
                if self.source_checker is not None:
                    events.emit("check_slang", "started", round=round_number)
                    checked = self.source_checker(
                        archived_source, top=top, timeout=max(0.0, min(10.0, remaining())))
                    events.result("check_slang", checked, round=round_number)
                    source_result = checked
                    if checked.status != "passed":
                        # Do not derive requirement diagnoses from a source that
                        # has not completed compilation successfully.
                        interface_result = arithmetic_result = counter_result = None
                semantic_results = review_semantics(
                    archived_code, prompt, top,
                    features=problem.get("retrieval_features", []),
                    source_result=source_result)
            observation = static_observation(attempt_record["attempt_id"], digest,
                                             standalone, interface_result,
                                             arithmetic_result=arithmetic_result,
                                             counter_result=counter_result,
                                             semantic_results=semantic_results,
                                              source=archived_code)
            bind_observation_requirements(observation, problem)
            observation["archive_ref"] = archive.add_static_observation(attempt, observation)
            static_observations[attempt] = observation
            persist_state(state)
            events.result("check_standalone", standalone, round=round_number)
            if interface_result is not None:
                events.result("check_interface", interface_result, round=round_number)
            if arithmetic_result is not None:
                events.result("check_saturating_add_width", arithmetic_result,
                              round=round_number)
            if counter_result is not None:
                events.result("check_counter_transition_pulse", counter_result,
                              round=round_number)
            for check_name, check_result in semantic_results:
                if check_name == "slang":
                    continue  # Already recorded at the process boundary.
                events.result("check_" + check_name, check_result,
                              round=round_number)
            static_next = advance("static_check", observation, round_number)
            static_elapsed = max(time.monotonic() - static_started, 0)
            measured_check_elapsed = max(measured_check_elapsed, static_elapsed)
            if static_next not in ("vivado_verification", "error_memory_retrieval", "candidate_repair", "candidate_selection"):
                raise ValueError(f"Unsupported transition from static_check to {static_next}")
            if static_next != "vivado_verification":
                feedback = "\n".join(gate["summary"] for gate in observation["gates"]
                                     if gate["status"] != "passed")
                if static_next == "candidate_repair":
                    parent_attempt = attempt
                    repair_observation = observation
                    continue
                if static_next == "error_memory_retrieval":
                    use_stage(static_next)
                    current_guidance = self._retrieve_error_guidance(
                        observation, attempt=attempt, problem=problem, catalog=catalog,
                        snapshot=snapshot, state=state, archive=archive,
                        persist_state=persist_state)
                    parent_attempt = attempt
                    repair_observation = observation
                    continue
                stop = "static_" + observation["status"]
                break
            # Routing chooses a stage, never execution or publication eligibility.
            diagnostic_only = (observation.get("status") == "unknown"
                               and observation.get("eligible_for_diagnostics") is True)
            if not diagnostic_only and (observation.get("status") != "passed"
                                        or observation.get("eligible_for_vivado") is not True):
                raise ValueError("Vivado route requires a passed, eligible static observation")
            if diagnostic_only and self.interface_diagnoser is None:
                events.emit("interface_diagnostics", "skipped", round=round_number,
                            reason="No compile/elaborate diagnostic capability configured")
                stop = "static_unknown"
                break
            if diagnostic_only and (round_number >= self.limits.rounds
                                    or remaining() <= self.limits.repair_verification_reserve_s):
                events.emit("interface_diagnostics", "skipped", round=round_number,
                            reason="No remaining repair round or diagnostic budget")
                stop = "static_unknown"
                break
            if remaining() <= 0:
                stop = "deadline"
                break

            diagnostic_deadline = None
            if diagnostic_only and self.limits.dynamic_budget:
                code_tokens = (self.token_counter.count_text(candidate) if self.token_counter
                               else len(candidate.encode("utf-8")))
                rate = (measured_tokens / measured_seconds if measured_seconds
                        else self.limits.decode_tokens_per_s)
                output_seconds = self.limits.reserve_output_tokens(code_tokens) / rate
                check_seconds = max(self.limits.verification_reserve_s, measured_check_elapsed)
                thinking_seconds = (0 if getattr(self.model, 'enable_thinking', None) is False
                                    else self.limits.min_thinking_budget_tokens / rate)
                repair_reserve = (output_seconds + thinking_seconds
                                  + self.limits.prefill_allowance_s + check_seconds)
                required_seconds = INTERFACE_DIAGNOSTIC_ESTIMATE_S + repair_reserve
                diagnostic_deadline = work_deadline - repair_reserve
                # Work time already excludes publication; the next model call
                # will recompute thinking from the time actually left.
                if remaining() < required_seconds:
                    stop = "repair_budget_exhausted"
                    events.emit("interface_diagnostics", "skipped", round=round_number,
                                reason=stop, remaining_s=remaining(), required_s=required_seconds,
                                diagnostic_estimate_s=INTERFACE_DIAGNOSTIC_ESTIMATE_S,
                                output_estimate_s=output_seconds,
                                thinking_reserve_s=thinking_seconds,
                                verification_reserve_s=check_seconds)
                    break
            elif diagnostic_only:
                diagnostic_deadline = min(
                    time.monotonic() + REPAIR_COMPILE_TIMEOUT_CAP_S,
                    work_deadline - self.limits.repair_verification_reserve_s)

            use_stage(static_next)
            persist_state(state)
            allow_latches = "level_sensitive_storage" in problem["retrieval_features"]
            verification_deadline = (min(work_deadline,
                                         time.monotonic() + self.limits.verification_timeout_s)
                                     if self.limits.verification_timeout_s else work_deadline)
            if diagnostic_deadline is not None:
                verification_deadline = min(verification_deadline, diagnostic_deadline)
            verification_plan = self._verification_plan(
                attempt_record=attempt_record, digest=digest, top=top,
                allow_latches=allow_latches,
                remaining_s=verification_deadline - time.monotonic(),
                diagnostic_only=diagnostic_only)
            archive.write_record(
                f"attempts/attempt_{attempt:03d}/verification-plan.json", verification_plan)
            if remaining() <= 0:
                stop = "deadline"
                break
            diagnostic_timeout = None
            if diagnostic_only:
                diagnostic_timeout = min(verification_plan["total_timeout"],
                                         verification_deadline - time.monotonic())
                if diagnostic_timeout <= 0:
                    stop = "static_unknown"
                    break
            events.emit("verify_candidate", "started", round=round_number)
            verification_started = time.monotonic()
            tool_timeout = min(remaining(), verification_deadline - time.monotonic())
            if tool_timeout <= 0:
                stop = "deadline"
                break
            result: ToolResult
            if diagnostic_only:
                assert diagnostic_timeout is not None and self.interface_diagnoser is not None
                diagnostic_timeout = min(diagnostic_timeout,
                                         tool_timeout)
                if diagnostic_timeout <= 0:
                    stop = "static_unknown"
                    break
                result = self.interface_diagnoser(
                    archived_source, top=top, timeout=diagnostic_timeout)
            else:
                # The native and bridged DUT verifier share the full-flow policy.
                # Preserve custom verifiers' default call shape for non-latch tasks.
                policy = {"allow_latches": True} if allow_latches else {}
                result = self.verifier(archived_source, top=top, timeout=tool_timeout, **policy)
                if result.status == "unavailable":
                    retry_cause = verification_observation(
                        attempt_record["attempt_id"], digest, result, source=archived_code)
                    retry_timeout = min(remaining(), verification_deadline - time.monotonic())
                    if (retry_cause["cause"]["owner"] in ("environment", "license")
                            and not any(issue.get("owner") == "candidate"
                                        for issue in retry_cause.get("issues", []))
                            and not any(issue.get("kind") in ("cleanup", "process_termination")
                                        for issue in retry_cause.get("issues", []))
                            and not any(stage.get("cleanup_error") for stage in
                                        result.evidence.get("report", {}).get("stages", []))
                            and retry_timeout > self.limits.reserve_s):
                        # One retry of the same source, inside the original verification
                        # deadline. It neither generates a candidate nor consumes a round.
                        report_before_retry = result.evidence.get("report")
                        if report_before_retry:
                            archive.add_vivado_result(attempt, report_before_retry, before_retry=True)
                        archive.write_record(
                            f"attempts/attempt_{attempt:03d}/verification-retry.json",
                            {"status": result.status, "summary": result.summary,
                             "cause": retry_cause["cause"]})
                        events.result("verify_candidate", result, round=round_number,
                                      environment_retry_pending=True)
                        retry_timeout = min(remaining(), verification_deadline - time.monotonic())
                        if retry_timeout > self.limits.reserve_s:
                            events.emit("verify_candidate", "started", round=round_number,
                                        environment_retry=1)
                            result = self.verifier(
                                archived_source, top=top, timeout=retry_timeout, **policy)
            result, report, verification_ref = self._retain_verification_result(
                result, verification_plan=verification_plan, attempt=attempt,
                attempt_record=attempt_record, archive=archive)
            verification_elapsed = time.monotonic() - verification_started
            last_verification_elapsed = max(verification_elapsed, 0)
            measured_check_elapsed = max(
                measured_check_elapsed, static_elapsed + last_verification_elapsed)
            vivado_observation = verification_observation(attempt_record["attempt_id"],
                                                          digest, result,
                                                          plan_id=verification_plan["plan_id"],
                                                          source=archived_code)
            vivado_observation["source_diagnostics"] = [
                gate for gate in observation["gates"] if gate["name"] == "slang"]
            if diagnostic_only:
                vivado_observation["purpose"] = "interface_diagnostics"
                if result.status == "unknown":
                    vivado_observation["cause"] = {
                        "owner": "tool", "kind": "interface_unconfirmed",
                        "retryable": False, "actionable": False}
                vivado_observation["scope"]["not_established"] = [
                    "public_interface", "synthesis", "functional_behavior",
                    "timing_closure", "bitstream", "hardware"]
            bind_observation_requirements(vivado_observation, problem)
            if (result.status == "passed" and observation.get("status") == "passed"
                    and not warning_review_used and round_number < self.limits.rounds
                    and remaining() > max(self.limits.verification_reserve_s,
                                          self.limits.repair_verification_reserve_s,
                                          verification_elapsed)):
                codes = sorted({d["code"] for d in model_slang_warnings(vivado_observation, candidate)
                                if d.get("code") in routing.WARNING_REVIEW_CODES})
                if codes:
                    vivado_observation["warning_review_codes"] = codes
                    warning_review_used = True
                    events.emit("warning_review", "requested", round=round_number, codes=codes)
            vivado_observation["artifact_manifest_ref"] = verification_ref
            vivado_observation["archive_ref"] = archive.add_verification_observation(
                attempt, vivado_observation)
            observations[attempt] = vivado_observation
            verification = vivado_observation["outcome"]
            persist_state(state)
            for stage in (report or {}).get("stages", []):
                events.emit(stage.get("name", "vivado_stage"), "result",
                            round=round_number, rc=stage.get("returncode"),
                            log=stage.get("log"), success=stage.get("success", False),
                            timed_out=stage.get("timed_out", False))
            events.result("verify_candidate", ToolResult(
                result.status, result.summary, result.retryable,
                {"result_file": result.evidence.get("result_file")}), round=round_number,
                elapsed_s=verification_elapsed)
            if result.status == "passed":
                selected_number = attempt
                selected_verified = True
                verification = "dut_checks_passed_function_unverified"
            verification_next = advance("vivado_verification", vivado_observation, round_number)
            if verification_next == "candidate_selection":
                if result.status == "passed":
                    stop = "checks_passed"
                else:
                    stop = "verification_" + result.status
                    verification = result.status
                break
            if verification_next == "candidate_repair":
                if vivado_observation.get("warning_review_codes"):
                    feedback = ""
                    current_guidance = {}
                else:
                    feedback = result.summary
                parent_attempt = attempt
                repair_observation = vivado_observation
                continue
            if verification_next == "error_memory_retrieval":
                use_stage(verification_next)
                current_guidance = self._retrieve_error_guidance(
                    vivado_observation, attempt=attempt, problem=problem, catalog=catalog,
                    snapshot=snapshot, state=state, archive=archive,
                    persist_state=persist_state)
                feedback = result.summary
                parent_attempt = attempt
                repair_observation = vivado_observation
                continue
            raise ValueError(f"Unsupported transition from vivado_verification to {verification_next}")

        use_stage("candidate_selection")
        persist_state(state)
        (selected_number, selected, verification, unverified_publication,
         selection) = self._publish_selection(
             selected_number=selected_number, selected_verified=selected_verified,
             observations=observations,
             static_observations=static_observations, archive=archive, output=output,
             stop=stop, snapshot=snapshot, invoked=invoked,
             retrieved_memory_ids=state["retrieved_memory_ids"],
             verification=verification, context_failure=context_failure)
        state["selection"] = "final/selection-record.json"
        state["phase"] = "selected"
        persist_state(state)

        after_selection = advance("candidate_selection", selection)
        if after_selection not in ("experience_extraction", "complete"):
            raise ValueError(f"Unsupported transition from candidate_selection to {after_selection}")
        extraction = self._build_experience_record(
            should_extract=(after_selection == "experience_extraction"
                            and remaining(hard=True) > 0),
            after_selection=after_selection, problem=problem, archive=archive,
            observations=observations, static_observations=static_observations,
            selected_number=selected_number, selected_verified=selected_verified,
            selected=selected, retrieved_memory_ids=state["retrieved_memory_ids"],
            state=state, use_stage=use_stage, persist_state=persist_state,
            events=events)
        terminal_stage = (after_selection if after_selection == "complete"
                          else advance("experience_extraction", extraction))
        if terminal_stage != "complete":
            raise ValueError(f"Unsupported transition from experience_extraction to {terminal_stage}")
        history_ref = archive.record_solve_history(events.path, stop_reason=stop)
        state["history_ref"] = history_ref
        state["phase"] = terminal_stage
        state["status"] = "complete"
        persist_state(state)

        summary = {"schema_version": 2, "stop_reason": stop,
                   "skills_enabled": self.skills_enabled,
                   "selected_attempt": selected_number, "verification": verification,
                   "official_level": None,
                   "unverified_publication": unverified_publication,
                   "solution_sha256": hashlib.sha256(selected.encode()).hexdigest(),
                   "elapsed_s": time.monotonic() - started, "archive": str(archive.path),
                   "selection_record": "final/selection-record.json",
                   "history_record": history_ref,
                   "experience_extraction": {"status": extraction["status"],
                                               "ref": extraction["storage_ref"]},
                   "invoked_skills": [item["name"] for item in invoked],
                   "knowledge_snapshot": snapshot}
        if context_failure is not None:
            summary["failure"] = context_failure
        output.write("solve-result.json", json.dumps(summary, indent=2))
        events.emit("agent", "finished", **summary)
        return summary
