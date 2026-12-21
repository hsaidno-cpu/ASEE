from __future__ import annotations

from pathlib import Path
from typing import Any
import hashlib
import json
import os

from .capabilities import discover
from .contracts import GoalSpec
from .deployment import reproducible_archive, source_manifest
from .engineering import EngineeringBackend, OpenAICompatibleBackend, ProviderNotConfigured, apply_changes, snapshot_workspace
from .evolution import build_evolution_plan, write_evolution_plan
from .execution import feedback_from_results, run_checks
from .ledger import EvidenceLedger
from .planner import compile_architecture


class AseeRunError(RuntimeError):
    pass


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare_workspace(root: Path) -> tuple[GoalSpec, dict[str, Any], list[dict[str, Any]], EvidenceLedger]:
    goal = GoalSpec.load(root / "goal.json")
    state = root / ".asee"
    state.mkdir(parents=True, exist_ok=True)
    plan = compile_architecture(goal).to_dict()
    capabilities = discover(goal)
    _write_json(state / "architecture.json", plan)
    _write_json(state / "capabilities.json", capabilities)
    ledger = EvidenceLedger(state / "evidence.sqlite3")
    ledger.append("workspace.prepared", {"goal_id": goal.goal_id, "architecture_id": plan["plan_id"], "capability_count": len(capabilities)})
    return goal, plan, capabilities, ledger


def execute_run(root: Path, max_iterations: int | None = None) -> dict[str, Any]:
    root = root.resolve()
    if not root.is_dir():
        raise AseeRunError(f"Workspace does not exist: {root}")
    goal = GoalSpec.load(root / "goal.json")
    state = root / ".asee"
    state.mkdir(parents=True, exist_ok=True)
    architecture_path = state / "architecture.json"
    architecture = json.loads(architecture_path.read_text(encoding="utf-8")) if architecture_path.exists() else compile_architecture(goal).to_dict()
    capabilities = discover(goal)
    _write_json(state / "architecture.json", architecture)
    _write_json(state / "capabilities.json", capabilities)
    ledger = EvidenceLedger(state / "evidence.sqlite3")
    ledger.append("run.started", {"goal_id": goal.goal_id, "workspace": root.name})

    backend: EngineeringBackend | None = None
    try:
        backend = OpenAICompatibleBackend(timeout=goal.timeout_seconds)
    except ProviderNotConfigured:
        backend = None
    backend_configured = backend is not None
    attempts = max_iterations or goal.max_iterations
    attempts = max(1, min(attempts, 10))
    all_change_sets = []
    latest_checks = []
    feedback = "Initial implementation pass. Review the workspace and implement the goal while satisfying the acceptance criteria."
    iteration_count = 0

    for iteration in range(1, attempts + 1):
        iteration_count = iteration
        if backend is not None:
            snapshot = snapshot_workspace(root)
            try:
                result = backend.implement_or_repair(goal, architecture, feedback, snapshot)
                applied = apply_changes(root, result.changes)
                all_change_sets.extend(applied)
                ledger.append("engineering.changes_applied", {"iteration": iteration, "summary": result.summary, "changes": applied})
            except Exception as exc:
                ledger.append("engineering.backend_error", {"iteration": iteration, "error": f"{type(exc).__name__}: {exc}"})
                feedback = f"Engineering backend failed: {type(exc).__name__}: {exc}. Diagnose the provider issue; do not fabricate a success."
                if iteration == attempts:
                    break
                continue
        else:
            if iteration == 1:
                ledger.append("engineering.blocked", {"reason": "ASEE_API_KEY is not configured", "status": "NOT_RUN"})
        latest_checks = run_checks(root, goal)
        check_dicts = [c.to_dict() for c in latest_checks]
        _write_json(state / "test-results.json", {"iteration": iteration, "checks": check_dicts})
        ledger.append("verification.completed", {"iteration": iteration, "passed": all(c.passed for c in latest_checks), "checks": check_dicts})
        if all(c.passed for c in latest_checks):
            break
        feedback = feedback_from_results(latest_checks)
        ledger.append("recovery.retry_scheduled", {"iteration": iteration, "next_iteration": iteration + 1, "max_iterations": attempts})
        if backend is None:
            ledger.append("recovery.blocked", {"iteration": iteration, "reason": "No engineering backend configured; bounded retry cannot modify source"})
            break

    passed = bool(latest_checks) and all(check.passed for check in latest_checks)
    captured_output = "\n".join(check.stdout + "\n" + check.stderr for check in latest_checks)
    criterion_results = []
    for criterion in goal.acceptance_criteria:
        refs = goal.acceptance_evidence_map.get(criterion, ())
        found = [ref for ref in refs if ref in captured_output]
        criterion_passed = bool(refs) and len(found) == len(refs) and passed
        criterion_results.append({
            "criterion": criterion,
            "status": "PASS" if criterion_passed else ("UNMAPPED" if not refs else "NOT_EVIDENCED"),
            "evidence_references": list(refs),
            "matched_references": found,
        })
    acceptance_passed = bool(criterion_results) and all(item["status"] == "PASS" for item in criterion_results)
    check_summary = {"passed": passed, "checks": [c.to_dict() for c in latest_checks], "acceptance_criteria": criterion_results, "acceptance_passed": acceptance_passed}
    _write_json(state / "test-results.json", {"iteration": iteration_count, **check_summary})
    evolution = build_evolution_plan(goal, latest_checks, backend_configured, iteration_count, criterion_results)
    write_evolution_plan(state / "evolution-plan.json", evolution)
    ledger.append("evolution.plan_created", {"status": evolution["overall_status"], "recommendation_count": len(evolution["recommendations"])})

    source_files = source_manifest(root)
    evidence_files = ["goal.json", ".asee/architecture.json", ".asee/capabilities.json", ".asee/test-results.json", ".asee/evolution-plan.json"]
    evidence_digests = []
    for relative in evidence_files:
        candidate = root / relative
        if candidate.exists():
            evidence_digests.append({"path": relative, "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()})
    _write_json(state / "source-manifest.json", source_files)
    _write_json(state / "evidence-manifest.json", evidence_digests)
    ledger.append("evidence.snapshot_created", {"source_file_count": len(source_files), "evidence_files": evidence_digests})
    integrity = ledger.verify()
    _write_json(state / "ledger-verification.json", integrity)
    ledger.append("ledger.integrity_checked", integrity)
    archive, archive_digest = reproducible_archive(root, state / "dist")
    ledger.append("package.created", {"archive": str(archive.relative_to(root)), "sha256": archive_digest, "verified_tests": passed})
    verification_status = "PASS" if passed and acceptance_passed else "FAIL_OR_INCOMPLETE"
    engineering_success = backend_configured and bool(all_change_sets) and verification_status == "PASS" and integrity["valid"]
    engineering_status = "VERIFIED" if engineering_success else ("NO_CHANGE" if backend_configured else "NOT_RUN")
    evolution_status = "VERIFIED" if engineering_success and evolution["overall_status"] == "STABLE" else ("IMPROVEMENT_REQUIRED" if engineering_success else "NOT_RUN")
    preliminary_status = "VERIFIED" if engineering_success else ("VERIFICATION_ONLY" if verification_status == "PASS" and integrity["valid"] else "UNVERIFIED")
    result = {
        "goal_id": goal.goal_id,
        "status": preliminary_status,
        "verification_status": verification_status,
        "engineering_success_status": engineering_status,
        "evolution_success_status": evolution_status,
        "engineering_backend_configured": backend_configured,
        "engineering_changes": all_change_sets,
        "iteration_count": iteration_count,
        "verification": check_summary,
        "acceptance_passed": acceptance_passed,
        "ledger_integrity_before_final_event": integrity,
        "archive": str(archive.relative_to(root)),
        "archive_sha256": archive_digest,
        "evolution_plan": str((state / "evolution-plan.json").relative_to(root)),
    }
    ledger.append("run.completed", result)
    final_integrity = ledger.verify()
    _write_json(state / "ledger-verification.json", final_integrity)
    result["ledger_integrity_final"] = final_integrity
    if not final_integrity["valid"]:
        result["status"] = "UNVERIFIED"
    elif preliminary_status == "VERIFIED" and engineering_success:
        result["status"] = "VERIFIED"
    elif preliminary_status == "VERIFICATION_ONLY":
        result["status"] = "VERIFICATION_ONLY"
    else:
        result["status"] = "UNVERIFIED"
    _write_json(state / "run-report.json", result)
    return result
