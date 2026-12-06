"""Upload persistence, atomic writes and checksums."""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core.config import settings
from app.core.errors import PayloadTooLargeError, StorageError, UnsupportedMediaTypeError

ALLOWED_EXTENSIONS = {"pdf", "pptx", "xlsx", "csv", "json", "txt"}

MAGIC_BYTES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "pptx": (b"PK\x03\x04", b"PK\x05\x06"),
    "xlsx": (b"PK\x03\x04", b"PK\x05\x06"),
}

CHUNK_SIZE = 1024 * 256


@dataclass(frozen=True)
class SavedFile:
    path: Path
    size_bytes: int
    sha256: str
    filename: str
    content_type: str | None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def extension_of(filename: str) -> str:
    return Path(filename or "").suffix.lower().lstrip(".")


def validate_extension(filename: str, allowed: set[str] | None = None) -> str:
    ext = extension_of(filename)
    allow = allowed or {e.lower() for e in settings.allowed_extension_set} or ALLOWED_EXTENSIONS
    if not ext or ext not in allow:
        raise UnsupportedMediaTypeError(f"Extension '.{ext}' is not allowed")
    return ext


def validate_magic(header: bytes, ext: str) -> None:
    """Reject files whose leading bytes do not match the claimed type."""
    signatures = MAGIC_BYTES.get(ext)
    if not signatures:
        return
    if not any(header.startswith(sig) for sig in signatures):
        raise UnsupportedMediaTypeError(f"File content is not a valid .{ext} document")


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except OSError as exc:  # pragma: no cover - defensive
        tmp.unlink(missing_ok=True)
        raise StorageError("Failed to write file") from exc
    return path


def save_stream(
    stream: BinaryIO,
    dest: Path,
    *,
    filename: str,
    content_type: str | None = None,
    max_bytes: int | None = None,
    allowed: set[str] | None = None,
) -> SavedFile:
    """Stream-copy an upload to ``dest`` with extension, magic-byte and size checks."""
    limit = max_bytes if max_bytes is not None else settings.max_upload_bytes
    ext = validate_extension(filename, allowed)

    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix=".upload-")
    tmp = Path(tmp_name)
    header = b""
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = stream.read(CHUNK_SIZE)
                if not chunk:
                    break
                if not header:
                    header = chunk[:16]
                    validate_magic(header, ext)
                total += len(chunk)
                if total > limit:
                    raise PayloadTooLargeError(f"File exceeds the {limit} byte limit")
                digest.update(chunk)
                out.write(chunk)
        if total == 0:
            raise UnsupportedMediaTypeError("Uploaded file is empty")
        if not header:
            validate_magic(b"", ext)
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return SavedFile(
        path=dest,
        size_bytes=total,
        sha256=digest.hexdigest(),
        filename=filename,
        content_type=content_type,
    )


def save_upload(
    upload,
    dest: Path,
    *,
    max_bytes: int | None = None,
    allowed: set[str] | None = None,
) -> SavedFile:
    """Persist a FastAPI ``UploadFile`` (sync read via its spooled file object)."""
    filename = getattr(upload, "filename", None) or "file"
    content_type = getattr(upload, "content_type", None)
    stream = getattr(upload, "file", upload)
    if hasattr(stream, "seek"):
        stream.seek(0)
    return save_stream(
        stream,
        dest,
        filename=filename,
        content_type=content_type,
        max_bytes=max_bytes,
        allowed=allowed,
    )


def read_bytes(path: Path, *, max_bytes: int = 26_214_400) -> bytes:
    if not path.exists():
        raise StorageError("File not found")
    if path.stat().st_size > max_bytes:
        raise PayloadTooLargeError("File is too large to read")
    return path.read_bytes()
