"""Renderer registry: ``output_format`` -> concrete renderer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.ai.schemas import FinalPayload
from app.core.errors import RenderFailedError
from app.core.logging import get_logger, log_event

logger = get_logger(__name__)


@dataclass(frozen=True)
class RenderResult:
    path: Path
    size_bytes: int
    sha256: str


RendererFn = Callable[..., Path]


def _pdf(**kwargs) -> Path:
    from app.render.pdf_renderer import render_pdf

    return render_pdf(**kwargs)


def _pptx(**kwargs) -> Path:
    from app.render.pptx_renderer import render_pptx

    return render_pptx(**kwargs)


def _xlsx(**kwargs) -> Path:
    from app.render.xlsx_renderer import render_xlsx

    return render_xlsx(**kwargs)


RENDERERS: dict[str, RendererFn] = {
    "pdf": _pdf,
    "pptx": _pptx,
    "xlsx": _xlsx,
}


def render(
    output_format: str,
    *,
    template_path: Path | None,
    template_schema: dict | None,
    payload: FinalPayload,
    out_path: Path,
) -> RenderResult:
    """Render ``payload`` into ``out_path`` and return its size + checksum."""
    fmt = (output_format or "").lower().lstrip(".")
    renderer = RENDERERS.get(fmt)
    if renderer is None:
        raise RenderFailedError(f"Unsupported output format '{output_format}'")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        renderer(
            template_path=Path(template_path) if template_path else None,
            template_schema=template_schema or {},
            payload=payload,
            out_path=out_path,
        )
    except RenderFailedError:
        raise
    except Exception as exc:  # noqa: BLE001 - normalised into a single error contract
        log_event(logger, "render.failed", error_code="render_failed", error=type(exc).__name__)
        raise RenderFailedError(f"Rendering {fmt} failed: {exc}") from exc

    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RenderFailedError(f"Renderer produced no output for {fmt}")

    from app.storage.files import sha256_file

    size = out_path.stat().st_size
    return RenderResult(path=out_path, size_bytes=size, sha256=sha256_file(out_path))


__all__ = ["RENDERERS", "RenderResult", "render"]
