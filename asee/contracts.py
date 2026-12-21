from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import json


class ContractError(ValueError):
    """Raised when an input contract is invalid."""


@dataclass(frozen=True)
class GoalSpec:
    goal_id: str
    title: str
    goal: str
    acceptance_criteria: tuple[str, ...]
    acceptance_evidence_map: dict[str, tuple[str, ...]] = field(default_factory=dict)
    constraints: tuple[str, ...] = ()
    stack: tuple[str, ...] = ("python",)
    verification_commands: tuple[tuple[str, ...], ...] = ()
    max_iterations: int = 3
    timeout_seconds: int = 120

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GoalSpec":
        if not isinstance(raw, dict):
            raise ContractError("Goal specification must be a JSON object")
        required = ("goal_id", "title", "goal", "acceptance_criteria")
        missing = [key for key in required if key not in raw]
        if missing:
            raise ContractError(f"Missing required fields: {', '.join(missing)}")
        for key in ("goal_id", "title", "goal"):
            if not isinstance(raw[key], str) or not raw[key].strip():
                raise ContractError(f"{key} must be a non-empty string")
        criteria = raw["acceptance_criteria"]
        if not isinstance(criteria, list) or not criteria or not all(isinstance(x, str) and x.strip() for x in criteria):
            raise ContractError("acceptance_criteria must be a non-empty array of strings")
        evidence_raw = raw.get("acceptance_evidence_map", {})
        if not isinstance(evidence_raw, dict):
            raise ContractError("acceptance_evidence_map must be an object mapping each criterion to evidence references")
        evidence_map: dict[str, tuple[str, ...]] = {}
        for criterion, refs in evidence_raw.items():
            if criterion not in criteria:
                raise ContractError(f"acceptance_evidence_map contains an unknown criterion: {criterion}")
            if not isinstance(refs, list) or not refs or not all(isinstance(ref, str) and ref.strip() for ref in refs):
                raise ContractError(f"Evidence references for criterion must be a non-empty array: {criterion}")
            evidence_map[criterion.strip()] = tuple(ref.strip() for ref in refs)
        commands_raw = raw.get("verification_commands", [])
        if not isinstance(commands_raw, list):
            raise ContractError("verification_commands must be an array of argv arrays")
        commands: list[tuple[str, ...]] = []
        for command in commands_raw:
            if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
                raise ContractError("Each verification command must be a non-empty array of strings")
            commands.append(tuple(command))
        max_iterations = raw.get("max_iterations", 3)
        timeout_seconds = raw.get("timeout_seconds", 120)
        if type(max_iterations) is not int or not 1 <= max_iterations <= 10:
            raise ContractError("max_iterations must be an integer from 1 to 10")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 1800:
            raise ContractError("timeout_seconds must be an integer from 1 to 1800")
        if any("\x00" in item for command in commands for item in command):
            raise ContractError("verification command arguments must not contain NUL bytes")
        return cls(
            goal_id=raw["goal_id"].strip(),
            title=raw["title"].strip(),
            goal=raw["goal"].strip(),
            acceptance_criteria=tuple(x.strip() for x in criteria),
            acceptance_evidence_map=evidence_map,
            constraints=tuple(_string_list(raw.get("constraints", []), "constraints")),
            stack=tuple(_string_list(raw.get("stack", ["python"]), "stack")),
            verification_commands=tuple(commands),
            max_iterations=max_iterations,
            timeout_seconds=timeout_seconds,
        )

    @classmethod
    def load(cls, path: Path) -> "GoalSpec":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ContractError(f"Goal file not found: {path}") from exc
        except json.JSONDecodeError as exc:
            raise ContractError(f"Invalid JSON in {path}: {exc}") from exc
        return cls.from_dict(raw)

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "title": self.title,
            "goal": self.goal,
            "acceptance_criteria": list(self.acceptance_criteria),
            "acceptance_evidence_map": {key: list(value) for key, value in self.acceptance_evidence_map.items()},
            "constraints": list(self.constraints),
            "stack": list(self.stack),
            "verification_commands": [list(c) for c in self.verification_commands],
            "max_iterations": self.max_iterations,
            "timeout_seconds": self.timeout_seconds,
        }


def _string_list(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise ContractError(f"{name} must be an array of non-empty strings")
    return [x.strip() for x in value]
