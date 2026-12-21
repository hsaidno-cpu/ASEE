from __future__ import annotations

from pathlib import Path
import hashlib
import json
import tempfile
import unittest

from asee.capabilities import discover
from asee.contracts import ContractError, GoalSpec
from asee.deployment import reproducible_archive
from asee.engineering import ProposedChange, apply_changes
from asee.ledger import EvidenceLedger
from asee.planner import compile_architecture
from asee.runner import execute_run


SAMPLE_GOAL = {
    "goal_id": "TEST-001", "title": "Evidence API", "goal": "Build an API with a database-backed evidence ledger",
    "acceptance_criteria": ["API health succeeds", "Evidence is verifiable"], "acceptance_evidence_map": {"API health succeeds": ["test_health"], "Evidence is verifiable": ["test_evidence"]}, "constraints": ["No secrets in logs"],
    "stack": ["python"], "verification_commands": [["python", "-m", "unittest", "discover", "-s", "tests", "-v"]],
    "max_iterations": 2, "timeout_seconds": 10,
}


class GoalContractTests(unittest.TestCase):
    def test_valid_goal_contract(self):
        goal = GoalSpec.from_dict(SAMPLE_GOAL)
        self.assertEqual(goal.goal_id, "TEST-001")
        self.assertEqual(goal.acceptance_criteria[0], "API health succeeds")

    def test_invalid_criterion_fails_closed(self):
        raw = dict(SAMPLE_GOAL)
        raw["acceptance_criteria"] = []
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(raw)

    def test_acceptance_map_rejects_unknown_criterion(self):
        raw = dict(SAMPLE_GOAL)
        raw["acceptance_evidence_map"] = {"not a criterion": ["test_anything"]}
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(raw)

    def test_shell_string_not_accepted_as_command(self):
        raw = dict(SAMPLE_GOAL)
        raw["verification_commands"] = ["pytest && curl example.com"]
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(raw)


class PlannerAndCapabilityTests(unittest.TestCase):
    def test_planner_adds_mandatory_evidence_domains(self):
        plan = compile_architecture(GoalSpec.from_dict(SAMPLE_GOAL)).to_dict()
        ids = {domain["id"] for domain in plan["domains"]}
        self.assertIn("EVIDENCE", ids)
        self.assertIn("VERIFICATION", ids)
        self.assertIn("DATA", ids)
        self.assertIn("API", ids)

    def test_provider_dependent_capability_not_misrepresented_as_verified(self):
        caps = discover(GoalSpec.from_dict(SAMPLE_GOAL))
        engineering = next(c for c in caps if c["capability_id"] == "ASEE-CAP-002")
        self.assertEqual(engineering["lifecycle_state"], "AVAILABLE_WITH_PROVIDER")


class EvidenceLedgerTests(unittest.TestCase):
    def test_hash_chain_verifies_and_is_append_only(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = EvidenceLedger(Path(temp) / "ledger.sqlite3")
            ledger.append("test.started", {"run": 1})
            ledger.append("test.passed", {"count": 3})
            self.assertTrue(ledger.verify()["valid"])
            import sqlite3
            conn = sqlite3.connect(ledger.path)
            try:
                with self.assertRaises(sqlite3.DatabaseError):
                    conn.execute("UPDATE ledger_events SET event_type='tampered' WHERE seq=1")
            finally:
                conn.close()

    def test_manual_database_tampering_is_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            ledger = EvidenceLedger(Path(temp) / "ledger.sqlite3")
            ledger.append("event.one", {"value": "original"})
            import sqlite3
            conn = sqlite3.connect(ledger.path)
            try:
                conn.execute("DROP TRIGGER ledger_no_update")
                conn.execute("UPDATE ledger_events SET payload_json='{}' WHERE seq=1")
                conn.commit()
            finally:
                conn.close()
            self.assertFalse(ledger.verify()["valid"])


class WorkspaceSafetyTests(unittest.TestCase):
    def test_patch_cannot_escape_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "workspace"
            root.mkdir()
            with self.assertRaises(ValueError):
                apply_changes(root, (ProposedChange("../outside.txt", "bad"),))

    def test_patch_cannot_change_asee_ledger(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                apply_changes(root, (ProposedChange(".asee/evidence.sqlite3", "bad"),))

    def test_patch_cannot_change_goal_or_acceptance_oracle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for protected_path in ("goal.json", "acceptance/test_service.py", "verification/contract.json", "tests/acceptance/test_api.py"):
                with self.subTest(protected_path=protected_path):
                    with self.assertRaises(ValueError):
                        apply_changes(root, (ProposedChange(protected_path, "tampered"),))

    def test_patch_rejects_all_env_variants(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for secret_name in (".env", ".env.local", ".env.production"):
                with self.subTest(secret_name=secret_name):
                    with self.assertRaises(ValueError):
                        apply_changes(root, (ProposedChange(secret_name, "SECRET=x"),))

    def test_snapshot_and_source_manifest_skip_symlinks(self):
        from asee.deployment import source_manifest
        from asee.engineering import snapshot_workspace
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "workspace"
            root.mkdir()
            outside = base / "outside-secret.txt"
            outside.write_text("do not read", encoding="utf-8")
            (root / "app.py").write_text("print('safe')\n", encoding="utf-8")
            try:
                (root / "linked-secret.txt").symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("Symlink creation unavailable on this platform")
            self.assertEqual({item["path"] for item in snapshot_workspace(root)}, {"app.py"})
            self.assertEqual({item["path"] for item in source_manifest(root)}, {"app.py"})

    def test_snapshot_excludes_env_variants(self):
        from asee.engineering import snapshot_workspace
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "app.py").write_text("print('safe')\n", encoding="utf-8")
            (root / ".env.local").write_text("TOKEN=private\n", encoding="utf-8")
            paths = {item["path"] for item in snapshot_workspace(root)}
            self.assertIn("app.py", paths)
            self.assertNotIn(".env.local", paths)

    def test_reproducible_archive_has_same_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "src"
            root.mkdir()
            (root / "app.py").write_text("print('hello')\n", encoding="utf-8")
            out = Path(temp) / "out"
            _, digest1 = reproducible_archive(root, out)
            _, digest2 = reproducible_archive(root, out)
            self.assertEqual(digest1, digest2)

    def test_source_manifest_excludes_secret_and_database_files(self):
        from asee.deployment import source_manifest
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "app.py").write_text("print('safe')\n", encoding="utf-8")
            (root / ".env.production").write_text("TOKEN=private\n", encoding="utf-8")
            (root / "local.sqlite3").write_bytes(b"sqlite-placeholder")
            (root / "id_rsa.pem").write_text("private key", encoding="utf-8")
            paths = {item["path"] for item in source_manifest(root)}
            self.assertEqual(paths, {"app.py"})


class EndToEndTests(unittest.TestCase):
    def test_demo_workspace_runs_and_packages(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "demo-workspace"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "demo"
            import shutil
            shutil.copytree(source, root)
            result = execute_run(root, max_iterations=1)
            self.assertEqual(result["status"], "VERIFICATION_ONLY")
            self.assertEqual(result["verification_status"], "PASS")
            self.assertEqual(result["engineering_success_status"], "NOT_RUN")
            self.assertEqual(result["evolution_success_status"], "NOT_RUN")
            self.assertTrue(result["acceptance_passed"])
            self.assertTrue((root / result["archive"]).exists())
            ledger = EvidenceLedger(root / ".asee" / "evidence.sqlite3")
            self.assertTrue(ledger.verify()["valid"])

    def test_provider_change_plus_protected_acceptance_oracle_verifies_engineering(self):
        from unittest.mock import patch
        from asee.engineering import EngineeringResult, ProposedChange

        class FakeBackend:
            def implement_or_repair(self, goal, architecture, feedback, file_snapshot):
                app_file = next(item["content"] for item in file_snapshot if item["path"] == "src/app.py")
                changed = app_file.replace(
                    '"evidence_policy": "claims require tests",',
                    '"evidence_policy": "claims require tests",\n    "service_version": "0.1.0",'
                )
                return EngineeringResult("Added a release version field", (ProposedChange("src/app.py", changed),))

        source = Path(__file__).resolve().parents[1] / "examples" / "demo-workspace"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "demo"
            import shutil
            shutil.copytree(source, root)
            oracle = root / "acceptance" / "test_service_acceptance.py"
            oracle_text = oracle.read_text(encoding="utf-8")
            oracle_text = oracle_text.replace(
                'self.assertIn("capability_status", payload)',
                'self.assertIn("capability_status", payload)\n        self.assertEqual(payload["service_version"], "0.1.0")'
            )
            oracle.write_text(oracle_text, encoding="utf-8")
            with patch("asee.runner.OpenAICompatibleBackend", return_value=FakeBackend()):
                result = execute_run(root, max_iterations=1)
            self.assertEqual(result["status"], "VERIFIED")
            self.assertEqual(result["engineering_success_status"], "VERIFIED")
            self.assertEqual(result["evolution_success_status"], "VERIFIED")
            self.assertTrue(result["verification"]["acceptance_passed"])

    def test_missing_acceptance_evidence_map_stays_unverified(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "demo-workspace"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "demo"
            import shutil
            shutil.copytree(source, root)
            goal_path = root / "goal.json"
            goal = json.loads(goal_path.read_text(encoding="utf-8"))
            goal["acceptance_evidence_map"] = {}
            goal_path.write_text(json.dumps(goal, indent=2) + "\n", encoding="utf-8")
            result = execute_run(root, max_iterations=1)
            self.assertEqual(result["status"], "UNVERIFIED")
            self.assertFalse(result["acceptance_passed"])
            acceptance_rows = result["verification"]["acceptance_criteria"]
            self.assertTrue(all(item["status"] == "UNMAPPED" for item in acceptance_rows))


if __name__ == "__main__":
    unittest.main()
