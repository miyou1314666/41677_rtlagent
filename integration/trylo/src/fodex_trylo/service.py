from __future__ import annotations

import asyncio
import time

from fodex_trylo.config import Config
from fodex_trylo.dispatcher_process import can_spawn_independently, dispatcher_status, spawn_ephemeral
from fodex_trylo.store import Store
from fodex_trylo.workspace import JobWorkspace


class Service:
    def __init__(self, config: Config):
        self.config = config
        self.store = Store(config.runtime_root)

    def health(self):
        return {"backend": self.config.backend, "mock": self.config.backend == "mock",
                "connector_ready": True, "engine_verified": False,
                "note": "Connector readiness does not prove model, license or EDA readiness",
                **dispatcher_status(self.config.runtime_root)}

    def submit(self, prompt: str, nonce: str, interface: str = "", deadline_s: int = 900, title: str = ""):
        # The service may reconnect its local gateway after MCP initialization.
        # Freeze fresh configuration per admitted job, without redirecting existing runtime data.
        current = Config.load(self.config.path)
        if current.runtime_root != self.config.runtime_root:
            raise ValueError("Runtime location changed; reconnect MCP before submitting")
        self.config = current
        for value, maximum, name in ((prompt, 100000, "prompt"), (nonce, 512, "nonce"),
                                     (interface, 10000, "interface"), (title, 128, "title")):
            if not isinstance(value, str) or len(value) > maximum or (name in ("prompt", "nonce") and not value.strip()):
                raise ValueError(f"Invalid {name}")
            value.encode("utf-8")
        if type(deadline_s) is not int or not 2 <= deadline_s <= 3600:
            raise ValueError("deadline_s must be an integer between 2 and 3600")
        row, created = self.store.admit(nonce, prompt, interface, deadline_s, self.config.backend,
                                        self.config.snapshot(), title)
        dispatcher = dispatcher_status(self.config.runtime_root)
        independent = can_spawn_independently()
        if (created or row["status"] == "queued") and not dispatcher["dispatcher_ready"] and independent:
            try:
                spawn_ephemeral(JobWorkspace(self.config.runtime_root / row["id"]).config_file)
            except OSError:
                self.store.update(row["id"], "failed", "Could not launch dispatcher")
                from fodex_trylo.publication import publish_result
                publish_result(self.config, self.store, row["id"])
        result = self.status(row["id"])
        if result["status"] == "queued" and not dispatcher["dispatcher_ready"] and not independent:
            result["dispatcher_note"] = "Queued durably; run worker-start from an independent terminal outside MCP"
        return result

    def status(self, job_id: str):
        row = self.store.get(job_id)
        now = time.time()
        result = {"job_id": row["id"], "status": row["status"], "backend": row["backend"],
                  "deadline_epoch": row["deadline"],
                  "observed_at_epoch": now,
                  "elapsed_since_submission_s": round(max(0, now - row["created"]), 1),
                  "remaining_task_budget_s": round(max(0, row["deadline"] - now), 1),
                  "mock": row["backend"] == "mock", "error": row["error"],
                  "official_level": None, "title": row["title"], **dispatcher_status(self.config.runtime_root)}
        if row["status"] in ("completed", "failed", "timed_out"):
            from fodex_trylo.outcome import read_outcome
            result.update(read_outcome(self.config.runtime_root / job_id))
            result["artifacts_directory"] = str(self.config.runtime_root / job_id)
            result["results_directory"] = row["result_dir"]
            result["result_error"] = row["result_error"]
            result["publication_status"] = "failed" if row["result_error"] else "published" if row["result_dir"] else "pending"
            result["solution_path"] = str(JobWorkspace(self.config.runtime_root / job_id).solution) if result["candidate_available"] else None
            result["delivery_note"] = (
                "Results archive published." if row["result_dir"] else
                "Archive failed; original runtime artifacts and any solution remain at artifacts_directory." if row["result_error"] else
                "Solver finished; archive is still being prepared. Any returned solution is already saved at solution_path."
            )
        else:
            from fodex_trylo.outcome import read_progress
            result["last_engine_event"] = read_progress(self.config.runtime_root / job_id)
            result["progress_note"] = "Last recorded event, not a live stage or completion percentage. An unchanged event does not prove the solver is stalled."
        return result

    async def wait_status(self, job_id: str, wait_seconds: int = 20):
        """Wait for an existing job without launching a process or changing its deadline."""
        if type(wait_seconds) is not int or not 0 <= wait_seconds <= 25:
            raise ValueError("wait_seconds must be an integer between 0 and 25")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds
        while True:
            result = await asyncio.to_thread(self.status, job_id)
            terminal = result["status"] not in ("queued", "running")
            remaining = deadline - loop.time()
            archiving = terminal and result.get("publication_status") == "pending"
            if (terminal and not archiving) or remaining <= 0 or not result.get("dispatcher_ready", False):
                result["terminal"] = terminal
                result["next_action"] = (
                    "display_result" if terminal else
                    "check_dispatcher" if not result.get("dispatcher_ready", False) else
                    "call_fodex_status_again"
                )
                if terminal:
                    result["message"] = "Fodex finished. Display the returned code, verification status and saved path."
                elif not result.get("dispatcher_ready", False):
                    result["message"] = "Dispatcher unavailable. Report this environment issue with the existing job ID; do not resubmit."
                else:
                    result["message"] = (
                        "Fodex has not finished; keep waiting for this existing task. "
                        "This response ends only a transport wait, not the task. "
                        "The remaining task budget and last recorded event are reported above. "
                        "Do not resubmit, run shell sleep or treat an unchanged status as a failed attempt."
                    )
                return result
            await asyncio.sleep(min(1.0, remaining))

    def publish(self, job_id: str, title: str | None = None):
        from fodex_trylo.publication import publish_result
        row = self.store.get(job_id)
        if row["status"] not in ("completed", "failed", "timed_out"):
            raise ValueError("The task has not finished")
        if title is not None:
            if not isinstance(title, str) or not title.strip() or len(title) > 128:
                raise ValueError("title must contain 1..128 characters")
            title.encode("utf-8")
            if row["result_dir"] and title != row["title"]:
                raise ValueError("Published result names are stable; existing files are not renamed")
            self.store.set_title(job_id, title)
        publish_result(self.config, self.store, job_id)
        return self.status(job_id)

    def sync_results(self):
        return [self.publish(row["id"]) for row in self.store.list_jobs()
                if row["status"] in ("completed", "failed", "timed_out")]
