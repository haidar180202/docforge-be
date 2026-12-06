"""Path safety: traversal, symlinks, odd identifiers."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import settings
from app.core.errors import StorageError, UnsupportedMediaTypeError, ValidationAppError
from app.storage.files import validate_extension, validate_magic
from app.storage.paths import (
    from_storage_relative,
    output_file,
    raw_data_path,
    safe_component,
    safe_filename,
    safe_path,
    template_file,
    to_storage_relative,
)

USER_ID = "11111111-2222-3333-4444-555555555555"


def test_safe_path_builds_inside_root():
    path = output_file(USER_ID, "job-1", "report.pdf")
    root = Path(settings.storage_root).resolve()
    assert path.is_absolute()
    assert root in path.parents
    assert path.name == "report.pdf"


@pytest.mark.parametrize(
    "bad",
    ["..", "../etc/passwd", "..%2f..%2fetc", "/etc/passwd", "\\windows\\system32", "a/../b"],
)
def test_safe_path_rejects_traversal(bad):
    with pytest.raises((ValidationAppError, StorageError)):
        safe_path(USER_ID, bad)


@pytest.mark.parametrize("bad_user", ["", "..", "user name", "user/name", "../root", "a" * 200])
def test_safe_component_rejects_odd_ids(bad_user):
    with pytest.raises((ValidationAppError, StorageError)):
        safe_component(bad_user, name="user id")


def test_symlink_escape_is_blocked(tmp_path):
    root = Path(settings.storage_root).resolve()
    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    link = root / "escape"
    link.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValidationAppError):
        safe_path("escape", "report.pdf")


def test_safe_filename_strips_directories():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("..\\..\\windows\\evil.exe") == "evil.exe"
    assert safe_filename("") == "file"
    assert safe_filename(" rap ot 2024.pdf ") == "rap_ot_2024.pdf"


def test_template_and_raw_paths_are_namespaced():
    template = template_file(USER_ID, "tpl-1", "deck.pptx")
    raw = raw_data_path(USER_ID, "job-1", "data.csv")
    assert template.parent.name == "tpl-1"
    assert "templates" in template.parts
    assert "raw" in raw.parts


def test_storage_relative_roundtrip():
    path = output_file(USER_ID, "job-9", "out.xlsx")
    relative = to_storage_relative(path)
    assert not Path(relative).is_absolute()
    assert from_storage_relative(relative) == path


def test_extension_allowlist():
    assert validate_extension("a.PDF") == "pdf"
    with pytest.raises(UnsupportedMediaTypeError) as excinfo:
        validate_extension("a.exe")
    assert "not allowed" in str(excinfo.value).lower()

    with pytest.raises(UnsupportedMediaTypeError):
        validate_extension("noextension")


def test_magic_bytes_enforced():
    validate_magic(b"%PDF-1.7", "pdf")
    with pytest.raises(UnsupportedMediaTypeError):
        validate_magic(b"plain text", "pdf")
    with pytest.raises(UnsupportedMediaTypeError):
        validate_magic(b"nope", "pptx")
