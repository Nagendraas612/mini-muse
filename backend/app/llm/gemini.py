import uuid

from .base import LLMError, LLMResponse, OnToken, ToolCall, portable, sse

BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def to_contents(history: list[dict]) -> list[dict]:
    contents = []
    native_ids: set[str] = set()
    for m in portable(history, "gemini"):
        if m["role"] == "user":
            contents.append({"role": "user", "parts": [{"text": m["text"]}]})
        elif m["role"] == "assistant":
            parts = m["raw"] or [{"text": m["text"] or "(no reply)"}]
            native_ids.update(p["functionCall"]["id"] for p in parts if p.get("functionCall", {}).get("id"))
            contents.append({"role": "model", "parts": parts})
        else:
            parts = []
            for r in m["results"]:
                key = "result" if r["ok"] else "error"
                response = {"name": r["name"], "response": {key: r["content"]}}
                if r["id"] in native_ids:
                    response["id"] = r["id"]
                parts.append({"functionResponse": response})
            contents.append({"role": "user", "parts": parts})
    return contents


def declaration(tool) -> dict:
    entry = {"name": tool.name, "description": tool.description}
    if tool.properties:
        entry["parameters"] = tool.schema
    return entry


async def generate(key: str, model: str, system: str, history: list, tools: list, on_token: OnToken) -> LLMResponse:
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": to_contents(history),
        "tools": [{"functionDeclarations": [declaration(t) for t in tools]}],
    }
    url = f"{BASE}/{model}:streamGenerateContent?alt=sse"
    result = LLMResponse()
    finish = None
    async for event in sse(url, {"x-goog-api-key": key}, payload):
        if "error" in event:
            raise LLMError(f"Gemini stream error: {event['error'].get('message')}")
        candidates = event.get("candidates") or []
        if not candidates:
            if event.get("promptFeedback", {}).get("blockReason"):
                raise LLMError("Gemini blocked the prompt.")
            continue
        finish = candidates[0].get("finishReason") or finish
        for part in candidates[0].get("content", {}).get("parts", []):
            # Parts are kept verbatim so that thoughtSignature survives the round trip.
            result.raw.append(part)
            if "functionCall" in part:
                call = part["functionCall"]
                call_id = call.get("id") or uuid.uuid4().hex
                result.tool_calls.append(ToolCall(call_id, call["name"], call.get("args") or {}))
            elif part.get("text") and not part.get("thought"):
                result.text += part["text"]
                await on_token(part["text"])
    if finish != "STOP":
        raise LLMError(f"Gemini stopped early ({finish or 'stream interrupted'}).")
    return result
