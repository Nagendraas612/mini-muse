"""One entry point for every provider."""
from ..config import settings
from . import anthropic, gemini, openai
from .base import LLMError, LLMResponse, OnToken

ADAPTERS = {"anthropic": anthropic, "gemini": gemini, "openai": openai}


async def generate(system: str, history: list, tools: list, on_token: OnToken) -> LLMResponse:
    provider = settings.llm_provider
    if provider not in ADAPTERS:
        raise LLMError("LLM_PROVIDER must be gemini, anthropic or openai.")
    key = getattr(settings, f"{provider}_api_key")
    if not key:
        raise LLMError(f"{provider.upper()}_API_KEY is not set in .env.")
    return await ADAPTERS[provider].generate(key, settings.model, system, history, tools, on_token)
