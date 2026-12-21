from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .contracts import GoalSpec


@dataclass(frozen=True)
class Capability:
    capability_id: str
    name: str
    purpose: str
    lifecycle_state: str
    dependencies: tuple[str, ...]
    evidence_required: tuple[str, ...]
    autonomous: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


CATALOG = (
    Capability("ASEE-CAP-001", "Goal-to-Architecture", "Translate a goal contract into bounded architecture domains and gates", "IMPLEMENTED", (), ("goal.json", "architecture.json"), True),
    Capability("ASEE-CAP-002", "Autonomous Engineering", "Apply controlled code changes through a configured engineering backend", "AVAILABLE_WITH_PROVIDER", ("ASEE-CAP-001",), ("change_manifest.json", "patch_digest"), True),
    Capability("ASEE-CAP-003", "Capability Discovery", "Resolve required capabilities from the local capability catalog", "IMPLEMENTED", ("ASEE-CAP-001",), ("capabilities.json",), True),
    Capability("ASEE-CAP-004", "Self-Testing", "Execute declared verification commands with timeouts and captured output", "IMPLEMENTED", ("ASEE-CAP-001",), ("test-results.json",), True),
    Capability("ASEE-CAP-005", "Failure Recovery", "Retry bounded failed verification cycles and preserve failure evidence", "IMPLEMENTED", ("ASEE-CAP-004",), ("recovery-log.json",), True),
    Capability("ASEE-CAP-006", "Evidence Ledger", "Append hash-chained, tamper-evident event and evidence records", "IMPLEMENTED", (), ("evidence.sqlite3", "ledger-verification.json"), True),
    Capability("ASEE-CAP-007", "Evolution Engine", "Convert verification outcomes into prioritized, evidence-linked evolution proposals", "IMPLEMENTED", ("ASEE-CAP-004", "ASEE-CAP-006"), ("evolution-plan.json",), True),
    Capability("ASEE-CAP-008", "Reproducible Deployment", "Create deterministic source archives and SHA-256 manifests", "IMPLEMENTED", ("ASEE-CAP-004",), ("artifact.tar.gz", "artifact.sha256"), True),
)


def discover(goal: GoalSpec) -> list[dict[str, Any]]:
    """Return the explicit ASEE capability inventory; no runtime claims are inferred."""
    capabilities = []
    for capability in CATALOG:
        row = capability.to_dict()
        row["selected_for_goal"] = True
        row["goal_id"] = goal.goal_id
        if capability.capability_id == "ASEE-CAP-002":
            row["availability_reason"] = "Requires ASEE_API_KEY and a compatible chat-completions endpoint"
        capabilities.append(row)
    return capabilities
