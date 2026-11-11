"""Single directory contract for one immutable request and its engine evidence.

This module does not import the engine or own its execution policy.
"""
from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class JobWorkspace:
    root: Path

    @property
    def input(self) -> Path:
        return self.root / "input"

    @property
    def output(self) -> Path:
        return self.root / "output"

    @property
    def solution(self) -> Path:
        return self.output / "solution.v"

    @property
    def report(self) -> Path:
        return self.output / "solve-result.json"

    @property
    def config_file(self) -> Path:
        return self.root / "config.json"

    @property
    def review(self) -> Path:
        return self.root / "experience-review"

    def prepare(self, prompt: str, interface: str, configuration: dict):
        self.input.mkdir(parents=True)
        (self.input / "prompt.txt").write_text(prompt, encoding="utf-8", newline="")
        (self.input / "interface.txt").write_text(interface, encoding="utf-8")
        self.config_file.write_text(json.dumps(configuration, ensure_ascii=False), encoding="utf-8")
