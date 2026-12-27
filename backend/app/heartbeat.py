"""Scheduled wake-ups that work through due TASKS.md items under Sentinel rules."""
import asyncio
import json
import time
import uuid
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from . import agent, brain
from .config import settings
from .events import bus

scheduler = AsyncIOScheduler(timezone=timezone.utc)
_lock = asyncio.Lock()
_background: set[asyncio.Task] = set()


def _state_path():
    return settings.data_dir / "heartbeat_state.json"


def _load_state() -> dict[str, float]:
    try:
        raw = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        str(key): float(value)
        for key, value in raw.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def _save_state(state: dict[str, float]) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    path = _state_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def due_tasks(now: float | None = None) -> tuple[list[brain.Task], dict[str, float]]:
    """Return open tasks whose schedule is due, plus the persisted last-run state."""
    current = time.time() if now is None else now
    state = _load_state()
    due: list[brain.Task] = []
    for task in brain.open_tasks():
        last = state.get(task.task_id)
        if last is None:
            due.append(task)
        elif task.interval_minutes is not None and current - last >= task.interval_minutes * 60:
            due.append(task)
    return due, state


async def beat() -> None:
    if _lock.locked():
        await bus.emit("heartbeat", text="Heartbeat skipped: another heartbeat is already running.")
        return
    async with _lock:
        tasks, state = due_tasks()
        if not brain.has_open_tasks():
            await bus.emit("heartbeat", text="Heartbeat: no open tasks.")
            return
        if not tasks:
            await bus.emit("heartbeat", text="Heartbeat: open tasks exist, but none are due yet.")
            return

        run_id = uuid.uuid4().hex
        await bus.emit(
            "heartbeat",
            text=f"Heartbeat: checking {len(tasks)} due task(s): "
            + ", ".join(task.task_id for task in tasks),
        )
        now = datetime.now(timezone.utc).isoformat(timespec="minutes")
        due_lines = "\n".join(
            f"- ({task.task_id}) [{task.schedule}] {task.text}" for task in tasks
        )
        prompt = (
            f"Scheduled heartbeat at {now}. Work only on these due tasks:\n{due_lines}\n"
            "Do not work on any other open task in TASKS.md during this heartbeat. "
            "Nobody may be watching, so prefer local read tools. Web searches, non-allowlisted "
            "pages and every write still need approval. Finish with a short report of what you "
            "checked, what changed, and what is still waiting."
        )
        error = None
        try:
            await agent.run([{"role": "user", "text": prompt}], run_id, "heartbeat")
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        finally:
            # Record the attempt even on error so a broken task cannot burn model
            # calls every heartbeat. Its next run follows its own schedule.
            checked_at = time.time()
            for task in tasks:
                state[task.task_id] = checked_at
            # Drop state for tasks that no longer exist.
            open_ids = {task.task_id for task in brain.open_tasks()}
            _save_state({key: value for key, value in state.items() if key in open_ids})
        await bus.emit("run_end", run_id=run_id, source="heartbeat", error=error)


def trigger() -> None:
    task = asyncio.create_task(beat())
    _background.add(task)
    task.add_done_callback(_background.discard)


def start() -> None:
    if settings.heartbeat_minutes > 0 and not scheduler.running:
        scheduler.add_job(
            beat,
            "interval",
            minutes=settings.heartbeat_minutes,
            max_instances=1,
            coalesce=True,
            id="mini-muse-heartbeat",
            replace_existing=True,
        )
        scheduler.start()


def stop() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
