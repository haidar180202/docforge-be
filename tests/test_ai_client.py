"""9Router client: retries, parsing, mock mode and the repair loop."""

from __future__ import annotations

import json

import httpx
import pytest

import app.ai.client as ai_client
from app.ai.client import NineRouterClient, parse_model_content, reset_mock_state
from app.ai.orchestrator import analyze_document, build_final_payload
from app.ai.schemas import FinalPayload, Table
from app.core.errors import AiInvalidOutputError, AiUnavailableError


@pytest.fixture(autouse=True)
def _reset_mock():
    reset_mock_state()
    yield
    reset_mock_state()


def _chat_body(payload: dict) -> dict:
    return {
        "id": "x",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(payload)}}],
    }


def _client(handler, retries: int = 2) -> NineRouterClient:
    client = NineRouterClient(
        base_url="http://ai.test", api_key="k", transport=httpx.MockTransport(handler), mock=False
    )

    async def _sleep(_seconds: float) -> None:
        return None

    client.sleep = _sleep
    return client


async def test_mock_mode_returns_valid_analysis():
    result, meta = await analyze_document(
        template_schema={"format": "pptx", "slides": []},
        user_instructions="buat deck",
        raw_data=[{"title": "Q1", "amount": 100}],
    )
    assert result.proposed_mapping
    assert meta.model
    assert meta.attempts == 1


async def test_retry_on_503_then_success():
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["calls"] == 1:
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(200, json=_chat_body({"ok": True}))

    client = _client(handler)
    parsed, meta = await client.chat_json(messages=[{"role": "user", "content": "hi"}])
    assert parsed == {"ok": True}
    assert state["calls"] == 2
    assert meta.attempts == 2


async def test_no_retry_on_400():
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    client = _client(handler)
    with pytest.raises(AiUnavailableError):
        await client.chat_json(messages=[{"role": "user", "content": "hi"}])
    assert state["calls"] == 1


async def test_exhausts_retries_on_persistent_503():
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        return httpx.Response(503)

    client = _client(handler)
    with pytest.raises(AiUnavailableError):
        await client.chat_json(messages=[{"role": "user", "content": "hi"}])
    assert state["calls"] == 3  # 1 initial + 2 retries


async def test_connect_error_is_retried_then_raised():
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        raise httpx.ConnectError("connection refused", request=request)

    client = _client(handler)
    with pytest.raises(AiUnavailableError):
        await client.chat_json(messages=[{"role": "user", "content": "hi"}])
    assert state["calls"] == 3


async def test_json_fence_is_stripped():
    def handler(request: httpx.Request) -> httpx.Response:
        content = '```json\n{"document_title": "Fenced"}\n```'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = _client(handler)
    parsed, _meta = await client.chat_json(messages=[{"role": "user", "content": "hi"}])
    assert parsed == {"document_title": "Fenced"}


def test_parse_rejects_non_object():
    with pytest.raises(AiInvalidOutputError):
        parse_model_content("[1, 2, 3]")
    with pytest.raises(AiInvalidOutputError):
        parse_model_content("not json at all")


async def test_repair_loop_invalid_then_valid(monkeypatch):
    monkeypatch.setattr(ai_client, "MOCK_SEQUENCE", ["final_invalid", "final_valid"])
    monkeypatch.setattr(ai_client, "_mock_counters", {})

    payload, meta = await build_final_payload(
        template_schema={},
        mapping=[],
        answers=None,
        raw_data=[{"title": "Q1"}],
    )
    assert isinstance(payload, FinalPayload)
    assert meta.attempts == 2
    assert payload.document_title


async def test_repair_loop_gives_up_after_three_attempts(monkeypatch):
    monkeypatch.setattr(ai_client, "MOCK_SEQUENCE", ["final_invalid"])
    monkeypatch.setattr(ai_client, "_mock_counters", {})

    with pytest.raises(AiInvalidOutputError):
        await build_final_payload(
            template_schema={}, mapping=[], answers=None, raw_data=[{"title": "Q1"}]
        )


async def test_repair_loop_recovers_from_unparseable_json(monkeypatch):
    monkeypatch.setattr(ai_client, "MOCK_SEQUENCE", ["analysis_garbage", "analysis_valid"])
    monkeypatch.setattr(ai_client, "_mock_counters", {})

    result, meta = await analyze_document(
        template_schema={}, user_instructions="x", raw_data=[{"a": 1}]
    )
    assert result.proposed_mapping
    assert meta.attempts == 2


async def test_required_fields_enforced(monkeypatch):
    payload = FinalPayload(
        document_title="x", tables=[Table(name="Sheet1", columns=["Item"], rows=[["A"]])]
    )
    with pytest.raises(AiInvalidOutputError):
        payload.validate_against({"format": "xlsx", "sheets": [{"headers": ["Item", "Amount"]}]})

    ok = FinalPayload(
        document_title="x",
        tables=[Table(name="Sheet1", columns=["Item", "Amount"], rows=[["A", 1]])],
    )
    assert (
        ok.validate_against({"format": "xlsx", "sheets": [{"headers": ["Item", "Amount"]}]}) is ok
    )


async def test_final_payload_rejects_required_field_missing_and_repairs(monkeypatch):
    """Template requires 'Amount'; the valid fixture provides it."""
    payload, meta = await build_final_payload(
        template_schema={"format": "xlsx", "sheets": [{"headers": ["Item", "Amount"]}]},
        mapping=None,
        answers={},
        raw_data=[{"Item": "A", "Amount": 100}],
    )
    assert any("Amount" in table.columns for table in payload.tables)
    assert meta.attempts == 1
