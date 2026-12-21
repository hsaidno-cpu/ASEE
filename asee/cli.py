from __future__ import annotations

from pathlib import Path
import argparse
import json
import sys
import uuid

from .contracts import GoalSpec
from .ledger import EvidenceLedger
from .planner import compile_architecture
from .report import build_html_report
from .runner import execute_run, prepare_workspace


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def command_init(args: argparse.Namespace) -> int:
    root = Path(args.workspace).resolve()
    root.mkdir(parents=True, exist_ok=True)
    goal_file = root / "goal.json"
    if goal_file.exists() and not args.force:
        raise SystemExit(f"Refusing to overwrite existing {goal_file}; use --force deliberately")
    spec = {
        "goal_id": args.goal_id or f"GOAL-{uuid.uuid4().hex[:10].upper()}",
        "title": args.title,
        "goal": args.goal,
        "acceptance_criteria": args.acceptance or ["The product launches successfully", "Critical behavior is covered by automated tests"],
        "acceptance_evidence_map": {},
        "constraints": args.constraint or ["Keep the implementation modular", "Preserve evidence for every verification claim"],
        "stack": ["python"],
        "verification_commands": [["python", "-m", "unittest", "discover", "-s", "tests", "-v"]],
        "max_iterations": 3,
        "timeout_seconds": 120,
    }
    GoalSpec.from_dict(spec)
    _write(goal_file, spec)
    (root / "src").mkdir(exist_ok=True)
    (root / "tests").mkdir(exist_ok=True)
    if not (root / "src" / "app.py").exists():
        (root / "src" / "app.py").write_text('"""Initial application entry point. Replace or extend through your engineering workflow."""\n\ndef main() -> int:\n    print("ASEE workspace initialized")\n    return 0\n\n\nif __name__ == "__main__":\n    raise SystemExit(main())\n', encoding="utf-8")
    if not (root / "tests" / "test_app.py").exists():
        (root / "tests" / "test_app.py").write_text('import unittest\n\nfrom src.app import main\n\n\nclass AppTests(unittest.TestCase):\n    def test_main_returns_success(self):\n        self.assertEqual(main(), 0)\n\n\nif __name__ == "__main__":\n    unittest.main()\n', encoding="utf-8")
    print(f"Initialized ASEE workspace: {root}")
    print(f"Goal contract: {goal_file}")
    return 0


def command_plan(args: argparse.Namespace) -> int:
    root = Path(args.workspace).resolve()
    goal = GoalSpec.load(root / "goal.json")
    plan = compile_architecture(goal).to_dict()
    state = root / ".asee"
    _write(state / "architecture.json", plan)
    ledger = EvidenceLedger(state / "evidence.sqlite3")
    ledger.append("architecture.compiled", {"goal_id": goal.goal_id, "plan_id": plan["plan_id"], "domain_count": len(plan["domains"])})
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    return 0


def command_run(args: argparse.Namespace) -> int:
    result = execute_run(Path(args.workspace), args.max_iterations)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] not in {"VERIFIED", "VERIFICATION_ONLY"}:
        return 2
    return 0


def command_verify(args: argparse.Namespace) -> int:
    ledger = EvidenceLedger(Path(args.workspace).resolve() / ".asee" / "evidence.sqlite3")
    result = ledger.verify()
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 3


def command_report(args: argparse.Namespace) -> int:
    path = build_html_report(Path(args.workspace).resolve())
    print(path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asee", description="Autonomous System Evolution Engine")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Create a new goal workspace")
    init.add_argument("workspace")
    init.add_argument("--title", required=True)
    init.add_argument("--goal", required=True)
    init.add_argument("--goal-id")
    init.add_argument("--acceptance", action="append")
    init.add_argument("--constraint", action="append")
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=command_init)
    plan = sub.add_parser("plan", help="Compile goal into architecture and gates")
    plan.add_argument("workspace")
    plan.set_defaults(func=command_plan)
    run = sub.add_parser("run", help="Run the autonomous engineering and verification loop")
    run.add_argument("workspace")
    run.add_argument("--max-iterations", type=int)
    run.set_defaults(func=command_run)
    verify = sub.add_parser("verify-ledger", help="Verify the append-only evidence hash chain")
    verify.add_argument("workspace")
    verify.set_defaults(func=command_verify)
    report = sub.add_parser("report", help="Generate a static HTML run report")
    report.add_argument("workspace")
    report.set_defaults(func=command_report)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        print(f"ASEE ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
