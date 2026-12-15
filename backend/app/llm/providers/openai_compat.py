"""One adapter for every OpenAI-compatible chat endpoint (local llama.cpp, Ollama /v1, Groq).
Streams text deltas and returns provider-reported token usage; nothing is estimated."""
import asyncio
import json
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0


@dataclass
class LLMRequest:
    messages: list[dict]
    max_tokens: int = 300
    temperature: float = 0.4
    reasoning_effort: str | None = "low"
    extra: dict = field(default_factory=dict)


class LLMError(RuntimeError):
    def __init__(self, msg: str, retryable: bool = False, retry_after: float | None = None):
        super().__init__(msg)
        self.retryable, self.retry_after = retryable, retry_after


class OpenAICompatLLM:
    def __init__(self, provider: str, model: str, base_url: str, api_key: str = "",
                 supports_reasoning_effort: bool = False, timeout: float = 20):
        self.provider, self.model, self.base_url = provider, model, base_url.rstrip("/")
        self.api_key, self.supports_reasoning_effort, self.timeout = (
            api_key, supports_reasoning_effort, timeout)

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"

    async def stream(self, req: LLMRequest, usage: Usage) -> AsyncIterator[str]:
        body = {"model": self.model, "messages": req.messages, "stream": True,
                "max_completion_tokens": req.max_tokens, "temperature": req.temperature,
                "stream_options": {"include_usage": True}, **req.extra}
        if self.supports_reasoning_effort and req.reasoning_effort:
            body |= {"reasoning_effort": req.reasoning_effort, "include_reasoning": False}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout, connect=5)) as c, \
                    c.stream("POST", f"{self.base_url}/chat/completions", json=body,
                             headers=headers) as r:
                if r.status_code != 200:
                    text = (await r.aread()).decode()[:300]
                    ra = r.headers.get("retry-after")
                    raise LLMError(f"{self.key} HTTP {r.status_code}: {text}",
                                   retryable=r.status_code in (408, 429, 500, 502, 503, 504),
                                   retry_after=float(ra) if ra and ra.isdigit() else None)
                async for line in r.aiter_lines():
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue
                    chunk = json.loads(line[6:])
                    if u := chunk.get("usage") or chunk.get("x_groq", {}).get("usage"):
                        usage.input_tokens = u.get("prompt_tokens", 0)
                        usage.output_tokens = u.get("completion_tokens", 0)
                        usage.reasoning_tokens = (u.get("completion_tokens_details") or {}).get(
                            "reasoning_tokens", 0)
                        usage.cached_tokens = (u.get("prompt_tokens_details") or {}).get(
                            "cached_tokens", 0)
                    for ch in chunk.get("choices", []):
                        if delta := ch.get("delta", {}).get("content"):
                            yield delta
        except httpx.TimeoutException as e:
            raise LLMError(f"{self.key} timeout", retryable=True) from e
        except httpx.HTTPError as e:
            raise LLMError(f"{self.key} unreachable: {type(e).__name__}", retryable=True) from e


def backoff(attempt: int, retry_after: float | None) -> float:
    return retry_after if retry_after else min(8.0, 0.5 * 2 ** attempt) * (0.5 + random.random())


async def sleep_backoff(attempt: int, retry_after: float | None) -> None:
    await asyncio.sleep(backoff(attempt, retry_after))
