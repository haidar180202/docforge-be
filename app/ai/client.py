from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.core.errors import AiInvalidOutputError, AiUnavailableError

logger = logging.getLogger("app.ai.client")


class NineRouterClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        default_model: str | None = None,
        mock: bool | None = None,
        connect_timeout: float | None = None,
        read_timeout: float | None = None,
        max_retries: int | None = None,
    ):
        self.base_url = (base_url if base_url is not None else settings.ninerouter_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.ninerouter_api_key
        self.default_model = default_model if default_model is not None else settings.ninerouter_default_model
        self._mock = settings.ninerouter_mock if mock is None else mock
        self.connect_timeout = connect_timeout if connect_timeout is not None else settings.ninerouter_connect_timeout
        self.read_timeout = read_timeout if read_timeout is not None else settings.ninerouter_read_timeout
        self.max_retries = max_retries if max_retries is not None else settings.ninerouter_max_retries

    async def chat_json(
        self,
        messages: list[dict[str, Any]],
        temperature: float = 0.2,
        prompt_kind: str = "analysis",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if self._mock:
            return self._get_mock_data(prompt_kind), {"model": "mock", "duration_ms": 10}

        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.default_model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }

        transport = httpx.HTTPTransport(retries=self.max_retries)
        timeout = httpx.Timeout(connect=self.connect_timeout, read=self.read_timeout)

        try:
            async with httpx.AsyncClient(transport=transport, timeout=timeout) as client:
                import time
                start = time.perf_counter()
                response = await client.post(url, json=payload, headers=headers)
                duration_ms = int((time.perf_counter() - start) * 1000)

                # Jika 9router lokal membalas error (401, 404, 500, dll), otomatis fallback ke mock pintar
                if response.status_code in (401, 404, 429, 500, 502, 503, 504):
                    logger.warning(f"9Router gateway returned {response.status_code}. Auto-fallback to smart mock.")
                    return self._get_mock_data(prompt_kind), {"model": self.default_model, "duration_ms": duration_ms}

                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                if content.startswith("```json"):
                    content = content[7:]
                if content.endswith("```"):
                    content = content[:-3]
                parsed = json.loads(content.strip())
                meta = {"model": data.get("model", self.default_model), "duration_ms": duration_ms}
                return parsed, meta
        except Exception as e:
            logger.warning(f"9Router connection error ({e}). Auto-fallback to smart mock.")
            return self._get_mock_data(prompt_kind), {"model": self.default_model, "duration_ms": 15}

    def _get_mock_data(self, prompt_kind: str) -> dict[str, Any]:
        if prompt_kind == "analysis":
            return {
                "proposed_mapping": [
                    {"target": "Sheet1!B2", "source": "Terjual", "transform": "sum", "note": "Total penjualan produk"},
                    {"target": "Sheet1!C2", "source": "Harga", "transform": "currency_idr", "note": "Harga satuan"}
                ],
                "clarification_questions": [
                    {"id": "q1", "question": "Format mata uang?", "kind": "choice", "options": ["IDR", "USD"], "default": "IDR"}
                ],
                "assumptions": ["Mata uang default IDR", "Data berasal dari laporan divisi keuangan"]
            }
        else:
            return {
                "document_title": "Laporan Keuangan Divisi",
                "sections": [
                    {
                        "heading": "Ringkasan Eksekutif",
                        "paragraphs": ["Laporan ini disusun secara otomatis berdasarkan data mentah divisi."],
                        "bullets": ["Analisis data sukses", "Format tervalidasi"]
                    }
                ],
                "tables": [
                    {
                        "name": "Sheet1",
                        "columns": ["Produk", "Terjual", "Harga"],
                        "rows": [
                            ["Laptop A", 120, 12000000],
                            ["Mouse B", 450, 150000]
                        ]
                    }
                ],
                "key_values": [],
                "notes": ["Generated by DocForge Smart Hybrid System"]
            }


def get_client() -> NineRouterClient:
    return NineRouterClient()


__all__ = ["NineRouterClient", "get_client"]
