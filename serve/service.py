"""Transport-independent admission, request isolation and official solve routing."""

from collections import deque
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import threading
import time
from types import MappingProxyType
import uuid

from serve.job import JobRunner
import agent.config as runtime_config
from agent.run.workspace import Workspace
from agent.run.publication import published_selection


class ServiceError(ValueError):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


@dataclass(frozen=True)
class SolveRequest:
    task_id: str
    nonce: str
    mode: str
    prompt: str
    interface: str
    deadline_s: float

    @classmethod
    def parse(cls, value: object, *, max_deadline_s: float | None = None,
              default_deadline_s: float | None = None):
        if not isinstance(value, dict):
            raise ServiceError(400, "invalid_request")
        if max_deadline_s is None:
            max_deadline_s = runtime_config.http_max_deadline_s()
        if default_deadline_s is None:
            default_deadline_s = runtime_config.default_deadline_s()
        defaults = {"mode": "agent", "interface": "",
                    "deadline_s": min(default_deadline_s, max_deadline_s)}
        data = {**defaults, **value}
        for name, limit in (("task_id", 256), ("nonce", 512), ("prompt", 100_000), ("interface", 10_000)):
            text = data.get(name)
            if not isinstance(text, str) or len(text) > limit or (name != "interface" and not text.strip()):
                raise ServiceError(400, "invalid_" + name)
            # JSON escapes may decode into lone surrogates, which cannot be
            # written to task files or echoed in the UTF-8 HTTP response.
            try:
                text.encode("utf-8")
            except UnicodeEncodeError:
                raise ServiceError(400, "invalid_" + name) from None
        if data["mode"] not in ("agent", "baseline"):
            raise ServiceError(400, "invalid_mode")
        deadline = data["deadline_s"]
        if type(deadline) not in (float, int) or not math.isfinite(deadline) or not 2 <= deadline <= max_deadline_s:
            raise ServiceError(400, "invalid_deadline")
        return cls(data["task_id"], data["nonce"], data["mode"], data["prompt"],
                   data["interface"], float(deadline))


@dataclass(frozen=True)
class ServiceConfig:
    work_root: Path
    model: str
    token: str = field(repr=False)
    environment: dict[str, str] = field(repr=False)
    max_deadline_s: float | None = None
    max_body_bytes: int = 262_144
    response_reserve_s: float = 1.0
    default_deadline_s: float | None = None

    def __post_init__(self):
        if (not isinstance(self.token, str) or not self.token
                or not isinstance(self.model, str) or not self.model.strip()):
            raise ValueError("A service token and model name are required")
        env = runtime_config.resolve_environment(self.environment)
        maximum = (runtime_config.http_max_deadline_s(env)
                   if self.max_deadline_s is None else self.max_deadline_s)
        default = (runtime_config.default_deadline_s(env)
                   if self.default_deadline_s is None else self.default_deadline_s)
        if (not math.isfinite(maximum) or not 2 <= maximum <= 3600
                or not math.isfinite(default) or not 2 <= default <= 3600
                or not 1024 <= self.max_body_bytes <= 1_048_576):
            raise ValueError("Invalid service limits")
        object.__setattr__(self, "max_deadline_s", maximum)
        object.__setattr__(self, "default_deadline_s", min(default, maximum))
        if not math.isfinite(self.response_reserve_s) or self.response_reserve_s < 0:
            raise ValueError("Invalid response reserve")
        # One startup snapshot for both modes; caller changes cannot alter an active service.
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in env.items()):
            raise ValueError("Worker environment keys and values must be strings")
        env.pop("FPGACHINA_TOKEN", None)
        env.update(MODEL_NAME=self.model, LLM_MODEL=self.model)
        object.__setattr__(self, "environment", MappingProxyType(env))
        object.__setattr__(self, "work_root", Path(self.work_root).resolve())


class SolveService:
    def __init__(self, config: ServiceConfig, *, runner=None, health_provider=None):
        self.config = config
        self.runner = runner or JobRunner(Path(__file__).resolve().parents[1])
        self.health_provider = health_provider
        self._slot = threading.Lock()
        self._closing = threading.Event()
        self._condition = threading.Condition()
        self._jobs = {}
        self._by_nonce = {}
        self._pending = deque()
        self._worker = None
        config.work_root.mkdir(parents=True, exist_ok=True)

    def submit(self, request: SolveRequest, *, started_at: float | None = None) -> dict:
        """Admit once per nonce; the single worker owns all solving and deadlines."""
        with self._condition:
            if request.nonce in self._by_nonce:
                return self._public_job(self._jobs[self._by_nonce[request.nonce]])
            if self._closing.is_set():
                raise ServiceError(503, "service_stopping")
            job_id = uuid.uuid4().hex
            record = {"job_id": job_id, "task_id": request.task_id, "status": "queued",
                      "started": time.monotonic() if started_at is None else started_at,
                      "deadline_s": request.deadline_s}
            self._jobs[job_id] = record
            self._by_nonce[request.nonce] = job_id
            self._pending.append((job_id, request))
            # Take the queued response before the worker can change its state.
            response = self._public_job(record)
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, name="rtl-solve", daemon=True)
                self._worker.start()
            self._condition.notify()
            return response

    def _empty_result(self, record):
        return {"task_id": record["task_id"], "solution": "", "trace": "",
                "elapsed_s": round(max(time.monotonic() - record["started"], 0), 3)}

    def _finish_job(self, record, result):
        # Keep bounded response data on local disk, rather than all traces in RAM.
        try:
            Workspace(self.config.work_root).write(
                f"results/{record['job_id']}.json", json.dumps(result, ensure_ascii=False))
        except (OSError, ValueError):
            # Disk failure must not strand a task in running or silently accept more work.
            record["fallback"] = self._empty_result(record)
            self._closing.set()
        record["status"] = "done"

    def _public_job(self, record):
        public = {key: record[key] for key in ("job_id", "task_id", "status")}
        if record["status"] == "done":
            result = record.get("fallback")
            if result is None:
                result = json.loads(Workspace(self.config.work_root).read(
                    f"results/{record['job_id']}.json", limit=16_000_000))
            public.update(result)
        return public

    def get_job(self, job_id: str) -> dict:
        with self._condition:
            if job_id not in self._jobs:
                raise ServiceError(404, "job_not_found")
            record = self._jobs[job_id]
            if (record["status"] == "queued"
                    and time.monotonic() >= record["started"] + record["deadline_s"]):
                self._finish_job(record, self._empty_result(record))
            return self._public_job(record)

    def _work(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._pending or self._closing.is_set())
                if not self._pending:
                    return
                job_id, request = self._pending.popleft()
                record = self._jobs[job_id]
                if record["status"] == "done":
                    continue
                if (self._closing.is_set()
                        or time.monotonic() >= record["started"] + request.deadline_s):
                    self._finish_job(record, self._empty_result(record))
                    continue
                record["status"] = "running"
            try:
                result = self.solve(request, started_at=record["started"])
            except Exception:
                result = self._empty_result(record)
            with self._condition:
                self._finish_job(record, result)

    def health(self) -> dict:
        if self._closing.is_set():
            return {"ready": False, "track": "rtl", "model": self.config.model, "vram_gb": None}
        if self.health_provider is None:
            return {"ready": False, "track": "rtl", "model": self.config.model,
                    "vram_gb": None, "reason": "readiness_provider_required"}
        try:
            sample = self.health_provider()
            measured = sample.get("vram_gb")
            ready = (sample.get("ready") is True and sample.get("model") == self.config.model
                     and sample.get("track") == "rtl" and type(measured) in (int, float)
                     and math.isfinite(measured) and 0 < measured <= 32)
            return {"ready": ready, "track": "rtl", "model": self.config.model,
                    "vram_gb": measured if ready else None}
        except Exception:
            return {"ready": False, "track": "rtl", "model": self.config.model, "vram_gb": None}

    def solve(self, request: SolveRequest, *, started_at: float | None = None) -> dict:
        if self._closing.is_set():
            raise ServiceError(503, "service_stopping")
        if not self._slot.acquire(blocking=False):
            raise ServiceError(503, "service_busy")
        started = time.monotonic() if started_at is None else started_at
        deadline = started + request.deadline_s - min(
            self.config.response_reserve_s, request.deadline_s / 4)
        try:
            workspace = Workspace(self.config.work_root / uuid.uuid4().hex)
            workspace.root.mkdir(mode=0o700)
            task_dir, out_dir = workspace.path("input"), workspace.path("output")
            task_dir.mkdir()
            out_dir.mkdir()
            workspace.write("input/prompt.txt", request.prompt)
            if request.interface:
                workspace.write("input/interface.txt", request.interface)
            workspace.write("request.json", json.dumps({
                "task_id": request.task_id, "nonce": request.nonce, "mode": request.mode,
                "deadline_s": request.deadline_s, "model": self.config.model,
            }))
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"task_id": request.task_id, "solution": "", "trace": "",
                            "elapsed_s": round(time.monotonic() - started, 3)}
                result = self.runner(mode=request.mode, task_dir=task_dir, out_dir=out_dir,
                                     deadline_s=remaining, hard_deadline=deadline,
                                     environment=dict(self.config.environment))
                solution = workspace.read("output/solution.v", limit=200_000)
                trace = workspace.read("output/trace.jsonl", limit=2_000_000)
                # Validate framing so one corrupt worker cannot corrupt the HTTP contract.
                if any(not isinstance(json.loads(line), dict) for line in trace.splitlines() if line.strip()):
                    raise ValueError("Malformed trace")
                if result.returncode != 0 or result.cleanup_error:
                    solution = ""
                elif result.timed_out:
                    # A soft worker timeout may have returned through the agent's
                    # cancellation handler with a fully committed answer.
                    completed = None
                    if request.mode == "agent":
                        output = Workspace(out_dir)
                        try:
                            outcome = json.loads(output.read("solve-result.json"))
                            completed = published_selection(output, Path(outcome["archive"]))
                        except (OSError, ValueError, TypeError, KeyError, AttributeError):
                            pass
                    if completed is None:
                        solution = ""
                replacements = [
                    (str(workspace.root), "[run]"),
                    (str(Path(__file__).resolve().parents[1]), "[repository]"),
                    *((secret, "[redacted]") for secret in
                      {self.config.token, *(self.config.environment.get(key, "")
                                            for key in ("LLM_API_KEY",
                                                        "SILICONFLOW_API_KEY",
                                                        "DASHSCOPE_API_KEY",
                                                        "AMD_API_KEY"))}
                      if secret),
                ]
                for value, marker in replacements:
                    # 路径和密钥写进 JSON 后，反斜杠、引号、中文可能换一种写法，只查原文会漏掉。
                    # 所以把原文和 JSON 中的写法都替换掉；先处理长的，避免只替换了一部分。
                    forms = {value, *(json.dumps(value, ensure_ascii=ascii_only)[1:-1]
                                      for ascii_only in (True, False))}
                    for form in sorted(forms, key=len, reverse=True):
                        trace = trace.replace(form, marker)
            except Exception as exc:
                solution, trace = "", ""
                workspace.write("service-error.json", json.dumps({"exception_type": type(exc).__name__}))
            return {"task_id": request.task_id, "solution": solution, "trace": trace,
                    "elapsed_s": round(time.monotonic() - started, 3)}
        finally:
            self._slot.release()

    def shutdown(self):
        self._closing.set()
        if hasattr(self.runner, "cancel"):
            self.runner.cancel()
        with self._condition:
            self._condition.notify_all()
        if self._worker is not None:
            self._worker.join(timeout=10)
