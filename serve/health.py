"""Readiness requires a responding model plus a fresh, externally measured GPU sample."""

import json
import math
from pathlib import Path
import time
import urllib.request
import urllib.parse

from agent.models.chat import ChatClient, NoRedirect


class Readiness:
    """Telemetry is supplied by the deployment monitor, never inferred from config."""

    def __init__(self, client: ChatClient, telemetry_file: Path | None):
        self.client, self.telemetry_file = client, telemetry_file

    def __call__(self) -> dict:
        result = {"ready": False, "track": "rtl", "model": self.client.name,
                  "vram_gb": None, "reason": "model_unavailable"}
        if (urllib.parse.urlsplit(self.client.base_url).hostname not in ("127.0.0.1", "localhost", "::1")
                or self.client.api_key):
            result["reason"] = "local_unauthenticated_model_required_for_official_baseline"
            return result
        headers: dict[str, str] = (
            {"Authorization": "Bearer " + self.client.api_key} if self.client.api_key else {})
        request = urllib.request.Request(self.client.base_url.rstrip("/") + "/models", headers=headers)
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=2) as response:
                raw = response.read(100_001)
            if len(raw) > 100_000:
                return result
            models = json.loads(raw)["data"]
            if self.client.name not in [item["id"] for item in models]:
                return result
        except Exception as exc:
            close = getattr(exc, "close", None)
            if callable(close):
                close()
            return result
        result["reason"] = "fresh_gpu_measurement_required"
        if self.telemetry_file is None:
            return result
        try:
            with self.telemetry_file.open("rb") as stream:
                raw = stream.read(4097)
            sample = json.loads(raw) if len(raw) <= 4096 else {}
            measured, stamp = sample["vram_gb"], sample["ts"]
            if (type(measured) not in (int, float) or type(stamp) not in (int, float)
                    or not math.isfinite(measured) or not math.isfinite(stamp)
                    or not 0 < measured <= 32 or not 0 <= time.time() - stamp <= 30
                    or sample.get("model") != self.client.name):
                return result
        except (OSError, ValueError, KeyError, TypeError):
            return result
        result.update(ready=True, vram_gb=measured, reason="ready")
        return result
