"""LLM provider chain: API 1 -> API 2 -> API 3, each with a base model and a fallback model.

Each provider is either Gemini (google-genai) or any OpenAI-compatible chat API (OpenAI, Groq,
OpenRouter, Together, a local server...) called over plain HTTP. Configure in backend/.env:

    LLM1_KIND=gemini    LLM1_API_KEY=...  LLM1_MODEL=gemini-3.5-flash-lite  LLM1_FALLBACK_MODEL=gemini-3.8-flash
    LLM2_KIND=openai    LLM2_API_KEY=...  LLM2_MODEL=gpt-4.1-mini          LLM2_FALLBACK_MODEL=gpt-4o-mini
                        LLM2_BASE_URL=https://api.openai.com/v1
    LLM3_KIND=gemini    LLM3_API_KEY=<second Google key> ...

If no LLM1_* is set, the old GEMINI_API_KEY / GEMINI_MODEL / GEMINI_FALLBACK_MODELS settings are used.
Speed: Gemini "thinking" is switched to its minimum, every call has a timeout, and a whole run has a
deadline after which no new calls start.
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field

import httpx

from app import config


class LLMError(RuntimeError):
    pass


class BudgetExceeded(LLMError):
    pass


def normalize(data, vision: bool = False) -> dict:
    """Models sometimes answer with a bare list or a one-item list. Callers always get a dict."""
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        if len(data) == 1 and isinstance(data[0], dict) and "buildings" in data[0]:
            return data[0]  # the whole answer wrapped in a one-item list
        if vision:
            return {"buildings": [b for b in data if isinstance(b, (dict, list))]}
        if len(data) == 1 and isinstance(data[0], dict):
            return data[0]
        return {"items": data}
    raise ValueError(f"expected a JSON object, got {type(data).__name__}")


def _parse_json(text: str) -> object:
    text = (text or "").strip()
    if text.startswith("```"):  # some OpenAI-compatible models wrap JSON in a fence
        text = text.strip("`")
        text = text[text.find("\n") + 1:] if "\n" in text else text
    return json.loads(text or "{}")


# ---------- providers ----------

@dataclass
class Provider:
    name: str
    kind: str                       # "gemini" | "openai"
    api_key: str
    models: list[str]               # [base, fallback]
    base_url: str = ""
    _client: object = field(default=None, repr=False)

    def call(self, model: str, prompt: str, system: str | None, image: bytes | None, mime: str,
             timeout_s: float) -> tuple[str, int]:
        """Returns (text, tokens_used). Raises on any failure."""
        if self.kind == "gemini":
            return self._gemini(model, prompt, system, image, mime, timeout_s)
        return self._openai(model, prompt, system, image, mime, timeout_s)

    def _gemini(self, model, prompt, system, image, mime, timeout_s):
        from google import genai
        from google.genai import types

        if self._client is None:
            self._client = genai.Client(api_key=self.api_key)
        contents: list = [prompt]
        if image is not None:
            contents.insert(0, types.Part.from_bytes(data=image, mime_type=mime))

        def cfg(thinking):
            return types.GenerateContentConfig(
                system_instruction=system, response_mime_type="application/json", temperature=0.2,
                thinking_config=thinking, http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))

        thinking = _min_thinking(model)
        try:
            resp = self._client.models.generate_content(model=model, contents=contents, config=cfg(thinking))
        except Exception as exc:  # model refuses this thinking setting: retry once with its default
            if thinking is None or "think" not in str(exc).lower():
                raise
            resp = self._client.models.generate_content(model=model, contents=contents, config=cfg(None))
        usage = getattr(resp, "usage_metadata", None)
        return resp.text or "", int(getattr(usage, "total_token_count", 0) or 0)

    def _openai(self, model, prompt, system, image, mime, timeout_s):
        content: list | str = prompt
        if image is not None:
            b64 = base64.b64encode(image).decode()
            content = [{"type": "text", "text": prompt},
                       {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
        url = (self.base_url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        r = httpx.post(url, timeout=timeout_s, headers={"Authorization": f"Bearer {self.api_key}"},
                       json={"model": model, "messages": messages, "temperature": 0.2,
                             "response_format": {"type": "json_object"}})
        if r.status_code >= 400:
            raise RuntimeError(f"{r.status_code} {r.text[:300]}")
        body = r.json()
        return body["choices"][0]["message"]["content"] or "", int((body.get("usage") or {}).get("total_tokens", 0))


def _min_thinking(model: str):
    """Least thinking the model allows: thinking makes flash models several times slower."""
    from google.genai import types
    m = model.lower()
    if m.startswith("gemini-2.5"):
        return types.ThinkingConfig(thinking_budget=128 if "pro" in m else 0)
    if m.startswith("gemini-3") or m.startswith("gemini-omni"):
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)
    return None


def _is_transient(msg: str) -> bool:
    return any(s in msg for s in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL",
                                  "timed out", "Timeout", "timeout", "overloaded"))


def _is_network(msg: str) -> bool:
    """The PC's connection dropped (DNS, TLS, reset): another key won't help, waiting and retrying will."""
    return any(s in msg for s in ("getaddrinfo", "SSL", "EOF", "Connection", "connection", "RemoteProtocol",
                                  "Name or service", "Network is unreachable", "WinError 100"))


def _is_gone(msg: str) -> bool:
    return "404" in msg or "NOT_FOUND" in msg or "model_not_found" in msg or "does not exist" in msg


def _is_auth(msg: str) -> bool:
    return any(s in msg for s in ("401", "403", "PERMISSION_DENIED", "API_KEY_INVALID", "invalid_api_key",
                                  "API key not valid"))


# ---------- the chain ----------

class LLMChain:
    """Tries provider 1 (base model, then fallback), then provider 2, then provider 3."""

    def __init__(self, providers: list[Provider], budget: int):
        self.providers = providers
        self.budget = budget
        self.used = 0
        self.last_model = ""
        self.on_fallback = None  # callback(failed "provider/model", next "provider/model", error)
        self.dead: set[str] = set()   # "provider/model" that returned 404, or "provider" whose key failed
        self.retries, self.backoff = 1, 1.5
        self.net_retries, self.net_backoff = 3, 2.0  # network drops: wait 2s, 4s, 6s before giving up
        self.sleep = time.sleep
        self.deadline = time.time() + 10_000  # set per run by the agents' Ctx
        self.cancelled = lambda: False       # set per run: True stops all further calls

    def _route(self) -> list[tuple[Provider, str]]:
        return [(p, m) for p in self.providers if p.name not in self.dead
                for m in dict.fromkeys(p.models) if m and f"{p.name}/{m}" not in self.dead]

    def json(self, prompt: str, *, system: str | None = None, image: bytes | None = None,
             mime: str = "image/png", vision: bool = False) -> dict:
        if self.used >= self.budget:
            raise BudgetExceeded(f"run token budget used up ({self.used}/{self.budget})")
        per_call = config.LLM_VISION_TIMEOUT if vision else config.LLM_TIMEOUT
        route = self._route()
        errors: list[str] = []
        net_fails = 0
        for i, (prov, model) in enumerate(route):
            if prov.name in self.dead:
                continue
            attempt = 0
            while True:
                if self.cancelled():
                    raise LLMError("cancelled")
                left = self.deadline - time.time()
                if left < 5:
                    errors.append("run time limit reached")
                    raise LLMError("all models failed: " + " | ".join(errors))
                try:
                    text, tokens = prov.call(model, prompt, system, image, mime, min(per_call, left))
                    self.used += tokens
                    result = normalize(_parse_json(text), vision)
                except Exception as exc:  # unknown model, bad key, quota, overload, bad JSON
                    msg = str(exc)
                    if _is_network(msg) and net_fails < self.net_retries:
                        net_fails += 1  # same connection for every key: wait it out on this model
                        if self.on_fallback:
                            self.on_fallback(f"{prov.name}/{model}", f"{prov.name}/{model} (retry {net_fails})",
                                             "network error: " + msg)
                        self.sleep(self.net_backoff * net_fails)
                        continue
                    if _is_auth(msg):
                        self.dead.add(prov.name)           # whole provider unusable this run
                    elif _is_gone(msg):
                        self.dead.add(f"{prov.name}/{model}")
                    elif _is_transient(msg) and attempt < self.retries:
                        attempt += 1
                        self.sleep(self.backoff * attempt)
                        continue
                    errors.append(f"{prov.name}/{model}: {msg[:200]}")
                    nxt = next(((p, m) for p, m in route[i + 1:] if p.name not in self.dead), None)
                    if nxt and self.on_fallback:
                        self.on_fallback(f"{prov.name}/{model}", f"{nxt[0].name}/{nxt[1]}", msg)
                    break
                self.last_model = f"{prov.name}/{model}"
                return result
        raise LLMError("all models failed: " + " | ".join(errors or ["no provider configured"]))


# kept for older imports/tests
GeminiLLM = LLMChain


def providers_from_config() -> list[Provider]:
    out = []
    for n in (1, 2, 3):
        key = config.env(f"LLM{n}_API_KEY")
        if not key:
            continue
        kind = (config.env(f"LLM{n}_KIND") or "gemini").lower()
        models = [config.env(f"LLM{n}_MODEL"), config.env(f"LLM{n}_FALLBACK_MODEL")]
        out.append(Provider(name=f"api{n}", kind=kind, api_key=key, models=[m for m in models if m],
                            base_url=config.env(f"LLM{n}_BASE_URL")))
    if not out and config.GEMINI_API_KEY:  # legacy single-key settings
        out.append(Provider(name="api1", kind="gemini", api_key=config.GEMINI_API_KEY,
                            models=[config.GEMINI_MODEL, *config.GEMINI_FALLBACK_MODELS[:1]]))
    return [p for p in out if p.models]


def llm_configured() -> bool:
    return config.USE_LLM and bool(providers_from_config())


def get_llm():
    """The provider chain if any provider is configured and USE_LLM is on, else None (deterministic mode)."""
    if not config.USE_LLM:
        return None
    provs = providers_from_config()
    return LLMChain(provs, config.RUN_TOKEN_BUDGET) if provs else None
