"""Checks each LLM adapter parses a streamed tool call and replays it. No network needed.

    python tests/adapter_test.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import tools  # noqa: E402
from app.llm import anthropic, gemini, openai  # noqa: E402

STREAMS = {
    anthropic: [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
        {"type": "content_block_start", "index": 1,
         "content_block": {"type": "tool_use", "id": "a1", "name": "read_file", "input": {}}},
        {"type": "content_block_delta", "index": 1,
         "delta": {"type": "input_json_delta", "partial_json": '{"path":"a"}'}},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}},
    ],
    gemini: [
        {"candidates": [{"content": {"parts": [{"text": "Hi"}]}}]},
        {"candidates": [{"content": {"parts": [
            {"functionCall": {"id": "g1", "name": "read_file", "args": {"path": "a"}}, "thoughtSignature": "s"}
        ]}, "finishReason": "STOP"}]},
    ],
    openai: [
        {"type": "response.output_text.delta", "delta": "Hi"},
        {"type": "response.output_item.done", "item": {
            "type": "function_call", "call_id": "o1", "name": "read_file", "arguments": '{"path":"a"}'}},
        {"type": "response.completed", "response": {}},
    ],
}


async def main():
    for module, events in STREAMS.items():
        async def fake_sse(url, headers, payload, events=events):
            for event in events:
                yield event

        module.sse = fake_sse
        seen = []

        async def on_token(text):
            seen.append(text)

        history = [{"role": "user", "text": "x"}]
        name = module.__name__.rsplit(".", 1)[1]
        reply = await module.generate("k", "m", "s", history, list(tools.TOOLS.values()), on_token)
        assert reply.text == "Hi" and seen == ["Hi"]
        assert reply.tool_calls[0].args == {"path": "a"}
        history += [
            {"role": "assistant", "text": reply.text, "provider": name, "raw": reply.raw,
             "tool_calls": [vars(c) for c in reply.tool_calls]},
            {"role": "tool", "results": [{"id": reply.tool_calls[0].id, "name": "read_file",
                                          "content": "ok", "ok": True}]},
        ]
        await module.generate("k", "m", "s", history, list(tools.TOOLS.values()), on_token)
        print(name, "ok")


asyncio.run(main())
