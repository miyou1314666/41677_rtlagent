"""Single-task competition entry point. Run with python3 -B -m agent.main."""

import argparse
import hashlib
import json
from pathlib import Path
import signal
import time
import uuid

from agent import bootstrap, config
from agent.run.workspace import Workspace
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events

# 任务超时与外部中断信号处理
class Cancelled(BaseException):
    """The caller cancelled, or the solve wall-clock timer expired."""


def _cancel(signum, frame):
    raise Cancelled("Solve cancelled or deadline reached")


def _published_selection(output: Workspace, archive: RunArtifacts | None) -> dict | None:
    """Recognize only this run's completed publication when handling an error."""
    if archive is None:
        return None
    try:
        record = json.loads((archive.path / "final/selection-record.json").read_text(encoding="utf-8"))
        publication = record.get("publication", {})
        digest = hashlib.sha256(output.path("solution.v").read_bytes()).hexdigest()
        if (record.get("status") in ("published", "published_empty")
                and publication.get("output_ref") == "solution.v"
                and publication.get("output_hash") == "sha256:" + digest):
            return record
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def main(argv=None):
    # 命令行参数解析与输入输出路径校验
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    source, destination = args.input.resolve(), args.output.resolve()
    if destination == source or source.is_relative_to(destination) or destination.is_relative_to(source):
        parser.error("Input and output directories must be separate, non-nested roots")
    entry_started = time.monotonic()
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
    try:
        # 读取环境变量预算限制并注册高精度硬超时闹钟
        limits = config.limits_from_env()
        hard_deadline = entry_started + limits.deadline_s
        for name in ("SIGTERM", "SIGINT"):
            number = getattr(signal, name)
            previous_handlers[number] = signal.signal(number, _cancel)
        if hasattr(signal, "setitimer"):
            previous_handlers[signal.SIGALRM] = signal.signal(signal.SIGALRM, _cancel)
            signal.setitimer(signal.ITIMER_REAL, max(hard_deadline - time.monotonic(), 0.001))
            alarm_armed = True

        # 读取题目要求并初始化模型客户端与工具链
        events.emit("read_task", "started")
        task = Workspace(source)
        prompt = task.read("prompt.txt")
        interface = task.read("interface.txt") if task.path("interface.txt").is_file() else ""
        if not prompt.strip():
            raise ValueError("prompt.txt is empty")
        events.emit("read_task", "result", rc=0)
        runtime = bootstrap.build_runtime(limits)

        # 构建运行归档并启动核心求解引擎
        archive = RunArtifacts(destination / "runs", uuid.uuid4().hex,
                               {"problem": prompt, "interface": interface})
        runtime.solve(
            prompt=prompt, interface=interface, output=output, events=events, archive=archive,
            hard_deadline=hard_deadline)

    # 异常安全兜底与比赛契约保护
    except Cancelled:
        publication = _published_selection(output, archive)
        if publication is None:
            output.write("solution.v", "")
        events.emit("agent", "cancelled", reason="signal_or_deadline",
                    publication_preserved=publication is not None)
        output.write("solve-result.json", json.dumps({
            "stop_reason": "cancelled", "official_level": None,
            "publication_preserved": publication is not None,
            "selection_record": (str(archive.path / "final/selection-record.json")
                                 if publication is not None and archive is not None else None)}))
    except Exception as exc:
        # Exception text can contain credentials or server response bodies.
        events.emit("agent", "error", exception_type=type(exc).__name__)
        publication = _published_selection(output, archive)
        if publication is None:
            output.write("solution.v", "")
        output.write("solve-result.json", json.dumps({
            "stop_reason": "post_publication_error" if publication else "error",
            "exception_type": type(exc).__name__,
            "publication_preserved": publication is not None,
            "selection_record": (str(archive.path / "final/selection-record.json")
                                 if publication and archive is not None else None)}))

    # 恢复系统信号与清理运行资源
    finally:
        if alarm_armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
        events.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
