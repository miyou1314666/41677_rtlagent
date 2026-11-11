"""Publish terminal jobs as complete, immutable handoff snapshots.

Execution state stays in Store and the original workspace. This module owns only
the derived delivery directory and its generated index.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import uuid
from urllib.parse import quote

from fodex_trylo.locking import file_lock
from fodex_trylo.outcome import read_outcome
from fodex_trylo.workspace import JobWorkspace


PUBLISHER = "fodex-trylo"
SCHEMA_VERSION = 1
INDEX_MARKER = "<!-- fodex-trylo-results-index:v1 -->"
DISPLAY_TIMEZONE = timezone(timedelta(hours=8), "Asia/Shanghai")
TERMINAL_STATUSES = frozenset({"completed", "failed", "timed_out"})


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _reparse_point(path: Path) -> bool:
    info = path.lstat()
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _safe_title(title: str, identifier: str) -> str:
    title = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", "_", title)
    title = re.sub(r"\s+", " ", title).strip(" ._")[:48].rstrip(" ._")
    if not title:
        return "任务-" + identifier[:8]
    if title.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        return "任务-" + title
    return title


def _markdown(value) -> str:
    text = html.escape(str(value), quote=False).replace("\r", " ").replace("\n", " ")
    return re.sub(r"([\\`*_\[\]!|])", r"\\\1", text)


def _created_at(value) -> datetime:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("A finite job creation timestamp is required")
    return datetime.fromtimestamp(value, DISPLAY_TIMEZONE)


def _read_metadata(directory: Path) -> dict | None:
    path = directory / "result.json"
    if not path.is_file() or _reparse_point(path):
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(value, dict) or value.get("publisher") != PUBLISHER or value.get("schema_version") != SCHEMA_VERSION:
        return None
    return value


def _snapshot(source: Path, destination: Path) -> None:
    """Copy every ordinary file and empty directory; refuse links or changing files."""
    def walk_error(error):
        raise error

    destination.mkdir()
    for base, directories, files in os.walk(source, followlinks=False, onerror=walk_error):
        current = Path(base)
        if _reparse_point(current) or not current.resolve().is_relative_to(source):
            raise ValueError("Workspace links and junctions cannot be published")
        target = destination / current.relative_to(source)
        target.mkdir(exist_ok=True)
        for name in directories:
            path = current / name
            if _reparse_point(path) or not path.resolve().is_relative_to(source):
                raise ValueError("Workspace links and junctions cannot be published")
            (target / name).mkdir(exist_ok=True)
        for name in files:
            path = current / name
            if _reparse_point(path) or not path.resolve().is_relative_to(source):
                raise ValueError("Workspace links and junctions cannot be published")
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError("Workspace contains a non-regular evidence file")
            before = file_digest(path)
            copied = target / name
            shutil.copy2(path, copied)
            if before != file_digest(path) or before != file_digest(copied):
                raise RuntimeError("Workspace changed during result publication")


def _conclusion(job: dict, summary: dict) -> str:
    if job["backend"] == "mock":
        return "模拟通信结果，不能作为 RTL 实现或验证证据"
    if not summary["candidate_available"]:
        return "未生成可交付 RTL；功能正确性未验证"
    if summary.get("verification") == "dut_checks_passed_function_unverified":
        return "DUT 工具检查通过；未执行功能仿真，功能正确性未验证"
    if summary.get("unverified_publication") is True:
        return "已发布未验证候选；功能正确性未验证"
    return "已生成候选代码；功能正确性未验证"


def _report(job: dict, metadata: dict) -> str:
    summary = metadata["summary"]
    created = metadata["created_at"]
    lines = [f"# {_markdown(metadata['title'])}", "", _conclusion(job, summary) + "。", "",
             "| 项目 | 记录 |", "| --- | --- |",
             f"| 任务编号 | `{job['id']}` |", f"| 提交时间 | {created} |",
             f"| 执行状态 | {_markdown(job['status'])} |",
             f"| 后端 | {_markdown(job['backend'])} |",
             f"| 停止原因 | {_markdown(summary.get('stop_reason') or '未提供')} |",
             f"| 验证范围 | {_markdown(summary.get('verification') or '未提供')} |",
             "| 功能正确性 | 未验证 |", "| 官方等级或分数 | 未提供 |"]
    if job.get("error"):
        lines.append(f"| 执行错误 | {_markdown(job['error'])} |")
    for name in ("report_error", "source_error"):
        if summary.get(name):
            lines.append(f"| 产物读取说明 | {_markdown(summary[name])} |")
    lines.extend(["", "## 文件入口", ""])
    if summary["candidate_available"]:
        lines.append("- [solution.v](solution.v)：发布时的候选代码副本。")
    lines.extend(["- [data](data/)：完整运行工作区快照，保留输入、调用、候选、失败、工具日志和原始报告。",
                  "- [result.json](result.json)：汇总、来源映射、相对路径和 SHA-256 文件清单。", "",
                  "`completed` 表示执行进程结束，不代表 RTL 功能正确。原始记录中的历史绝对路径原样保留；",
                  "它们来自工作区，交付快照对应内容位于 `data/`。本目录不会因重复发布被自动覆盖。", ""])
    return "\n".join(lines)


class ResultPublisher:
    def __init__(self, root: Path, lock_path: Path):
        self.root = root.resolve()
        self.lock_path = lock_path.resolve()

    def _published(self):
        if not self.root.exists():
            return []
        records = []
        for directory in self.root.iterdir():
            if directory.name.startswith(".") or not directory.is_dir() or _reparse_point(directory):
                continue
            value = _read_metadata(directory)
            if value is not None:
                records.append((directory, value))
        return records

    def _check_index_owner(self):
        index = self.root / "README.md"
        if index.exists():
            if _reparse_point(index):
                raise FileExistsError("Result index must not be a link")
            try:
                owned = index.read_text(encoding="utf-8").startswith(INDEX_MARKER)
            except (OSError, UnicodeError):
                owned = False
            if not owned:
                raise FileExistsError("Refusing to overwrite a user-owned results README.md")

    def _write_index(self):
        self._check_index_owner()
        lines = [INDEX_MARKER, "# 任务结果", "", "每项结果包含中文说明、候选代码（如有）和完整原始记录。执行结束不等于功能验证通过。", "",
                 "| 时间 | 任务 | 执行状态 | 结果说明 |", "| --- | --- | --- | --- |"]
        for directory, metadata in sorted(self._published(), key=lambda item: item[0].name, reverse=True):
            summary = metadata.get("summary")
            if not isinstance(summary, dict):
                summary = {}
            label = "模拟结果" if metadata.get("backend") == "mock" else "有候选" if summary.get("candidate_available") else "无候选"
            destination = quote(directory.name + "/结果说明.md")
            lines.append(f"| {_markdown(metadata.get('created_at', ''))} | [{_markdown(metadata.get('title', directory.name))}]({destination}) | {_markdown(metadata.get('status', ''))} | {label} |")
        lines.append("")
        temporary = self.root / (".index-" + uuid.uuid4().hex + ".tmp")
        temporary.write_text("\n".join(lines), encoding="utf-8")
        temporary.replace(self.root / "README.md")

    def publish(self, job: dict, job_dir: Path) -> Path:
        if job.get("status") not in TERMINAL_STATUSES:
            raise ValueError("Only terminal jobs can be published")
        identifier = job.get("id", "")
        if not isinstance(identifier, str) or re.fullmatch(r"[a-f0-9]{32}", identifier) is None:
            raise ValueError("A valid job id is required")
        source = job_dir.resolve()
        # Acquiring a file lock may create its parent and file. Keep even that
        # write outside the engine evidence, including for idempotent calls.
        if self.lock_path == source or self.lock_path.is_relative_to(source):
            raise ValueError("Publication lock must be outside the original workspace")
        with file_lock(self.lock_path):
            self._check_index_owner()
            for previous, record in self._published():
                if record.get("job_id") == identifier:
                    self._write_index()
                    return previous
            source = source.resolve(strict=True)
            if not source.is_dir() or _reparse_point(job_dir):
                raise ValueError("Job workspace must be an ordinary directory")
            if self.root == source or self.root.is_relative_to(source) or source.is_relative_to(self.root):
                raise ValueError("Result root and job workspace must not overlap")
            created = _created_at(job.get("created"))
            title = job.get("title") or "任务-" + identifier[:8]
            if not isinstance(title, str):
                raise ValueError("Task title must be text")
            safe_title = _safe_title(title, identifier)
            sequence = job.get("sequence")
            number = f"{sequence:03d}" if type(sequence) is int and sequence > 0 else identifier[:8]
            destination = self.root / f"{created:%Y%m%d}_{number}_{safe_title}"
            self.root.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise FileExistsError("Refusing to overwrite another result directory")
            pending = self.root / ".pending"
            if pending.exists() and _reparse_point(pending):
                raise ValueError("Publication staging must not be a link")
            pending.mkdir(exist_ok=True)
            staged = pending / (identifier + "-" + uuid.uuid4().hex)
            staged.mkdir()
            # A failed staging directory is retained for diagnosis, never recursively deleted.
            _snapshot(source, staged / "data")
            summary = read_outcome(staged / "data")
            metadata = {
                "publisher": PUBLISHER, "schema_version": SCHEMA_VERSION,
                "job_id": identifier, "title": title, "status": job["status"],
                "backend": job["backend"], "mock": job["backend"] == "mock",
                "created_at": created.isoformat(),
                "published_at": datetime.now(DISPLAY_TIMEZONE).isoformat(),
                "source_workspace": str(source),
                "job": {name: job.get(name) for name in ("id", "nonce", "title", "sequence", "status", "created", "deadline", "error", "backend")},
                "summary": {name: value for name, value in summary.items() if name != "solution"},
                "paths": {"solution": "solution.v" if summary["candidate_available"] else None,
                          "report": "结果说明.md", "data": "data"},
            }
            if summary["candidate_available"]:
                shutil.copy2(JobWorkspace(staged / "data").solution, staged / "solution.v")
            (staged / "结果说明.md").write_text(_report(job, metadata), encoding="utf-8")
            metadata["files"] = {
                path.relative_to(staged).as_posix(): {"sha256": file_digest(path), "bytes": path.stat().st_size}
                for path in sorted(staged.rglob("*")) if path.is_file()
            }
            (staged / "result.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            staged.rename(destination)
            self._write_index()
            return destination
