"""Check llama.cpp's loaded weight path and context independently of its alias."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class BackendIdentity:
    model_path: Path
    model_name: str
    context_per_slot: int
    parallel: int

    @classmethod
    def from_manifest(cls, manifest, environment):
        return cls(
            Path(environment.get("MODEL") or manifest["model"]["local_path"]).resolve(),
            environment.get("MODEL_NAME") or manifest["model"]["name"],
            int(environment.get("MAX_LEN") or manifest["context"]["max_model_len"]),
            int(manifest["serving"]["llama_cpp"]["parallel"]),
        )

    def check(self, properties):
        if not isinstance(properties, dict):
            return "model_identity_unavailable"
        path = properties.get("model_path")
        settings = properties.get("default_generation_settings")
        if (not isinstance(path, str) or not Path(path).is_absolute()
                or not isinstance(settings, dict)):
            return "model_identity_unavailable"
        if (Path(path).resolve() != self.model_path
                or properties.get("model_alias") != self.model_name
                or type(properties.get("total_slots")) is not int
                or properties["total_slots"] != self.parallel
                or type(settings.get("n_ctx")) is not int
                or settings["n_ctx"] != self.context_per_slot):
            return "model_identity_mismatch"
        return None

    def probe(self, base_url):
        parts = urllib.parse.urlsplit(base_url)
        url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, "/props", "", ""))
        # This endpoint is local; do not follow a redirect to another service.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        try:
            with urllib.request.build_opener(
                    urllib.request.ProxyHandler({}), NoRedirect).open(url, timeout=2) as response:
                raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                return "model_identity_unavailable"
            return self.check(json.loads(raw))
        except (OSError, ValueError, TypeError):
            return "model_identity_unavailable"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--verify-operator", action="store_true")
    args = parser.parse_args()
    import os
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        raw = sys.stdin.buffer.read(1_000_001)
        reason = ("model_identity_unavailable" if len(raw) > 1_000_000 else
                  BackendIdentity.from_manifest(manifest, os.environ).check(json.loads(raw)))
    except (OSError, ValueError, KeyError, TypeError):
        reason = "model_identity_unavailable"
    if (not reason and args.verify_operator
            and (os.environ.get("FODEX_OPERATOR_PROFILE") or
                 manifest["serving"]["llama_cpp"].get("operator_profile", "stock")) != "stock"):
        # CLI startup owns local-process provenance; /props cannot identify a HIP library.
        from serve.operators.runtime import verify_running
        try:
            verify_running(manifest, os.environ)
        except (OSError, ValueError, KeyError) as error:
            print("start.sh: operator_identity_mismatch: " + str(error), file=sys.stderr)
            return 1
    if reason:
        print("start.sh: " + reason + "; loaded weights/context must match manifest", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
