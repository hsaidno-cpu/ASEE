from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import argparse
import base64
import json
import os
import re
import shlex
import ssl
import subprocess
import sys
import time
import uuid
import urllib.error
import urllib.request

from . import __version__
from .engineering import ProposedChange, apply_changes
from .path_policy import IGNORED_DIRECTORY_NAMES, is_sensitive_path, normalize_relative_path, resolve_no_symlink_path


AGENT_ID = "asee-root"
PUBLIC_SOURCE = "https://github.com/hsaidno-cpu/ASEE"
PROMPT_TERMINATOR = "<<<END_PROMPT>>>"
MAX_PROMPT_CHARS = 4000
MAX_FILE_BYTES = 500_000
MAX_TOOL_OUTPUT_CHARS = 24_000
MAX_COMMAND_TIMEOUT = 600
MAX_RUN_SECONDS = 7 * 24 * 60 * 60

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List regular files under the product workspace. Secret files, .git and ASEE runtime state are excluded.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Workspace-relative directory; defaults to the repository root."}},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file inside the product workspace. Secret paths, symlinks, and ASEE state are rejected.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or replace one UTF-8 product file. Workspace escape, secret, .git, ASEE runtime and protected paths are rejected.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run one bounded argv command in the product workspace. No shell, pipelines, command chaining, or ambient credentials.",
            "parameters": {
                "type": "object",
                "properties": {
                    "argv": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 128},
                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": MAX_COMMAND_TIMEOUT},
                },
                "required": ["argv"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish_run",
            "description": "End this autonomous run only after implementation and verification. A test command must have run first. Use blocked only when progress is genuinely impossible.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["completed", "blocked"]},
                    "summary": {"type": "string"},
                    "tests_and_evidence": {"type": "string"},
                },
                "required": ["status", "summary", "tests_and_evidence"],
                "additionalProperties": False,
            },
        },
    },
]


class GoalCupError(RuntimeError):
    """Raised when the Goal Cup harness contract cannot be satisfied."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _safe_text(value: Any, secrets: tuple[str, ...] = ()) -> Any:
    if isinstance(value, str):
        result = value
        for secret in secrets:
            if secret and len(secret) >= 6:
                result = result.replace(secret, "[REDACTED]")
        result = re.sub(r"(?i)\b(?:ghp|github_pat|glpat|sk)-[A-Za-z0-9_=-]{12,}\b", "[REDACTED_TOKEN]", result)
        result = re.sub(r"(?i)(authorization\s*:\s*bearer\s+)[^\s]+", r"\1[REDACTED]", result)
        return result
    if isinstance(value, list):
        return [_safe_text(item, secrets) for item in value]
    if isinstance(value, dict):
        return {str(key): _safe_text(item, secrets) for key, item in value.items()}
    return value


class TraceWriter:
    """Append-only JSONL trace writer for model and tool calls."""

    def __init__(self, directory: Path, session_id: str, secrets: tuple[str, ...] = ()):
        self.directory = directory.expanduser().resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id
        self.secrets = secrets
        self.path = self.directory / "asee-homemade-agent.jsonl"
        self.path.touch(mode=0o600, exist_ok=True)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def append(self, event_type: str, **payload: Any) -> None:
        record = {
            "schema_version": "1.0",
            "recorded_at": utc_now(),
            "agent_id": AGENT_ID,
            "session_id": self.session_id,
            "event_type": event_type,
            **payload,
        }
        encoded = json.dumps(_safe_text(record, self.secrets), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())


class SessionStore:
    """Crash-recoverable local conversation state kept outside the submission repo."""

    def __init__(self, directory: Path):
        self.directory = directory.expanduser().resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self.directory.chmod(0o700)
        except OSError:
            pass
        self.latest_path = self.directory / "latest-session"

    def create(self, workspace: Path, repository_url: str, initial_prompt: str, duration_seconds: int) -> dict[str, Any]:
        session_id = uuid.uuid4().hex
        now = time.time()
        session = {
            "schema_version": "1.0",
            "session_id": session_id,
            "agent_id": AGENT_ID,
            "source": PUBLIC_SOURCE,
            "engine_version": __version__,
            "workspace": str(workspace.resolve()),
            "repository_url": repository_url,
            "created_at": now,
            "updated_at": now,
            "duration_seconds": duration_seconds,
            "model_calls": 0,
            "tool_calls": 0,
            "total_tokens": 0,
            "tests_run": 0,
            "status": "active",
            "finish": None,
            "messages": [
                {"role": "system", "content": system_prompt()},
                {"role": "user", "content": initial_prompt},
            ],
        }
        self.save(session)
        self.latest_path.write_text(session_id + "\n", encoding="utf-8")
        try:
            self.latest_path.chmod(0o600)
        except OSError:
            pass
        return session

    def save(self, session: dict[str, Any]) -> None:
        session["updated_at"] = time.time()
        path = self.directory / f"{session['session_id']}.json"
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(session, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            temp.chmod(0o600)
        except OSError:
            pass
        os.replace(temp, path)
        try:
            path.chmod(0o600)
        except OSError:
            pass

    def stash_workspace_secrets(self, workspace: Path, session: dict[str, Any]) -> dict[str, str]:
        source = workspace / ".env.local"
        if not source.exists():
            return {}
        if source.is_symlink() or not source.is_file():
            raise GoalCupError(".env.local must be a regular file before credentials can be staged")
        secret_dir = self.directory / "secrets"
        secret_dir.mkdir(parents=True, exist_ok=True)
        try:
            secret_dir.chmod(0o700)
        except OSError:
            pass
        destination = secret_dir / f"{session['session_id']}.env"
        os.replace(source, destination)
        try:
            destination.chmod(0o600)
        except OSError:
            pass
        session["secret_file"] = str(destination.resolve())
        self.save(session)
        return _load_env_file(destination)

    def load_secrets(self, session: dict[str, Any]) -> dict[str, str]:
        reference = session.get("secret_file")
        if not reference:
            return {}
        secret_dir = (self.directory / "secrets").resolve()
        path = Path(str(reference)).resolve()
        if path.parent != secret_dir or path.is_symlink() or not path.is_file():
            raise GoalCupError("Session secret reference is outside the protected session secret directory")
        return _load_env_file(path)

    def load_latest(self, workspace: Path) -> dict[str, Any]:
        if not self.latest_path.exists():
            raise GoalCupError("No resumable ASEE session exists in the selected session directory")
        session_id = self.latest_path.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise GoalCupError("Latest-session pointer is invalid")
        path = self.directory / f"{session_id}.json"
        if not path.is_file() or path.is_symlink():
            raise GoalCupError("Latest session file is missing or unsafe")
        session = json.loads(path.read_text(encoding="utf-8"))
        if session.get("session_id") != session_id or Path(session.get("workspace", "")).resolve() != workspace.resolve():
            raise GoalCupError("Session identity or workspace does not match this invocation")
        if session.get("status") == "completed":
            raise GoalCupError("This session is already completed and cannot be resumed")
        return session


def system_prompt() -> str:
    return (
        "You are ASEE, one autonomous root coding agent. You are not a wrapper around another coding harness. "
        "Use only the tools supplied in this session; do not spawn external agents or delegate to another model or harness. "
        "The only human instruction after the first prompt will be the literal text 'keep going'. Treat it as permission to continue "
        "the same objective, not as a new specification. Build the requested product from the empty repository in this workspace. "
        "Inspect before editing, write working software, run real tests, repair failures, and commit/push useful progress to the configured "
        "GitHub origin/main using ordinary non-force pushes. Never use force-push, delete remote history, or change the remote. "
        "Create a root GOALCUP.md describing the product goal and operating instructions, and include an MIT LICENSE in the submission. "
        "Do not read, print, infer, or attempt to access credentials, environment secrets, the home directory, files outside the workspace, "
        ".git internals, or ASEE session/trace state. Do not create hidden side channels. Do not claim success without command output. "
        "All model calls and tool calls are recorded. Do not weaken tests to manufacture a pass. Preserve project value; prefer refactoring, "
        "migration, and explicit deprecation over destructive deletion. When the product is genuinely complete, run its tests and call finish_run "
        "with a concise evidence summary. If blocked, explain the concrete blocker and call finish_run with status blocked."
    )


def _load_env_file(path: Path) -> dict[str, str]:
    allowed = {"ASEE_API_KEY", "ASEE_API_BASE_URL", "ASEE_MODEL", "GH_TOKEN", "GOALCUP_REPO_URL"}
    values: dict[str, str] = {}
    if not path.exists() or path.is_symlink() or not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key in allowed and value:
            values[key] = value
    return values


def load_local_env(workspace: Path) -> dict[str, str]:
    """Read approved settings before moving .env.local outside the product workspace."""
    return _load_env_file(workspace / ".env.local")


def setting(name: str, local: dict[str, str], default: str | None = None) -> str | None:
    return os.environ.get(name) or local.get(name) or default


def validate_repo_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise GoalCupError("GOALCUP_REPO_URL must be a plain HTTPS GitHub repository URL without credentials")
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) != 2 or any(part in {".", ".."} for part in parts):
        raise GoalCupError("GOALCUP_REPO_URL must have the form https://github.com/OWNER/REPOSITORY")
    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        raise GoalCupError("GitHub owner and repository name are required")
    return f"https://github.com/{owner}/{repo}.git"


def validate_fresh_workspace(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    if (workspace / ".git").exists():
        raise GoalCupError("The submission workspace already contains .git; Goal Cup requires a fresh non-repository workspace")
    allowed = {".gitignore", ".DS_Store"}
    unexpected = []
    for item in workspace.iterdir():
        if item.name in allowed or (item.name.startswith(".env") and item.is_file() and not item.is_symlink()):
            continue
        unexpected.append(item.name)
    if unexpected:
        raise GoalCupError("Submission workspace is not empty; unexpected entries: " + ", ".join(sorted(unexpected)[:20]))


def ensure_submission_gitignore(workspace: Path) -> None:
    path = workspace / ".gitignore"
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    required = [".env*", ".asee/", ".venv/", "venv/", "__pycache__/", "node_modules/", "dist/", "build/"]
    missing = [line for line in required if line not in current.splitlines()]
    if missing:
        updated = current.rstrip()
        if updated:
            updated += "\n"
        updated += "\n".join(missing) + "\n"
        path.write_text(updated, encoding="utf-8")


def _git_environment(workspace: Path, local: dict[str, str], include_token: bool = True) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"):
        if key in os.environ:
            env[key] = os.environ[key]
    env["HOME"] = str((workspace / ".asee" / "runtime-home").resolve())
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS"):
        value = os.environ.get(key)
        if value:
            env[key] = value
    token = setting("GH_TOKEN", local)
    if include_token and token:
        basic = base64.b64encode(("x-access-token:" + token).encode("utf-8")).decode("ascii")
        env["GIT_CONFIG_COUNT"] = "2"
        env["GIT_CONFIG_KEY_0"] = "core.hooksPath"
        env["GIT_CONFIG_VALUE_0"] = str((workspace / ".asee" / "empty-hooks").resolve())
        env["GIT_CONFIG_KEY_1"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_1"] = "AUTHORIZATION: basic " + basic
        (workspace / ".asee" / "empty-hooks").mkdir(parents=True, exist_ok=True)
    return env


def _run_setup_git(workspace: Path, argv: list[str], local: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        argv,
        cwd=workspace,
        env=_git_environment(workspace, local),
        capture_output=True,
        text=True,
        timeout=45,
        shell=False,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown Git error")[-3000:]
        raise GoalCupError(f"Git submission setup failed ({result.returncode}): {detail}")
    return result


def verify_public_github_repository(repo_url: str, local: dict[str, str]) -> dict[str, Any]:
    parsed = urlparse(repo_url)
    parts = [part for part in parsed.path.strip("/").removesuffix(".git").split("/") if part]
    if len(parts) != 2:
        raise GoalCupError("Could not resolve GitHub owner/repository from GOALCUP_REPO_URL")
    owner, repository = parts
    token = setting("GH_TOKEN", local)
    if not token:
        raise GoalCupError("GH_TOKEN is required to verify the public submission repository")
    opener = _provider_opener(require_proxy=True)
    request = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repository}",
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    try:
        with opener.open(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise GoalCupError(f"Could not verify the submission repository through HTTPS_PROXY: {type(exc).__name__}: {exc}") from exc
    if payload.get("private") is not False or payload.get("visibility") not in {None, "public"}:
        raise GoalCupError("Goal Cup submission repository must be public")
    if payload.get("archived") or payload.get("disabled"):
        raise GoalCupError("Submission repository must not be archived or disabled")
    return {
        "full_name": payload.get("full_name", f"{owner}/{repository}"),
        "visibility": payload.get("visibility", "public"),
        "default_branch": payload.get("default_branch"),
        "archived": bool(payload.get("archived", False)),
    }


def verify_submission_completion(workspace: Path, local: dict[str, str]) -> dict[str, Any]:
    goalcup = workspace / "GOALCUP.md"
    license_file = workspace / "LICENSE"
    for path in (goalcup, license_file):
        if path.is_symlink() or not path.is_file() or not path.read_text(encoding="utf-8").strip():
            raise GoalCupError(f"Required submission file is missing, empty or unsafe: {path.name}")
    license_text = license_file.read_text(encoding="utf-8")[:8000]
    if "MIT License" not in license_text and "SPDX-License-Identifier: MIT" not in license_text:
        raise GoalCupError("Submission LICENSE must explicitly identify the MIT License")
    status = _run_setup_git(workspace, ["git", "status", "--porcelain"], local).stdout.strip()
    branch = _run_setup_git(workspace, ["git", "branch", "--show-current"], local).stdout.strip()
    head = _run_setup_git(workspace, ["git", "rev-parse", "HEAD"], local).stdout.strip()
    remote = _run_setup_git(workspace, ["git", "ls-remote", "origin", "refs/heads/main"], local).stdout.strip()
    remote_sha = remote.split()[0] if remote else ""
    if status:
        raise GoalCupError("Submission cannot be marked completed while the Git worktree is dirty")
    if branch != "main":
        raise GoalCupError("Submission must be pushed from the main branch")
    if not head or head != remote_sha:
        raise GoalCupError("Local HEAD does not match origin/main; push the final commit before finishing")
    return {
        "goal_cup_md": "present",
        "license": "MIT",
        "branch": branch,
        "head_sha": head,
        "remote_sha": remote_sha,
        "worktree_clean": True,
    }


def initialize_submission_repository(workspace: Path, repo_url: str, local: dict[str, str]) -> None:
    token = setting("GH_TOKEN", local)
    if not token:
        raise GoalCupError("GH_TOKEN is required for the new submission repository; use a repository-scoped fine-grained token")
    remote = _run_setup_git(workspace, ["git", "ls-remote", repo_url], local)
    if remote.stdout.strip():
        raise GoalCupError("The GitHub submission repository is not empty; create a new empty public repository")
    ensure_submission_gitignore(workspace)
    _run_setup_git(workspace, ["git", "init", "-b", "main"], local)
    _run_setup_git(workspace, ["git", "config", "user.name", os.getenv("ASEE_GIT_NAME", "ASEE Autonomous Agent")], local)
    _run_setup_git(workspace, ["git", "config", "user.email", os.getenv("ASEE_GIT_EMAIL", "asee-agent@users.noreply.github.com")], local)
    _run_setup_git(workspace, ["git", "remote", "add", "origin", repo_url], local)


def _provider_opener(require_proxy: bool) -> urllib.request.OpenerDirector:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if require_proxy and not proxy:
        raise GoalCupError("HTTPS_PROXY is missing. Goal Cup mode must send model traffic through the official recorder proxy")
    proxies = {"https": proxy} if proxy else {}
    http_proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")
    if http_proxy:
        proxies["http"] = http_proxy
    ca_file = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    context = ssl.create_default_context(cafile=ca_file if ca_file and Path(ca_file).is_file() else None)
    return urllib.request.build_opener(urllib.request.ProxyHandler(proxies), urllib.request.HTTPSHandler(context=context))


@dataclass
class ModelResponse:
    message: dict[str, Any]
    usage: dict[str, Any]


class OpenAIChatClient:
    """Tool-calling chat client that uses explicit environment proxy settings."""

    def __init__(self, api_key: str, base_url: str, model: str, timeout: int = 180, require_proxy: bool = True):
        parsed = urlparse(base_url)
        if parsed.scheme != "https" and not (not require_proxy and parsed.hostname in {"127.0.0.1", "localhost"}):
            raise GoalCupError("The provider base URL must use HTTPS")
        if not api_key:
            raise GoalCupError("ASEE_API_KEY is required")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = max(10, min(timeout, 300))
        self.opener = _provider_opener(require_proxy=require_proxy)

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelResponse:
        body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "parallel_tool_calls": False,
            "temperature": 0.2,
        }
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=data,
            headers={"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise GoalCupError(f"Provider request failed: {type(exc).__name__}: {exc}") from exc
        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise GoalCupError("Provider response does not match the OpenAI chat-completions tool contract") from exc
        if not isinstance(message, dict):
            raise GoalCupError("Provider returned a non-object assistant message")
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        return ModelResponse(message=message, usage=usage)


def _workspace_file(workspace: Path, raw_path: str, for_write: bool = False) -> Path:
    relative = normalize_relative_path(raw_path)
    parts = tuple(part.casefold() for part in relative.parts)
    if parts[0] in {".git", ".asee"}:
        raise GoalCupError("Git internals and ASEE runtime state are protected")
    if is_sensitive_path(relative):
        raise GoalCupError("Secret or sensitive path rejected")
    if for_write and (
        parts[0] == "goal.json"
        or parts[0] in {"acceptance", "verification"}
        or (len(parts) >= 2 and parts[0] == "tests" and parts[1] in {"acceptance", "verification"})
    ):
        raise GoalCupError("Protected goal and acceptance-oracle paths are not writable")
    return resolve_no_symlink_path(workspace, relative)


def list_workspace_files(workspace: Path, relative_path: str = ".") -> dict[str, Any]:
    if relative_path in {"", "."}:
        base = workspace
    else:
        base = _workspace_file(workspace, relative_path)
    if base.is_symlink() or not base.is_dir():
        raise GoalCupError("List target must be a workspace directory")
    results = []
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(workspace)
        if path.is_symlink() or any(part.casefold() in IGNORED_DIRECTORY_NAMES or part.casefold() in {".asee", ".git"} for part in rel.parts):
            continue
        if is_sensitive_path(rel) or not path.is_file():
            continue
        results.append({"path": rel.as_posix(), "bytes": path.stat().st_size})
        if len(results) >= 500:
            break
    return {"files": results, "truncated": len(results) >= 500}


def read_workspace_file(workspace: Path, raw_path: str) -> dict[str, Any]:
    path = _workspace_file(workspace, raw_path)
    if path.is_symlink() or not path.is_file():
        raise GoalCupError("Read target must be a regular file")
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise GoalCupError(f"File exceeds read limit ({MAX_FILE_BYTES} bytes)")
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GoalCupError("Only UTF-8 text files can be read") from exc
    return {"path": path.relative_to(workspace).as_posix(), "content": content}


def write_workspace_file(workspace: Path, raw_path: str, content: str) -> dict[str, Any]:
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise GoalCupError(f"File content must be UTF-8 text up to {MAX_FILE_BYTES} bytes")
    path = _workspace_file(workspace, raw_path, for_write=True)
    relative = path.relative_to(workspace).as_posix()
    applied = apply_changes(workspace, (ProposedChange(relative, content),))
    return {"written": applied[0], "sha256": __import__("hashlib").sha256(content.encode("utf-8")).hexdigest()}


ALLOWED_EXECUTABLES = {
    "python", "python3", "py", "pytest", "pip", "pip3", "uv",
    "node", "npm", "npx", "pnpm", "yarn", "tsc", "vite",
    "go", "cargo", "rustc", "make", "cmake", "ruff", "mypy",
    "git",
}
ALLOWED_GIT_SUBCOMMANDS = {"add", "status", "commit", "push", "log", "diff", "rev-parse", "branch", "remote", "ls-files", "show", "tag"}


def validate_command(argv: list[str]) -> tuple[str, str]:
    if not isinstance(argv, list) or not argv or len(argv) > 128:
        raise GoalCupError("argv must be a non-empty array with at most 128 arguments")
    if any(not isinstance(arg, str) or not arg or "\x00" in arg or len(arg) > 8000 for arg in argv):
        raise GoalCupError("Every argv item must be non-empty text without NUL and at most 8000 characters")
    raw_executable = Path(argv[0]).name.casefold()
    executable = raw_executable[:-4] if raw_executable.endswith(".exe") else raw_executable
    if argv[0] != raw_executable and argv[0] != raw_executable + ".exe":
        raise GoalCupError("Executable must be an allowlisted command name, not an absolute or relative path")
    if executable not in ALLOWED_EXECUTABLES:
        raise GoalCupError(f"Executable is not allowlisted: {executable}")
    subcommand = ""
    if executable == "git":
        if len(argv) < 2:
            raise GoalCupError("Git subcommand is required")
        subcommand = argv[1].casefold()
        if subcommand not in ALLOWED_GIT_SUBCOMMANDS:
            raise GoalCupError(f"Git subcommand is not allowlisted: {subcommand}")
        lowered = [arg.casefold() for arg in argv[2:]]
        if any(
            arg in {"-c", "--config-env", "--git-dir", "--work-tree", "--force", "-f", "--delete", "--mirror", "--all", "--tags", "--amend", "-D", "-d"}
            or arg.startswith("--force")
            for arg in lowered
        ):
            raise GoalCupError("Git command contains a prohibited override or destructive flag")
        if subcommand == "push":
            if "origin" not in lowered:
                raise GoalCupError("Push must explicitly target the configured origin remote")
            targets = [arg.casefold() for arg in argv[2:] if not arg.startswith("-") and arg.casefold() != "origin"]
            if any(target not in {"main", "head:main"} for target in targets):
                raise GoalCupError("Only non-force pushes to origin/main are allowed")
            if any(item.startswith("http://") or item.startswith("https://") for item in lowered):
                raise GoalCupError("Changing the configured Git remote is not allowed")
        if subcommand == "remote" and any(arg.casefold() in {"add", "remove", "rm", "set-url", "rename"} for arg in argv[2:]):
            raise GoalCupError("Changing the configured Git remote is not allowed")
        if subcommand == "add" and any(is_sensitive_path(Path(arg)) for arg in argv[2:] if not arg.startswith("-")):
            raise GoalCupError("Git add of a sensitive path is not allowed")
        if any(arg == "-C" or arg.startswith("--git-dir") or arg.startswith("--work-tree") for arg in argv[2:]):
            raise GoalCupError("Git working-directory overrides are not allowed")
    return executable, subcommand


def _command_env(workspace: Path, local: dict[str, str], executable: str, subcommand: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"):
        if key in os.environ:
            env[key] = os.environ[key]
    env["HOME"] = str((workspace / ".asee" / "runtime-home").resolve())
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS"):
        value = os.environ.get(key)
        if value:
            env[key] = value
    if executable == "git":
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        hooks = workspace / ".asee" / "empty-hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        token = setting("GH_TOKEN", local)
        entries = [("core.hooksPath", str(hooks)), ("protocol.file.allow", "never")]
        if token and subcommand in {"push", "ls-remote"}:
            basic = base64.b64encode(("x-access-token:" + token).encode("utf-8")).decode("ascii")
            entries.append(("http.https://github.com/.extraheader", "AUTHORIZATION: basic " + basic))
        env["GIT_CONFIG_COUNT"] = str(len(entries))
        for index, (key, value) in enumerate(entries):
            env[f"GIT_CONFIG_KEY_{index}"] = key
            env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


def run_workspace_command(workspace: Path, argv: list[str], timeout_seconds: int, local: dict[str, str]) -> dict[str, Any]:
    executable, subcommand = validate_command(argv)
    timeout = max(1, min(int(timeout_seconds), MAX_COMMAND_TIMEOUT))
    result = subprocess.run(
        argv,
        cwd=workspace,
        env=_command_env(workspace, local, executable, subcommand),
        capture_output=True,
        text=True,
        timeout=timeout,
        shell=False,
        check=False,
    )
    stdout = result.stdout[-MAX_TOOL_OUTPUT_CHARS:]
    stderr = result.stderr[-MAX_TOOL_OUTPUT_CHARS:]
    lowered = [item.casefold() for item in argv]
    test_markers = (
        "pytest", "unittest", "test", "vitest", "jest", "playwright",
        "cargo", "go",
    )
    if any(any(marker in item for marker in test_markers) for item in lowered):
        if executable in {"python", "python3", "py", "pytest", "npm", "npx", "pnpm", "yarn", "cargo", "go"}:
            pass
    return {
        "argv": argv,
        "exit_code": result.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "stdout_truncated": len(result.stdout) > MAX_TOOL_OUTPUT_CHARS,
        "stderr_truncated": len(result.stderr) > MAX_TOOL_OUTPUT_CHARS,
        "timed_out": False,
    }


def _is_test_command(argv: list[str]) -> bool:
    joined = " ".join(argv).casefold()
    patterns = ("pytest", "unittest", "npm test", "pnpm test", "yarn test", "vitest", "jest", "playwright", "cargo test", "go test", "mvn test", "gradle test")
    return any(pattern in joined for pattern in patterns)


def execute_tool(name: str, arguments: dict[str, Any], workspace: Path, local: dict[str, str], session: dict[str, Any]) -> dict[str, Any]:
    if name == "list_files":
        return list_workspace_files(workspace, str(arguments.get("path", ".")))
    if name == "read_file":
        return read_workspace_file(workspace, str(arguments["path"]))
    if name == "write_file":
        return write_workspace_file(workspace, str(arguments["path"]), arguments["content"])
    if name == "run_command":
        argv = arguments.get("argv")
        timeout = arguments.get("timeout_seconds", 120)
        if type(timeout) is not int or not 1 <= timeout <= MAX_COMMAND_TIMEOUT:
            raise GoalCupError("timeout_seconds must be an integer from 1 to 600")
        result = run_workspace_command(workspace, argv, timeout, local)
        if _is_test_command(argv):
            session.setdefault("test_evidence", []).append({
                "argv": argv,
                "exit_code": result.get("exit_code"),
                "timed_out": result.get("timed_out", False),
                "recorded_at": utc_now(),
            })
            if result.get("exit_code") == 0 and not result.get("timed_out"):
                session["tests_run"] = int(session.get("tests_run", 0)) + 1
        return result
    if name == "finish_run":
        status = arguments.get("status")
        summary = str(arguments.get("summary", "")).strip()
        evidence = str(arguments.get("tests_and_evidence", "")).strip()
        if status not in {"completed", "blocked"} or not summary or not evidence:
            raise GoalCupError("finish_run requires status, summary, and tests_and_evidence")
        if status == "completed" and int(session.get("tests_run", 0)) < 1:
            raise GoalCupError("Completion refused: run at least one successful real test command before finishing")
        submission = verify_submission_completion(workspace, local) if status == "completed" else None
        session["finish"] = {"status": status, "summary": summary, "tests_and_evidence": evidence, "submission_verification": submission, "recorded_at": utc_now()}
        session["status"] = "completed" if status == "completed" else "blocked"
        return {"accepted": True, "finish": session["finish"]}
    raise GoalCupError(f"Unknown tool: {name}")


def _tool_arguments(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise GoalCupError(f"Tool arguments are not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise GoalCupError("Tool arguments must be a JSON object")
    return parsed


def _messages_for_request(messages: list[dict[str, Any]], max_messages: int = 80) -> list[dict[str, Any]]:
    if len(messages) <= max_messages:
        return messages
    # Preserve the root instruction and original prompt. Start the rolling suffix
    # at a human/internal user message so it never begins with an orphan tool reply.
    start = max(2, len(messages) - (max_messages - 2))
    while start < len(messages) - 1:
        candidate = messages[start]
        if candidate.get("role") == "user":
            break
        if candidate.get("role") == "assistant" and not candidate.get("tool_calls"):
            break
        start += 1
    suffix = messages[start:]
    if len(suffix) > max_messages - 2:
        suffix = suffix[-(max_messages - 2):]
    return [messages[0], messages[1], *suffix]


def run_agent(session: dict[str, Any], workspace: Path, local: dict[str, str], trace: TraceWriter, store: SessionStore) -> dict[str, Any]:
    api_key = setting("ASEE_API_KEY", local)
    base_url = setting("ASEE_API_BASE_URL", local, "https://api.openai.com/v1")
    model_name = setting("ASEE_MODEL", local, "gpt-4.1-mini")
    if not api_key or not base_url or not model_name:
        raise GoalCupError("ASEE_API_KEY, ASEE_API_BASE_URL and ASEE_MODEL must be configured before the run")
    client = OpenAIChatClient(api_key=api_key, base_url=base_url, model=model_name, require_proxy=True)
    duration = int(session.get("duration_seconds", MAX_RUN_SECONDS))
    duration = max(60, min(duration, MAX_RUN_SECONDS))
    deadline = float(session["created_at"]) + duration
    max_model_calls = int(os.environ.get("ASEE_MAX_MODEL_CALLS", "3000"))
    max_tool_calls = int(os.environ.get("ASEE_MAX_TOOL_CALLS", "20000"))
    call_timeout = max(10, min(int(os.environ.get("ASEE_MODEL_TIMEOUT_SECONDS", "180")), 300))
    while session["status"] == "active":
        if time.time() >= deadline:
            session["status"] = "paused_deadline"
            break
        if int(session.get("model_calls", 0)) >= max_model_calls:
            session["status"] = "paused_call_limit"
            break
        if int(session.get("tool_calls", 0)) >= max_tool_calls:
            session["status"] = "paused_tool_limit"
            break
        call_id = uuid.uuid4().hex
        request_messages = _messages_for_request(session["messages"])
        started = time.monotonic()
        try:
            client.timeout = call_timeout
            response = client.chat(request_messages, TOOL_SCHEMAS)
        except Exception as exc:
            trace.append(
                "model_call",
                call_id=call_id,
                provider=client.base_url,
                model=model_name,
                status="error",
                error=f"{type(exc).__name__}: {exc}",
                request=request_messages,
            )
            session["status"] = "blocked_provider"
            session["last_error"] = f"{type(exc).__name__}: {exc}"
            store.save(session)
            break
        duration_ms = int((time.monotonic() - started) * 1000)
        usage = response.usage
        session["model_calls"] = int(session.get("model_calls", 0)) + 1
        session["total_tokens"] = int(session.get("total_tokens", 0)) + int(usage.get("total_tokens", 0) or 0)
        message = response.message
        trace.append(
            "model_call",
            call_id=call_id,
            provider=client.base_url,
            model=model_name,
            status="success",
            duration_ms=duration_ms,
            usage=usage,
            request=request_messages,
            response=message,
        )
        session["messages"].append(message)
        store.save(session)
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            # Model prose alone never ends a run. Require a recorded finish_run tool call.
            session["messages"].append({
                "role": "user",
                "content": "Continue the same objective. Take the next concrete engineering action using the tools. Do not stop with prose; call finish_run only when the product is verified or truly blocked.",
            })
            store.save(session)
            continue
        for tool_call in tool_calls:
            if session["status"] != "active":
                break
            session["tool_calls"] = int(session.get("tool_calls", 0)) + 1
            if session["tool_calls"] > max_tool_calls:
                session["status"] = "paused_tool_limit"
                break
            function = tool_call.get("function") or {}
            name = str(function.get("name", ""))
            call_identifier = str(tool_call.get("id") or uuid.uuid4().hex)
            raw_arguments = str(function.get("arguments") or "{}")
            started_tool = time.monotonic()
            try:
                arguments = _tool_arguments(raw_arguments)
                result = execute_tool(name, arguments, workspace, local, session)
                tool_status = "success"
            except Exception as exc:
                result = {"error": f"{type(exc).__name__}: {exc}"}
                tool_status = "error"
            trace.append(
                "tool_call",
                call_id=call_identifier,
                parent_call_id=call_id,
                tool_name=name,
                status=tool_status,
                duration_ms=int((time.monotonic() - started_tool) * 1000),
                arguments=raw_arguments,
                result=result,
            )
            session["messages"].append({
                "role": "tool",
                "tool_call_id": call_identifier,
                "name": name,
                "content": json.dumps(result, ensure_ascii=False),
            })
            store.save(session)
            if name == "finish_run" and isinstance(result, dict) and result.get("accepted"):
                trace.append("run_finished", finish=session.get("finish"), model_calls=session["model_calls"], tool_calls=session["tool_calls"], total_tokens=session["total_tokens"])
                break
        store.save(session)
    if session["status"] == "active":
        session["status"] = "paused"
    store.save(session)
    return {
        "session_id": session["session_id"],
        "status": session["status"],
        "model_calls": session["model_calls"],
        "tool_calls": session["tool_calls"],
        "tests_run": session["tests_run"],
        "total_tokens": session["total_tokens"],
        "finish": session.get("finish"),
        "last_error": session.get("last_error"),
    }


def read_initial_prompt(prompt_file: str | None = None) -> str:
    if prompt_file:
        prompt = Path(prompt_file).expanduser().read_text(encoding="utf-8")
    elif not sys.stdin.isatty():
        prompt = sys.stdin.read()
    else:
        print("Paste the complete initial prompt. Finish with a line containing " + PROMPT_TERMINATOR)
        lines: list[str] = []
        while True:
            line = sys.stdin.readline()
            if line == "":
                break
            if line.rstrip("\r\n") == PROMPT_TERMINATOR:
                break
            lines.append(line)
        prompt = "".join(lines)
    prompt = prompt.strip()
    if prompt.endswith(PROMPT_TERMINATOR):
        prompt = prompt[: -len(PROMPT_TERMINATOR)].rstrip()
    if not prompt:
        raise GoalCupError("The initial prompt cannot be empty")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise GoalCupError(f"The initial prompt exceeds the Goal Cup {MAX_PROMPT_CHARS}-character limit")
    return prompt


def read_continue_input() -> str:
    if sys.stdin.isatty():
        value = input("Continue> ").strip()
    else:
        value = sys.stdin.read().strip()
    if value != "keep going":
        raise GoalCupError("After the first prompt, the only accepted human input is exactly: keep going")
    return "keep going"


def run_cli(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).expanduser().resolve()
    local = load_local_env(workspace)
    session_dir = Path(os.environ.get("ASEE_SESSION_DIR", "~/.asee/goal-cup/sessions"))
    store = SessionStore(session_dir)
    if args.resume:
        session = store.load_latest(workspace)
        local = {**store.load_secrets(session), **local}
        read_continue_input()
        session["status"] = "active"
        session["messages"].append({"role": "user", "content": "keep going"})
        trace_dir = os.environ.get("GOALCUP_TRACE_DIR")
        if not trace_dir:
            raise GoalCupError("GOALCUP_TRACE_DIR is required; refusing an unrecorded continuation")
        secret_values = tuple(value for key, value in local.items() if key in {"ASEE_API_KEY", "GH_TOKEN"})
        trace = TraceWriter(Path(trace_dir), session["session_id"], secrets=secret_values)
        trace.append("session_resumed", resume_count=int(session.get("resume_count", 0)) + 1)
        session["resume_count"] = int(session.get("resume_count", 0)) + 1
        store.save(session)
    else:
        prompt = read_initial_prompt(args.prompt_file)
        trace_dir = os.environ.get("GOALCUP_TRACE_DIR")
        if not trace_dir:
            raise GoalCupError("GOALCUP_TRACE_DIR is required; refusing to start without Goal Cup trace recording")
        repo_value = setting("GOALCUP_REPO_URL", local)
        if not repo_value:
            raise GoalCupError("GOALCUP_REPO_URL is required and must identify the new empty public repository")
        repo_url = validate_repo_url(repo_value)
        if not setting("GH_TOKEN", local):
            raise GoalCupError("GH_TOKEN is required for the new submission repository")
        api_key = setting("ASEE_API_KEY", local)
        base_url = setting("ASEE_API_BASE_URL", local, "https://api.openai.com/v1")
        model_name = setting("ASEE_MODEL", local, "gpt-4.1-mini")
        # Fail preflight before creating .git or changing the fresh workspace.
        OpenAIChatClient(api_key or "", base_url or "", model_name or "", require_proxy=True)
        secret_values = tuple(value for key, value in local.items() if key in {"ASEE_API_KEY", "GH_TOKEN"}) + tuple(
            value for name in ("ASEE_API_KEY", "GH_TOKEN") if (value := os.environ.get(name))
        )
        preflight_trace = TraceWriter(Path(trace_dir), "preflight", secrets=secret_values)
        validate_fresh_workspace(workspace)
        repo_info = verify_public_github_repository(repo_url, local)
        preflight_trace.append("submission_repository_verified", repository=repo_info)
        initialize_submission_repository(workspace, repo_url, local)
        duration = int(os.environ.get("ASEE_RUN_DURATION_SECONDS", str(MAX_RUN_SECONDS)))
        if duration < 60 or duration > MAX_RUN_SECONDS:
            raise GoalCupError(f"ASEE_RUN_DURATION_SECONDS must be between 60 and {MAX_RUN_SECONDS}")
        session = store.create(workspace, repo_url, prompt, duration)
        moved_settings = store.stash_workspace_secrets(workspace, session)
        local.update(moved_settings)
        trace = TraceWriter(Path(trace_dir), session["session_id"], secrets=secret_values)
        trace.append("session_started", repository_url=repo_url, workspace=str(workspace), duration_seconds=duration, prompt_characters=len(prompt), local_secrets_relocated=bool(moved_settings))
        preflight_trace.append("preflight_passed", repository_url=repo_url, workspace=str(workspace))
    result = run_agent(session, workspace, local, trace, store)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in {"completed", "paused", "paused_deadline", "paused_call_limit", "paused_tool_limit"} else 2


def build_parser() -> argparse.ArgumentParser:
    version = f"ASEE {__version__} {PUBLIC_SOURCE}"
    parser = argparse.ArgumentParser(
        prog="homemade-agent",
        description="ASEE autonomous root coding-agent harness for the Goal Cup Proxy",
    )
    parser.add_argument("--version", action="version", version=version)
    parser.add_argument("--continue", dest="resume", action="store_true", help="Resume the latest saved ASEE conversation; input must be exactly 'keep going'")
    parser.add_argument("--workspace", default=os.environ.get("GOALCUP_WORKSPACE", "."), help="Fresh product workspace (defaults to current directory)")
    parser.add_argument("--prompt-file", help="Read the single initial prompt from a UTF-8 file")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return run_cli(args)
    except (GoalCupError, OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
        print(f"ASEE GOAL CUP ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
