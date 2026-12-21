from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
import json
import os
import urllib.error
import urllib.request

from .contracts import GoalSpec
from .path_policy import IGNORED_DIRECTORY_NAMES, is_sensitive_path, normalize_relative_path, resolve_no_symlink_path


@dataclass(frozen=True)
class ProposedChange:
    path: str
    content: str


@dataclass(frozen=True)
class EngineeringResult:
    summary: str
    changes: tuple[ProposedChange, ...]


class EngineeringBackend(Protocol):
    def implement_or_repair(self, goal: GoalSpec, architecture: dict[str, Any], feedback: str, file_snapshot: list[dict[str, str]]) -> EngineeringResult: ...


class ProviderNotConfigured(RuntimeError):
    pass


class OpenAICompatibleBackend:
    """Optional external engineering backend using an OpenAI-compatible chat endpoint."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None, model: str | None = None, timeout: int = 120):
        self.api_key = api_key or os.getenv("ASEE_API_KEY")
        self.base_url = (base_url or os.getenv("ASEE_API_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.model = model or os.getenv("ASEE_MODEL", "gpt-4.1-mini")
        self.timeout = timeout
        if not self.api_key:
            raise ProviderNotConfigured("ASEE_API_KEY is not configured")

    def implement_or_repair(self, goal: GoalSpec, architecture: dict[str, Any], feedback: str, file_snapshot: list[dict[str, str]]) -> EngineeringResult:
        system = (
            "You are ASEE, an autonomous software engineering worker. Implement the user's goal in the provided workspace. "
            "Return only JSON with keys summary and changes. changes is an array of objects with path and complete UTF-8 text content. "
            "Do not propose shell commands, secrets, binary data, symlinks, or files outside the workspace. Preserve existing behavior unless tests require a change. "
            "Prefer small, testable changes. Do not claim tests passed unless the supplied feedback says so."
        )
        user = {
            "goal": goal.to_dict(),
            "architecture": architecture,
            "verification_feedback": feedback,
            "workspace_snapshot": file_snapshot,
            "output_contract": {"summary": "string", "changes": [{"path": "relative/path", "content": "complete file content"}]},
        }
        request_body = json.dumps({
            "model": self.model,
            "temperature": 0.1,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(user, ensure_ascii=False)}],
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=request_body,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
            parsed = json.loads(content)
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Engineering provider request failed: {exc}") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("changes"), list):
            raise RuntimeError("Provider returned an invalid change-set contract")
        changes = []
        for item in parsed["changes"]:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("content"), str):
                raise RuntimeError("Provider change entries must contain string path and content fields")
            changes.append(ProposedChange(item["path"], item["content"]))
        return EngineeringResult(str(parsed.get("summary", "No summary supplied")), tuple(changes))


def snapshot_workspace(root: Path, max_file_bytes: int = 100_000, max_files: int = 100) -> list[dict[str, str]]:
    result = []
    resolved_root = root.resolve()
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file() or any(part.casefold() in IGNORED_DIRECTORY_NAMES for part in path.relative_to(root).parts):
            continue
        try:
            resolved = path.resolve(strict=True)
        except OSError:
            continue
        if resolved_root not in resolved.parents or is_sensitive_path(path.relative_to(root)):
            continue
        try:
            data = path.read_bytes()
            if len(data) > max_file_bytes:
                continue
            content = data.decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        result.append({"path": path.relative_to(root).as_posix(), "content": content})
        if len(result) >= max_files:
            break
    return result


def apply_changes(root: Path, changes: tuple[ProposedChange, ...]) -> list[dict[str, str]]:
    """Preflight and apply normalized workspace-contained text changes.

    Every path is validated before the first write. Symlinks are rejected in
    every path component, and writes use unique temporary files plus os.replace
    rather than a predictable temporary filename.
    """
    import tempfile

    base = root.resolve()
    if not base.is_dir():
        raise ValueError(f"Workspace root is not a directory: {base}")

    planned: list[tuple[ProposedChange, Path, str]] = []
    seen: set[str] = set()
    for change in changes:
        relative = normalize_relative_path(change.path)
        parts = tuple(part.casefold() for part in relative.parts)
        if (
            parts[0] == "goal.json"
            or parts[0] in {"acceptance", "verification"}
            or (len(parts) >= 2 and parts[0] == "tests" and parts[1] in {"acceptance", "verification"})
        ):
            raise ValueError(f"Unsafe or protected change path rejected: {change.path}")
        if is_sensitive_path(relative):
            raise ValueError(f"Sensitive file path rejected: {change.path}")
        normalized_key = "/".join(parts)
        if normalized_key in seen:
            raise ValueError(f"Duplicate change path rejected: {change.path}")
        seen.add(normalized_key)
        target = resolve_no_symlink_path(base, relative)
        if target.exists() and not target.is_file():
            raise ValueError(f"Change target is not a regular file: {change.path}")
        if not isinstance(change.content, str):
            raise ValueError(f"Change content must be UTF-8 text: {change.path}")
        planned.append((change, target, relative.as_posix()))

    staged: list[tuple[Path, Path]] = []
    try:
        for change, target, relative_text in planned:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=".asee-stage-", dir=str(target.parent))
            temp_path = Path(temp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                    handle.write(change.content)
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                temp_path.unlink(missing_ok=True)
                raise
            staged.append((temp_path, target))

        applied = []
        for (temp_path, target), (change, _planned_target, relative_text) in zip(staged, planned):
            rel = normalize_relative_path(relative_text)
            checked_target = resolve_no_symlink_path(base, rel)
            if checked_target != target:
                raise ValueError(f"Workspace target changed during write: {relative_text}")
            os.replace(temp_path, target)
            applied.append({"path": relative_text, "bytes": len(change.content.encode("utf-8"))})
        return applied
    finally:
        for temp_path, _target in staged:
            temp_path.unlink(missing_ok=True)
