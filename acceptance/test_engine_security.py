from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from asee.contracts import ContractError, GoalSpec
from asee.deployment import source_manifest
from asee.engineering import ProposedChange, apply_changes, snapshot_workspace
from asee.path_policy import normalize_relative_path


def valid_goal(**overrides):
    data = {
        "goal_id": "SECURITY-001",
        "title": "Security fixture",
        "goal": "Verify safe workspace behavior",
        "acceptance_criteria": ["safe changes are applied"],
        "max_iterations": 2,
        "timeout_seconds": 10,
        "verification_commands": [["python", "-V"]],
    }
    data.update(overrides)
    return data


class IndependentContractAcceptance(unittest.TestCase):
    def test_boolean_iteration_limit_is_rejected(self):
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(valid_goal(max_iterations=True))

    def test_boolean_timeout_is_rejected(self):
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(valid_goal(timeout_seconds=False))

    def test_nul_in_verification_argv_is_rejected(self):
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(valid_goal(verification_commands=[["python\x00evil"]]))

    def test_non_array_shell_command_is_rejected(self):
        with self.assertRaises(ContractError):
            GoalSpec.from_dict(valid_goal(verification_commands=["python -V"]))


class IndependentPathPolicyAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_normalized_relative_path_is_accepted(self):
        self.assertEqual(normalize_relative_path("src/module.py").as_posix(), "src/module.py")

    def test_parent_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_relative_path("../outside.txt")

    def test_windows_backslash_path_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_relative_path(r"..\outside.txt")

    def test_windows_drive_and_ads_paths_are_rejected(self):
        for raw in ("C:/outside.txt", "src/file.txt:secret"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                normalize_relative_path(raw)

    def test_absolute_path_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_relative_path("/tmp/outside.txt")

    def test_goal_contract_is_protected(self):
        with self.assertRaises(ValueError):
            apply_changes(self.root, (ProposedChange("goal.json", "{}"),))

    def test_root_acceptance_oracle_is_protected(self):
        with self.assertRaises(ValueError):
            apply_changes(self.root, (ProposedChange("acceptance/test_oracle.py", "# forged"),))

    def test_root_verification_oracle_is_protected(self):
        with self.assertRaises(ValueError):
            apply_changes(self.root, (ProposedChange("verification/oracle.py", "# forged"),))

    def test_nested_acceptance_oracle_is_protected(self):
        with self.assertRaises(ValueError):
            apply_changes(self.root, (ProposedChange("tests/acceptance/test_oracle.py", "# forged"),))

    def test_secret_material_is_rejected(self):
        paths = (".env.production", "id_rsa", ".aws/credentials", "credentials.local/token.json", "certs/client.pem")
        for name in paths:
            with self.subTest(name=name), self.assertRaises(ValueError):
                apply_changes(self.root, (ProposedChange(name, "secret"),))

    def test_symlinked_parent_is_rejected(self):
        protected = self.root / "acceptance"
        protected.mkdir()
        (self.root / "redirect").symlink_to(protected, target_is_directory=True)
        with self.assertRaises(ValueError):
            apply_changes(self.root, (ProposedChange("redirect/test_oracle.py", "# bypass"),))

    def test_symlinked_final_target_is_rejected(self):
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("safe", encoding="utf-8")
        (self.root / "target.txt").symlink_to(outside)
        with self.assertRaises(ValueError):
            apply_changes(self.root, (ProposedChange("target.txt", "tampered"),))
        self.assertEqual(outside.read_text(encoding="utf-8"), "safe")

    def test_entire_changeset_is_preflighted_before_any_write(self):
        with self.assertRaises(ValueError):
            apply_changes(self.root, (
                ProposedChange("src/safe.py", "print('safe')"),
                ProposedChange("acceptance/oracle.py", "# forbidden"),
            ))
        self.assertFalse((self.root / "src/safe.py").exists())

    def test_duplicate_paths_are_rejected(self):
        with self.assertRaises(ValueError):
            apply_changes(self.root, (
                ProposedChange("src/app.py", "one"),
                ProposedChange("src/app.py", "two"),
            ))

    def test_valid_multi_file_patch_is_applied(self):
        result = apply_changes(self.root, (
            ProposedChange("src/app.py", "print('ok')"),
            ProposedChange("docs/notes.md", "safe notes"),
        ))
        self.assertEqual(len(result), 2)
        self.assertEqual((self.root / "src/app.py").read_text(encoding="utf-8"), "print('ok')")
        self.assertEqual((self.root / "docs/notes.md").read_text(encoding="utf-8"), "safe notes")

    def test_snapshot_excludes_secret_files_and_symlinks(self):
        (self.root / "safe.txt").write_text("ok", encoding="utf-8")
        (self.root / ".env.production").write_text("token", encoding="utf-8")
        (self.root / ".env.example").write_text("KEY=replace-me", encoding="utf-8")
        (self.root / "id_ed25519").write_text("private", encoding="utf-8")
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        (self.root / "link.txt").symlink_to(outside)
        paths = {item["path"] for item in snapshot_workspace(self.root)}
        self.assertEqual(paths, {"safe.txt", ".env.example"})

    def test_non_secret_config_json_remains_in_snapshot_and_manifest(self):
        (self.root / "config.json").write_text("{\"feature\": true}", encoding="utf-8")
        snapshot_paths = {item["path"] for item in snapshot_workspace(self.root)}
        manifest_paths = {item["path"] for item in source_manifest(self.root)}
        self.assertIn("config.json", snapshot_paths)
        self.assertIn("config.json", manifest_paths)

    def test_source_manifest_excludes_secret_files_and_symlinks(self):
        (self.root / "source.py").write_text("print('ok')", encoding="utf-8")
        (self.root / ".netrc").write_text("password", encoding="utf-8")
        (self.root / "client.p12").write_text("private", encoding="utf-8")
        outside = Path(self.temp.name) / "outside.py"
        outside.write_text("outside", encoding="utf-8")
        (self.root / "outside.py").symlink_to(outside)
        paths = {item["path"] for item in source_manifest(self.root)}
        self.assertEqual(paths, {"source.py"})


if __name__ == "__main__":
    unittest.main()
