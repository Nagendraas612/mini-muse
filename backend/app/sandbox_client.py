"""Calls into the isolated runtime. The sandbox never calls back."""
import httpx

from .config import settings


async def call(path: str, payload: dict, timeout: float = 60) -> dict:
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        response = await client.post(
            f"{settings.sandbox_url}{path}",
            json=payload,
            headers={"X-Sandbox-Token": settings.sandbox_token},
        )
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise RuntimeError(f"Sandbox error: {detail}")
    return response.json()
