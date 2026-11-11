"""Synthetic CLI for actual Windows process-boundary tests, never RTL solving."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("--input", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--experience-review-root", type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
mode = (args.input / "prompt.txt").read_text(encoding="utf-8")
child = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(60)"])
(args.output / "pids.json").write_text(json.dumps({"engine": os.getpid(), "child": child.pid}))
(args.output / "observed.json").write_text(json.dumps({
    "backend": os.environ.get("FODEX_VIVADO_BACKEND"),
    "scratch": os.environ.get("EDA_TMP"),
    "review": str(args.experience_review_root),
    "bytecode_disabled": sys.dont_write_bytecode,
}))
if mode == "wait":
    time.sleep(60)
(args.output / "solution.v").write_text("// SYNTHETIC PROCESS FIXTURE\nmodule test; endmodule\n")
(args.output / "solve-result.json").write_text(json.dumps({"stop_reason": "fixture", "official_level": None}))
