"""WebSocket event bus: agents emit AgentEvents, every connected dashboard gets them."""
from __future__ import annotations

from fastapi import WebSocket

from app.schemas import AgentEvent


class EventBus:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.history: list[AgentEvent] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, event: AgentEvent) -> None:
        self.history.append(event)
        data = event.model_dump_json()
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:
                self.disconnect(ws)

    def reset(self) -> None:
        self.history.clear()


bus = EventBus()
