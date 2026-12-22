from __future__ import annotations

from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from asee.goal_cup import (
    GoalCupError,
    SessionStore,
    TraceWriter,
    _messages_for_request,
    list_workspace_files,
    read_workspace_file,
    validate_command,
    validate_fresh_workspace,
    validate_repo_url,
    write_workspace_file,
)


class GoalCupTraceTests(unittest.TestCase):
    def test_trace_writer_appends_one_json_object_per_event(self):
        with tempfile.TemporaryDirectory() as temp:
            trace = TraceWriter(Path(temp), "session-123")
            trace.append("model_call", call_id="call-1", status="success", request=[{"role": "user", "content": "build"}])
            trace.append("tool_call", call_id="tool-1", tool_name="list_files", status="success", result={"files": []})
            lines = trace.path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0])["event_type"], "model_call")
            self.assertEqual(json.loads(lines[1])["event_type"], "tool_call")

    def test_trace_writer_redacts_configured_secret_values(self):
        with tempfile.TemporaryDirectory() as temp:
            trace = TraceWriter(Path(temp), "session-123", secrets=("ghp_supersecretvalue123",))
            trace.append("tool_call", arguments="token=ghp_supersecretvalue123")
            payload = trace.path.read_text(encoding="utf-8")
            self.assertNotIn("ghp_supersecretvalue123", payload)
            self.assertIn("[REDACTED]", payload)


class GoalCupSessionTests(unittest.TestCase):
    def test_session_round_trips_and_resume_checks_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "product"
            workspace.mkdir()
            store = SessionStore(root / "sessions")
            session = store.create(workspace, "https://github.com/acme/product.git", "Build a product", 3600)
            loaded = store.load_latest(workspace)
            self.assertEqual(loaded["session_id"], session["session_id"])
            self.assertEqual(loaded["messages"][1]["content"], "Build a product")
            with self.assertRaises(GoalCupError):
                store.load_latest(root)

    def test_latest_session_pointer_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "product"
            workspace.mkdir()
            store = SessionStore(root / "sessions")
            store.latest_path.write_text("../../outside\n", encoding="utf-8")
            with self.assertRaises(GoalCupError):
                store.load_latest(workspace)


class GoalCupWorkspaceTests(unittest.TestCase):
    def test_fresh_empty_workspace_is_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / ".gitignore").write_text(".env*\n", encoding="utf-8")
            (workspace / ".env.local").write_text("GH_TOKEN=private\n", encoding="utf-8")
            validate_fresh_workspace(workspace)

    def test_existing_git_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / ".git").mkdir()
            with self.assertRaises(GoalCupError):
                validate_fresh_workspace(workspace)

    def test_prebuilt_product_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "README.md").write_text("already built", encoding="utf-8")
            with self.assertRaises(GoalCupError):
                validate_fresh_workspace(workspace)

    def test_repo_url_requires_plain_github_https_url(self):
        self.assertEqual(
            validate_repo_url("https://github.com/acme/product"),
            "https://github.com/acme/product.git",
        )
        for invalid in (
            "http://github.com/acme/product",
            "https://user:token@github.com/acme/product",
            "https://github.com/acme/product/issues",
            "https://evil.example/acme/product",
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(GoalCupError):
                    validate_repo_url(invalid)

    def test_file_listing_excludes_git_state_and_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "README.md").write_text("readme", encoding="utf-8")
            (workspace / ".env.local").write_text("TOKEN=secret", encoding="utf-8")
            (workspace / ".git").mkdir()
            (workspace / ".git" / "config").write_text("private", encoding="utf-8")
            (workspace / ".asee").mkdir()
            (workspace / ".asee" / "session.json").write_text("private", encoding="utf-8")
            result = list_workspace_files(workspace)
            self.assertEqual([item["path"] for item in result["files"]], ["README.md"])

    def test_read_and_write_reject_sensitive_and_protected_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "README.md").write_text("hello", encoding="utf-8")
            self.assertEqual(read_workspace_file(workspace, "README.md")["content"], "hello")
            for path in (".env.local", ".git/config", ".asee/session.json", "goal.json", "acceptance/oracle.py", "tests/acceptance/test_oracle.py"):
                with self.subTest(path=path):
                    with self.assertRaises(GoalCupError):
                        read_workspace_file(workspace, path) if path.startswith(".") else write_workspace_file(workspace, path, "blocked")
            with self.assertRaises(GoalCupError):
                write_workspace_file(workspace, ".env.local", "TOKEN=bad")

    def test_write_file_creates_product_source(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            result = write_workspace_file(workspace, "src/app.py", "print('ok')\n")
            self.assertEqual(result["written"]["path"], "src/app.py")
            self.assertEqual((workspace / "src" / "app.py").read_text(encoding="utf-8"), "print('ok')\n")


class GoalCupCommandPolicyTests(unittest.TestCase):
    def test_python_test_command_is_allowlisted(self):
        executable, subcommand = validate_command(["python", "-m", "unittest", "discover", "-s", "tests"])
        self.assertEqual(executable, "python")
        self.assertEqual(subcommand, "")

    def test_shell_and_unlisted_commands_are_rejected(self):
        for argv in (
            ["bash", "-lc", "echo bad"],
            ["curl", "https://example.com"],
            ["/usr/bin/python", "-c", "print(1)"],
            ["git", "reset", "--hard"],
            ["git", "push", "--force"],
            ["git", "commit", "--amend"],
        ):
            with self.subTest(argv=argv):
                with self.assertRaises(GoalCupError):
                    validate_command(argv)

    def test_only_origin_main_push_is_allowed(self):
        validate_command(["git", "push", "origin", "main"])
        with self.assertRaises(GoalCupError):
            validate_command(["git", "push", "origin", "feature/other"])


class GoalCupContextTests(unittest.TestCase):
    def test_context_window_keeps_root_goal(self):
        messages = [
            {"role": "system", "content": "root"},
            {"role": "user", "content": "goal"},
        ]
        messages.extend({"role": "user", "content": f"turn-{i}"} for i in range(100))
        shortened = _messages_for_request(messages, max_messages=20)
        self.assertLessEqual(len(shortened), 20)
        self.assertEqual(shortened[0]["content"], "root")
        self.assertEqual(shortened[1]["content"], "goal")

    def test_goal_cup_mode_fails_closed_without_https_proxy(self):
        from asee.goal_cup import _provider_opener
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(GoalCupError):
                _provider_opener(require_proxy=True)



class GoalCupSecretAndCompletionTests(unittest.TestCase):
    def test_workspace_secrets_are_moved_outside_product_and_restored_for_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "product"
            workspace.mkdir()
            env_file = workspace / ".env.local"
            env_file.write_text("GH_TOKEN=ghp_exampletoken123\nASEE_MODEL=unit-test-model\n", encoding="utf-8")
            store = SessionStore(root / "sessions")
            session = store.create(workspace, "https://github.com/acme/product.git", "Build a product", 3600)
            secrets = store.stash_workspace_secrets(workspace, session)
            self.assertFalse(env_file.exists())
            self.assertTrue(session["secret_file"])
            secret_path = Path(session["secret_file"])
            self.assertTrue(secret_path.is_file())
            self.assertNotIn(workspace.resolve(), secret_path.parents)
            self.assertEqual(secrets["GH_TOKEN"], "ghp_exampletoken123")
            self.assertEqual(store.load_secrets(session), secrets)
            if os.name != "nt":
                self.assertEqual(secret_path.stat().st_mode & 0o777, 0o600)

    def test_workspace_secret_reference_cannot_escape_vault(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "product"
            workspace.mkdir()
            store = SessionStore(root / "sessions")
            session = store.create(workspace, "https://github.com/acme/product.git", "Build a product", 3600)
            session["secret_file"] = str(root / "outside.env")
            (root / "outside.env").write_text("GH_TOKEN=leak\n", encoding="utf-8")
            with self.assertRaises(GoalCupError):
                store.load_secrets(session)

    def test_completion_requires_clean_main_and_matching_remote_sha(self):
        from types import SimpleNamespace
        from asee.goal_cup import verify_submission_completion
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "GOALCUP.md").write_text("Product intent\n", encoding="utf-8")
            (workspace / "LICENSE").write_text("MIT License\n", encoding="utf-8")
            results = iter([
                SimpleNamespace(stdout=""),
                SimpleNamespace(stdout="main\n"),
                SimpleNamespace(stdout="abc123\n"),
                SimpleNamespace(stdout="abc123\trefs/heads/main\n"),
            ])
            with patch("asee.goal_cup._run_setup_git", side_effect=lambda *args, **kwargs: next(results)):
                result = verify_submission_completion(workspace, {})
            self.assertEqual(result["head_sha"], "abc123")
            self.assertTrue(result["worktree_clean"])
            self.assertEqual(result["license"], "MIT")

    def test_completion_rejects_dirty_worktree(self):
        from asee.goal_cup import verify_submission_completion
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "GOALCUP.md").write_text("Product intent\n", encoding="utf-8")
            (workspace / "LICENSE").write_text("MIT License\n", encoding="utf-8")
            with patch("asee.goal_cup._run_setup_git", return_value=SimpleNamespace(stdout=" M app.py\n")):
                with self.assertRaises(GoalCupError):
                    verify_submission_completion(workspace, {})

    def test_completion_rejects_unpushed_head(self):
        from asee.goal_cup import verify_submission_completion
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "GOALCUP.md").write_text("Product intent\n", encoding="utf-8")
            (workspace / "LICENSE").write_text("MIT License\n", encoding="utf-8")
            results = iter([
                SimpleNamespace(stdout=""),
                SimpleNamespace(stdout="main\n"),
                SimpleNamespace(stdout="local-sha\n"),
                SimpleNamespace(stdout="remote-sha\trefs/heads/main\n"),
            ])
            with patch("asee.goal_cup._run_setup_git", side_effect=lambda *args, **kwargs: next(results)):
                with self.assertRaises(GoalCupError):
                    verify_submission_completion(workspace, {})

    def test_completion_requires_root_goal_cup_manifest_and_mit_license(self):
        from asee.goal_cup import verify_submission_completion
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "GOALCUP.md").write_text("Product intent\n", encoding="utf-8")
            (workspace / "LICENSE").write_text("Apache License\n", encoding="utf-8")
            with self.assertRaises(GoalCupError):
                verify_submission_completion(workspace, {})


if __name__ == "__main__":
    unittest.main()
