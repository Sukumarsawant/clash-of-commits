"""Provider chain: API 1 (base, fallback) -> API 2 (base, fallback) -> API 3 (base, fallback)."""
import time

import pytest

from app import llm as llm_mod
from app.llm import LLMChain, Provider


class FakeProvider(Provider):
    def __init__(self, name, models, behaviour, calls):
        super().__init__(name=name, kind="fake", api_key="k", models=models)
        self.behaviour, self.calls = behaviour, calls

    def call(self, model, prompt, system, image, mime, timeout_s):
        self.calls.append(f"{self.name}/{model}")
        b = self.behaviour.get(model)
        if isinstance(b, list):  # sequence of outcomes
            b = b.pop(0) if b else None
        if b:
            raise RuntimeError(b)
        return '{"ok": true}', 7


def chain(behaviour: dict, calls: list):
    provs = [FakeProvider("api1", ["a1", "a2"], behaviour, calls),
             FakeProvider("api2", ["b1", "b2"], behaviour, calls),
             FakeProvider("api3", ["c1", "c2"], behaviour, calls)]
    c = LLMChain(provs, budget=1000)
    c.sleep = lambda s: None
    return c


def test_base_model_ok_no_fallback():
    calls = []
    c = chain({}, calls)
    assert c.json("hi") == {"ok": True} and calls == ["api1/a1"] and c.used == 7


def test_falls_back_model_then_api_in_order():
    calls, seen = [], []
    c = chain({"a1": "404 NOT_FOUND", "a2": "404 NOT_FOUND", "b1": "400 bad request"}, calls)
    c.on_fallback = lambda a, b, e: seen.append((a, b))
    assert c.json("hi") == {"ok": True}
    assert calls == ["api1/a1", "api1/a2", "api2/b1", "api2/b2"] and c.last_model == "api2/b2"
    assert seen == [("api1/a1", "api1/a2"), ("api1/a2", "api2/b1"), ("api2/b1", "api2/b2")]


def test_bad_key_skips_whole_api_and_is_remembered():
    calls = []
    c = chain({"a1": "401 API key not valid"}, calls)
    c.json("hi")
    assert calls == ["api1/a1", "api2/b1"]  # api1's fallback model not tried: same bad key
    calls.clear()
    c.json("hi")
    assert calls == ["api2/b1"]


def test_overloaded_retried_once_then_next():
    calls = []
    c = chain({"a1": ["503 UNAVAILABLE", None]}, calls)
    c.json("hi")
    assert calls == ["api1/a1", "api1/a1"]
    calls.clear()
    c2 = chain({"a1": "503 UNAVAILABLE"}, calls)
    c2.json("hi")
    assert calls == ["api1/a1", "api1/a1", "api1/a2"]


def test_network_drop_waits_and_retries_same_model():
    calls, slept = [], []
    c = chain({"a1": ["[Errno 11001] getaddrinfo failed", "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF", None]}, calls)
    c.sleep = slept.append
    assert c.json("hi") == {"ok": True}
    assert calls == ["api1/a1"] * 3 and slept == [2.0, 4.0]


def test_all_fail_raises():
    calls = []
    c = chain({m: "404 NOT_FOUND" for m in ("a1", "a2", "b1", "b2", "c1", "c2")}, calls)
    with pytest.raises(llm_mod.LLMError, match="all models failed"):
        c.json("hi")
    assert len(calls) == 6


def test_deadline_stops_trying():
    calls = []
    c = chain({}, calls)
    c.deadline = time.time() + 1
    with pytest.raises(llm_mod.LLMError, match="time limit"):
        c.json("hi")
    assert calls == []


def test_budget_exhausted():
    calls = []
    c = chain({}, calls)
    c.used = 1000
    with pytest.raises(llm_mod.BudgetExceeded):
        c.json("hi")


def test_ctx_skips_optional_llm_near_deadline():
    from app.agents.base import Ctx
    calls, events = [], []
    ctx = Ctx(emit=events.append, llm=chain({}, calls), deadline=time.time() + 5)
    assert ctx.ask("Critic", "x", "sys") is None and calls == []
    assert "Time limit" in events[0].content


def test_providers_from_env(monkeypatch):
    from app import config
    monkeypatch.setenv("LLM1_API_KEY", "g1")
    monkeypatch.setenv("LLM1_MODEL", "gemini-x")
    monkeypatch.setenv("LLM1_FALLBACK_MODEL", "gemini-y")
    monkeypatch.setenv("LLM2_API_KEY", "o2")
    monkeypatch.setenv("LLM2_KIND", "openai")
    monkeypatch.setenv("LLM2_MODEL", "gpt-x")
    monkeypatch.setenv("LLM2_BASE_URL", "https://example.test/v1")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "legacy")
    ps = llm_mod.providers_from_config()
    assert [(p.name, p.kind, p.models) for p in ps] == [("api1", "gemini", ["gemini-x", "gemini-y"]),
                                                       ("api2", "openai", ["gpt-x"])]


def test_legacy_gemini_settings(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "GEMINI_API_KEY", "legacy")
    ps = llm_mod.providers_from_config()
    assert ps[0].name == "api1" and ps[0].models[0] == config.GEMINI_MODEL and len(ps[0].models) == 2


def test_openai_compatible_call(monkeypatch):
    import httpx
    seen = {}

    def fake_post(url, timeout, headers, json):
        seen.update(url=url, auth=headers["Authorization"], body=json)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}],
                                         "usage": {"total_tokens": 11}})
    monkeypatch.setattr(llm_mod.httpx, "post", fake_post)
    p = Provider(name="api2", kind="openai", api_key="sk", models=["m"], base_url="https://x.test/v1/")
    text, tok = p.call("m", "hello", "sys", b"PNG", "image/png", 10)
    assert text == '{"ok": true}' and tok == 11 and seen["url"] == "https://x.test/v1/chat/completions"
    assert seen["auth"] == "Bearer sk" and seen["body"]["messages"][0]["role"] == "system"
    assert seen["body"]["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_normalize_lists():
    assert llm_mod.normalize([{"issues": []}]) == {"issues": []}
    assert llm_mod.normalize([1, 2]) == {"items": [1, 2]}
    assert llm_mod.normalize([{"type": "X"}, "junk"], vision=True) == {"buildings": [{"type": "X"}]}
    with pytest.raises(ValueError):
        llm_mod.normalize("text")
