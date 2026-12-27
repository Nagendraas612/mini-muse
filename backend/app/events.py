"""WebSocket fan-out plus a persisted, size-capped activity log."""
import asyncio
import copy
import json
import time
import uuid

from fastapi import WebSocket

from .config import settings

MAX_EVENTS = 500
MAX_PERSISTED_STRING = 2_000
MAX_PERSISTED_TEXT = 10_000
# Streaming fragments and live-only signals are never written to disk.
TRANSIENT = {"token", "approval_request", "approval_resolved", "cleared"}


def _truncate(value, limit: int = MAX_PERSISTED_STRING):
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "\n[truncated in activity log]"
    if isinstance(value, dict):
        return {str(key)[:200]: _truncate(item, limit) for key, item in list(value.items())[:50]}
    if isinstance(value, list):
        return [_truncate(item, limit) for item in value[:50]]
    return value


def persistable(event: dict) -> dict:
    """Return the copy that may be written to disk.

    The live UI still receives the exact approval payload. The persisted activity
    log only needs enough context to replay the feed, so large file contents,
    commands, request bodies and outputs are truncated before they reach disk.
    """
    saved = copy.deepcopy(event)
    if "args" in saved:
        saved["args"] = _truncate(saved["args"])
    if "output" in saved:
        saved["output"] = _truncate(saved["output"], 4_000)
    if "text" in saved:
        saved["text"] = _truncate(saved["text"], MAX_PERSISTED_TEXT)
    return saved


class EventBus:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.log: list[dict] = []
        self.lock = asyncio.Lock()

    @property
    def path(self):
        return settings.data_dir / "activity.jsonl"

    def load(self) -> None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            return
        events = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(persistable(json.loads(line)))
            except (json.JSONDecodeError, TypeError, AttributeError):
                continue
        self.log = events[-MAX_EVENTS:]
        self._rewrite()

    def _rewrite(self) -> None:
        text = "".join(json.dumps(e) + "\n" for e in self.log)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.path)

    async def emit(self, type_: str, **data) -> None:
        event = {"type": type_, "id": uuid.uuid4().hex, "ts": time.time(), **data}
        async with self.lock:
            if type_ not in TRANSIENT:
                self.log.append(persistable(event))
                if len(self.log) > MAX_EVENTS * 2:
                    self.log = self.log[-MAX_EVENTS:]
                    self._rewrite()
                else:
                    with self.path.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(self.log[-1]) + "\n")
            for client in list(self.clients):
                try:
                    await asyncio.wait_for(client.send_json(event), timeout=5)
                except Exception:
                    self.clients.discard(client)

    async def clear(self) -> None:
        async with self.lock:
            self.log = []
            self._rewrite()
        await self.emit("cleared")


bus = EventBus()
