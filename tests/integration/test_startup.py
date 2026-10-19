"""Shell entry points with fake inference processes; no GPU or model calls."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "posix" and shutil.which("bash") and shutil.which("flock"),
                     "Linux/WSL shell startup contract")
class StartupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="fodex-startup-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.environment = {
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.root),
            "CAPTURE": str(self.root / "capture.json"),
            "READY_FILE": str(self.root / "ready"),
            "SERVE_LOG_DIR": str(self.root / "logs"),
            "EDA_TMP": str(self.root / "eda"),
            "START_TIMEOUT_S": "3",
            "LLAMA_RUNTIME_DIR": str(self.root / "runtime"),
        }
        self.executable("python3", f'''#!{sys.executable}
import json, os, sys
from pathlib import Path
if sys.argv[1] in ("-", "-c") or (sys.argv[1] == "-B" and sys.argv[2].endswith("llamacpp.py")):
    os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])
Path(os.environ["CAPTURE"]).write_text(json.dumps({{
    "arguments": sys.argv[1:],
    "license": os.environ.get("XILINXD_LICENSE_FILE"),
    "flexlm": os.environ.get("FLEXLM_TIMEOUT"),
}}))
sys.exit(int(os.environ.get("WORKER_EXIT", "0")))
''')

    def executable(self, name, content):
        target = self.bin / name
        target.write_text(content, encoding="utf-8")
        target.chmod(0o755)

    def run_script(self, script, *arguments, **environment):
        return subprocess.run(["bash", str(script), *map(str, arguments)],
                              cwd=self.root, env={**self.environment, **environment},
                              capture_output=True, text=True, timeout=15)

    def test_run_preserves_entry_arguments_exit_and_license_overrides(self):
        task = self.root / "task with spaces"
        task.mkdir()
        for overrides, license_value, timeout in (
            ({}, "2100@vivado-lic.fpgachina.svc.cluster.local", "300000000"),
            ({"XILINXD_LICENSE_FILE": "2100@custom", "FLEXLM_TIMEOUT": "123"},
             "2100@custom", "123"),
        ):
            with self.subTest(overrides=overrides):
                result = self.run_script(ROOT / "run.sh", task, "output with spaces",
                                         WORKER_EXIT="7", **overrides)
                self.assertEqual(result.returncode, 7, result.stderr)
                data = json.loads((self.root / "capture.json").read_text())
                self.assertEqual(data["arguments"], [
                    "-B", "-m", "agent.main", "--input", str(task),
                    "--output", str(self.root / "output with spaces")])
                self.assertEqual((data["license"], data["flexlm"]), (license_value, timeout))

    def test_llamacpp_check_matches_deployed_configuration_without_starting(self):
        result = self.run_script(ROOT / "serve/llamacpp.sh", "--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        configuration = json.loads(result.stdout)
        arguments = configuration["command"]
        self.assertEqual(arguments[0], "/opt/llamacpp/llama-server")
        for option, expected in (("--alias", "Qwen3.8-27B-Q4_K_M"),
                                 ("--host", "127.0.0.1"), ("--port", "8000"),
                                 ("--ctx-size", "32768"), ("--parallel", "1"),
                                 ("--reasoning-budget", "16384")):
            self.assertEqual(arguments[arguments.index(option) + 1], expected)
        self.assertEqual(configuration["context_per_slot"], 32768)
        self.assertNotIn("--spec-type", arguments)
        self.assertFalse((self.root / "runtime").exists())

    def test_llamacpp_check_preserves_explicit_paths_and_trial_configuration(self):
        weights = self.root / "weights with spaces.gguf"
        result = self.run_script(ROOT / "serve/llamacpp.sh", "--check", "--parallel", "1",
                                 MODEL=str(weights), MODEL_NAME="trial-model", MAX_LEN="24576",
                                 PORT="8123", LLAMA_SERVER="/opt/custom/llama-server")
        self.assertEqual(result.returncode, 0, result.stderr)
        configuration = json.loads(result.stdout)
        arguments = configuration["command"]
        self.assertEqual(arguments[0], "/opt/custom/llama-server")
        for option, expected in (("--model", str(weights)), ("--alias", "trial-model"),
                                 ("--port", "8123"), ("--ctx-size", "24576")):
            self.assertEqual(arguments[arguments.index(option) + 1], expected)
        self.assertFalse(configuration["weights_present"])

    def test_llamacpp_requires_existing_local_weights(self):
        result = self.run_script(ROOT / "serve/llamacpp.sh", MODEL=str(self.root / "missing"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Local GGUF is missing or has the wrong size", result.stderr)
        self.assertFalse((self.root / "capture.json").exists())

    def prepare_start(self, *, fail=False):
        serve = self.root / "serve"
        serve.mkdir()
        shutil.copyfile(ROOT / "serve/start.sh", serve / "start.sh")
        shutil.copyfile(ROOT / "manifest.json", self.root / "manifest.json")
        worker = serve / "llamacpp.sh"
        worker.write_text("#!/bin/bash\nexit 7\n" if fail else
                          '#!/bin/bash\nprintf "started\\n" >> "$READY_FILE"\n')
        worker.chmod(0o755)
        # Do not run the real long-lived EDA deletion loop in software tests.
        self.executable("setsid", '#!/bin/bash\n'
                        'if [ "$1" = flock ]; then exit 0; fi\nexec "$@"\n')
        self.executable("curl", f'''#!{sys.executable}
import json, os, sys
from pathlib import Path
if not Path(os.environ["READY_FILE"]).exists():
    sys.exit(7)
print(json.dumps({{"data": [{{"id": os.environ.get("SERVED_MODEL", "Qwen3.8-27B-Q4_K_M")}}]}}))
''')
        return serve / "start.sh"

    def test_start_waits_for_model_and_repeated_start_does_not_launch_again(self):
        script = self.prepare_start()
        for _ in range(2):
            result = self.run_script(script)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "ready").read_text().splitlines(), ["started"])

    def test_start_rejects_wrong_model_and_reports_worker_failure(self):
        script = self.prepare_start(fail=True)
        (self.root / "ready").touch()
        result = self.run_script(script, SERVED_MODEL="another-model")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("exited during startup", result.stderr)


if __name__ == "__main__":
    unittest.main()
