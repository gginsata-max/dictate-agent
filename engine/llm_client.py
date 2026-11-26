"""Async OpenAI-compatible LLM client with JSON mode, SSE streaming, and token tracking."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from config_loader import LLMConfig


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    brace_match = re.search(r"\{[\s\S]*\}", cleaned)
    if brace_match:
        try:
            parsed = json.loads(brace_match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


class LLMClient:
    """Thin async client for OpenAI-compatible /chat/completions endpoints."""

    def __init__(self, cfg: LLMConfig) -> None:
        self.cfg = cfg

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        return headers

    def _endpoint(self) -> str:
        return f"{self.cfg.base_url.rstrip('/')}/chat/completions"

    async def complete_text(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        max_tokens: int = 700,
        temperature: float | None = None,
    ) -> tuple[str, dict[str, Any]]:
        payload = {
            "model": model or self.cfg.fast_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(self._endpoint(), headers=self._headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        content = ((choice.get("message") or {}).get("content")) or ""
        usage = data.get("usage") or {}
        return content.strip(), usage

    async def complete_json(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        max_tokens: int = 550,
    ) -> tuple[dict[str, Any], dict[str, Any], str]:
        text, usage = await self.complete_text(
            messages=messages,
            model=model,
            max_tokens=max_tokens,
            temperature=0.1,
        )
        parsed = _extract_json(text)
        return parsed, usage, text

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        max_tokens: int = 1100,
        temperature: float | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        payload = {
            "model": model or self.cfg.synthesis_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "stream": True,
        }
        async with httpx.AsyncClient(timeout=90.0) as client:
            async with client.stream("POST", self._endpoint(), headers=self._headers(), json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk_str = line[5:].strip()
                    if chunk_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(chunk_str)
                    except json.JSONDecodeError:
                        continue
                    usage = chunk.get("usage")
                    choices = chunk.get("choices") or []
                    delta_text = ""
                    if choices:
                        delta = choices[0].get("delta") or {}
                        delta_text = delta.get("content") or ""
                    if delta_text or usage:
                        yield {"delta": delta_text, "usage": usage}
