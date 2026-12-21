from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import os
import shlex
import shutil
import subprocess
import sys

from .contracts import GoalSpec


@dataclass(frozen=True)
class CheckResult:
    command: tuple[str, ...]
    exit_code: int
    passed: bool
    timed_out: bool
    stdout: str
    stderr: str
    duration_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": list(self.command), "exit_code": self.exit_code, "passed": self.passed,
            "timed_out": self.timed_out, "stdout": self.stdout, "stderr": self.stderr,
            "duration_seconds": round(self.duration_seconds, 3),
        }


def discover_verification_commands(root: Path, goal: GoalSpec) -> list[tuple[str, ...]]:
    if goal.verification_commands:
        return list(goal.verification_commands)
    has_python_tests = (root / "tests").exists() and any((root / "tests").glob("test_*.py"))
    if (root / "pyproject.toml").exists() or has_python_tests:
        return [(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")]
    if (root / "package.json").exists():
        return [("npm", "test", "--", "--runInBand")]
    if (root / "Cargo.toml").exists():
        return [("cargo", "test", "--locked")]
    return []


def run_checks(root: Path, goal: GoalSpec) -> list[CheckResult]:
    commands = discover_verification_commands(root, goal)
    if not commands:
        return [CheckResult(("NO_VERIFICATION_COMMAND_FOUND",), 2, False, False, "", "No supported verification command discovered. Declare verification_commands in goal.json.", 0.0)]
    results = []
    for command in commands:
        if not isinstance(command, tuple) or not command or not all(isinstance(x, str) for x in command):
            raise ValueError("Verification command must be a non-empty argv tuple")
        if shutil.which(command[0]) is None and not Path(command[0]).exists():
            results.append(CheckResult(command, 127, False, False, "", f"Executable not found: {command[0]}", 0.0))
            continue
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(root), "CI": "1", "PYTHONIOENCODING": "utf-8"}
        started = __import__("time").monotonic()
        try:
            completed = subprocess.run(
                list(command), cwd=root, env=env, text=True, capture_output=True,
                timeout=goal.timeout_seconds, check=False, shell=False,
            )
            duration = __import__("time").monotonic() - started
            results.append(CheckResult(command, completed.returncode, completed.returncode == 0, False,
                                       completed.stdout[-12000:], completed.stderr[-12000:], duration))
        except subprocess.TimeoutExpired as exc:
            duration = __import__("time").monotonic() - started
            stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            results.append(CheckResult(command, 124, False, True, stdout[-12000:], (stderr + "\nASEE: verification timeout")[ -12000:], duration))
    return results


def feedback_from_results(results: list[CheckResult]) -> str:
    failed = [r for r in results if not r.passed]
    if not failed:
        return "All verification commands passed. Preserve working behavior and focus on remaining acceptance criteria."
    sections = []
    for result in failed:
        sections.append(f"COMMAND: {shlex.join(result.command)}\nEXIT: {result.exit_code}\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
    return "Verification failures to diagnose and repair:\n\n" + "\n\n".join(sections)
