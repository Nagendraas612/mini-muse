"""Tool registry, Sentinel classification and execution."""
import base64
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse

from . import brain, sandbox_client, web
from .config import settings

READ, WRITE = "READ", "WRITE"
MAX_OUTPUT = 20_000
MAX_SCREENSHOT_BYTES = 2_000_000


@dataclass(frozen=True)
class Tool:
    name: str
    level: str
    description: str
    properties: dict
    required: tuple = ()

    @property
    def schema(self) -> dict:
        return {
            "type": "object",
            "properties": self.properties,
            "required": list(self.required),
            "additionalProperties": False,
        }


def S(description: str, max_length: int, **extra) -> dict:
    return {"type": "string", "description": description, "maxLength": max_length, **extra}


def I(description: str, minimum: int, maximum: int) -> dict:
    return {"type": "integer", "description": description, "minimum": minimum, "maximum": maximum}


TOOLS = {
    t.name: t
    for t in [
        Tool("read_file", READ, "Read a text file in the workspace.",
             {"path": S("Path relative to /workspace", 1_000)}, ("path",)),
        Tool("list_workspace", READ, "List files in a workspace directory.",
             {"path": S("Directory relative to /workspace; empty for the root", 1_000)}),
        # Browsing is only automatic for allowlisted domains; classify() escalates the rest.
        Tool("browse_read", READ, "Open a web page in headless Chromium; returns its text and a screenshot.",
             {"url": S("Full http(s) URL", 4_000)}, ("url",)),
        Tool("read_memory", READ, "Read the long-term memory file.", {}),
        # A search query leaves the machine, so it always needs approval.
        Tool("web_search", WRITE, "Search the web. The exact query is shown for approval first.",
             {"query": S("Search query", 500)}, ("query",)),
        Tool("run_shell", WRITE, "Run a bash command or Python script in the sandbox.",
             {"command": S("The bash command or Python source", 100_000),
              "language": S("Interpreter", 20, enum=["bash", "python"]),
              "timeout": I("Seconds, 1 to 120", 1, 120)}, ("command",)),
        Tool("write_file", WRITE, "Create or overwrite a workspace file.",
             {"path": S("Path relative to /workspace", 1_000),
              "content": S("Full file content", 1_000_000)},
             ("path", "content")),
        Tool("delete_file", WRITE, "Delete a workspace file or empty directory.",
             {"path": S("Path relative to /workspace", 1_000)}, ("path",)),
        Tool("http_post", WRITE, "Send an HTTP POST request to a public URL.",
             {"url": S("Full http(s) URL", 4_000), "body": S("Request body", 100_000),
              "content_type": S("Content-Type header, default application/json", 200)}, ("url", "body")),
        Tool("update_memory", WRITE, "Append one durable fact about the user to MEMORY.md.",
             {"fact": S("A single concise fact", 1_000)}, ("fact",)),
        Tool("update_tasks", WRITE, "Manage TASKS.md: add, complete or remove a task.",
             {"action": S("Operation", 20, enum=["add", "complete", "remove"]),
              "text": S("Task text, for add", 1_000),
              "task_id": S("Six-character id, for complete or remove", 32),
              "schedule": S(
                  "For add: every_heartbeat, once, daily, every:30m or every:6h",
                  32,
              )}, ("action",)),
    ]
}

# Names a model might reasonably use for the same tool.
ALIASES = {"manage_tasks": "update_tasks"}


def validate(tool: Tool, args: dict) -> None:
    if not isinstance(args, dict):
        raise ValueError("Arguments must be an object")
    missing = [key for key in tool.required if key not in args]
    if missing:
        raise ValueError(f"Missing arguments: {', '.join(missing)}")
    for key, value in args.items():
        spec = tool.properties.get(key)
        if spec is None:
            raise ValueError(f"Unknown argument: {key}")
        expected = int if spec["type"] == "integer" else str
        if not isinstance(value, expected) or isinstance(value, bool):
            raise ValueError(f"Argument '{key}' must be of type {spec['type']}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"Argument '{key}' must be one of {spec['enum']}")
        if isinstance(value, str) and len(value) > spec.get("maxLength", 100_000):
            raise ValueError(f"Argument '{key}' is too long (max {spec['maxLength']} characters)")
        if isinstance(value, int) and not spec.get("minimum", value) <= value <= spec.get("maximum", value):
            raise ValueError(
                f"Argument '{key}' must be between {spec['minimum']} and {spec['maximum']}"
            )


def classify(tool: Tool, args: dict) -> tuple[str, str]:
    """Return the effective level and why. A READ can be escalated, a WRITE never lowered."""
    if tool.name == "web_search":
        return WRITE, "This search query leaves the machine, so the exact query needs approval."
    if tool.level == WRITE:
        return WRITE, "This action changes state or runs code."
    if tool.name == "browse_read":
        parsed = urlparse(args["url"])
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not host or parsed.username:
            return WRITE, "This is not a plain public http(s) URL."
        allowed = any(
            host == domain or host.endswith("." + domain)
            for domain in settings.browse_allowed_domains
        )
        if not allowed:
            return WRITE, (
                f"{host} is not in BROWSE_ALLOWED_DOMAINS, so the exact URL needs approval."
            )
        return READ, f"{host} is in BROWSE_ALLOWED_DOMAINS."
    return READ, "Read only."


def _save_screenshot(encoded: str) -> str:
    if len(encoded) > MAX_SCREENSHOT_BYTES * 4 // 3 + 4:
        raise ValueError("Screenshot returned by the sandbox is too large")
    data = base64.b64decode(encoded, validate=True)
    if len(data) > MAX_SCREENSHOT_BYTES or not data.startswith(b"\xff\xd8"):
        raise ValueError("Sandbox returned an invalid screenshot")
    folder = settings.data_dir / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.jpg"
    (folder / name).write_bytes(data)
    for old in sorted(folder.glob("*.jpg"), key=lambda p: p.stat().st_mtime)[:-100]:
        old.unlink(missing_ok=True)
    return name


async def execute(name: str, args: dict) -> tuple[str, str | None]:
    """Run an already-authorised call. Returns (text for the model, screenshot name)."""
    screenshot = None
    if name == "read_file":
        data = await sandbox_client.call("/files/read", {"path": args["path"]})
        output = data["content"] + ("\n[truncated]" if data["truncated"] else "")
    elif name == "list_workspace":
        data = await sandbox_client.call("/files/list", {"path": args.get("path", "")})
        output = "\n".join(
            f"{e['name']}/" if e["is_dir"] else f"{e['name']} ({e['size']} bytes)"
            for e in data["entries"]
        ) or "(empty)"
        if data.get("truncated"):
            output += "\n[listing truncated]"
    elif name == "write_file":
        data = await sandbox_client.call("/files/write", args)
        output = f"Wrote {data['bytes']} bytes to {args['path']}"
    elif name == "delete_file":
        await sandbox_client.call("/files/delete", args)
        output = f"Deleted {args['path']}"
    elif name == "run_shell":
        timeout = max(1, min(args.get("timeout", 30), 120))
        data = await sandbox_client.call("/exec", {**args, "timeout": timeout}, timeout=timeout + 15)
        status = "timed out" if data["timed_out"] else f"exit code {data['exit_code']}"
        output = f"[{status}]\nstdout:\n{data['stdout']}\nstderr:\n{data['stderr']}"
    elif name == "browse_read":
        data = await sandbox_client.call("/browse", {"url": args["url"]}, timeout=75)
        screenshot = _save_screenshot(data["screenshot"])
        output = f"Title: {data['title']}\nURL: {data['url']}\n\n{data['text']}"
    elif name == "read_memory":
        output = brain.read("MEMORY.md")
    elif name == "web_search":
        output = await web.search(args["query"])
    elif name == "http_post":
        output = await web.post(args["url"], args["body"], args.get("content_type", "application/json"))
    elif name == "update_memory":
        output = await brain.append_memory(args["fact"])
    elif name == "update_tasks":
        output = await brain.update_tasks(
            args["action"],
            args.get("text", ""),
            args.get("task_id", ""),
            args.get("schedule", "every_heartbeat"),
        )
    else:
        raise ValueError(f"Unknown tool: {name}")
    return output[:MAX_OUTPUT], screenshot
