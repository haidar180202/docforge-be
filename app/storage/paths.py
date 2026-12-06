"""Single choke-point for filesystem paths.

Every path under ``STORAGE_ROOT`` MUST be built here so that traversal and
symlink escapes are impossible.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from app.core.config import settings
from app.core.errors import StorageError, ValidationAppError

_COMPONENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def storage_root() -> Path:
    return Path(settings.storage_root).expanduser().resolve()


def _reject_encoded_traversal(part: str) -> None:
    """``..%2f`` is harmless on POSIX but becomes traversal after a decode."""
    decoded = part
    for _ in range(2):
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    if decoded != part and (
        decoded != part and ("/" in decoded or "\\" in decoded or ".." in decoded)
    ):
        raise ValidationAppError("Encoded path traversal detected")


def safe_component(value: str, *, name: str = "path component") -> str:
    """Validate a single path segment (ids, emails never used here)."""
    if not isinstance(value, str):
        raise ValidationAppError(f"Invalid {name}")
    candidate = value.strip()
    _reject_encoded_traversal(candidate)
    if candidate in ("", ".", "..") or not _COMPONENT_RE.match(candidate):
        raise ValidationAppError(f"Invalid {name}")
    return candidate


def safe_filename(filename: str, *, fallback: str = "file") -> str:
    """Normalise a user supplied filename into a single safe segment."""
    raw = unicodedata.normalize("NFKD", filename or "").strip()
    base = Path(raw.replace("\\", "/")).name
    base = _SAFE_NAME_RE.sub("_", base).strip("._")
    if not base:
        base = fallback
    return base[:180]


def safe_path(*parts: str, base: Path | None = None) -> Path:
    """Join ``parts`` under the storage root and prove the result stays inside."""
    root = (base or storage_root()).expanduser().resolve()
    if not parts:
        raise StorageError("No path parts supplied")
    cleaned: list[str] = []
    for part in parts:
        if not isinstance(part, str) or part in ("", ".", ".."):
            raise ValidationAppError("Invalid path component")
        _reject_encoded_traversal(part)
        if part.startswith(("/", "\\")) or "\\" in part or "\x00" in part:
            raise ValidationAppError("Absolute or malformed path component")
        if Path(part).is_absolute() or len(Path(part).parts) != 1:
            raise ValidationAppError("Path component must be a single segment")
        cleaned.append(part)
    candidate = root.joinpath(*cleaned)
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:  # pragma: no cover - platform guard
        raise StorageError("Unable to resolve path") from exc
    if resolved != root and root not in resolved.parents:
        raise ValidationAppError("Path escapes storage root")
    return resolved


def user_root(user_id: str) -> Path:
    return safe_path(safe_component(user_id, name="user id"))


def template_dir(user_id: str, template_id: str) -> Path:
    return safe_path(
        safe_component(user_id, name="user id"),
        "templates",
        safe_component(template_id, name="template id"),
    )


def template_file(user_id: str, template_id: str, filename: str) -> Path:
    return safe_path(
        safe_component(user_id, name="user id"),
        "templates",
        safe_component(template_id, name="template id"),
        safe_filename(filename),
    )


def output_dir(user_id: str, job_id: str) -> Path:
    return safe_path(
        safe_component(user_id, name="user id"),
        "outputs",
        safe_component(job_id, name="job id"),
    )


def output_file(user_id: str, job_id: str, filename: str) -> Path:
    return safe_path(
        safe_component(user_id, name="user id"),
        "outputs",
        safe_component(job_id, name="job id"),
        safe_filename(filename),
    )


def raw_data_path(user_id: str, job_id: str, filename: str) -> Path:
    return safe_path(
        safe_component(user_id, name="user id"),
        "raw",
        safe_component(job_id, name="job id"),
        safe_filename(filename),
    )


def to_storage_relative(path: Path | str) -> str:
    """Store paths relative to the storage root so the root can move."""
    resolved = Path(path).resolve()
    root = storage_root()
    try:
        return str(resolved.relative_to(root))
    except ValueError as exc:
        raise StorageError("Path is outside storage root") from exc


def from_storage_relative(relative: str) -> Path:
    return safe_path(*Path(relative).parts)
