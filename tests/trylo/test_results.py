"""Local-only result delivery tests; no model, WSL or EDA execution."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import pytest

from fodex_trylo import results as results_module
from fodex_trylo.outcome import read_outcome
from fodex_trylo.results import INDEX_MARKER, ResultPublisher


CREATED = datetime(2026, 10, 27, 0, 15, tzinfo=timezone(timedelta(hours=8))).timestamp()


def job(**changes) -> dict:
    value = {"id": "a" * 32, "status": "completed", "created": CREATED,
             "backend": "wsl", "title": "加法器", "sequence": 12, "error": None}
    value.update(changes)
    return value


def write_workspace(root: Path, *, candidate: bytes = b"module top;\r\nendmodule\r\n", report=None) -> Path:
    root.mkdir()
    files = {
        "input/prompt.txt": "实现加法器，保留此原始需求。".encode(),
        "input/interface.txt": b"module top; endmodule",
        "config.json": json.dumps({"old_path": "E:/historical/work/output"}).encode(),
        "output/solution.v": candidate,
        "output/trace.jsonl": b'{"event":"failed_attempt"}\n',
        "output/runs/attempt_001/model/request.json": b'{"messages":[]}',
        "output/runs/attempt_001/model/response.txt": b"retained model response",
        "output/runs/attempt_001/failure/error.log": b"original tool failure",
        "output/runs/attempt_001/verification/vivado.log": b"tool evidence",
        "experience-review/notes.json": b'{"failure":"retained"}',
    }
    if report is None:
        report = {"stop_reason": "checks_passed", "verification": "dut_checks_passed_function_unverified",
                  "unverified_publication": False, "historical_path": "E:/historical/work/output/solution.v"}
    files["output/solve-result.json"] = report if isinstance(report, bytes) else json.dumps(report).encode()
    for name, content in files.items():
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
    (root / "empty-evidence").mkdir()
    return root


def tree_bytes(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*") if path.is_file()}


def publisher(tmp_path: Path) -> ResultPublisher:
    return ResultPublisher(tmp_path / "results", tmp_path / "locks" / "publish.lock")


def test_outcome_missing_files_has_no_inferred_execution_status(tmp_path):
    outcome = read_outcome(tmp_path)
    assert outcome == {"solution": "", "stop_reason": None, "verification": None,
                       "unverified_publication": None, "candidate_available": False,
                       "functional_correctness": "not_verified"}


@pytest.mark.parametrize("report", [b"{broken", b"[]", b"\xff"])
def test_corrupt_report_keeps_candidate_and_can_be_archived(tmp_path, report):
    source = write_workspace(tmp_path / "job", report=report)
    outcome = read_outcome(source)
    assert outcome["candidate_available"] is True
    assert outcome["functional_correctness"] == "not_verified"
    assert outcome["report_error"]
    result = publisher(tmp_path).publish(job(), source)
    metadata = json.loads((result / "result.json").read_text(encoding="utf-8"))
    assert metadata["summary"]["report_error"]
    assert (result / "data/output/solve-result.json").read_bytes() == report


def test_completed_snapshot_preserves_all_evidence_and_source_bytes(tmp_path):
    source = write_workspace(tmp_path / "job")
    original = tree_bytes(source)
    result = publisher(tmp_path).publish(job(), source)
    assert result.name == "20261027_012_加法器"
    assert tree_bytes(source) == original
    assert tree_bytes(result / "data") == original
    assert (result / "data/empty-evidence").is_dir()
    assert (result / "solution.v").read_bytes() == original["output/solution.v"]
    metadata = json.loads((result / "result.json").read_text(encoding="utf-8"))
    assert metadata["job_id"] == job()["id"]
    assert metadata["status"] == "completed"
    assert metadata["source_workspace"] == str(source.resolve())
    assert metadata["created_at"] == "2026-10-27T00:15:00+08:00"
    assert metadata["summary"]["verification"] == "dut_checks_passed_function_unverified"
    assert metadata["summary"]["functional_correctness"] == "not_verified"
    assert metadata["paths"] == {"solution": "solution.v", "report": "结果说明.md", "data": "data"}
    payload = tree_bytes(result)
    assert set(metadata["files"]) == set(payload) - {"result.json"}
    for name, record in metadata["files"].items():
        assert record == {"sha256": hashlib.sha256(payload[name]).hexdigest(), "bytes": len(payload[name])}
    report = (result / "结果说明.md").read_text(encoding="utf-8")
    assert "未执行功能仿真，功能正确性未验证" in report
    assert "执行进程结束，不代表 RTL 功能正确" in report
    index = (result.parent / "README.md").read_text(encoding="utf-8")
    assert index.startswith(INDEX_MARKER)
    assert "加法器" in index and "completed" in index


@pytest.mark.parametrize("status", ["failed", "timed_out"])
def test_failure_keeps_execution_error_and_full_evidence(tmp_path, status):
    source = write_workspace(tmp_path / "job", candidate=b"")
    result = publisher(tmp_path).publish(job(status=status, error="adapter unavailable"), source)
    metadata = json.loads((result / "result.json").read_text(encoding="utf-8"))
    assert metadata["status"] == status
    assert metadata["job"]["error"] == "adapter unavailable"
    assert metadata["summary"]["candidate_available"] is False
    assert metadata["paths"]["solution"] is None
    assert not (result / "solution.v").exists()
    assert (result / "data/output/runs/attempt_001/failure/error.log").read_bytes() == b"original tool failure"
    report = (result / "结果说明.md").read_text(encoding="utf-8")
    assert "adapter unavailable" in report and "未生成可交付 RTL" in report


@pytest.mark.parametrize("candidate", [b"", b" \r\n\t"])
def test_empty_candidate_does_not_create_top_level_solution(tmp_path, candidate):
    source = write_workspace(tmp_path / "job", candidate=candidate)
    result = publisher(tmp_path).publish(job(), source)
    assert not (result / "solution.v").exists()
    assert (result / "data/output/solution.v").read_bytes() == candidate


def test_completed_without_output_still_has_an_explanatory_snapshot(tmp_path):
    source = tmp_path / "job"
    source.mkdir()
    (source / "supervision.json").write_bytes(b'{"return_code":0}')
    result = publisher(tmp_path).publish(job(), source)
    metadata = json.loads((result / "result.json").read_text(encoding="utf-8"))
    assert metadata["status"] == "completed"
    assert metadata["summary"]["candidate_available"] is False
    assert metadata["summary"]["stop_reason"] is None
    assert (result / "data/supervision.json").read_bytes() == b'{"return_code":0}'
    assert not (result / "solution.v").exists()


@pytest.mark.parametrize("nonempty", [True, False])
def test_large_candidate_is_archived_even_when_display_is_limited(tmp_path, nonempty):
    candidate = b" " * 1_000_100 + (b"module top; endmodule" if nonempty else b"")
    source = write_workspace(tmp_path / "job", candidate=candidate)
    outcome = read_outcome(source)
    assert outcome["solution"] == ""
    assert outcome["source_error"]
    assert outcome["candidate_available"] is nonempty
    result = publisher(tmp_path).publish(job(), source)
    assert (result / "data/output/solution.v").read_bytes() == candidate
    assert (result / "solution.v").is_file() is nonempty
    if nonempty:
        assert (result / "solution.v").read_bytes() == candidate


def test_mock_results_are_explicitly_not_rtl_verification(tmp_path):
    source = write_workspace(tmp_path / "job")
    result = publisher(tmp_path).publish(job(backend="mock"), source)
    metadata = json.loads((result / "result.json").read_text(encoding="utf-8"))
    assert metadata["mock"] is True
    assert metadata["summary"]["functional_correctness"] == "not_verified"
    assert "模拟通信结果，不能作为 RTL 实现或验证证据" in (result / "结果说明.md").read_text(encoding="utf-8")
    assert "模拟结果" in (result.parent / "README.md").read_text(encoding="utf-8")


def test_republication_is_idempotent_and_retains_user_edits(tmp_path):
    source = write_workspace(tmp_path / "job")
    output = publisher(tmp_path)
    result = output.publish(job(), source)
    manifest = (result / "result.json").read_bytes()
    (result / "solution.v").write_bytes(b"user-edited handoff")
    (result / "结果说明.md").write_text("用户补充说明", encoding="utf-8")
    assert output.publish(job(title="后改标题", sequence=99), source) == result
    assert (result / "solution.v").read_bytes() == b"user-edited handoff"
    assert (result / "结果说明.md").read_text(encoding="utf-8") == "用户补充说明"
    assert (result / "result.json").read_bytes() == manifest


def test_existing_snapshot_can_be_retrieved_when_source_is_unavailable(tmp_path):
    source = write_workspace(tmp_path / "job")
    output = publisher(tmp_path)
    result = output.publish(job(), source)
    assert output.publish(job(), tmp_path / "source-no-longer-mounted") == result
    assert (result / "data/output/solution.v").read_bytes() == (source / "output/solution.v").read_bytes()


def test_unreadable_directory_fails_instead_of_claiming_a_complete_snapshot(tmp_path, monkeypatch):
    source = write_workspace(tmp_path / "job")
    original = tree_bytes(source)

    def denied_walk(path, *, followlinks=False, onerror=None):
        if onerror is not None:
            onerror(PermissionError("unreadable evidence directory"))
        yield from ()

    with monkeypatch.context() as patch:
        patch.setattr(results_module.os, "walk", denied_walk)
        with pytest.raises(PermissionError, match="unreadable evidence"):
            publisher(tmp_path).publish(job(), source)
    assert tree_bytes(source) == original
    assert not list((tmp_path / "results").glob("2026*"))
    pending = list((tmp_path / "results/.pending").iterdir())
    assert len(pending) == 1 and (pending[0] / "data").is_dir()


def test_index_failure_retains_atomic_snapshot_for_retry(tmp_path, monkeypatch):
    source = write_workspace(tmp_path / "job")
    output = publisher(tmp_path)

    def denied_index():
        raise PermissionError("index is temporarily unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(output, "_write_index", denied_index)
        with pytest.raises(PermissionError, match="index is temporarily"):
            output.publish(job(), source)
    results = list((tmp_path / "results").glob("2026*"))
    assert len(results) == 1
    assert (results[0] / "result.json").is_file()
    assert output.publish(job(), tmp_path / "unmounted-source") == results[0]
    assert (tmp_path / "results/README.md").is_file()


def test_concurrent_same_job_produces_single_snapshot(tmp_path):
    source = write_workspace(tmp_path / "job")
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: publisher(tmp_path).publish(job(), source), range(4)))
    assert len(set(results)) == 1
    assert [path for path in (tmp_path / "results").iterdir() if path.name.startswith("2026")] == [results[0]]
    assert (results[0] / "data/output/trace.jsonl").read_bytes() == b'{"event":"failed_attempt"}\n'


def test_concurrent_distinct_jobs_both_remain_in_index(tmp_path):
    source_one = write_workspace(tmp_path / "one")
    source_two = write_workspace(tmp_path / "two")
    jobs = [(job(), source_one), (job(id="b" * 32, sequence=13, title="计数器"), source_two)]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda entry: publisher(tmp_path).publish(*entry), jobs))
    assert len(set(results)) == 2
    index = (tmp_path / "results/README.md").read_text(encoding="utf-8")
    assert "加法器" in index and "计数器" in index


def test_existing_user_owned_index_is_not_overwritten(tmp_path):
    source = write_workspace(tmp_path / "job")
    root = tmp_path / "results"
    root.mkdir()
    index = root / "README.md"
    index.write_text("用户自己的索引", encoding="utf-8")
    with pytest.raises(FileExistsError, match="user-owned"):
        publisher(tmp_path).publish(job(), source)
    assert index.read_text(encoding="utf-8") == "用户自己的索引"
    assert list(root.iterdir()) == [index]


def test_different_job_cannot_overwrite_colliding_directory(tmp_path):
    source = write_workspace(tmp_path / "job")
    output = publisher(tmp_path)
    first = output.publish(job(), source)
    before = tree_bytes(first)
    with pytest.raises(FileExistsError, match="another result"):
        output.publish(job(id="b" * 32), source)
    assert tree_bytes(first) == before


@pytest.mark.parametrize("title", ["../../CON:<bad>\\file|?*", "..", "CON", "NUL.txt", "a" * 200])
def test_title_is_windows_safe_and_cannot_escape_root(tmp_path, title):
    source = write_workspace(tmp_path / "job")
    result = publisher(tmp_path).publish(job(title=title), source)
    assert result.parent == (tmp_path / "results").resolve()
    assert re.search(r'[<>:"/\\|?*\x00-\x1f]', result.name) is None
    assert len(result.name) < 100
    assert not result.name.endswith((" ", "."))
    assert json.loads((result / "result.json").read_text(encoding="utf-8"))["title"] == title


@pytest.mark.parametrize("status", ["queued", "running", None])
def test_active_job_is_not_publishable(tmp_path, status):
    source = write_workspace(tmp_path / "job")
    with pytest.raises(ValueError, match="terminal"):
        publisher(tmp_path).publish(job(status=status), source)
    assert not (tmp_path / "results").exists()


def test_workspace_and_result_paths_must_not_overlap(tmp_path):
    source = write_workspace(tmp_path / "job")
    before = tree_bytes(source)
    with pytest.raises(ValueError, match="overlap"):
        ResultPublisher(source / "results", tmp_path / "lock").publish(job(), source)
    with pytest.raises(ValueError, match="outside"):
        ResultPublisher(tmp_path / "results", source / "lock").publish(job(), source)
    assert tree_bytes(source) == before


def test_workspace_symlink_escape_is_refused_without_copying_target(tmp_path):
    source = write_workspace(tmp_path / "job")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"must not be copied")
    link = source / "external-evidence"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        if os.name != "nt":
            raise
        # A Windows junction does not require symlink privileges. The helper has
        # no visible window and only creates the test link; no shell deletion.
        completed = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if completed.returncode:
            pytest.skip(f"OS does not permit symlink or junction creation: {error.winerror}")
    try:
        with pytest.raises(ValueError, match="links and junctions"):
            publisher(tmp_path).publish(job(), source)
        assert (outside / "secret.txt").read_bytes() == b"must not be copied"
        assert not list((tmp_path / "results").glob("2026*"))
        assert link.resolve() == outside.resolve()
    finally:
        if link.is_symlink():
            link.unlink()
        else:
            # Remove only the junction entry, never recurse into its target.
            link.rmdir()


def test_missing_title_uses_task_and_short_job_id(tmp_path):
    source = write_workspace(tmp_path / "job")
    result = publisher(tmp_path).publish(job(title=None), source)
    assert result.name == "20261027_012_任务-aaaaaaaa"
