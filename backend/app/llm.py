"""Gemini wrapper (google-genai). One LLM object per run, with a per-run token budget."""
from __future__ import annotations

import json

from app import config


class LLMError(RuntimeError):
    pass


class BudgetExceeded(LLMError):
    pass


def normalize(data, vision: bool = False) -> dict:
    """Gemini sometimes answers with a bare list or a one-item list. Callers always get a dict."""
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        if vision:
            return {"buildings": [b for b in data if isinstance(b, dict)]}
        if len(data) == 1 and isinstance(data[0], dict):
            return data[0]
        return {"items": data}
    raise ValueError(f"expected a JSON object, got {type(data).__name__}")


class GeminiLLM:
    def __init__(self, api_key: str, model: str, vision_model: str, budget: int,
                 fallbacks: list[str] | None = None):
        from google import genai  # lazy: tests and key-less runs don't import the SDK

        self._client = genai.Client(api_key=api_key)
        self.model, self.vision_model, self.budget = model, vision_model, budget
        self.fallbacks = [m for m in (fallbacks or []) if m]
        self.used = 0
        self.last_model = ""
        self.on_fallback = None  # optional callback(failed_model, next_model, error)
        self.dead: set[str] = set()  # models that returned 404 (retired / not available to this key)
        self.retries, self.backoff = 1, 2.0  # retry an overloaded (503/429) model once before moving on
        self.sleep = __import__("time").sleep
        self.deadline = __import__("time").time() + 10_000  # set per run by the agents' Ctx

    def _models(self, vision: bool) -> list[str]:
        first = self.vision_model if vision else self.model
        return list(dict.fromkeys([first, *self.fallbacks]))  # keep order, drop duplicates

    def _call(self, model: str, contents: list, system: str | None):
        from google.genai import types

        return self._client.models.generate_content(
            model=model, contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system, response_mime_type="application/json", temperature=0.2,
                # without a timeout a hung request blocks the whole run (and its lock) forever
                http_options=types.HttpOptions(timeout=self._timeout_ms)))

    def json(self, prompt: str, *, system: str | None = None, image: bytes | None = None,
             mime: str = "image/png", vision: bool = False) -> dict:
        if self.used >= self.budget:
            raise BudgetExceeded(f"run token budget used up ({self.used}/{self.budget})")
        from google.genai import types

        contents: list = [prompt]
        if image is not None:
            contents.insert(0, types.Part.from_bytes(data=image, mime_type=mime))

        per_call = config.LLM_VISION_TIMEOUT if vision else config.LLM_TIMEOUT
        models = [m for m in self._models(vision) if m not in self.dead]
        errors: list[str] = []
        for i, model in enumerate(models):
            for attempt in range(1 + self.retries):
                left = self.deadline - __import__("time").time()
                if left < 5:
                    errors.append("run time limit reached")
                    raise LLMError("all Gemini models failed: " + " | ".join(errors))
                self._timeout_ms = int(min(per_call, left) * 1000)
                try:
                    resp = self._call(model, contents, system)
                    usage = getattr(resp, "usage_metadata", None)
                    self.used += int(getattr(usage, "total_token_count", 0) or 0)
                    result = normalize(json.loads(resp.text or "{}"), vision)
                except Exception as exc:  # unknown model, quota, overload, bad JSON
                    msg = str(exc)
                    if _is_gone(msg):
                        self.dead.add(model)  # don't try it again this run
                    elif _is_transient(msg) and attempt < self.retries:
                        self.sleep(self.backoff * (attempt + 1))
                        continue
                    errors.append(f"{model}: {msg[:300]}")
                    if i + 1 < len(models) and self.on_fallback:
                        self.on_fallback(model, models[i + 1], msg)
                    break
                self.last_model = model
                return result
        raise LLMError("all Gemini models failed: " + " | ".join(errors))


def _is_transient(msg: str) -> bool:
    return any(s in msg for s in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL",
                                  "timed out", "Timeout", "timeout"))


def _is_gone(msg: str) -> bool:
    return "404" in msg or "NOT_FOUND" in msg


def get_llm():
    """GeminiLLM if a key is configured and USE_LLM is on, else None (deterministic mode)."""
    if not (config.USE_LLM and config.GEMINI_API_KEY):
        return None
    return GeminiLLM(config.GEMINI_API_KEY, config.GEMINI_MODEL, config.GEMINI_VISION_MODEL,
                     config.RUN_TOKEN_BUDGET, config.GEMINI_FALLBACK_MODELS)
