"""Gemini wrapper (google-genai). One LLM object per run, with a per-run token budget."""
from __future__ import annotations

import json

from app import config


class LLMError(RuntimeError):
    pass


class BudgetExceeded(LLMError):
    pass


class GeminiLLM:
    def __init__(self, api_key: str, model: str, vision_model: str, budget: int):
        from google import genai  # lazy: tests and key-less runs don't import the SDK

        self._client = genai.Client(api_key=api_key)
        self.model, self.vision_model, self.budget = model, vision_model, budget
        self.used = 0

    def json(self, prompt: str, *, system: str | None = None, image: bytes | None = None,
             mime: str = "image/png", vision: bool = False) -> dict:
        if self.used >= self.budget:
            raise BudgetExceeded(f"run token budget used up ({self.used}/{self.budget})")
        from google.genai import types

        contents: list = [prompt]
        if image is not None:
            contents.insert(0, types.Part.from_bytes(data=image, mime_type=mime))
        try:
            resp = self._client.models.generate_content(
                model=self.vision_model if vision else self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
        except Exception as exc:  # network, auth, quota
            raise LLMError(f"Gemini call failed: {exc}") from exc
        usage = getattr(resp, "usage_metadata", None)
        self.used += int(getattr(usage, "total_token_count", 0) or 0)
        try:
            return json.loads(resp.text or "{}")
        except json.JSONDecodeError as exc:
            raise LLMError(f"Gemini returned invalid JSON: {exc}") from exc


def get_llm():
    """GeminiLLM if a key is configured and USE_LLM is on, else None (deterministic mode)."""
    if not (config.USE_LLM and config.GEMINI_API_KEY):
        return None
    return GeminiLLM(config.GEMINI_API_KEY, config.GEMINI_MODEL, config.GEMINI_VISION_MODEL,
                     config.RUN_TOKEN_BUDGET)
