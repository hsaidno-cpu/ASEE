from __future__ import annotations

from pathlib import Path, PurePosixPath


IGNORED_DIRECTORY_NAMES = {
    ".git", ".asee", ".venv", "venv", "__pycache__", "node_modules",
    "dist", "build", ".aws", ".azure", ".gcloud", ".kube", ".docker", ".ssh",
}
SENSITIVE_FILE_NAMES = {
    ".netrc", ".npmrc", ".pypirc", "credentials.json", "secrets.json",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys",
    "known_hosts", "credentials", "application_default_credentials.json",
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".p7b", ".p7c", ".jks", ".keystore", ".sqlite", ".sqlite3", ".db"}
SENSITIVE_DIRECTORY_NAMES = {"secrets.local", "credentials.local"}


def normalize_relative_path(raw: str) -> PurePosixPath:
    """Accept only portable, normalized POSIX workspace-relative paths."""
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError("Change path must be a non-empty text path")
    # Backslashes and colons are rejected to avoid Windows traversal, drive,
    # and NTFS alternate-stream ambiguities across operating systems.
    if "\\" in raw or ":" in raw or raw.startswith("/"):
        raise ValueError(f"Non-portable or absolute path rejected: {raw}")
    parts = raw.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"Path traversal or non-normalized path rejected: {raw}")
    return PurePosixPath(*parts)


def is_sensitive_path(path: Path | PurePosixPath) -> bool:
    parts = tuple(part.casefold() for part in path.parts)
    name = path.name.casefold()
    suffix = Path(name).suffix.casefold()
    return (
        any(part.startswith(".env") and part not in {".env.example", ".env.template"} for part in parts)
        or any(part in SENSITIVE_DIRECTORY_NAMES or part in {".aws", ".azure", ".gcloud", ".kube", ".docker", ".ssh"} for part in parts)
        or name in SENSITIVE_FILE_NAMES
        or suffix in SENSITIVE_SUFFIXES
    )


def resolve_no_symlink_path(root: Path, relative: PurePosixPath) -> Path:
    """Resolve a workspace path while rejecting symlinks in every component."""
    base = root.resolve()
    cursor = base
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError(f"Symlink path component is not allowed: {relative.as_posix()}")
    target = cursor.resolve(strict=False)
    if target != base and base not in target.parents:
        raise ValueError(f"Change escapes workspace: {relative.as_posix()}")
    return target
