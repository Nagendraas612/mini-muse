"""Provider-neutral message format and streaming helpers.

History entries:
  {"role": "user", "text": str}
  {"role": "assistant", "text": str, "tool_calls": [ToolCall dicts], "provider": str, "raw": list}
  {"role": "tool", "results": [{"id", "name", "content", "ok"}]}
`raw` keeps the provider's own blocks (thinking signatures, reasoning items) for exact replay.
"""
import json
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable

import httpx

OnToken = Callable[[str], Awaitable[None]]
MAX_SSE_LINE = 1_000_000
MAX_ERROR_BODY = 64_000


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: list = field(default_factory=list)


def portable(history: list[dict], provider: str) -> list[dict]:
    """Flatten turns made by another provider into plain text so a provider switch is safe."""
    result: list[dict] = []
    foreign = False
    for message in history:
        if message["role"] == "assistant":
            foreign = message.get("provider") != provider
            if foreign:
                if message["text"]:
                    result.append({"role": "assistant", "text": message["text"], "tool_calls": [],
                                   "provider": provider, "raw": []})
                continue
        elif message["role"] == "tool" and foreign:
            continue
        elif message["role"] == "user":
            foreign = False
        result.append(message)
    return result


async def sse(url: str, headers: dict, payload: dict) -> AsyncIterator[dict]:
    """POST and yield each server-sent JSON event."""
    timeout = httpx.Timeout(30, read=300)
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        chunks.append(chunk[: MAX_ERROR_BODY - total])
                        total += len(chunks[-1])
                        if total >= MAX_ERROR_BODY:
                            break
                    body = b"".join(chunks).decode(errors="replace")
                    raise LLMError(f"LLM API returned {response.status_code}: {body[:600]}")
                async for line in response.aiter_lines():
                    if len(line) > MAX_SSE_LINE:
                        raise LLMError("LLM API sent an oversized streaming event.")
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data and data != "[DONE]":
                        yield json.loads(data)
    except httpx.HTTPError as error:
        raise LLMError(f"Could not reach the LLM API: {type(error).__name__}") from error
