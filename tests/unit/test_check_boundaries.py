"""Behavior tests for the repository's narrow import checker."""

from pathlib import Path
import tempfile
import unittest

from scripts.check_boundaries import scan


class BoundaryCheckerTests(unittest.TestCase):
    def check_tree(self, files):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative, content in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            return scan(root)

    def test_allowed_core_and_test_imports_pass(self):
        count, errors = self.check_tree({
            "agent/__init__.py": "",
            "agent/core.py": "from agent.run import artifacts\n",
            "agent/run/__init__.py": "",
            "agent/run/artifacts.py": "",
            "tests/__init__.py": "",
            "tests/unit/__init__.py": "",
            "tests/unit/test_core.py": "from agent import core\n",
        })
        self.assertEqual(count, 7)
        self.assertEqual(errors, [])

    def test_production_cannot_import_test_fixtures(self):
        _, errors = self.check_tree({
            "agent/__init__.py": "",
            "agent/core.py": "from tests.fixtures import sample\n",
            "tests/__init__.py": "",
            "tests/fixtures/__init__.py": "",
            "tests/fixtures/sample.py": "",
        })
        self.assertTrue(any("agent.core imports developer/test code: tests.fixtures"
                            in error for error in errors), errors)

    def test_package_initializer_cycle_is_reported(self):
        _, errors = self.check_tree({
            "agent/__init__.py": "",
            "agent/context/__init__.py": "from agent.solver import policy\n",
            "agent/context/prompts.py": "",
            "agent/solver/__init__.py": "from agent.context import prompts\n",
            "agent/solver/policy.py": "",
        })
        self.assertTrue(any("import cycle:" in error and "agent.context" in error
                            and "agent.solver" in error for error in errors), errors)

    def test_package_initializers_follow_owner_boundaries(self):
        _, errors = self.check_tree({
            "agent/context/__init__.py": "from agent.solver import runtime\n",
            "agent/solver/runtime.py": "",
            "agent/solver/__init__.py": "from agent.models.chat import ChatClient\n",
            "agent/models/chat.py": "",
            "adapter/windows/__init__.py": "from agent.solver import runtime\n",
        })
        self.assertTrue(any("agent.context imports outside" in error for error in errors), errors)
        self.assertTrue(any("agent.solver imports a concrete model" in error for error in errors), errors)
        self.assertTrue(any("adapter.windows imports outside" in error for error in errors), errors)

    def test_direct_package_import_cannot_bypass_owner_boundary(self):
        _, errors = self.check_tree({
            "agent/solver/runtime.py": "import adapter\n",
            "adapter/__init__.py": "",
        })
        self.assertTrue(any("agent.solver.runtime imports outside its boundary: adapter"
                            in error for error in errors), errors)

    def test_package_initializer_can_export_its_own_module(self):
        _, errors = self.check_tree({
            "agent/context/__init__.py": "from agent.context.prompts import SYSTEM\n",
            "agent/context/prompts.py": "SYSTEM = 'test'\n",
        })
        self.assertEqual(errors, [])

    def test_context_can_use_only_the_shared_run_measurement_utility(self):
        _, errors = self.check_tree({
            "agent/context/prompts.py": (
                "from agent.run.context_metrics import context_manifest\n"
                "from agent.run.events import Events\n"),
            "agent/run/context_metrics.py": "def context_manifest(): pass\n",
            "agent/run/events.py": "class Events: pass\n",
        })
        self.assertFalse(any("agent.run.context_metrics" in error for error in errors), errors)
        self.assertTrue(any("agent.run.events" in error for error in errors), errors)

    def test_wildcard_import_is_reported(self):
        _, errors = self.check_tree({
            "agent/__init__.py": "",
            "agent/core.py": "from agent.run import *\n",
            "agent/run/__init__.py": "",
        })
        self.assertTrue(any("wildcard import" in error for error in errors), errors)


    def test_new_package_directions_and_private_symbols_are_checked(self):
        _, errors = self.check_tree({
            "agent/__init__.py": "",
            "agent/solver/__init__.py": "",
            "agent/solver/runtime.py": "from agent.models.chat import ChatClient\n",
            "agent/models/__init__.py": "",
            "agent/models/chat.py": "from agent.tools.vivado import flow\n",
            "agent/tools/__init__.py": "",
            "agent/tools/vivado/__init__.py": "",
            "agent/tools/vivado/flow.py": "_hidden = 1\n",
            "adapter/__init__.py": "",
            "adapter/windows/__init__.py": "",
            "adapter/windows/bridge.py": (
                "from agent.solver import runtime\n"
                "from agent.tools.vivado.flow import _hidden\n"),
        })
        self.assertTrue(any("concrete model" in error for error in errors), errors)
        self.assertTrue(any("agent.models.chat imports outside" in error for error in errors), errors)
        self.assertTrue(any("adapter.windows.bridge imports outside" in error for error in errors), errors)
        self.assertTrue(any("private symbol" in error for error in errors), errors)

    def test_sys_path_mutation_is_rejected(self):
        _, errors = self.check_tree({
            "agent/__init__.py": "",
            "agent/main.py": "import sys\nsys.path.insert(0, '/tmp/other')\n",
        })
        self.assertTrue(any("sys.path mutation" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
