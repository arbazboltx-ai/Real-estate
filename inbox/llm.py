"""Tiny OpenAI-compatible chat client. Works with OpenAI, Azure, OpenRouter,
and local servers like Ollama — anything exposing /chat/completions.

Configure with AI_BASE_URL, AI_API_KEY, AI_MODEL in the environment.
Returns None on any failure so callers can fall back to deterministic logic.
"""
import json

from django.conf import settings


def configured():
    return bool(getattr(settings, "AI_API_KEY", "") and getattr(settings, "AI_MODEL", ""))


def chat_json(system, user, timeout=25):
    """Ask the model for a JSON object answer. Returns dict or None."""
    if not configured():
        return None
    try:
        import httpx
        resp = httpx.post(
            f"{settings.AI_BASE_URL.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.AI_API_KEY}"},
            json={
                "model": settings.AI_MODEL,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception:  # noqa: BLE001 - network, auth, malformed JSON
        return None
