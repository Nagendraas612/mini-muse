"""OpenAI Responses API, stateless (store=false)."""
import json

from .base import LLMError, LLMResponse, OnToken, ToolCall, portable, sse

URL = "https://api.openai.com/v1/responses"


def to_input(history: list[dict]) -> list[dict]:
    items = []
    for m in portable(history, "openai"):
        if m["role"] == "user":
            items.append({"role": "user", "content": m["text"]})
        elif m["role"] == "assistant":
            items.extend(m["raw"] or [{"role": "assistant", "content": m["text"] or "(no reply)"}])
        else:
            items.extend(
                {"type": "function_call_output", "call_id": r["id"], "output": r["content"] or "(empty)"}
                for r in m["results"]
            )
    return items


async def generate(key: str, model: str, system: str, history: list, tools: list, on_token: OnToken) -> LLMResponse:
    payload = {
        "model": model,
        "instructions": system,
        "input": to_input(history),
        "stream": True,
        "store": False,
        "include": ["reasoning.encrypted_content"],
        "tools": [
            {"type": "function", "name": t.name, "description": t.description,
             "parameters": t.schema, "strict": False}
            for t in tools
        ],
    }
    result = LLMResponse()
    completed = False
    async for event in sse(URL, {"Authorization": f"Bearer {key}"}, payload):
        kind = event.get("type")
        if kind == "response.output_text.delta":
            result.text += event["delta"]
            await on_token(event["delta"])
        elif kind == "response.output_item.done":
            item = event["item"]
            result.raw.append(item)
            if item["type"] == "function_call":
                args = json.loads(item.get("arguments") or "{}")
                result.tool_calls.append(ToolCall(item["call_id"], item["name"], args))
        elif kind == "response.completed":
            completed = True
        elif kind in ("response.failed", "response.incomplete", "error"):
            detail = event.get("message") or json.dumps(event.get("response", {}).get("error"))
            raise LLMError(f"OpenAI {kind}: {detail}")
    if not completed:
        raise LLMError("OpenAI stream was interrupted.")
    return result
