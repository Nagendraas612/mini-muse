"""The single interactive conversation."""
import asyncio
import json
import uuid

from . import agent
from .config import settings
from .events import bus


class Chat:
    def __init__(self) -> None:
        self.history: list[dict] = []
        self.task: asyncio.Task | None = None

    @property
    def path(self):
        return settings.data_dir / "history.json"

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def load(self) -> None:
        try:
            self.history = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.history = []

    def _save(self) -> None:
        starts = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        if len(starts) > settings.history_turns:
            self.history = self.history[starts[-settings.history_turns]:]
        self.path.write_text(json.dumps(self.history), encoding="utf-8")

    def send(self, message: str) -> str:
        run_id = uuid.uuid4().hex
        self.task = asyncio.create_task(self._run(message, run_id))
        return run_id

    async def _run(self, message: str, run_id: str) -> None:
        error = None
        self.history.append({"role": "user", "text": message})
        try:
            await bus.emit("user_message", run_id=run_id, source="chat", text=message)
            await agent.run(self.history, run_id, "chat")
        except asyncio.CancelledError:
            error = "Stopped."
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        finally:
            self._save()
            await bus.emit("run_end", run_id=run_id, source="chat", error=error)

    def stop(self) -> None:
        if self.busy:
            self.task.cancel()

    async def clear(self) -> None:
        self.history = []
        self._save()
        await bus.clear()


chat = Chat()
