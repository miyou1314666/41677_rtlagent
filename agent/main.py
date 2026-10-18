"""Single-task competition entry point. Run with python3 -B -m agent.main."""

import argparse
import json
import math
import os
from pathlib import Path
import signal
import tempfile
import time
import traceback
import uuid

from agent import bootstrap, config
from agent.run.workspace import Workspace
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.run.publication import published_selection
from agent.run.experience_review import (
    CandidateStoreError,
    DEFAULT_REVIEW_ROOT,
    collect_run_candidates,
)

# 任务超时与外部中断信号处理
class Cancelled(BaseException):
    """The caller cancelled, or the solve wall-clock timer expired."""


def _cancel(signum, frame):
    raise Cancelled("Solve cancelled or deadline reached")


def _record_candidate_collection(output: Workspace, archive: RunArtifacts | None,
                                 review_root: Path) -> None:
    """Collect one completed run without changing its published solution."""
    if archive is None:
        return
    try:
        collection = collect_run_candidates(archive.path, review_root)
    except (CandidateStoreError, OSError, TypeError) as exc:
        collection = {
            "schema_version": 1,
            "status": "blocked",
            "candidate_catalog_ref": str(
                Path(review_root).expanduser().resolve() / "candidates.json"),
            "counts": {},
            "error": type(exc).__name__,
        }
    try:
        result_path = output.path("solve-result.json")
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if isinstance(result, dict):
            result["experience_candidate_collection"] = collection
            output.write("solve-result.json", json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError):
        pass


def _retain_interruption(events: Events, archive: RunArtifacts | None, *,
                         exception: BaseException, stop_reason: str, cancelled=False,
                         publication_preserved: bool | None = None) -> dict:
    """Best-effort evidence only; never replace the primary error or publication.

    State describes the last persisted phase, not necessarily the throwing line.
    Stack locations carry no source text or locals; diagnostic text goes through
    Events redaction and byte bounds. The result only contains metadata/links.
    """
    failure = {"exception_type": type(exception).__name__,
               "last_recorded_phase": None, "last_attempt_id": None}
    if archive is not None:
        try:
            state = json.loads((archive.path / "state/solve-state.json").read_text(encoding="utf-8"))
            phase = state.get("phase")
            if isinstance(phase, str):
                failure["last_recorded_phase"] = phase
        except (OSError, ValueError, AttributeError):
            pass
        try:
            if archive.summary["attempts"]:
                failure["last_attempt_id"] = archive.summary["attempts"][-1]["attempt_id"]
        except (KeyError, TypeError, AttributeError):
            pass
    try:
        project_root = Path(__file__).resolve().parents[1]
        stack = []
        for frame in traceback.extract_tb(exception.__traceback__)[-8:]:
            path = Path(frame.filename).resolve()
            stack.append({"file": (path.relative_to(project_root).as_posix()
                                   if path.is_relative_to(project_root) else path.name),
                          "line": frame.lineno, "function": frame.name})
        events.emit("agent", "cancelled" if cancelled else "error", **failure,
                    error=str(exception), stack=stack,
                    **({"publication_preserved": publication_preserved}
                       if publication_preserved is not None else {}),
                    **({"reason": "signal_or_deadline"} if cancelled else {}))
        failure["event_seq"] = events.sequence
    except Exception as diagnostic_error:
        failure["event_error_type"] = type(diagnostic_error).__name__
    if archive is not None:
        try:
            failure["history_record"] = archive.record_solve_history(
                events.path, stop_reason=stop_reason, interrupted=True)
        except Exception as history_error:
            failure["history_error_type"] = type(history_error).__name__
    return failure


def main(argv=None):
    entry_started = time.monotonic()
    # 命令行参数解析与输入输出路径校验
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--experience-review-root", type=Path, default=None,
                        help=("candidate review directory; defaults to "
                              "FODEX_EXPERIENCE_REVIEW_ROOT or repository/experience-review"))
    args = parser.parse_args(argv)
    configured_review_root = args.experience_review_root or os.environ.get(
        "FODEX_EXPERIENCE_REVIEW_ROOT")
    review_root = (Path(configured_review_root) if configured_review_root
                   else DEFAULT_REVIEW_ROOT)
    source, destination = args.input.resolve(), args.output.resolve()
    if destination == source or source.is_relative_to(destination) or destination.is_relative_to(source):
        parser.error("Input and output directories must be separate, non-nested roots")
    destination.mkdir(parents=True, exist_ok=True)

    # 输出工作区初始化与历史结果隔离
    output = Workspace(destination)
    previous_id = uuid.uuid4().hex
    for name in ("trace.jsonl", "solve-result.json"):
        previous = output.path(name)
        if previous.exists():
            archived_name = f"{previous.stem}-previous-{previous_id}{previous.suffix}"
            previous.rename(output.path(archived_name))
    # Reusing an output directory must not leak a previous solve's answer.
    output.write("solution.v", "")
    trace = output.path("trace.jsonl")
    events = Events(trace)
    previous_handlers = {}
    alarm_armed = False
    archive = None
    runtime = None
    scratch = None
    previous_eda = os.environ.get("EDA_TMP")
    try:
        # 读取环境变量预算限制并注册高精度硬超时闹钟
        limits = config.limits_from_env()
        hard_deadline = entry_started + limits.deadline_s
        inherited_value = os.environ.get("FODEX_HARD_DEADLINE_MONOTONIC")
        if inherited_value is not None:
            inherited_deadline = float(inherited_value)
            if not math.isfinite(inherited_deadline):
                raise ValueError("Invalid inherited deadline")
            hard_deadline = min(hard_deadline, inherited_deadline)
        for name in ("SIGTERM", "SIGINT"):
            number = getattr(signal, name)
            previous_handlers[number] = signal.signal(number, _cancel)
        if hasattr(signal, "setitimer"):
            previous_handlers[signal.SIGALRM] = signal.signal(signal.SIGALRM, _cancel)
            # Interrupt blocking work before the publication reserve is spent.
            signal.setitimer(signal.ITIMER_REAL,
                            max(hard_deadline - limits.reserve_s - time.monotonic(), 0.001))
            alarm_armed = True

        # 读取题目要求并初始化模型客户端与工具链
        events.emit("read_task", "started")
        task = Workspace(source)
        prompt = task.read("prompt.txt")
        interface = task.read("interface.txt") if task.path("interface.txt").is_file() else ""
        if not prompt.strip():
            raise ValueError("prompt.txt is empty")
        events.emit("read_task", "result", rc=0)
        if previous_eda:
            Path(previous_eda).mkdir(parents=True, exist_ok=True)
        scratch = tempfile.TemporaryDirectory(prefix="fodex-task-", dir=previous_eda)
        os.environ["EDA_TMP"] = scratch.name
        runtime = bootstrap.build_runtime(limits)

        # 构建运行归档并启动核心求解引擎
        archive = RunArtifacts(destination / "runs", uuid.uuid4().hex,
                               {"problem": prompt, "interface": interface})
        runtime.solve(
            prompt=prompt, interface=interface, output=output, events=events, archive=archive,
            hard_deadline=hard_deadline)

    # 异常安全兜底与比赛契约保护
    except Cancelled as exc:
        if alarm_armed:
            # SIGTERM may arrive before the work alarm. Replace that pending
            # alarm with the hard boundary so recovery gets the reserved time.
            signal.setitimer(signal.ITIMER_REAL,
                            max(hard_deadline - time.monotonic(), 0.001))
        publication = published_selection(output, archive.path if archive else None)
        recovery_error = None
        recovered = False
        if publication is None and runtime is not None and archive is not None:
            try:
                runtime.recover_publication(archive=archive, output=output)
            except (Exception, Cancelled) as error:
                # One recovery attempt only. A second cancellation must not
                # erase an atomic output that already matches its record.
                recovery_error = type(error).__name__
            publication = published_selection(output, archive.path if archive else None)
            recovered = publication is not None
        if publication is None:
            output.write("solution.v", "")
        failure = _retain_interruption(
            events, archive, exception=exc, stop_reason="cancelled", cancelled=True,
            publication_preserved=publication is not None)
        if recovery_error is not None:
            failure["publication_recovery_error"] = recovery_error
        output.write("solve-result.json", json.dumps({
            "stop_reason": "cancelled", "official_level": None, "failure": failure,
            "archive": str(archive.path) if archive else None,
            "history_record": failure.get("history_record"),
            "publication_preserved": publication is not None,
            "publication_recovered": recovered,
            "selected_attempt": archive.summary["selected_attempt"] if publication else None,
            "unverified_publication": (
                publication["selection"]["unverified_publication"] if publication else False),
            "selection_record": (str(archive.path / "final/selection-record.json")
                                 if publication is not None and archive is not None else None)}))
    except Exception as exc:
        publication = published_selection(output, archive.path if archive else None)
        stop_reason = "post_publication_error" if publication else "error"
        failure = _retain_interruption(events, archive, exception=exc, stop_reason=stop_reason)
        if publication is None:
            output.write("solution.v", "")
        output.write("solve-result.json", json.dumps({
            "stop_reason": stop_reason,
            "exception_type": type(exc).__name__,
            "failure": failure, "archive": str(archive.path) if archive else None,
            "history_record": failure.get("history_record"),
            "publication_preserved": publication is not None,
            "selection_record": (str(archive.path / "final/selection-record.json")
                                 if publication and archive is not None else None)}))

    # 恢复系统信号与清理运行资源
    finally:
        if alarm_armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
        _record_candidate_collection(output, archive, review_root)
        events.close()
        if scratch is not None:
            try:
                scratch.cleanup()
            finally:
                if previous_eda is None:
                    os.environ.pop("EDA_TMP", None)
                else:
                    os.environ["EDA_TMP"] = previous_eda
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
