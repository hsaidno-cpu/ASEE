from __future__ import annotations

from pathlib import Path
from typing import Any
import json

from .contracts import GoalSpec
from .execution import CheckResult


def build_evolution_plan(goal: GoalSpec, checks: list[CheckResult], backend_configured: bool, iteration_count: int, criterion_results: list[dict[str, Any]]) -> dict[str, Any]:
    failures = [c for c in checks if not c.passed]
    recommendations = []
    if failures:
        recommendations.append({
            "priority": "P0", "type": "reliability", "action": "Resolve failing verification commands before declaring capability verified",
            "evidence": [f"exit={c.exit_code}; command={' '.join(c.command)}" for c in failures],
            "status": "OPEN",
        })
    if not backend_configured:
        recommendations.append({
            "priority": "P1", "type": "engineering-provider", "action": "Configure a compatible engineering provider to enable autonomous code generation and repair",
            "evidence": ["ASEE_API_KEY is not configured"], "status": "BLOCKED",
        })
    unmapped = [row["criterion"] for row in criterion_results if row["status"] != "PASS"]
    if unmapped:
        recommendations.append({
            "priority": "P0", "type": "acceptance", "action": "Map every acceptance criterion to observable test evidence and rerun verification",
            "evidence": unmapped, "status": "OPEN",
        })
    return {
        "goal_id": goal.goal_id,
        "iteration_count": iteration_count,
        "overall_status": "EVOLUTION_REQUIRED" if recommendations else "STABLE",
        "recommendations": recommendations,
        "policy": "Evidence-linked proposals only; no self-promotion or protected-source mutation",
    }


def write_evolution_plan(path: Path, plan: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
