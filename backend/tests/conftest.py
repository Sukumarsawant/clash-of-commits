import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config  # noqa: E402
from app.schemas import BaseLayout  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """No keys, no network, a fresh DB and cache per test."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "COC_API_KEY", "")
    monkeypatch.setattr(config, "COC_DEV_EMAIL", "")   # never log in to the real developer portal in tests
    monkeypatch.setattr(config, "COC_DEV_PASSWORD", "")
    from app import coc_keys
    coc_keys._cache.clear()
    monkeypatch.setattr(config, "STEP_DELAY", 0)
    for n in (1, 2, 3):  # ignore the real provider settings in backend/.env
        for k in ("API_KEY", "KIND", "MODEL", "FALLBACK_MODEL", "BASE_URL"):
            monkeypatch.delenv(f"LLM{n}_{k}", raising=False)


def load_json(rel: str) -> dict:
    return json.loads((config.ROOT / rel).read_text(encoding="utf-8"))


def layout(name: str) -> BaseLayout:
    return BaseLayout.model_validate(load_json(f"inputs/layouts/{name}.json"))


class FakeLLM:
    """Test double for GeminiLLM: returns canned replies by caller (matched on the system prompt)."""

    def __init__(self, replies: dict[str, list[dict]]):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.used = 0
        self.calls: list[str] = []

    def json(self, prompt, *, system=None, image=None, mime="image/png", vision=False):
        key = "vision" if vision else next((k for k in self.replies if system and k.lower() in system.lower()), None)
        self.calls.append(key or "?")
        self.used += 100
        queue = self.replies.get(key) or [{}]
        return queue.pop(0) if len(queue) > 1 else queue[0]
