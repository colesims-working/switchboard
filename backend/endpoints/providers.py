"""LLM Provider abstraction — LiteLLM is never imported directly in business logic."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

import structlog

log = structlog.get_logger()


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol for all LLM access. Business logic depends only on this interface."""

    async def complete(
        self, messages: list[dict[str, Any]], model: str, stream: bool = True, **kwargs: Any
    ) -> AsyncIterator[str]: ...

    def count_tokens(self, text: str, model: str) -> int: ...

    async def list_models(self, api_key: str, base_url: str | None = None) -> list[str]: ...


class LiteLLMProvider:
    """Production provider backed by LiteLLM."""

    async def complete(
        self, messages: list[dict[str, Any]], model: str, stream: bool = True, **kwargs: Any
    ) -> AsyncIterator[str]:
        import litellm

        response = await litellm.acompletion(messages=messages, model=model, stream=stream, **kwargs)
        if stream:

            async def _stream() -> AsyncIterator[str]:
                async for chunk in response:  # type: ignore[union-attr]
                    delta = chunk.choices[0].delta.content
                    if delta:
                        yield delta

            return _stream()
        else:
            content: str = response.choices[0].message.content or ""  # type: ignore[union-attr]

            async def _single() -> AsyncIterator[str]:
                yield content

            return _single()

    def count_tokens(self, text: str, model: str) -> int:
        import tiktoken

        try:
            enc = tiktoken.encoding_for_model(model)
        except KeyError:
            # Fallback for unknown models
            return len(text) // 4
        return len(enc.encode(text))

    async def list_models(self, api_key: str, base_url: str | None = None) -> list[str]:
        import httpx

        headers = {"Authorization": f"Bearer {api_key}"}
        url = (base_url or "https://api.openai.com/v1").rstrip("/") + "/models"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        models: list[str] = sorted(m["id"] for m in data.get("data", []))
        log.info("models_fetched", count=len(models), url=url)
        return models


class MockLLMProvider:
    """Test provider — returns canned responses without hitting any API."""

    CANNED_RESPONSE = "This is a mock response from the test provider."

    async def complete(
        self, messages: list[dict[str, Any]], model: str, stream: bool = True, **kwargs: Any
    ) -> AsyncIterator[str]:
        async def _mock_stream() -> AsyncIterator[str]:
            for word in MockLLMProvider.CANNED_RESPONSE.split():
                yield word + " "

        return _mock_stream()

    def count_tokens(self, text: str, model: str) -> int:
        return len(text) // 4

    async def list_models(self, api_key: str, base_url: str | None = None) -> list[str]:
        return ["gpt-4o", "gpt-4o-mini", "gpt-3.5-turbo"]


def get_provider(test_mode: bool = False) -> LLMProvider:
    """Factory: returns MockLLMProvider when TEST_MODE=true, else LiteLLMProvider."""
    if test_mode:
        return MockLLMProvider()  # type: ignore[return-value]
    return LiteLLMProvider()  # type: ignore[return-value]
