"""Simulate the official posting client from a PC, using only the standard library."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class ProtocolError(ValueError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # Never forward the competition credential to another URL.


def validate_url(value):
    url = urllib.parse.urlsplit(value)
    if (url.scheme not in ("http", "https") or not url.hostname or url.username
            or url.password or url.query or url.fragment):
        raise ProtocolError("Use an HTTP(S) base URL without credentials, query or fragment")
    return value.rstrip("/")


def save_result(folder, result):
    """Preserve HTTP text as exact UTF-8 bytes, including on Windows."""
    folder = Path(folder)
    folder.mkdir()
    (folder / "solution.v").write_bytes(result["solution"].encode("utf-8"))
    (folder / "trace.jsonl").write_bytes(result["trace"].encode("utf-8"))
    (folder / "result.json").write_bytes(
        json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))


def run(base_url, token, output, *, task=None, expected_model=None,
        modes=("agent", "baseline"), deadline_s=900, poll_interval=2):
    base_url = validate_url(base_url)
    if not token or not token.isascii() or any(c.isspace() for c in token):
        raise ProtocolError("Set FPGACHINA_TOKEN to the issued credential")
    if type(deadline_s) is not int or not 2 <= deadline_s <= 900:
        raise ProtocolError("deadline_s must be an integer in 2..900")
    if not modes or len(set(modes)) != len(modes) or any(mode not in ("agent", "baseline") for mode in modes):
        raise ProtocolError("Choose agent and/or baseline")
    prompt = None if task is None else (Path(task) / "prompt.txt").read_text(encoding="utf-8")
    if prompt is not None and (not prompt.strip() or len(prompt) > 100_000):
        raise ProtocolError("Use a nonempty prompt.txt with the interface included in the prompt")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = {"base_url": base_url, "passed": False, "scope": "health_only" if task is None else "protocol_smoke",
              "official_score": None, "functional_correctness": "not_evaluated", "checks": [], "jobs": []}
    if prompt is not None:
        report["task"] = {"prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                          "interface": "", "deadline_s": deadline_s}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)

    def request(method, route, body=None, *, authenticated=True, timeout=15):
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer " + token
        raw = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        req = urllib.request.Request(base_url + route, data=raw, headers=headers, method=method)
        started = time.monotonic()
        try:
            response = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            status, data = response.code, response.read(16_000_001)
        if len(data) > 16_000_000:
            raise ProtocolError("Service response is too large")
        if token.encode() in data:
            raise ProtocolError("Service echoed the credential; response was not saved")
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ProtocolError("Service response is not a JSON object")
        return status, value, time.monotonic() - started

    def check(name, passed, **details):
        report["checks"].append({"name": name, "passed": bool(passed), **details})
        if not passed:
            raise ProtocolError("Failed check: " + name)

    try:
        status, _, _ = request("GET", "/v1/health", authenticated=False)
        check("authentication_required", status == 401, http_status=status)
        status, health, _ = request("GET", "/v1/health")
        measured = health.get("vram_gb")
        check("ready", status == 200 and health.get("ready") is True and health.get("track") == "rtl"
              and isinstance(health.get("model"), str) and bool(health["model"])
              and type(measured) in (float, int) and math.isfinite(measured) and 0 < measured <= 32,
              http_status=status)
        if expected_model is not None:
            check("declared_model", health["model"] == expected_model)
        report["health"] = {k: health[k] for k in ("ready", "track", "model", "vram_gb")}
        if prompt is not None:
            for mode in modes:
                task_id = "smoke-" + mode + "-" + uuid.uuid4().hex[:12]
                body = {"task_id": task_id, "nonce": uuid.uuid4().hex, "mode": mode,
                        "prompt": prompt, "interface": "", "deadline_s": deadline_s}
                started = time.monotonic()
                until = started + deadline_s + 20
                status, admitted, elapsed = request("POST", "/v1/solve", body)
                job = admitted.get("job_id")
                check(mode + "_async_admission", status == 202 and elapsed < 5
                      and admitted.get("status") in ("queued", "running")
                      and admitted.get("task_id") == task_id and isinstance(job, str) and bool(job))
                route = "/v1/jobs/" + urllib.parse.quote(job, safe="")
                status, duplicate, _ = request("POST", "/v1/solve", body)
                check(mode + "_nonce_deduplication", status == 202 and duplicate.get("job_id") == job)
                while True:
                    remaining = until - time.monotonic()
                    if remaining <= 0:
                        raise ProtocolError(mode + " exceeded deadline_s + 20")
                    status, result, _ = request("GET", route, timeout=min(15, remaining))
                    check(mode + "_job_identity", status == 200 and result.get("job_id") == job
                          and result.get("task_id") == task_id)
                    if result.get("status") == "done":
                        break
                    check(mode + "_pending", result.get("status") in ("queued", "running")
                          and "solution" not in result and "trace" not in result)
                    time.sleep(min(poll_interval, max(until - time.monotonic(), 0)))
                solution, trace = result.get("solution"), result.get("trace")
                check(mode + "_result_types", isinstance(solution, str) and isinstance(trace, str)
                      and type(result.get("elapsed_s")) in (int, float)
                      and math.isfinite(result["elapsed_s"]) and result["elapsed_s"] >= 0)
                folder = output / mode
                save_result(folder, result)
                rows = [json.loads(line) for line in trace.splitlines() if line.strip()]
                check(mode + "_nonempty_result", bool(solution.strip()) and bool(rows)
                      and all(isinstance(row, dict) for row in rows))
                if mode == "baseline":
                    check("baseline_isolation", [row.get("tool") for row in rows] == ["baseline_meta", "llm"])
                status, duplicate, _ = request("POST", "/v1/solve", body)
                check(mode + "_completed_nonce", status == 202 and duplicate.get("job_id") == job)
                report["jobs"].append({"mode": mode, "task_id": task_id, "job_id": job,
                                       "wall_s": round(time.monotonic() - started, 3),
                                       "solution_sha256": hashlib.sha256(solution.encode()).hexdigest()})
        report["passed"] = True
        return report
    except Exception as error:
        report["error_type"] = type(error).__name__
        raise
    finally:
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--task", type=Path, help="Directory with prompt.txt; omission runs health checks only")
    parser.add_argument("--expected-model")
    parser.add_argument("--modes", nargs="+", choices=("agent", "baseline"), default=("agent", "baseline"))
    parser.add_argument("--deadline-s", type=int, default=900)
    args = parser.parse_args(argv)
    try:
        result = run(args.base_url, os.environ.get("FPGACHINA_TOKEN", ""), args.out,
                     task=args.task, expected_model=args.expected_model, modes=args.modes,
                     deadline_s=args.deadline_s)
    except (ValueError, OSError) as error:
        # The credential is never an argument, URL component, output field or log.
        print("Submission smoke failed: " + type(error).__name__)
        return 1
    print(json.dumps({"passed": result["passed"], "scope": result["scope"],
                      "completed_jobs": len(result["jobs"]), "report": str(args.out / "report.json")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
