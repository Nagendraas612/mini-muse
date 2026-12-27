"""Runtime worker. Holds no API keys and only answers requests carrying the sandbox token."""
import asyncio
import base64
import ctypes
import itertools
import os
import secrets
import signal
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

WORKSPACE = Path(os.getenv("WORKSPACE", "/workspace")).resolve()
TOKEN = os.getenv("SANDBOX_TOKEN", "")
PROXY = os.getenv("EGRESS_PROXY", "")
MAX_READ = 200_000
MAX_STREAM = 20_000
MAX_LIST_SCAN = 5_000
MAX_LIST_ENTRIES = 500

# Stop child processes from reading this process's environment through /proc.
# PR_SET_CHILD_SUBREAPER makes orphaned descendants (including setsid daemons)
# reparent to this worker, so execute() can find and terminate every process a
# command leaves behind instead of only killing its original process group.
try:
    _libc = ctypes.CDLL(None)
    _libc.prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE = 0
    _libc.prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER = 1
except (OSError, AttributeError):
    pass

state: dict = {}
# Shell and browser work are serialized. That prevents a shell cleanup sweep
# from mistaking newly spawned Chromium processes for command leftovers, and
# prevents concurrent browser launches from racing each other.
operation_lock = asyncio.Lock()


def auth(x_sandbox_token: str = Header(default="")) -> None:
    if not TOKEN or not secrets.compare_digest(x_sandbox_token.encode(), TOKEN.encode()):
        raise HTTPException(401, "Unauthorized")


@asynccontextmanager
async def lifespan(_: FastAPI):
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    yield
    if "browser" in state:
        await state["browser"].close()
        await state["playwright"].stop()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class PathIn(BaseModel):
    path: str = Field(default="", max_length=1_000)


class WriteIn(PathIn):
    content: str = Field(max_length=1_000_000)


class ExecIn(BaseModel):
    command: str = Field(max_length=100_000)
    language: str = Field(default="bash", max_length=20)
    timeout: int = Field(default=30, ge=1, le=120)


class BrowseIn(BaseModel):
    url: str = Field(max_length=4_000)


def resolve(relative: str) -> Path:
    cleaned = relative.removeprefix("/workspace").lstrip("/")
    target = (WORKSPACE / cleaned).resolve()
    if not target.is_relative_to(WORKSPACE):
        raise HTTPException(400, "Path escapes /workspace")
    return target


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/files/list", dependencies=[Depends(auth)])
def list_files(body: PathIn) -> dict:
    folder = resolve(body.path)
    if not folder.is_dir():
        raise HTTPException(404, "Not a directory")
    try:
        scanned = list(itertools.islice(folder.iterdir(), MAX_LIST_SCAN + 1))
    except OSError as error:
        raise HTTPException(400, str(error))
    truncated = len(scanned) > MAX_LIST_SCAN
    entries = []
    for item in sorted(scanned[:MAX_LIST_SCAN], key=lambda path: path.name.lower())[:MAX_LIST_ENTRIES]:
        try:
            is_dir = item.is_dir() and not item.is_symlink()
            size = item.lstat().st_size
        except OSError:
            continue
        entries.append({"name": item.name, "is_dir": is_dir, "size": size})
    return {"entries": entries, "truncated": truncated or len(scanned) > MAX_LIST_ENTRIES}


@app.post("/files/read", dependencies=[Depends(auth)])
def read_file(body: PathIn) -> dict:
    target = resolve(body.path)
    if not target.is_file():
        raise HTTPException(404, "File not found")
    with target.open("rb") as handle:
        data = handle.read(MAX_READ + 1)
    return {"content": data[:MAX_READ].decode(errors="replace"), "truncated": len(data) > MAX_READ}


@app.post("/files/write", dependencies=[Depends(auth)])
def write_file(body: WriteIn) -> dict:
    target = resolve(body.path)
    if target == WORKSPACE or target.is_dir():
        raise HTTPException(400, "Path is a directory")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        data = body.content.encode()
        target.write_bytes(data)
    except OSError as error:
        raise HTTPException(400, str(error))
    return {"bytes": len(data)}


@app.post("/files/delete", dependencies=[Depends(auth)])
def delete_file(body: PathIn) -> dict:
    target = resolve(body.path)
    if target == WORKSPACE or not target.exists():
        raise HTTPException(404, "Nothing to delete at that path")
    try:
        target.rmdir() if target.is_dir() else target.unlink()
    except OSError as error:
        raise HTTPException(400, str(error))
    return {"ok": True}


async def _collect(stream: asyncio.StreamReader, sink: bytearray) -> None:
    while chunk := await stream.read(4096):
        sink.extend(chunk[: max(0, MAX_STREAM - len(sink))])


def _process_ids() -> set[int]:
    pids: set[int] = set()
    try:
        names = os.listdir("/proc")
    except OSError:
        return pids
    for name in names:
        if name.isdigit():
            pids.add(int(name))
    return pids


def _reap_children() -> None:
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except (ChildProcessError, OSError):
            return
        if pid <= 0:
            return


async def _kill_new_processes(before: set[int]) -> None:
    """Kill every process created during an exec, including setsid daemons.

    The worker is a child subreaper, so orphaned descendants reparent here.
    Repeated sweeps handle a process that forks while cleanup is running.
    Existing worker/browser processes are in `before` and are left alone.
    """
    own_pid = os.getpid()
    for _ in range(40):
        leftovers = _process_ids() - before - {own_pid}
        if not leftovers:
            _reap_children()
            return
        for pid in sorted(leftovers, reverse=True):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        await asyncio.sleep(0.05)
        _reap_children()


@app.post("/exec", dependencies=[Depends(auth)])
async def execute(body: ExecIn) -> dict:
    if body.language not in ("bash", "python"):
        raise HTTPException(400, "language must be bash or python")
    async with operation_lock:
        before = _process_ids()
        argv = (
            ["bash", "-c", body.command]
            if body.language == "bash"
            else ["python3", "-c", body.command]
        )
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": "/tmp",
            "LANG": "C.UTF-8",
            "PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright",
        }
        if PROXY:
            env.update(
                {key: PROXY for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
            )
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=WORKSPACE,
            env=env,
            start_new_session=True,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = bytearray(), bytearray()
        readers = [
            asyncio.create_task(_collect(process.stdout, out)),
            asyncio.create_task(_collect(process.stderr, err)),
        ]
        timed_out = False
        try:
            await asyncio.wait_for(process.wait(), timeout=body.timeout)
        except asyncio.TimeoutError:
            timed_out = True
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            await process.wait()
            await _kill_new_processes(before)
            _, unfinished = await asyncio.wait(readers, timeout=2)
            for task in unfinished:
                task.cancel()
            if unfinished:
                await asyncio.gather(*unfinished, return_exceptions=True)
        return {
            "exit_code": process.returncode,
            "timed_out": timed_out,
            "stdout": out.decode(errors="replace"),
            "stderr": err.decode(errors="replace"),
        }


async def browser():
    if "browser" not in state or not state["browser"].is_connected():
        from playwright.async_api import async_playwright

        if "playwright" not in state:
            state["playwright"] = await async_playwright().start()
        options = {"headless": True, "args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        if PROXY:
            # "<-loopback>" sends even localhost through the proxy, which refuses it.
            options["proxy"] = {"server": PROXY, "bypass": "<-loopback>"}
        state["browser"] = await state["playwright"].chromium.launch(**options)
    return state["browser"]


@app.post("/browse", dependencies=[Depends(auth)])
async def browse(body: BrowseIn) -> dict:
    parsed = urlparse(body.url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username:
        raise HTTPException(400, "Only plain http and https URLs are allowed")
    async with operation_lock:
        context = await (await browser()).new_context(
            viewport={"width": 1280, "height": 800},
            accept_downloads=False,
            service_workers="block",
        )
        try:
            page = await context.new_page()
            response = await page.goto(body.url, wait_until="domcontentloaded", timeout=30_000)
            try:
                await page.wait_for_load_state("networkidle", timeout=5_000)
            except Exception:
                pass  # busy pages never go idle; use what has rendered
            text = await page.evaluate("() => document.body ? document.body.innerText : ''")
            image = await page.screenshot(type="jpeg", quality=65)
            title = await page.title()
            status = response.status if response else 0
            return {
                "url": page.url,
                "title": title,
                "text": f"[HTTP {status}]\n{text[:15_000]}",
                "screenshot": base64.b64encode(image).decode(),
            }
        except Exception as error:
            raise HTTPException(502, f"Browsing failed: {str(error).splitlines()[0]}")
        finally:
            await context.close()
