"""9Router chat-completions client with retries and an offline mock mode."""

from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path
from typing import Any

import httpx

from app.ai.schemas import AiCallMeta
from app.core.config import settings
from app.core.errors import AiInvalidOutputError, AiUnavailableError
from app.core.logging import get_logger, log_event

logger = get_logger(__name__)

RETRYABLE_STATUS = {429, 502, 503, 504}
RETRYABLE_EXCEPTIONS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.RemoteProtocolError,
)

#: Tests may set this to e.g. ["final_invalid", "final_valid"].
MOCK_SEQUENCE: list[str] | None = None
_mock_counters: dict[str, int] = {}


def reset_mock_state() -> None:
    global MOCK_SEQUENCE
    MOCK_SEQUENCE = None
    _mock_counters.clear()


def _strip_json_fence(text: str) -> str:
    candidate = (text or "").strip()
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        candidate = "\n".join(lines).strip()
    if candidate.startswith("json") and "\n" in candidate:
        candidate = candidate.split("\n", 1)[1].strip()
    return candidate


def parse_model_content(content: str) -> dict:
    """Parse the model reply into a dict, tolerating markdown fences."""
    cleaned = _strip_json_fence(content)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise AiInvalidOutputError(f"AI output is not valid JSON: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise AiInvalidOutputError("AI output must be a JSON object")
    return parsed


def _backoff_seconds(attempt: int) -> float:
    return 0.5 * (2**attempt) + random.uniform(0, 0.25)  # noqa: S311 - jitter only


class NineRouterClient:
    """Async client for ``POST {base}/v1/chat/completions``."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        mock: bool | None = None,
    ) -> None:
        self.base_url = (base_url or settings.ninerouter_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.ninerouter_api_key
        self._transport = transport
        self._mock = settings.ninerouter_mock if mock is None else mock
        self.request_count = 0
        self.sleep = asyncio.sleep

    # -- public API --------------------------------------------------------
    async def chat_json(
        self,
        *,
        messages: list[dict],
        model: str | None = None,
        temperature: float | None = None,
        prompt_kind: str = "analysis",
        timeout: float | None = None,
    ) -> tuple[dict, AiCallMeta]:
        if self._mock:
            return self._mock_response(prompt_kind, model)

        model_name = model or settings.ninerouter_default_model
        payload = {
            "model": model_name,
            "temperature": 0.2 if temperature is None else temperature,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request_timeout = httpx.Timeout(
            timeout if timeout is not None else settings.ninerouter_read_timeout,
            connect=settings.ninerouter_connect_timeout,
        )

        started = time.perf_counter()
        attempts = 0
        max_retries = max(settings.ninerouter_max_retries, 0)
        last_error: Exception | None = None

        async with httpx.AsyncClient(
            timeout=request_timeout, transport=self._transport, follow_redirects=False
        ) as client:
            while attempts <= max_retries:
                attempts += 1
                self.request_count += 1
                try:
                    response = await client.post(
                        f"{self.base_url}/v1/chat/completions", json=payload, headers=headers
                    )
                except RETRYABLE_EXCEPTIONS as exc:
                    last_error = exc
                    log_event(
                        logger,
                        "ai.retry",
                        attempt=attempts,
                        error=type(exc).__name__,
                        error_code="ai_unavailable",
                    )
                    if attempts > max_retries:
                        break
                    await self.sleep(_backoff_seconds(attempts - 1))
                    continue
                except httpx.HTTPError as exc:  # pragma: no cover - protocol guard
                    raise AiUnavailableError(
                        f"AI gateway request failed: {type(exc).__name__}"
                    ) from exc

                if response.status_code in RETRYABLE_STATUS:
                    last_error = AiUnavailableError(f"AI gateway returned {response.status_code}")
                    if attempts > max_retries:
                        break
                    log_event(
                        logger, "ai.retry", attempt=attempts, status_code=response.status_code
                    )
                    await self.sleep(_backoff_seconds(attempts - 1))
                    continue
                if response.status_code >= 400:
                    raise AiUnavailableError(
                        f"AI gateway returned {response.status_code}",
                        details={"status_code": response.status_code},
                    )

                try:
                    body = response.json()
                    content = body["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise AiInvalidOutputError(
                        "AI response is missing choices[0].message.content"
                    ) from exc
                parsed = parse_model_content(content)
                duration_ms = int((time.perf_counter() - started) * 1000)
                log_event(
                    logger,
                    "ai.call",
                    duration_ms=duration_ms,
                    attempt=attempts,
                    error_code=None,
                )
                return parsed, AiCallMeta(
                    model=model_name, duration_ms=duration_ms, attempts=attempts
                )

        if isinstance(last_error, AiUnavailableError):
            raise last_error
        raise AiUnavailableError(
            "AI gateway is unavailable after retries",
            details={"attempts": attempts},
        ) from last_error

    async def aclose(self) -> None:  # pragma: no cover - no persistent client
        return None

    # -- mock mode ---------------------------------------------------------
    def _mock_response(self, prompt_kind: str, model: str | None) -> tuple[dict, AiCallMeta]:
        fixtures_dir = Path(settings.ninerouter_mock_fixtures_dir)
        counter = _mock_counters.get(prompt_kind, 0)
        if MOCK_SEQUENCE:
            index = min(counter, len(MOCK_SEQUENCE) - 1)
            name = MOCK_SEQUENCE[index]
        else:
            name = f"{prompt_kind}_valid"
        _mock_counters[prompt_kind] = counter + 1

        path = fixtures_dir / f"{name}.json"
        if not path.exists():
            path = fixtures_dir / f"{prompt_kind}_valid.json"
        if not path.exists():
            raise AiUnavailableError(
                f"Mock fixture not found for '{prompt_kind}' in {fixtures_dir}"
            )
        body = json.loads(path.read_text(encoding="utf-8"))
        content = body
        if isinstance(body, dict) and "choices" in body:
            try:
                content = body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:  # pragma: no cover - fixture guard
                raise AiInvalidOutputError("Malformed mock fixture") from exc
        parsed = parse_model_content(content) if isinstance(content, str) else content
        return parsed, AiCallMeta(
            model=model or f"{settings.ninerouter_default_model}-mock",
            duration_ms=1,
            attempts=1,
        )


_client: NineRouterClient | None = None


def get_client() -> NineRouterClient:
    global _client
    if _client is None:
        _client = NineRouterClient()
    return _client


def reset_client() -> None:
    global _client
    _client = None


async def call_ai(**kwargs: Any) -> tuple[dict, AiCallMeta]:
    """Convenience wrapper used by the orchestrator."""
    return await get_client().chat_json(**kwargs)
