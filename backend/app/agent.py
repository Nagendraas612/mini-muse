"""The agent loop: model -> Sentinel -> tool -> model."""
import asyncio
import json

from . import brain, llm, tools
from .approvals import sentinel
from .config import settings
from .events import bus

# One agent run at a time across chat and heartbeat. This prevents two runs from
# racing on the workspace/brain or asking for approvals at the same time.
_run_lock = asyncio.Lock()


async def _run_call(call, run_id: str, source: str) -> dict:
    name = tools.ALIASES.get(call.name, call.name)
    tool = tools.TOOLS.get(name)
    ok, screenshot = False, None
    base = {"run_id": run_id, "call_id": call.id, "name": name, "source": source}
    level, reason = tools.WRITE, ""
    try:
        if tool is None:
            raise ValueError(f"Unknown tool: {call.name}")
        tools.validate(tool, call.args)
        level, reason = tools.classify(tool, call.args)
    except ValueError as error:
        await bus.emit("tool_start", **base, args=call.args, level=level)
        output = str(error)
    else:
        # Freeze the arguments so what you approve is exactly what runs.
        frozen = json.dumps(call.args)
        await bus.emit("tool_start", **base, args=json.loads(frozen), level=level)
        decision = "approved"
        if level == tools.WRITE:
            decision = await sentinel.request(name, json.loads(frozen), run_id, source, reason)
        if decision != "approved":
            why = "timed out waiting for approval" if decision == "timeout" else "was denied by the user"
            output = f"Not executed: this action {why}. Do not retry it."
        else:
            try:
                output, screenshot = await tools.execute(name, json.loads(frozen))
                ok = True
            except Exception as error:  # report every tool failure back to the model
                output = f"{type(error).__name__}: {error}"
    await bus.emit("tool_result", **base, ok=ok, output=output[:4000], screenshot=screenshot)
    return {"id": call.id, "name": call.name, "content": output, "ok": ok}


async def run(history: list, run_id: str, source: str) -> str:
    """Run one chat or heartbeat turn, serialized against every other run."""
    async with _run_lock:
        return await _run_locked(history, run_id, source)


async def _run_locked(history: list, run_id: str, source: str) -> str:
    """Extend `history` in place. Only complete model/tool turns are ever appended."""
    final = ""
    for _ in range(settings.max_steps):
        async def on_token(text: str) -> None:
            await bus.emit("token", run_id=run_id, source=source, text=text)

        response = await llm.generate(brain.system_prompt(), history, list(tools.TOOLS.values()), on_token)
        if response.text:
            final = response.text
            await bus.emit("assistant_message", run_id=run_id, source=source, text=response.text)
        turn = {
            "role": "assistant",
            "text": response.text,
            "tool_calls": [vars(c) for c in response.tool_calls],
            "provider": settings.llm_provider,
            "raw": response.raw,
        }
        if not response.tool_calls:
            history.append(turn)
            return final

        results: list[dict] = []
        try:
            for call in response.tool_calls:
                results.append(await _run_call(call, run_id, source))
        except asyncio.CancelledError:
            # Keep history valid if the user presses Stop in the middle of a turn.
            for call in response.tool_calls[len(results):]:
                results.append({"id": call.id, "name": call.name, "ok": False,
                                "content": "Cancelled by the user."})
            history.extend([turn, {"role": "tool", "results": results}])
            raise
        history.extend([turn, {"role": "tool", "results": results}])

    await bus.emit("notice", source=source, text=f"Stopped after {settings.max_steps} steps.")
    return final
