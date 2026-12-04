import pytest

from app import llm as llm_mod


class Resp:
    text = '{"ok": true}'
    usage_metadata = type("U", (), {"total_token_count": 7})()


def make(fail: set[str], fallbacks=("b", "c")):
    g = llm_mod.GeminiLLM.__new__(llm_mod.GeminiLLM)  # skip the real SDK client
    g.model, g.vision_model, g.budget, g.fallbacks = "a", "a", 1000, list(fallbacks)
    g.used, g.last_model, g.on_fallback = 0, "", None
    g.dead, g.retries, g.backoff, g.sleep = set(), 1, 0, lambda s: None
    g.deadline = __import__("time").time() + 1000
    calls = []

    def fake(model, contents, system):
        calls.append(model)
        if model in fail:
            raise RuntimeError("404 model not found")
        if model in getattr(g, "busy", {}) and g.busy[model] > 0:
            g.busy[model] -= 1
            raise RuntimeError("503 UNAVAILABLE high demand")
        return Resp()

    g._call = fake
    return g, calls


def test_falls_back_in_order():
    g, calls = make({"a", "b"})
    seen = []
    g.on_fallback = lambda a, b, e: seen.append((a, b))
    assert g.json("hi") == {"ok": True}
    assert calls == ["a", "b", "c"] and g.last_model == "c" and g.used == 7
    assert seen == [("a", "b"), ("b", "c")]


def test_normalize_lists():
    assert llm_mod.normalize([{"issues": []}]) == {"issues": []}
    assert llm_mod.normalize([1, 2]) == {"items": [1, 2]}
    assert llm_mod.normalize([{"type": "X"}, "junk"], vision=True) == {"buildings": [{"type": "X"}]}
    with pytest.raises(ValueError):
        llm_mod.normalize("text")


def test_overloaded_model_retried_once_then_succeeds():
    g, calls = make(set())
    g.busy = {"a": 1}
    assert g.json("hi") == {"ok": True}
    assert calls == ["a", "a"] and g.last_model == "a"


def test_still_overloaded_moves_on_and_dead_models_skipped_next_time():
    g, calls = make({"b"})
    g.busy = {"a": 5}
    g.json("hi")
    assert calls == ["a", "a", "b", "c"] and "b" in g.dead
    calls.clear()
    g.busy = {}
    g.json("hi")
    assert calls == ["a"]
    g.busy = {"a": 5}
    calls.clear()
    g.json("hi")
    assert "b" not in calls


def test_primary_ok_no_fallback_calls():
    g, calls = make(set())
    g.json("hi")
    assert calls == ["a"]


def test_all_fail_raises_with_every_error():
    g, _ = make({"a", "b", "c"})
    with pytest.raises(llm_mod.LLMError, match="all Gemini models failed"):
        g.json("hi")


def test_deadline_stops_trying_models():
    g, calls = make({"a", "b", "c"})
    g.deadline = __import__("time").time() + 1  # < 5s left
    with pytest.raises(llm_mod.LLMError, match="time limit"):
        g.json("hi")
    assert calls == []


def test_ctx_skips_optional_llm_near_deadline():
    import time
    from app.agents.base import Ctx
    g, calls = make(set())
    events = []
    ctx = Ctx(emit=events.append, llm=g, deadline=time.time() + 5)
    assert ctx.ask("Critic", "x", "sys") is None and calls == []
    assert "Time limit" in events[0].content


def test_budget_exhausted_does_not_try_models():
    g, calls = make(set())
    g.used = 1000
    with pytest.raises(llm_mod.BudgetExceeded):
        g.json("hi")
    assert calls == []
