"""REST and WebSocket API. Every route except /api/health needs the UI token."""
import asyncio
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import brain, heartbeat
from .approvals import sentinel
from .chat import chat
from .config import settings
from .events import bus

# The sandbox shares a private network with this backend. It does not know the
# UI token, but it can still try to connect, so auth failures and total API
# traffic are rate-limited by direct peer address.
_AUTH_FAILURES: dict[str, deque[float]] = defaultdict(deque)
_REQUESTS: dict[str, deque[float]] = defaultdict(deque)
_AUTH_FAILURE_LIMIT = 20
_AUTH_FAILURE_WINDOW = 300
_REQUEST_LIMIT = 300
_REQUEST_WINDOW = 60


def _peer(request: Request | WebSocket) -> str:
    return request.client.host if request.client else "unknown"


def _prune(bucket: deque[float], now: float, window: int) -> None:
    while bucket and now - bucket[0] >= window:
        bucket.popleft()


def auth_rate_limited(peer: str, now: float | None = None) -> bool:
    current = time.monotonic() if now is None else now
    bucket = _AUTH_FAILURES[peer]
    _prune(bucket, current, _AUTH_FAILURE_WINDOW)
    return len(bucket) >= _AUTH_FAILURE_LIMIT


def record_auth_failure(peer: str, now: float | None = None) -> None:
    current = time.monotonic() if now is None else now
    bucket = _AUTH_FAILURES[peer]
    _prune(bucket, current, _AUTH_FAILURE_WINDOW)
    bucket.append(current)


def request_rate_limited(peer: str, now: float | None = None) -> bool:
    current = time.monotonic() if now is None else now
    bucket = _REQUESTS[peer]
    _prune(bucket, current, _REQUEST_WINDOW)
    if len(bucket) >= _REQUEST_LIMIT:
        return True
    bucket.append(current)
    return False


def valid_token(token: str) -> bool:
    return bool(settings.ui_token) and secrets.compare_digest(
        token.encode(), settings.ui_token.encode()
    )


def require_token(request: Request, authorization: str = Header(default="")) -> None:
    peer = _peer(request)
    if auth_rate_limited(peer):
        raise HTTPException(429, "Too many failed sign-in attempts. Wait a few minutes.")
    if not valid_token(authorization.removeprefix("Bearer ")):
        record_auth_failure(peer)
        raise HTTPException(401, "Invalid access token")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.validate()
    bus.load()
    chat.load()
    heartbeat.start()
    yield
    heartbeat.stop()
    chat.stop()


app = FastAPI(
    title="Mini-Muse Sentinel",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def protect_api(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path != "/api/health":
        if request_rate_limited(_peer(request)):
            return JSONResponse(
                {"detail": "Too many requests. Wait a minute and try again."},
                status_code=429,
            )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=50_000)


class Decision(BaseModel):
    approve: bool


class BrainIn(BaseModel):
    content: str = Field(max_length=100_000)
    version: str | None = Field(default=None, max_length=64)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@api.get("/status")
def status() -> dict:
    return {
        "provider": settings.llm_provider,
        "model": settings.model,
        "busy": chat.busy,
        "heartbeat_minutes": settings.heartbeat_minutes,
        "browse_allowed_domains": settings.browse_allowed_domains,
        "web_search_requires_approval": True,
    }


@api.post("/chat", status_code=202)
async def send_chat(body: ChatIn) -> dict:
    if chat.busy:
        raise HTTPException(409, "The agent is still working on the last message.")
    return {"run_id": chat.send(body.message)}


@api.post("/chat/stop")
async def stop_chat() -> dict:
    chat.stop()
    return {"ok": True}


@api.delete("/chat")
async def clear_chat() -> dict:
    if chat.busy:
        raise HTTPException(409, "Stop the current run first.")
    await chat.clear()
    return {"ok": True}


@api.get("/approvals")
def approvals() -> list:
    return sentinel.pending()


@api.post("/approvals/{approval_id}")
async def decide(approval_id: str, body: Decision) -> dict:
    if not sentinel.resolve(approval_id, body.approve):
        raise HTTPException(409, "That request was already decided or has expired.")
    return {"ok": True}


@api.post("/heartbeat", status_code=202)
async def run_heartbeat() -> dict:
    heartbeat.trigger()
    return {"ok": True}


@api.get("/brain/{name}")
def get_brain(name: str) -> dict:
    if name not in brain.FILES:
        raise HTTPException(404, "Unknown file")
    content = brain.read(name)
    return {"name": name, "content": content, "version": brain.version(content)}


@api.put("/brain/{name}")
async def put_brain(name: str, body: BrainIn) -> dict:
    if name not in brain.FILES:
        raise HTTPException(404, "Unknown file")
    try:
        return {"version": await brain.save(name, body.content, body.version)}
    except brain.Conflict:
        raise HTTPException(409, "The file changed on disk since you opened it.")
    except ValueError as error:
        raise HTTPException(413, str(error))


@api.get("/screenshots/{name}")
def screenshot(name: str):
    path = settings.data_dir / "screenshots" / name
    if not re.fullmatch(r"[0-9a-f]{32}\.jpg", name) or not path.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="image/jpeg")


app.include_router(api)


@app.websocket("/ws")
async def live(socket: WebSocket) -> None:
    peer = _peer(socket)
    await socket.accept()
    try:
        if auth_rate_limited(peer):
            await socket.close(code=4429)
            return
        # The token arrives as the first message so it never appears in a URL or log.
        hello = await asyncio.wait_for(socket.receive_json(), timeout=10)
        if not isinstance(hello, dict) or not valid_token(str(hello.get("token", ""))):
            record_auth_failure(peer)
            await socket.close(code=4401)
            return
        async with bus.lock:  # no event can slip between the snapshot and the subscription
            await socket.send_json(
                {
                    "type": "snapshot",
                    "events": bus.log,
                    "pending": sentinel.pending(),
                    "busy": chat.busy,
                }
            )
            bus.clients.add(socket)
        while True:
            await socket.receive_text()
    except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, AttributeError, RuntimeError):
        pass
    finally:
        bus.clients.discard(socket)
