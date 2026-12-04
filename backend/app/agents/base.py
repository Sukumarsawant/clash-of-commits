from __future__ import annotations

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

    def tokens(self) -> int:
        return int(getattr(self.llm, "used", 0) or 0)

    def say(self, agent: str, type_: str, content: str, **kw) -> None:
        self.emit(AgentEvent(agent=agent, type=type_, content=content, tokens=self.tokens(), **kw))

    def ask(self, agent: str, prompt: str, system: str) -> dict | None:
        """LLM call that never breaks the run: on failure we log and fall back to deterministic output."""
        if self.llm is None:
            return None
        try:
            return self.llm.json(prompt, system=system)
        except LLMError as exc:
            self.say(agent, "system", f"LLM unavailable, using deterministic result ({exc})")
            return None
