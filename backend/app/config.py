"""All settings come from environment variables. Secrets live only in this service."""
import os
import re
from pathlib import Path

PROVIDERS = ("gemini", "anthropic", "openai")
_HOSTNAME = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$")


def _int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be a whole number, got {raw!r}.") from error
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}, got {value}.")
    return value


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


class Settings:
    def __init__(self) -> None:
        self.llm_provider = _str("LLM_PROVIDER", "gemini").lower()
        self.gemini_api_key = _str("GEMINI_API_KEY")
        self.anthropic_api_key = _str("ANTHROPIC_API_KEY")
        self.openai_api_key = _str("OPENAI_API_KEY")
        self.gemini_model = _str("GEMINI_MODEL", "gemini-3.8-flash")
        self.anthropic_model = _str("ANTHROPIC_MODEL", "claude-sonnet-5-6")
        self.openai_model = _str("OPENAI_MODEL", "gpt-6.2-sol")

        self.ui_token = _str("SENTINEL_UI_TOKEN")
        self.sandbox_token = _str("SANDBOX_TOKEN")
        self.sandbox_url = _str("SANDBOX_URL", "http://sandbox:8001").rstrip("/")
        self.egress_proxy = _str("EGRESS_PROXY")  # empty = direct (local development only)

        self.heartbeat_minutes = _int("HEARTBEAT_INTERVAL_MINUTES", 30, 0, 10_080)
        self.approval_timeout = _int("APPROVAL_TIMEOUT_SECONDS", 300, 1, 3_600)
        self.max_steps = _int("MAX_AGENT_STEPS", 15, 1, 50)
        self.history_turns = _int("HISTORY_TURNS", 20, 1, 100)
        self.browse_allowed_domains = [
            d.strip().lower().removeprefix("*.").rstrip(".")
            for d in _str("BROWSE_ALLOWED_DOMAINS").split(",")
            if d.strip()
        ]

        self.brain_dir = Path(_str("BRAIN_DIR", "/app/brain"))
        self.data_dir = Path(_str("DATA_DIR", "/app/data"))

    @property
    def model(self) -> str:
        return {
            "gemini": self.gemini_model,
            "anthropic": self.anthropic_model,
            "openai": self.openai_model,
        }.get(self.llm_provider, "unknown")

    def validate(self) -> None:
        """Fail fast with the exact .env variable that needs fixing."""
        if self.llm_provider not in PROVIDERS:
            raise ValueError("LLM_PROVIDER must be gemini, anthropic or openai.")
        if not self.model or self.model == "unknown":
            raise ValueError(f"{self.llm_provider.upper()}_MODEL must not be empty.")
        if len(self.ui_token) < 16:
            raise ValueError("SENTINEL_UI_TOKEN must be at least 16 characters.")
        if len(self.sandbox_token) < 16:
            raise ValueError("SANDBOX_TOKEN must be at least 16 characters.")
        if self.ui_token == self.sandbox_token:
            raise ValueError("SENTINEL_UI_TOKEN and SANDBOX_TOKEN must be different.")
        invalid = [d for d in self.browse_allowed_domains if not _HOSTNAME.fullmatch(d)]
        if invalid:
            raise ValueError(
                "BROWSE_ALLOWED_DOMAINS contains invalid domain(s): " + ", ".join(invalid)
            )


settings = Settings()
