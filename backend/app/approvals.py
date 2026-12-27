"""The Sentinel queue: WRITE actions wait here for a human decision."""
import asyncio
import time
import uuid

from .config import settings
from .events import bus


class Sentinel:
    def __init__(self) -> None:
        self._pending: dict[str, tuple[dict, asyncio.Future]] = {}

    def pending(self) -> list[dict]:
        return [item for item, _ in self._pending.values()]

    def resolve(self, approval_id: str, approve: bool) -> bool:
        entry = self._pending.get(approval_id)
        if not entry or entry[1].done() or time.time() >= entry[0]["expires_at"]:
            return False
        entry[1].set_result("approved" if approve else "denied")
        return True

    async def request(self, tool: str, args: dict, run_id: str, source: str, reason: str) -> str:
        """Returns 'approved', 'denied' or 'timeout'. Anything but 'approved' blocks the call."""
        approval_id = uuid.uuid4().hex
        now = time.time()
        item = {
            "approval_id": approval_id,
            "tool": tool,
            "args": args,
            "run_id": run_id,
            "source": source,
            "reason": reason,
            "created_at": now,
            "expires_at": now + settings.approval_timeout,
        }
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[approval_id] = (item, future)
        decision = "denied"
        try:
            await bus.emit("approval_request", approval=item)
            try:
                decision = await asyncio.wait_for(future, timeout=settings.approval_timeout)
            except asyncio.TimeoutError:
                decision = "timeout"
            return decision
        finally:
            self._pending.pop(approval_id, None)
            await bus.emit("approval_resolved", approval_id=approval_id, decision=decision)


sentinel = Sentinel()
