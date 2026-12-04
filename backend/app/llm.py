"""Gemini JSON-call wrapper (google-genai). Gemini only; no other provider for now.

Not used by the stub agents yet. Real agents call `call_json(prompt)`.
"""
from __future__ import annotations

import json

from app import config


class LLMUnavailable(RuntimeError):
    pass


_used_tokens = 0


def tokens_used() -> int:
    return _used_tokens


def call_json(prompt: str, *, system: str | None = None) -> dict:
    """Return parsed JSON from Gemini. Enforces TOKEN_BUDGET across the process."""
    global _used_tokens
    if not config.GEMINI_API_KEY:
        raise LLMUnavailable("GEMINI_API_KEY is not set")
    if _used_tokens >= config.TOKEN_BUDGET:
        raise LLMUnavailable(f"token budget exhausted ({_used_tokens}/{config.TOKEN_BUDGET})")
    from google import genai  # lazy: tests and stubs don't need the SDK/network
    from google.genai import types

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    resp = client.models.generate_content(
        model=config.GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
        ),
    )
    usage = getattr(resp, "usage_metadata", None)
    _used_tokens += int(getattr(usage, "total_token_count", 0) or 0)
    return json.loads(resp.text)


def call_vision_json(
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    *,
    system: str | None = None,
) -> dict:
    """Send an image + prompt to Gemini Vision and return parsed JSON."""
    global _used_tokens
    if not config.GEMINI_API_KEY:
        raise LLMUnavailable("GEMINI_API_KEY is not set")
    if _used_tokens >= config.TOKEN_BUDGET:
        raise LLMUnavailable(f"token budget exhausted ({_used_tokens}/{config.TOKEN_BUDGET})")
    from google import genai  # lazy: tests and stubs don't need the SDK/network
    from google.genai import types

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    resp = client.models.generate_content(
        model=config.GEMINI_MODEL,
        contents=[prompt, image_part],
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
        ),
    )
    usage = getattr(resp, "usage_metadata", None)
    _used_tokens += int(getattr(usage, "total_token_count", 0) or 0)
    return json.loads(resp.text)
