from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from app.llm import LLMError
from app.schemas import AgentEvent


@dataclass
class Ctx:
    emit: Callable[[AgentEvent], None]
    llm: object | None = None          # GeminiLLM or a test double with .json() and .used
    rounds: int = 3
    stats_fn: Callable[[str, int], dict] | None = None
    notes: list[str] = field(default_factory=list)
    cancelled: Callable[[], bool] = lambda: False
    fetch_player: Callable[[str], dict] | None = None  # official API, for identifying the enemy
    deadline: float = field(default_factory=lambda: time.time() + 10_000)

    def tokens(self) -> int:
        return int(getattr(self.llm, "used", 0) or 0)

    def say(self, agent: str, type_: str, content: str, **kw) -> None:
        self.emit(AgentEvent(agent=agent, type=type_, content=content, tokens=self.tokens(), **kw))

    def ask(self, agent: str, prompt: str, system: str, image: bytes | None = None,
            mime: str = "image/jpeg") -> dict | None:
        """LLM call that never breaks the run: on failure we log and fall back to deterministic output."""
        if self.llm is None:
            return None
        if self.cancelled():
            return None
        left = self.deadline - time.time()
        if left < 15:  # not enough time left for an optional call: keep the run fast
            self.say(agent, "system", "Time limit near: skipping the Gemini opinion, using the engine result")
            return None
        if hasattr(self.llm, "deadline"):
            self.llm.deadline = self.deadline
        if hasattr(self.llm, "on_fallback"):
            self.llm.on_fallback = lambda a, b, err: self.say(
                agent, "system", f"Model {a} failed ({err[:120]}); switching to {b}")
        try:
            out = (self.llm.json(prompt, system=system, image=image, mime=mime) if image is not None
                   else self.llm.json(prompt, system=system))
            return out if isinstance(out, dict) else None
        except LLMError as exc:
            self.say(agent, "system", f"LLM unavailable, using deterministic result ({exc})")
            return None
