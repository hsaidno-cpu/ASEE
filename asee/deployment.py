from __future__ import annotations

from pathlib import Path
import hashlib
import json
import tarfile

from .path_policy import IGNORED_DIRECTORY_NAMES, is_sensitive_path


def _is_sensitive_or_generated(path: Path) -> bool:
    return is_sensitive_path(path)


def source_manifest(root: Path) -> list[dict[str, str]]:
    records = []
    resolved_root = root.resolve()
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file() or any(part.casefold() in IGNORED_DIRECTORY_NAMES for part in path.relative_to(root).parts) or _is_sensitive_or_generated(path.relative_to(root)):
            continue
        try:
            resolved = path.resolve(strict=True)
        except OSError:
            continue
        if resolved_root not in resolved.parents:
            continue
        relative = path.relative_to(root).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        records.append({"path": relative, "sha256": digest})
    return records


def reproducible_archive(root: Path, output_dir: Path) -> tuple[Path, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / f"{root.name}-source.tar.gz"
    entries = source_manifest(root)
    with archive.open("wb") as raw:
        import gzip
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tar:
                for entry in entries:
                    source = root / entry["path"]
                    info = tar.gettarinfo(str(source), arcname=f"{root.name}/{entry['path']}")
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    with source.open("rb") as handle:
                        tar.addfile(info, handle)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output_dir / f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    (output_dir / "source-manifest.json").write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return archive, digest
