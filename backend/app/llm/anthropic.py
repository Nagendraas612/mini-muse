import json

from .base import LLMError, LLMResponse, OnToken, ToolCall, portable, sse

URL = "https://api.anthropic.com/v1/messages"


def to_messages(history: list[dict]) -> list[dict]:
    messages = []
    for m in portable(history, "anthropic"):
        if m["role"] == "user":
            messages.append({"role": "user", "content": m["text"]})
        elif m["role"] == "assistant":
            content = m["raw"] or [{"type": "text", "text": m["text"] or "(no reply)"}]
            messages.append({"role": "assistant", "content": content})
        else:
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"] or "(empty)",
                 "is_error": not r["ok"]}
                for r in m["results"]
            ]})
    return messages


async def generate(key: str, model: str, system: str, history: list, tools: list, on_token: OnToken) -> LLMResponse:
    payload = {
        "model": model,
        "max_tokens": 16000,
        "stream": True,
        "system": system,
        "messages": to_messages(history),
        "tools": [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools],
    }
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    blocks: dict[int, dict] = {}
    partial: dict[int, str] = {}
    stop_reason = None
    async for event in sse(URL, headers, payload):
        kind = event.get("type")
        if kind == "content_block_start":
            blocks[event["index"]] = dict(event["content_block"])
        elif kind == "content_block_delta":
            index, delta = event["index"], event["delta"]
            if delta["type"] == "text_delta":
                blocks[index]["text"] += delta["text"]
                await on_token(delta["text"])
            elif delta["type"] == "input_json_delta":
                partial[index] = partial.get(index, "") + delta["partial_json"]
            elif delta["type"] == "thinking_delta":
                blocks[index]["thinking"] = blocks[index].get("thinking", "") + delta["thinking"]
            elif delta["type"] == "signature_delta":
                blocks[index]["signature"] = blocks[index].get("signature", "") + delta["signature"]
        elif kind == "message_delta":
            stop_reason = event["delta"].get("stop_reason")
        elif kind == "error":
            raise LLMError(f"Anthropic stream error: {event.get('error', {}).get('message')}")
    if stop_reason in (None, "max_tokens", "refusal"):
        raise LLMError(f"The model stopped early ({stop_reason or 'stream interrupted'}).")

    result = LLMResponse()
    for index in sorted(blocks):
        block = blocks[index]
        if block["type"] == "tool_use":
            block["input"] = json.loads(partial.get(index) or "{}")
            result.tool_calls.append(ToolCall(block["id"], block["name"], block["input"]))
        elif block["type"] == "text":
            if not block["text"]:
                continue
            result.text += block["text"]
        result.raw.append(block)
    return result
