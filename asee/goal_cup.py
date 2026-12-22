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
        result = re.sub(r"(?i)\b(?:gh[pousr]_|github_pat_|glpat-|sk-)[A-Za-z0-9_=-]{12,}\b", "[REDACTED_TOKEN]", result)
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
        self.path = self.directory / f"asee-{session_id}.jsonl"
        if not self.path.exists():
            self.path.touch(mode=0o600, exist_ok=False)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def append(self, event_type: str, **payload: Any) -> None:
        record = {
            "schema_version": "1.0",
            "ts": utc_now(),
            "agent": AGENT_ID,
            "session_id": self.session_id,
            "type": event_type,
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

    def create(self, workspace: Path, repository_url: str | None, initial_prompt: str, duration_seconds: int) -> dict[str, Any]:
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
            "practice_mode": repository_url is None,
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
                {"role": "system", "content": system_prompt(repository_url is None)},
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


def system_prompt(practice_mode: bool) -> str:
    common = (
        "You are ASEE, one autonomous root coding agent. You are not a wrapper around another coding harness. "
        "Use only the tools supplied in this session; do not spawn external agents or delegate to another model or harness. "
        "The first user message is one complete paste. If it contains a Goal Cup push block, follow those instructions exactly. "
        "Never print, read, move, delete, overwrite, or commit .env.local. Never print or expose GH_TOKEN or any credential. "
        "For GitHub authentication, use only the credential helper specified in the push block; do not put credentials in a remote URL, "
        "a file, a Git setting or command output. Do not replace or remove the configured helper. "
        "Commit and push useful progress to origin/main often using ordinary non-force pushes. Never force-push, delete remote history, "
        "change the remote, or push another branch. Use the MIT License and create a root GOALCUP.md with product intent, setup, usage, "
        "and verified capabilities. Inspect before editing, build working software, run real tests, repair failures and preserve evidence. "
        "Do not weaken tests to manufacture a pass. Do not read or write outside the product workspace except normal installed tools and "
        "the Goal Cup trace/session directory. Never inspect .git internals or the Goal Cup trace/session files. "
        "Do not claim a test passed without command output. After the initial message, no human can provide technical help; continue "
        "autonomously and interpret a later human message 'keep going' only as continuation of this same objective. "
        "All model requests must traverse HTTPS_PROXY. Do not alter the provider base URL or bypass the recorder. "
        "When the product is genuinely complete, run tests and call finish_run with a concise evidence summary. "
        "If blocked, explain the concrete blocker and call finish_run with status blocked."
    )
    if practice_mode:
        return common + (
            " This is a Goal Cup practice run: there is no submission repository or GitHub token. Do not initialize Git, configure a remote, "
            "or attempt to push. Build and test only inside this temporary workspace, and exercise the complete read/write/command/tool flow."
        )
    return common + (
        " This is a competition/dry-run submission. The first message begins with 'Push to https://github.com/OWNER/REPOSITORY' and contains "
        "the complete Git initialization, credential-helper and push instructions. Execute those instructions through the Git tool before "
        "building. The target repository is new and empty; the only judged branch is main. Never perform product work outside this workspace."
    )


def setting(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name) or default


def extract_submission_url(initial_message: str) -> str | None:
    match = re.search(r"(?m)^\s*Push to\s+(https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s*$", initial_message)
    if not match:
        match = re.search(r"(?m)^\s*git remote add origin\s+(https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?)\s*$", initial_message)
    return validate_repo_url(match.group(1)) if match else None


def validate_prompt_length(initial_message: str, submission_url: str | None) -> None:
    if submission_url is None:
        prompt_text = initial_message
    else:
        push_line = re.search(r"(?m)^\s*Push your work to main often\b.*$", initial_message)
        prompt_text = initial_message[push_line.end():].lstrip() if push_line else initial_message
    if len(prompt_text) > MAX_PROMPT_CHARS:
        raise GoalCupError(f"The direct Goal Cup prompt exceeds {MAX_PROMPT_CHARS} characters")


def validate_repo_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise GoalCupError("Submission URL must be a plain HTTPS GitHub repository URL without credentials")
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) != 2 or any(part in {".", ".."} for part in parts):
        raise GoalCupError("Submission URL must have the form https://github.com/OWNER/REPOSITORY")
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


def validate_submission_secret_ignore(workspace: Path) -> None:
    """Require the Goal Cup credential file to be ignored before product work begins."""
    ignore_file = workspace / ".gitignore"
    if ignore_file.is_symlink() or not ignore_file.is_file():
        raise GoalCupError("Competition workspace requires a regular .gitignore file")
    lines = {
        line.strip()
        for line in ignore_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if ".env*" not in lines:
        raise GoalCupError("Competition workspace .gitignore must contain the .env* rule before product work begins")
    env_file = workspace / ".env.local"
    if env_file.is_symlink() or not env_file.is_file():
        raise GoalCupError("Competition workspace requires the intact participant-provided .env.local file")



def _private_runtime_home() -> Path:
    trace_dir = os.environ.get("GOALCUP_TRACE_DIR")
    if not trace_dir:
        raise GoalCupError("GOALCUP_TRACE_DIR is required; refusing an unrecorded command")
    home = Path(trace_dir).expanduser().resolve().parent / "runtime-home"
    home.mkdir(parents=True, exist_ok=True)
    try:
        home.chmod(0o700)
    except OSError:
        pass
    return home


def _command_env(workspace: Path, local: dict[str, str], executable: str, subcommand: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"):
        if key in os.environ:
            env[key] = os.environ[key]
    env["HOME"] = str(_private_runtime_home())
    for key in ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS", "NODE_USE_ENV_PROXY", "GOALCUP_TIME_LEFT_FILE"):
        value = os.environ.get(key)
        if value:
            env[key] = value
    if executable == "git":
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        hooks = _private_runtime_home() / "empty-hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        entries = [("core.hooksPath", str(hooks)), ("protocol.file.allow", "never")]
        env["GIT_CONFIG_COUNT"] = str(len(entries))
        for index, (key, value) in enumerate(entries):
            env[f"GIT_CONFIG_KEY_{index}"] = key
            env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


def _provider_opener(require_proxy: bool) -> urllib.request.OpenerDirector:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if require_proxy and not proxy:
        raise GoalCupError("HTTPS_PROXY is missing. Goal Cup mode must send model traffic through the official recorder proxy")
    proxies = {"https": proxy} if proxy else {}
    ca_file = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("NODE_EXTRA_CA_CERTS")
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
    "git", "goalcup",
}
ALLOWED_GIT_SUBCOMMANDS = {"init", "config", "add", "status", "commit", "push", "log", "diff", "rev-parse", "branch", "remote", "ls-files", "ls-remote", "show"}


def _valid_git_config(argv: list[str]) -> bool:
    args = argv[2:]
    if len(args) == 2 and args[0] == "user.name":
        return 1 <= len(args[1]) <= 100 and "\n" not in args[1] and "\r" not in args[1]
    if len(args) == 2 and args[0] == "user.email":
        return len(args[1]) <= 200 and "@" in args[1] and not any(ch.isspace() for ch in args[1])
    if len(args) == 3 and args[0] in {"--replace-all", "--add"} and args[1] == "credential.https://github.com.helper":
        helper = args[2]
        if helper == "":
            return args[0] == "--replace-all"
        pattern = r'!f\(\) \{ echo username=x-access-token; echo "password=\$\(sed -n s/\^GH_TOKEN=//p "([^"]+\.env\.local)"\)"; \}; f'
        return bool(re.fullmatch(pattern, helper))
    return False


def validate_command(argv: list[str]) -> tuple[str, str]:
    if not isinstance(argv, list) or not argv or len(argv) > 128:
        raise GoalCupError("argv must be a non-empty array with at most 128 arguments")
    for index, arg in enumerate(argv):
        allowed_empty = argv[0] == "git" and len(argv) > 2 and argv[1] == "config" and index == 4
        if not isinstance(arg, str) or (not arg and not allowed_empty) or "\x00" in arg or len(arg) > 8000:
            raise GoalCupError("Every argv item must be text without NUL and at most 8000 characters; empty text is allowed only for the Goal Cup credential-helper reset")
    raw_executable = Path(argv[0]).name.casefold()
    executable = raw_executable[:-4] if raw_executable.endswith(".exe") else raw_executable
    if argv[0] != raw_executable and argv[0] != raw_executable + ".exe":
        raise GoalCupError("Executable must be an allowlisted command name, not an absolute or relative path")
    if executable not in ALLOWED_EXECUTABLES:
        raise GoalCupError(f"Executable is not allowlisted: {executable}")
    subcommand = ""
    if executable == "goalcup":
        if len(argv) != 2 or argv[1] != "time-left":
            raise GoalCupError("Only goalcup time-left is permitted inside the agent")
    if executable == "git":
        if len(argv) < 2:
            raise GoalCupError("Git subcommand is required")
        subcommand = argv[1].casefold()
        if subcommand not in ALLOWED_GIT_SUBCOMMANDS:
            raise GoalCupError(f"Git subcommand is not allowlisted: {subcommand}")
        args = argv[2:]
        lowered = [arg.casefold() for arg in args]
        prohibited = {"-c", "--config-env", "--git-dir", "--work-tree", "--force", "-f", "--delete", "--mirror", "--tags", "--amend", "-D", "-d", "--no-verify", "--exec-path"}
        if any(arg in prohibited or arg.startswith("--force") for arg in lowered):
            raise GoalCupError("Git command contains a prohibited override or destructive flag")
        if any(arg == "-C" or arg.startswith("--git-dir") or arg.startswith("--work-tree") for arg in args):
            raise GoalCupError("Git working-directory overrides are not allowed")
        if subcommand == "init":
            if args not in (["-b", "main"], ["--initial-branch=main"]):
                raise GoalCupError("Only git init -b main is allowed")
        elif subcommand == "branch":
            if args not in (["-M", "main"], ["--show-current"], ["--list"]):
                raise GoalCupError("Only switching to or inspecting the main branch is allowed")
        elif subcommand == "config":
            if not _valid_git_config(argv):
                raise GoalCupError("Only Goal Cup user identity and .env.local credential-helper settings are permitted")
        elif subcommand == "remote":
            if len(args) == 3 and args[0] == "add" and args[1] == "origin":
                validate_repo_url(args[2])
            elif args == ["get-url", "origin"] or args == ["-v"]:
                pass
            else:
                raise GoalCupError("Only adding the initial GitHub origin or inspecting it is permitted")
        elif subcommand == "push":
            if "origin" not in lowered:
                raise GoalCupError("Push must explicitly target the configured origin remote")
            targets = [arg.casefold() for arg in args if not arg.startswith("-") and arg.casefold() != "origin"]
            if any(target not in {"main", "head:main"} for target in targets):
                raise GoalCupError("Only non-force pushes to origin/main are allowed")
            if not targets:
                raise GoalCupError("Push must explicitly target main")
            if any(item.startswith("http://") or item.startswith("https://") for item in lowered):
                raise GoalCupError("Changing the configured Git remote is not allowed")
        elif subcommand == "add":
            if not args or any(arg.startswith("-") and arg not in {"-A", "--all"} for arg in args):
                raise GoalCupError("Only ordinary Git add operations are permitted; force-add is prohibited")
            for arg in args:
                if arg in {"-A", "--all", "."}:
                    continue
                if is_sensitive_path(Path(arg)) or arg.startswith("/") or ".." in Path(arg).parts or "\\" in arg:
                    raise GoalCupError("Git add of a sensitive or non-workspace path is not allowed")
        elif subcommand == "commit":
            if len(args) != 2 or args[0] not in {"-m", "--message"} or not args[1].strip():
                raise GoalCupError("Only git commit -m <message> is permitted")
        elif subcommand == "ls-remote":
            if args not in (["origin", "refs/heads/main"], ["origin"]):
                raise GoalCupError("Only inspection of origin refs is permitted")
        elif subcommand == "rev-parse":
            if args not in (["HEAD"], ["--short", "HEAD"]):
                raise GoalCupError("Only inspection of the current commit is permitted")
        elif subcommand == "status":
            if args not in ([], ["--porcelain"], ["--short"]):
                raise GoalCupError("Only Git status inspection is permitted")
        elif subcommand == "diff":
            if any("env.local" in arg.casefold() or ".env" in arg.casefold() for arg in args):
                raise GoalCupError("Diff inspection of credential files is prohibited")
        elif subcommand == "log":
            if any(arg.startswith("--") and arg not in {"--oneline", "--decorate", "--max-count=20"} for arg in args):
                raise GoalCupError("Unsupported Git log option")
    return executable, subcommand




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
        submission = verify_submission_completion(workspace, session) if status == "completed" and not session.get("practice_mode") else None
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
    if len(messages) < 2:
        return messages

    # Keep complete exchanges. OpenAI-compatible chat APIs reject orphan tool
    # results, so compaction must never cut between an assistant tool call and
    # its corresponding tool result.
    groups: list[list[dict[str, Any]]] = []
    index = 2
    while index < len(messages):
        current = messages[index]
        group = [current]
        index += 1
        if current.get("role") == "assistant" and current.get("tool_calls"):
            expected = {
                str(call.get("id") or "")
                for call in current.get("tool_calls") or []
                if call.get("id")
            }
            seen: set[str] = set()
            while index < len(messages) and expected - seen:
                candidate = messages[index]
                if candidate.get("role") != "tool":
                    break
                group.append(candidate)
                seen.add(str(candidate.get("tool_call_id") or ""))
                index += 1
        groups.append(group)

    budget = max(1, max_messages - 2)
    selected: list[list[dict[str, Any]]] = []
    used = 0
    for group in reversed(groups):
        if selected and used + len(group) > budget:
            break
        selected.append(group)
        used += len(group)
    selected.reverse()
    suffix = [message for group in selected for message in group]
    return [messages[0], messages[1], *suffix]


def reconcile_interrupted_tool_calls(session: dict[str, Any], trace: TraceWriter, store: SessionStore) -> list[str]:
    """Close tool calls that were left without a durable result by a process stop.

    Never replay the tool automatically: it may already have changed the workspace
    or pushed a commit before the process died. Give the model an explicit unknown-
    outcome result so it can inspect state and decide the next safe action.
    """
    pending: dict[str, dict[str, Any]] = {}
    for message in session.get("messages", []):
        if message.get("role") == "assistant":
            for tool_call in message.get("tool_calls") or []:
                call_id = str(tool_call.get("id") or "")
                if call_id:
                    pending[call_id] = tool_call
        elif message.get("role") == "tool":
            pending.pop(str(message.get("tool_call_id") or ""), None)

    interrupted: list[str] = []
    for call_id, tool_call in pending.items():
        function = tool_call.get("function") or {}
        name = str(function.get("name") or "unknown")
        message = {
            "role": "tool",
            "tool_call_id": call_id,
            "name": name,
            "content": json.dumps({
                "error": "The agent process stopped before this tool result was durably recorded. The tool may or may not have completed. Do not replay it blindly; inspect the current workspace or remote state first, then continue safely.",
                "outcome": "unknown",
                "recovery": "interrupted_tool_call",
            }, ensure_ascii=False),
        }
        session["messages"].append(message)
        session.setdefault("recovery_events", []).append({
            "event_type": "tool_call_interrupted",
            "call_id": call_id,
            "tool_name": name,
            "recorded_at": utc_now(),
        })
        trace.append(
            "tool_call_interrupted",
            call_id=call_id,
            tool_name=name,
            status="interrupted_unknown_outcome",
            note="Not replayed automatically; model must inspect current state.",
        )
        interrupted.append(call_id)
    if interrupted:
        store.save(session)
    return interrupted


def run_agent(session: dict[str, Any], workspace: Path, local: dict[str, str], trace: TraceWriter, store: SessionStore) -> dict[str, Any]:
    reconcile_interrupted_tool_calls(session, trace, store)
    api_key = setting("ASEE_API_KEY")
    base_url = setting("ASEE_API_BASE_URL", "https://api.openai.com/v1")
    model_name = setting("ASEE_MODEL", "gpt-4.1-mini")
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
        try:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.key_binding import KeyBindings
        except ImportError as exc:
            raise GoalCupError("Install ASEE with its prompt_toolkit dependency to accept Goal Cup bracketed multi-line paste") from exc
        bindings = KeyBindings()

        @bindings.add("enter")
        def _submit_multiline(event: Any) -> None:
            event.current_buffer.validate_and_handle()

        session = PromptSession(multiline=True, key_bindings=bindings)
        prompt = session.prompt("Paste the complete first message, then press Enter: ")
    prompt = prompt.strip()
    if not prompt:
        raise GoalCupError("The initial prompt cannot be empty")
    return prompt


def read_continue_input() -> str:
    if sys.stdin.isatty():
        value = input("Continue> ").strip()
    else:
        value = sys.stdin.read().strip()
    if value != "keep going":
        raise GoalCupError("After the first prompt, the only accepted human input is exactly: keep going")
    return "keep going"


def _session_directory(trace_dir: Path) -> Path:
    if configured := os.environ.get("ASEE_SESSION_DIR"):
        return Path(configured).expanduser().resolve()
    # The official connector places GOALCUP_TRACE_DIR at {home}/traces.
    # Keep resumable state in that harness-specific home, not in the product repo
    # or the participant's normal home directory.
    return trace_dir.expanduser().resolve().parent / "sessions"


def _resume_session(store: SessionStore, workspace: Path, session: dict[str, Any], trace_dir: Path) -> tuple[dict[str, Any], TraceWriter]:
    session["status"] = "active"
    session["messages"].append({"role": "user", "content": "keep going"})
    trace = TraceWriter(trace_dir, session["session_id"])
    session["resume_count"] = int(session.get("resume_count", 0)) + 1
    trace.append("session_resumed", resume_count=session["resume_count"])
    store.save(session)
    return session, trace


def run_cli(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).expanduser().resolve()
    trace_value = os.environ.get("GOALCUP_TRACE_DIR")
    if not trace_value:
        raise GoalCupError("GOALCUP_TRACE_DIR is required; refusing to start without Goal Cup recording")
    trace_dir = Path(trace_value).expanduser().resolve()
    store = SessionStore(_session_directory(trace_dir))

    if args.resume:
        session = store.load_latest(workspace)
        read_continue_input()
        session, trace = _resume_session(store, workspace, session, trace_dir)
    else:
        first_message = read_initial_prompt(args.prompt_file)
        # Goal Cup's recovery contract may restart a failed part without --continue;
        # the resumed conversation then opens with only this literal message.
        if first_message == "keep going" and store.latest_path.is_file():
            session = store.load_latest(workspace)
            session, trace = _resume_session(store, workspace, session, trace_dir)
        else:
            validate_fresh_workspace(workspace)
            submission_url = extract_submission_url(first_message)
            validate_prompt_length(first_message, submission_url)
            practice_mode = submission_url is None
            if not practice_mode:
                validate_submission_secret_ignore(workspace)
            api_key = setting("ASEE_API_KEY")
            base_url = setting("ASEE_API_BASE_URL", "https://api.openai.com/v1")
            model_name = setting("ASEE_MODEL", "gpt-4.1-mini")
            # Preflight transport and provider configuration before starting the agent loop.
            OpenAIChatClient(api_key or "", base_url or "", model_name or "", require_proxy=True)
            configured_duration = int(os.environ.get("ASEE_RUN_DURATION_SECONDS", str(MAX_RUN_SECONDS)))
            if practice_mode:
                duration = min(configured_duration, 600)
            else:
                duration = min(configured_duration, MAX_RUN_SECONDS)
            if duration < 60 or duration > MAX_RUN_SECONDS:
                raise GoalCupError(f"ASEE_RUN_DURATION_SECONDS must be between 60 and {MAX_RUN_SECONDS}")
            session = store.create(workspace, submission_url, first_message, duration)
            trace = TraceWriter(trace_dir, session["session_id"])
            trace.append(
                "session_started",
                run_mode="practice" if practice_mode else "submission",
                repository_url=submission_url,
                workspace=str(workspace),
                duration_seconds=duration,
                direct_prompt_characters=len(first_message),
            )

    result = run_agent(session, workspace, {}, trace, store)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in {"completed", "paused", "paused_deadline", "paused_call_limit", "paused_tool_limit"} else 2


def _git_output(workspace: Path, argv: list[str]) -> str:
    result = run_workspace_command(workspace, argv, 45, {})
    if result["exit_code"] != 0:
        detail = (result.get("stderr") or result.get("stdout") or "unknown Git error")[-2000:]
        raise GoalCupError(f"Git completion check failed for {argv}: {detail}")
    return result.get("stdout", "").strip()


def verify_submission_completion(workspace: Path, session: dict[str, Any]) -> dict[str, Any]:
    for name in ("GOALCUP.md", "LICENSE"):
        path = workspace / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise GoalCupError(f"Required submission file is missing, empty or unsafe: {name}")
    license_text = (workspace / "LICENSE").read_text(encoding="utf-8")[:8000]
    if "MIT License" not in license_text and "SPDX-License-Identifier: MIT" not in license_text:
        raise GoalCupError("Submission LICENSE must explicitly identify the MIT License")
    token_file = workspace / ".env.local"
    if token_file.is_symlink() or not token_file.is_file():
        raise GoalCupError("The participant-provided .env.local must remain intact for Goal Cup Git authentication")
    remote_url = _git_output(workspace, ["git", "remote", "get-url", "origin"])
    if validate_repo_url(remote_url) != session.get("repository_url"):
        raise GoalCupError("The configured origin does not match the repository in the initial Goal Cup push block")
    worktree = _git_output(workspace, ["git", "status", "--porcelain"])
    branch = _git_output(workspace, ["git", "branch", "--show-current"])
    head = _git_output(workspace, ["git", "rev-parse", "HEAD"])
    remote = _git_output(workspace, ["git", "ls-remote", "origin", "refs/heads/main"])
    remote_sha = remote.split()[0] if remote else ""
    if worktree:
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


def build_commit() -> str:
    package_root = Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run(
            ["git", "-C", str(package_root), "rev-parse", "--short=7", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            shell=False,
            check=False,
        )
        candidate = result.stdout.strip()
        if result.returncode == 0 and re.fullmatch(r"[0-9a-fA-F]{7,40}", candidate):
            return candidate[:7].lower()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        from importlib.metadata import distribution
        direct_url = distribution("asee-engine").read_text("direct_url.json")
        if direct_url:
            commit = json.loads(direct_url).get("vcs_info", {}).get("commit_id", "")
            if re.fullmatch(r"[0-9a-fA-F]{7,40}", commit):
                return commit[:7].lower()
    except Exception:
        pass
    return "unknown"


def build_parser() -> argparse.ArgumentParser:
    version = f"ASEE {__version__}+{build_commit()} github.com/hsaidno-cpu/ASEE"
    parser = argparse.ArgumentParser(
        prog="homemade-agent",
        description="ASEE autonomous root coding-agent harness for the Goal Cup Proxy",
    )
    parser.add_argument("--version", action="version", version=version)
    parser.add_argument("--continue", dest="resume", action="store_true", help="Resume the latest saved ASEE conversation; input must be exactly 'keep going'")
    parser.add_argument("--workspace", default=os.environ.get("GOALCUP_WORKSPACE", "."), help="Product workspace; Goal Cup starts this program in the workspace")
    parser.add_argument("--prompt-file", help="Read a single first message from a UTF-8 file (local testing only)")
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
