from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any
import re

from .contracts import GoalSpec


@dataclass(frozen=True)
class ArchitecturePlan:
    plan_id: str
    goal_id: str
    architecture_style: str
    domains: tuple[dict[str, Any], ...]
    quality_gates: tuple[dict[str, Any], ...]
    execution_sequence: tuple[str, ...]
    non_goals: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


KEYWORD_DOMAINS = {
    "api": ("interface", "http", "endpoint", "rest", "api"),
    "data": ("data", "database", "record", "ledger", "history", "storage"),
    "agent": ("agent", "autonomous", "ai", "model", "prompt", "llm"),
    "security": ("security", "permission", "credential", "secret", "auth", "privacy"),
    "workflow": ("workflow", "orchestrat", "task", "process", "pipeline"),
    "analytics": ("analytics", "metric", "report", "dashboard", "measure"),
    "deployment": ("deploy", "deployment", "package", "release", "reproduc"),
}


def compile_architecture(goal: GoalSpec) -> ArchitecturePlan:
    corpus = " ".join((goal.title, goal.goal, *goal.acceptance_criteria, *goal.constraints)).lower()
    domains = []
    for domain, keywords in KEYWORD_DOMAINS.items():
        hits = [word for word in keywords if re.search(re.escape(word), corpus)]
        if hits:
            domains.append({"id": domain.upper(), "owner": domain, "reason": f"Matched goal vocabulary: {', '.join(hits[:5])}"})
    if not domains:
        domains.append({"id": "CORE", "owner": "core", "reason": "Default bounded core for an underspecified goal"})
    domains.extend([
        {"id": "VERIFICATION", "owner": "verification", "reason": "Mandatory independent test and acceptance evaluation"},
        {"id": "EVIDENCE", "owner": "evidence", "reason": "Mandatory provenance and immutable run history"},
    ])
    domains = list({item["id"]: item for item in domains}.values())
    gates = (
        {"id": "G0", "name": "Goal contract valid", "required": True},
        {"id": "G1", "name": "Architecture and capability map generated", "required": True},
        {"id": "G2", "name": "Implementation and workspace integrity checked", "required": True},
        {"id": "G3", "name": "Verification commands pass", "required": True},
        {"id": "G4", "name": "Evidence ledger chain verifies", "required": True},
        {"id": "G5", "name": "Reproducible package generated", "required": True},
    )
    return ArchitecturePlan(
        plan_id=f"ARCH-{goal.goal_id}",
        goal_id=goal.goal_id,
        architecture_style="modular_monolith_with_contract_boundaries",
        domains=tuple(domains),
        quality_gates=gates,
        execution_sequence=("goal_contract", "architecture", "capability_discovery", "engineering", "self_testing", "failure_recovery", "evidence", "evolution", "reproducible_packaging"),
        non_goals=("No autonomous merge to protected branches", "No credential or permission escalation", "No production deployment", "No self-promotion to VERIFIED without independent checks"),
    )
