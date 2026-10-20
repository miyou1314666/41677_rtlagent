"""Archive one RTL task's candidates and Vivado evidence with provenance."""

from collections.abc import Iterable
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any


TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
TESTBENCH_ORIGINS = {"provided", "human", "model", "unknown"}


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


class RunArtifacts:
    """Own a new task directory; never replace an existing run."""

    def __init__(self, root, task_id, task):
        if not TASK_ID.fullmatch(task_id):
            raise ValueError("task_id must contain only ASCII letters, digits, '-' or '_'")
        if not isinstance(task, dict) or not task:
            raise ValueError("task must be a nonempty dictionary describing the original problem")
        self.path = Path(root).expanduser().resolve() / task_id
        self.path.mkdir(parents=True, exist_ok=False)
        _write_json(self.path / "task.json", {**task, "schema_version": 1, "task_id": task_id})
        self.summary = {"schema_version": 1, "task_id": task_id, "attempts": [],
                        "selected_attempt": None}
        _write_json(self.path / "result.json", self.summary)

    @classmethod
    def open(cls, root, task_id):
        """Resume a task to append a later repair attempt in another process."""
        if not TASK_ID.fullmatch(task_id):
            raise ValueError("Invalid task_id")
        archive = cls.__new__(cls)
        archive.path = Path(root).expanduser().resolve() / task_id
        task = json.loads((archive.path / "task.json").read_text(encoding="utf-8"))
        archive.summary = json.loads((archive.path / "result.json").read_text(encoding="utf-8"))
        if any(record.get("task_id") != task_id or record.get("schema_version") != 1
               for record in (task, archive.summary)):
            raise ValueError("Archive metadata does not match the requested task")
        return archive

    def _attempt(self, number):
        if not isinstance(number, int) or number < 1 or number > len(self.summary["attempts"]):
            raise ValueError("Unknown attempt number")
        return self.summary["attempts"][number - 1]

    def _check_snapshot(self, attempt):
        for item in attempt["inputs"]:
            source = (self.path / item["path"]).resolve()
            if not source.is_relative_to(self.path):
                raise ValueError("Archived candidate path escapes the task directory")
            if not source.is_file() or _sha256(source) != item["sha256"]:
                raise ValueError("Archived candidate changed after its hash was recorded")

    @staticmethod
    def _candidate_hash(inputs):
        rtl = [item for item in inputs if item["role"] == "rtl"]
        if len(rtl) == 1:
            return rtl[0]["sha256"]
        manifest = [{"index": index, "sha256": item["sha256"]}
                    for index, item in enumerate(rtl)]
        encoded = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def write_record(self, name, value):
        """Atomically retain one JSON-compatible run record below the run root."""
        path = (self.path / name).resolve()
        if not path.is_relative_to(self.path):
            raise ValueError("Run record path escapes the task directory")
        _write_json(path, value)
        return path.relative_to(self.path).as_posix()

    def record_solve_history(self, trace_path, *, stop_reason, interrupted=False):
        """Index retained calls and candidates without deriving solving policy or scores.

        Round numbers describe model turns, not candidate numbers: rejected or
        truncated responses and model errors can leave a round without a candidate.
        Diagnostics here come only from the already-sanitized event stream.
        Interrupted runs use a separate record so completed evidence is retained.
        """
        trace_path = Path(trace_path)
        rounds = {}
        unscoped = []
        last_sequence = 0
        fields = ("seq", "tool", "event", "stage", "phase", "rc", "status",
                  "owner", "exception_type", "finish_reason", "success", "timed_out",
                  "summary", "excerpt", "error", "reason", "rejection",
                  "last_recorded_phase", "last_attempt_id", "stack")
        with trace_path.open(encoding="utf-8") as stream:
            for line in stream:
                event = json.loads(line)
                last_sequence = event["seq"]
                if event.get("event") not in (
                        "started", "result", "failed", "rejected", "error", "cancelled"):
                    continue
                milestone = {key: event[key] for key in fields if key in event}
                number = event.get("round")
                if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                    unscoped.append(milestone)
                    continue
                row = rounds.setdefault(number, {
                    "round": number, "parent_attempt_id": None,
                    "call_ref": None, "candidate": None, "events": []})
                row["events"].append(milestone)
                if "parent_attempt_id" in event:
                    row["parent_attempt_id"] = event["parent_attempt_id"]
                if event.get("tool") == "archive" and "attempt" in event:
                    attempt = self._attempt(event["attempt"])
                    row["parent_attempt_id"] = attempt["parent_attempt_id"]
                    row["candidate"] = {
                        "attempt_id": attempt["attempt_id"],
                        "candidate_hash": "sha256:" + attempt["candidate_hash"],
                        "record_ref": attempt["directory"] + "/candidate-attempt.json",
                        "generation_ref": attempt["generation"],
                        "inputs": [{key: item[key] for key in ("role", "path", "sha256")}
                                   for item in attempt["inputs"]],
                        "static_observation": attempt["static_observation"],
                        "verification_observation": attempt["verification_observation"],
                        "verification": attempt["verification"],
                    }
        for number, row in rounds.items():
            call_ref = f"calls/{number:03d}.json"
            if (self.path / call_ref).is_file():
                row["call_ref"] = call_ref
        name = "final/interrupted-history.json" if interrupted else "final/solve-history.json"
        return self.write_record(name, {
            "schema_version": 1, "purpose": "run_evidence_index",
            "completion": "interrupted" if interrupted else "complete",
            "solve_stop_reason": stop_reason,
            "selection_ref": ("final/selection-record.json"
                              if (self.path / "final/selection-record.json").is_file() else None),
            "trace": {"path": str(trace_path.resolve()), "through_seq": last_sequence},
            "rounds": [rounds[number] for number in sorted(rounds)],
            "unscoped_events": unscoped,
        })

    @staticmethod
    def _input_signature(items):
        if not isinstance(items, list):
            raise ValueError("Vivado result inputs must be a list")
        signature = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("role"), str) \
                    or not isinstance(item.get("sha256"), str):
                raise ValueError("Vivado result has an invalid input record")
            signature.append((item["role"], item["sha256"]))
        return signature

    def _check_verification(self, attempt):
        verification = attempt.get("verification")
        if not isinstance(verification, dict):
            raise ValueError("Attempt has no archived Vivado verification")
        number = attempt.get("number")
        if not isinstance(number, int) or number < 1 or not isinstance(attempt.get("directory"), str):
            raise ValueError("Attempt metadata is invalid")
        attempt_dir = (self.path / attempt["directory"]).resolve()
        canonical_dir = (self.path / "attempts" / f"attempt_{number:03d}").resolve()
        if attempt_dir != canonical_dir:
            raise ValueError("Attempt metadata points outside its canonical directory")
        base = attempt_dir / "verification"
        expected_result = (base / "vivado-result.json").relative_to(self.path).as_posix()
        expected_files = (base / "files.json").relative_to(self.path).as_posix()
        if verification.get("path") != expected_result or verification.get("files") != expected_files:
            raise ValueError("Vivado verification metadata points outside its attempt")
        result_path = self.path / expected_result
        files_path = self.path / expected_files
        if not result_path.is_file() or _sha256(result_path) != verification.get("sha256"):
            raise ValueError("Archived Vivado result changed after its hash was recorded")
        if not files_path.is_file() or _sha256(files_path) != verification.get("files_sha256"):
            raise ValueError("Archived verification manifest changed after its hash was recorded")
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            files = json.loads(files_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Archived verification metadata cannot be read: {exc}") from exc
        if not isinstance(result, dict) or not isinstance(files, list):
            raise ValueError("Archived verification metadata has an invalid shape")
        records = {}
        for item in files:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str) \
                    or not isinstance(item.get("sha256"), str):
                raise ValueError("Archived verification has an invalid file record")
            path = (self.path / item["path"]).resolve()
            if not path.is_relative_to(self.path) or path in records:
                raise ValueError("Archived verification has an escaping or duplicate file path")
            if not path.is_file() or _sha256(path) != item["sha256"]:
                raise ValueError(f"Archived verification evidence changed: {path}")
            records[path] = item["sha256"]
        required = set()
        stages = result.get("stages", [])
        artifacts = result.get("artifacts", {})
        if not isinstance(stages, list) or not isinstance(artifacts, dict):
            raise ValueError("Archived Vivado result has invalid stages or artifacts")
        for stage in stages:
            name = stage.get("name") if isinstance(stage, dict) else None
            if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise ValueError("Archived Vivado result has an invalid stage")
            required.add((base / "logs" / f"{name}.console.log").resolve())
        for name in artifacts:
            if not isinstance(name, str) or not name or "/" in name or "\\" in name or name in (".", ".."):
                raise ValueError("Archived Vivado result has an invalid artifact name")
            category = "sim" if name.endswith((".wdb", ".vcd")) else "synth"
            required.add((base / category / name).resolve())
        if not required.issubset(records):
            raise ValueError("Archived verification manifest omits result evidence")
        diagnostic_only = verification.get("diagnostic_only", False)
        if diagnostic_only and (result.get("verification_scope") != "compile_elaborate"
                                or result.get("success") is not False):
            raise ValueError("Archived interface diagnostics cannot claim full verification")
        checked_inputs = ([item for item in attempt["inputs"] if item["role"] == "rtl"]
                          if diagnostic_only else attempt["inputs"])
        expected_inputs = self._input_signature(checked_inputs)
        observed_inputs = self._input_signature(result.get("inputs", []))
        source_match = bool(observed_inputs) and observed_inputs == expected_inputs
        if verification.get("source_match") != source_match:
            raise ValueError("Archived Vivado source-match status is inconsistent")
        if verification.get("success") != bool(result.get("success")):
            raise ValueError("Archived Vivado success status is inconsistent")
        return verification

    def add_attempt(self, *, rtl, testbench=(), constraints=(),
                    testbench_origin: str | Iterable[str] = "unknown",
                    generation=None, parent_attempt=None, origin=None, basis=None,
                    repair=None):
        """Snapshot the exact files to be checked and the model's generation record."""
        rtl, testbench, constraints = tuple(rtl), tuple(testbench), tuple(constraints)
        origins = ([testbench_origin] * len(testbench) if isinstance(testbench_origin, str)
                   else list(testbench_origin))
        if len(origins) != len(testbench) or any(origin not in TESTBENCH_ORIGINS for origin in origins):
            raise ValueError(f"testbench_origin must match each testbench and use {sorted(TESTBENCH_ORIGINS)}")
        if not rtl:
            raise ValueError("At least one RTL file is required")
        if generation is not None:
            if not isinstance(generation, dict) or not all(
                    key in generation for key in ("model_name", "model_version", "parameters")):
                raise ValueError("generation needs model_name, model_version and parameters")
            if not all(isinstance(generation[key], str) and generation[key].strip()
                       for key in ("model_name", "model_version")):
                raise ValueError("generation model_name and model_version must be nonempty strings")
            if not isinstance(generation["parameters"], dict):
                raise ValueError("generation parameters must be a dictionary")
            if not generation.get("prompt") and not generation.get("prompt_ref"):
                raise ValueError("generation needs prompt or prompt_ref")
        number = len(self.summary["attempts"]) + 1
        folder = self.path / "attempts" / f"attempt_{number:03d}"
        if folder.exists():
            raise ValueError("Attempt directory already exists; inspect an interrupted archive")
        inputs = []
        for role, paths in (("rtl", rtl), ("tb", testbench), ("xdc", constraints)):
            for index, source in enumerate(paths):
                source = Path(source).expanduser().resolve(strict=True)
                destination = folder / "inputs" / role / f"{index}_{source.name}"
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                entry = {"role": role, "path": destination.relative_to(self.path).as_posix(),
                         "source": str(source), "sha256": _sha256(destination)}
                if role == "tb":
                    entry["origin"] = origins[index]
                inputs.append(entry)
        record: dict[str, Any] = dict(generation or {"origin": "external", "model_name": None,
                                     "model_version": None, "parameters": {}, "prompt_ref": None})
        record["candidate_number"] = number
        if "prompt" in record:
            prompt = record.pop("prompt")
            prompt_path = folder / "prompt.txt"
            prompt_path.write_text(prompt, encoding="utf-8")
            record["prompt_path"] = prompt_path.relative_to(self.path).as_posix()
        _write_json(folder / "generation.json", record)
        _write_json(folder / "inputs.json", inputs)
        candidate_hash = self._candidate_hash(inputs)
        attempt = {"number": number, "attempt_id": f"attempt_{number:03d}",
                    "parent_attempt_id": (f"attempt_{parent_attempt:03d}"
                                          if parent_attempt is not None else None),
                    "origin": origin or ("repair" if parent_attempt is not None else "initial_generation"),
                    "candidate_hash": candidate_hash,
                    "directory": folder.relative_to(self.path).as_posix(),
                    "inputs": inputs, "generation": (folder / "generation.json").relative_to(self.path).as_posix(),
                    "basis": basis or {}, "repair": repair,
                    "static_observation": None, "verification_observation": None,
                    "verification": None}
        _write_json(folder / "candidate-attempt.json", {
            "schema_version": 1, "status": "repaired" if parent_attempt is not None else "generated",
            "attempt_id": attempt["attempt_id"], "parent_attempt_id": attempt["parent_attempt_id"],
            "origin": attempt["origin"], "candidate_hash": f"sha256:{candidate_hash}",
            "sources": inputs, "generation_ref": attempt["generation"],
            "basis": attempt["basis"], "repair": repair,
        })
        self.summary["attempts"].append(attempt)
        _write_json(self.path / "result.json", self.summary)
        return number

    def attempt_path(self, number, *, role="rtl", index=0):
        """Return an immutable archived input after revalidating the snapshot."""
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        matches = [item for item in attempt["inputs"] if item["role"] == role]
        if index < 0 or index >= len(matches):
            raise ValueError(f"Attempt has no {role} input at index {index}")
        return (self.path / matches[index]["path"]).resolve()

    def add_testbench_inputs(self, number, testbench, *, testbench_origin="unknown"):
        """Freeze testbench inputs once after static gates and before verification."""
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        testbench = tuple(testbench)
        origins = ([testbench_origin] * len(testbench)
                   if isinstance(testbench_origin, str) else list(testbench_origin))
        if not testbench:
            raise ValueError("At least one testbench file is required")
        if len(origins) != len(testbench) or any(item not in TESTBENCH_ORIGINS for item in origins):
            raise ValueError(
                f"testbench origin must match each testbench and use {sorted(TESTBENCH_ORIGINS)}")
        if any(item["role"] == "tb" for item in attempt["inputs"]):
            raise ValueError("This attempt already has frozen testbench inputs")
        folder = self.path / attempt["directory"]
        if (attempt.get("verification") is not None
                or attempt.get("verification_observation") is not None
                or (folder / "verification-plan.json").exists()
                or (folder / "verification").exists()):
            raise ValueError("Testbench inputs must be frozen before verification")
        static = self.validate_stage_evidence(number)["static_observation"]
        if static.get("status") != "passed":
            raise ValueError("Testbench inputs require a passing static observation")

        entries = []
        for index, (source, source_origin) in enumerate(zip(testbench, origins)):
            source = Path(source).expanduser().resolve(strict=True)
            destination = folder / "inputs" / "tb" / f"{index}_{source.name}"
            if destination.exists():
                raise ValueError("Testbench input destination already exists")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            entries.append({"role": "tb",
                            "path": destination.relative_to(self.path).as_posix(),
                            "source": str(source), "sha256": _sha256(destination),
                            "origin": source_origin})

        insertion = next((index for index, item in enumerate(attempt["inputs"])
                          if item["role"] == "xdc"), len(attempt["inputs"]))
        attempt["inputs"][insertion:insertion] = entries
        handoff_path = folder / "candidate-attempt.json"
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        handoff["sources"] = attempt["inputs"]
        _write_json(folder / "inputs.json", attempt["inputs"])
        _write_json(handoff_path, handoff)
        _write_json(self.path / "result.json", self.summary)
        self._check_snapshot(attempt)
        return [entry["path"] for entry in entries]

    def add_static_observation(self, number, observation):
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        if attempt.get("static_observation") is not None:
            raise ValueError("This attempt already has a static observation")
        if observation.get("attempt_id") != attempt["attempt_id"] \
                or observation.get("candidate_hash") != "sha256:" + attempt["candidate_hash"]:
            raise ValueError("Static observation does not match the archived candidate")
        path = self.path / attempt["directory"] / "observations" / "static.json"
        _write_json(path, observation)
        attempt["static_observation"] = {"path": path.relative_to(self.path).as_posix(),
                                         "sha256": _sha256(path),
                                         "status": observation.get("status")}
        _write_json(self.path / "result.json", self.summary)
        return attempt["static_observation"]["path"]

    def add_verification_observation(self, number, observation):
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        if attempt.get("verification_observation") is not None:
            raise ValueError("This attempt already has a verification observation")
        if observation.get("attempt_id") != attempt["attempt_id"] \
                or observation.get("candidate_hash") != "sha256:" + attempt["candidate_hash"]:
            raise ValueError("Verification observation does not match the archived candidate")
        path = self.path / attempt["directory"] / "observations" / "vivado.json"
        _write_json(path, observation)
        attempt["verification_observation"] = {"path": path.relative_to(self.path).as_posix(),
                                               "sha256": _sha256(path),
                                               "outcome": observation.get("outcome")}
        _write_json(self.path / "result.json", self.summary)
        return attempt["verification_observation"]["path"]

    def validate_stage_evidence(self, number, *, require_verification=False,
                                require_static=True, include_verification=False):
        """Revalidate structured observations before runtime candidate selection."""
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        specifications = []
        if require_static or attempt.get("static_observation") is not None:
            specifications.append(("static_observation", "observations/static.json", "status"))
        if require_verification:
            specifications.append(
                ("verification_observation", "observations/vivado.json", "outcome"))
        values = {}
        for key, suffix, state_field in specifications:
            metadata = attempt.get(key)
            expected = (self.path / attempt["directory"] / suffix).relative_to(self.path).as_posix()
            if not isinstance(metadata, dict) or metadata.get("path") != expected:
                raise ValueError(f"Attempt has no canonical {key}")
            path = self.path / expected
            if not path.is_file() or _sha256(path) != metadata.get("sha256"):
                raise ValueError(f"Archived {key} changed after its hash was recorded")
            value = json.loads(path.read_text(encoding="utf-8"))
            if (value.get("attempt_id") != attempt["attempt_id"]
                    or value.get("candidate_hash") != "sha256:" + attempt["candidate_hash"]
                    or value.get(state_field) != metadata.get(state_field)):
                raise ValueError(f"Archived {key} does not match the candidate")
            values[key] = value
        if include_verification and attempt.get("verification") is not None:
            verification = self._check_verification(attempt)
            if verification["source_match"]:
                values["verification_report"] = json.loads(
                    (self.path / verification["path"]).read_text(encoding="utf-8"))
        return values

    def add_vivado_result(self, number, result, *, diagnostic_only=False, before_retry=False):
        """Retain stage logs and artifacts; reject a result for different source files."""
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        if attempt["verification"] is not None:
            raise ValueError("This attempt already has a Vivado result")
        observed = result.get("inputs", [])
        if diagnostic_only:
            stage_names = [stage.get("name") for stage in result.get("stages", [])]
            expected_stages = ["preflight", "compile", "elaborate"]
            if (result.get("success") is not False
                    or result.get("verification_scope") != "compile_elaborate"
                    or result.get("status") not in ("unknown", "failed", "unavailable")
                    or stage_names != expected_stages[:len(stage_names)]
                    or result.get("artifacts")):
                raise ValueError("Interface diagnostics require an unsuccessful, compile/elaborate-only report")
        checked_inputs = ([item for item in attempt["inputs"] if item["role"] == "rtl"]
                          if diagnostic_only else attempt["inputs"])
        expected_inputs = self._input_signature(checked_inputs)
        observed_inputs = self._input_signature(observed)
        if observed and observed_inputs != expected_inputs:
            raise ValueError("Vivado result inputs do not match the archived candidate")
        folder = self.path / attempt["directory"] / (
            "verification-before-retry" if before_retry else "verification")
        if folder.exists():
            raise ValueError("Verification directory already exists")
        to_retain = []
        for stage in result.get("stages", []):
            name = stage["name"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise ValueError("Invalid Vivado stage name")
            to_retain.append((stage["log"], "logs", f"{name}.console.log"))
        for name, source in result.get("artifacts", {}).items():
            if not name or "/" in name or "\\" in name or name in (".", ".."):
                raise ValueError("Invalid Vivado artifact name")
            category = "sim" if name.endswith((".wdb", ".vcd")) else "synth"
            to_retain.append((source, category, name))
        workdir = Path(result.get("workdir", ""))
        if result.get("workdir"):
            for name in ("preflight.tcl", "simulate.tcl", "synthesize.tcl"):
                script = workdir / name
                if script.is_file():
                    to_retain.append((script, "scripts", name))
        for source, _, _ in to_retain:
            if not Path(source).is_file():
                raise FileNotFoundError(source)
        folder.mkdir(parents=True)
        _write_json(folder / "vivado-result.json", result)
        files = []

        def retain(source, destination):
            source = Path(source)
            if not source.is_file():
                raise FileNotFoundError(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            files.append({"path": destination.relative_to(self.path).as_posix(),
                          "sha256": _sha256(destination)})

        for source, category, name in to_retain:
            retain(source, folder / category / name)
        _write_json(folder / "files.json", files)
        result_path = folder / "vivado-result.json"
        files_path = folder / "files.json"
        record = {"path": result_path.relative_to(self.path).as_posix(),
                                   "sha256": _sha256(result_path),
                                   "success": bool(result.get("success")),
                                   "source_match": bool(observed),
                                   "files": files_path.relative_to(self.path).as_posix(),
                                   "files_sha256": _sha256(files_path)}
        if diagnostic_only:
            record["diagnostic_only"] = True
        attempt["verification_before_retry" if before_retry else "verification"] = record
        _write_json(self.path / "result.json", self.summary)
        return record["path"]

    def validate_final_selection(self, number, *, verified):
        """Validate a completed export before restoring its external output."""
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        record = json.loads((self.path / "final/selection.json").read_text(encoding="utf-8"))
        if (record.get("attempt") != number
                or (record.get("verification_status") != "unverified") != verified):
            raise ValueError("Final export belongs to another candidate or verification mode")
        expected = {}
        for item in attempt["inputs"]:
            if not verified and item["role"] != "rtl":
                continue
            category = {"rtl": "rtl", "tb": "testbench", "xdc": "constraints"}[item["role"]]
            path = f"final/{category}/{Path(item['path']).name}"
            expected[path] = (item["role"], item["sha256"])
        files = record.get("files", [])
        actual = {item["path"]: (item["role"], item["sha256"]) for item in files}
        if len(actual) != len(files) or actual != expected:
            raise ValueError("Final export manifest does not match the selected snapshot")
        for path, (_, digest) in expected.items():
            source = (self.path / path).resolve()
            if not source.is_relative_to(self.path) or _sha256(source) != digest:
                raise ValueError("Final export changed after its hash was recorded")
        if verified:
            verification = self._check_verification(attempt)
            if (record.get("vivado_result") != verification["path"]
                    or record.get("vivado_result_sha256") != verification["sha256"]
                    or record.get("verification_files_sha256") != verification["files_sha256"]):
                raise ValueError("Final export does not match retained verification")
        elif (record.get("static_status") != (attempt.get("static_observation") or {}).get("status", "not_run")
              or record.get("verification_outcome") != (
                  attempt.get("verification_observation") or {}).get("outcome", "not_run")):
            raise ValueError("Unverified export conflicts with retained observations")
        return record

    def _selection_folder(self, number, *, verified, resume):
        selected = self.summary["selected_attempt"]
        mode = "verified" if verified else "unverified"
        if selected is not None and (not resume or selected != number):
            raise ValueError("A final candidate has already been selected")
        folder = self.path / "final"
        if folder.resolve() != folder:
            raise ValueError("Final export directory is not canonical")
        if (folder / "selection-record.json").exists():
            raise ValueError("A publication record already exists")
        if folder.exists() and (not resume or selected != number):
            raise ValueError("Cannot resume an unowned final export")
        if resume and selected is not None:
            retained_mode = self.summary.get("selection_mode")
            if retained_mode is None and (folder / "selection.json").is_file():
                record = json.loads((folder / "selection.json").read_text(encoding="utf-8"))
                retained_mode = "unverified" if record.get("verification_status") == "unverified" else "verified"
            if retained_mode != mode:
                raise ValueError("Cannot resume a different verification mode")
        completed = False
        if (folder / "selection.json").is_file():
            self.validate_final_selection(number, verified=verified)
            completed = True
        # Keep ownership in this run before an interruptible copy begins.
        self.summary.update(selected_attempt=number, selection_mode=mode)
        folder.mkdir(exist_ok=resume)
        return folder, completed

    def select_final(self, number, *, acceptance_note, resume=False):
        """Publish a verified candidate only after an explicit requirement review."""
        attempt = self._attempt(number)
        self._check_snapshot(attempt)
        verification = self._check_verification(attempt)
        if not verification or not verification["success"] or not verification["source_match"]:
            raise ValueError("Final candidate needs a successful matching Vivado result")
        if not acceptance_note.strip():
            raise ValueError("Record why the candidate meets the task requirements")
        folder, completed = self._selection_folder(number, verified=True, resume=resume)
        if completed:
            _write_json(self.path / "result.json", self.summary)
            return
        exported = []
        for item in attempt["inputs"]:
            source = self.path / item["path"]
            destination = folder / {"rtl": "rtl", "tb": "testbench", "xdc": "constraints"}[item["role"]] / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            exported.append({"role": item["role"], "path": destination.relative_to(self.path).as_posix(),
                             "sha256": _sha256(destination), **({"origin": item["origin"]} if item["role"] == "tb" else {})})
        _write_json(folder / "selection.json", {"attempt": number, "acceptance_note": acceptance_note,
                                                 "files": exported,
                                                 "vivado_result": verification["path"],
                                                 "vivado_result_sha256": verification["sha256"],
                                                 "verification_files_sha256": verification["files_sha256"],
                                                 "selected_at_utc": datetime.now(timezone.utc).isoformat()})
        self.summary["selected_attempt"] = number
        _write_json(self.path / "result.json", self.summary)

    def select_unverified(self, number, *, acceptance_note, allow_unverified=False,
                          best_effort=False, resume=False):
        """Archive an explicit unverified publication without calling it verified."""
        if not allow_unverified:
            raise ValueError("Unverified publication requires explicit policy")
        attempt = self._attempt(number)
        evidence = self.validate_stage_evidence(
            number, require_static=not best_effort,
            require_verification=attempt.get("verification_observation") is not None)
        static = attempt.get("static_observation") or {}
        if not best_effort and static.get("status") != "passed":
            raise ValueError("Unverified publication still requires passing static gates")
        verification = attempt.get("verification_observation") or {}
        if not best_effort and verification.get("outcome") == "failed":
            raise ValueError("A failed candidate cannot be published")
        if not acceptance_note.strip():
            raise ValueError("Record the unverified publication scope")
        folder, completed = self._selection_folder(number, verified=False, resume=resume)
        if completed:
            _write_json(self.path / "result.json", self.summary)
            return
        exported = []
        for item in attempt["inputs"]:
            if item["role"] != "rtl":
                continue
            source = self.path / item["path"]
            destination = folder / "rtl" / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            exported.append({"role": "rtl", "path": destination.relative_to(self.path).as_posix(),
                             "sha256": _sha256(destination)})
        _write_json(folder / "selection.json", {"attempt": number,
                                                 "acceptance_note": acceptance_note,
                                                 "verification_status": "unverified",
                                                 "best_effort": bool(best_effort),
                                                 "static_status": static.get("status", "not_run"),
                                                 "verification_outcome": verification.get("outcome", "not_run"),
                                                 "issues": evidence.get("verification_observation", {}).get("issues", []),
                                                 "files": exported,
                                                 "selected_at_utc": datetime.now(timezone.utc).isoformat()})
        self.summary["selected_attempt"] = number
        _write_json(self.path / "result.json", self.summary)

    def record_selection(self, record):
        """Retain the stage-8 SelectionRecord exactly once."""
        path = self.path / "final" / "selection-record.json"
        if path.exists():
            raise ValueError("SelectionRecord already exists")
        _write_json(path, record)
        return path.relative_to(self.path).as_posix()
