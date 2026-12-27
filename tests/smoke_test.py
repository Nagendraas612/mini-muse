"""Offline end-to-end check of the Sentinel flow with a scripted model and a real sandbox worker.

    pip install -r backend/requirements.txt
    python tests/smoke_test.py
"""
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
shutil.copytree(ROOT / "brain", TMP / "brain")
UI_TOKEN = "t" * 32
SANDBOX_TOKEN = "s" * 32
os.environ.update(
    SENTINEL_UI_TOKEN=UI_TOKEN,
    SANDBOX_TOKEN=SANDBOX_TOKEN,
    SANDBOX_URL="http://127.0.0.1:8765",
    BRAIN_DIR=str(TMP / "brain"),
    DATA_DIR=str(TMP / "data"),
    HEARTBEAT_INTERVAL_MINUTES="30",
    APPROVAL_TIMEOUT_SECONDS="2",
    WORKSPACE=str(TMP / "workspace"),
    EGRESS_PROXY="",
    BROWSE_ALLOWED_DOMAINS="example.com",
)
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "egress")]

from fastapi.testclient import TestClient  # noqa: E402

import proxy  # noqa: E402
from app import brain, heartbeat, llm, tools, web  # noqa: E402
from app.config import settings  # noqa: E402
from app.events import persistable  # noqa: E402
from app.llm.base import LLMResponse, ToolCall  # noqa: E402
from app.main import app, auth_rate_limited, record_auth_failure  # noqa: E402

script: list[LLMResponse] = []


async def fake_generate(system, history, tool_list, on_token):
    reply = script.pop(0)
    if reply.text:
        await on_token(reply.text)
    return reply


llm.generate = fake_generate
AUTH = {"Authorization": f"Bearer {UI_TOKEN}"}


def until(socket, kind):
    while True:
        event = socket.receive_json()
        if event["type"] == kind:
            return event


def write_run(client, socket, path, decision):
    script.extend([
        LLMResponse(tool_calls=[ToolCall("c1", "write_file", {"path": path, "content": "hi"})]),
        LLMResponse(text="Done."),
    ])
    assert client.post("/api/chat", headers=AUTH, json={"message": "write"}).status_code == 202
    approval = until(socket, "approval_request")["approval"]
    assert approval["args"] == {"path": path, "content": "hi"}
    assert not (TMP / "workspace" / path).exists(), "ran before approval"
    if decision is not None:
        url = f"/api/approvals/{approval['approval_id']}"
        assert client.post(url, headers=AUTH, json={"approve": decision}).status_code == 200
    result = until(socket, "tool_result")
    until(socket, "run_end")
    return result


def policy_checks():
    settings.validate()
    assert tools.classify(tools.TOOLS["web_search"], {"query": "hello"})[0] == tools.WRITE
    assert tools.classify(
        tools.TOOLS["browse_read"], {"url": "https://docs.example.com/page"}
    )[0] == tools.READ
    assert tools.classify(
        tools.TOOLS["browse_read"], {"url": "https://example.org/page"}
    )[0] == tools.WRITE
    try:
        tools.validate(tools.TOOLS["web_search"], {"query": "x" * 501})
        raise AssertionError("oversized tool argument allowed")
    except ValueError:
        pass

    saved = persistable({"type": "tool_start", "args": {"content": "x" * 5_000}})
    assert len(saved["args"]["content"]) < 2_100

    for _ in range(20):
        record_auth_failure("203.0.113.10")
    assert auth_rate_limited("203.0.113.10")

    (TMP / "brain" / "TASKS.md").write_text(
        "# Tasks\n"
        "- [ ] (daily1) [daily] Daily check\n"
        "- [ ] (once01) [once] One-time check\n",
        encoding="utf-8",
    )
    assert {task.task_id for task in brain.open_tasks()} == {"daily1", "once01"}
    now = time.time()
    heartbeat._save_state({"daily1": now, "once01": now})
    assert heartbeat.due_tasks(now)[0] == []
    heartbeat._save_state({"daily1": now - 25 * 60 * 60, "once01": now})
    assert [task.task_id for task in heartbeat.due_tasks(now)[0]] == ["daily1"]


async def response_cap_check():
    class FakeResponse:
        async def aiter_bytes(self):
            yield b"x" * 100
            yield b"y" * 100

    text, truncated = await web.read_capped(FakeResponse(), limit=120)
    assert len(text) == 120 and truncated


def main():
    policy_checks()
    asyncio.run(response_cap_check())
    worker = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "worker:app", "--port", "8765", "--log-level", "warning"],
        cwd=ROOT / "sandbox",
    )
    try:
        time.sleep(2)
        with TestClient(app) as client:
            assert client.get("/api/status").status_code == 401
            with client.websocket_connect("/ws") as socket:
                socket.send_json({"token": UI_TOKEN})
                assert socket.receive_json()["type"] == "snapshot"
                assert write_run(client, socket, "yes.txt", True)["ok"]
                assert (TMP / "workspace" / "yes.txt").read_text() == "hi"
                assert not write_run(client, socket, "no.txt", False)["ok"]
                assert not write_run(client, socket, "late.txt", None)["ok"]
                assert not (TMP / "workspace" / "no.txt").exists()
                assert not (TMP / "workspace" / "late.txt").exists()
            file = client.get("/api/brain/MEMORY.md", headers=AUTH).json()
            stale = {"content": "x", "version": "stale"}
            assert client.put("/api/brain/MEMORY.md", headers=AUTH, json=stale).status_code == 409
            fresh = {"content": file["content"], "version": file["version"]}
            assert client.put("/api/brain/MEMORY.md", headers=AUTH, json=fresh).status_code == 200

        async def sandbox_checks():
            out, _ = await tools.execute(
                "run_shell", {"command": "echo $((6*7)); echo token=$SANDBOX_TOKEN"}
            )
            assert "42" in out and SANDBOX_TOKEN not in out and UI_TOKEN not in out
            out, _ = await tools.execute("run_shell", {"command": "sleep 5", "timeout": 1})
            assert "timed out" in out

            daemon = TMP / "workspace" / "daemon.txt"
            command = (
                "setsid bash -c 'sleep 1; echo escaped > daemon.txt' "
                ">/dev/null 2>&1 & sleep 0.3; echo started"
            )
            out, _ = await tools.execute("run_shell", {"command": command, "timeout": 5})
            assert "started" in out
            await asyncio.sleep(1.4)
            assert not daemon.exists(), "setsid daemon survived shell cleanup"

            try:
                await tools.execute("read_file", {"path": "../../etc/passwd"})
                raise AssertionError("path escape allowed")
            except RuntimeError as error:
                assert "escapes" in str(error)
            for host, port in [
                ("127.0.0.1", 80),
                ("10.0.0.1", 443),
                ("169.254.169.254", 80),
                ("8.8.8.8", 22),
            ]:
                try:
                    await proxy.resolve_public(host, port)
                    raise AssertionError(f"proxy allowed {host}:{port}")
                except PermissionError:
                    pass

        asyncio.run(sandbox_checks())
        print("All smoke tests passed.")
    finally:
        worker.terminate()
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    main()
