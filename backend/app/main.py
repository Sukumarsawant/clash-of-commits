import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app import config
from app.events import bus
from app.graph import run_battle
from app.schemas import AgentEvent, BaseLayout, ScreenAnalyzeRequest, ScreenAnalyzeResponse
from app.vision import decode_screenshot, run_screen_analysis

app = FastAPI(title="CoC AI War Room")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await bus.connect(ws)
    try:
        while True:
            await ws.receive_text()  # keep-alive; clients send nothing meaningful
    except WebSocketDisconnect:
        bus.disconnect(ws)


def _load_base(name: str) -> BaseLayout:
    # name is a bare file stem; reject anything path-like
    if not name.replace("_", "").replace("-", "").isalnum():
        raise HTTPException(400, "invalid base name")
    path: Path = config.DATA_DIR / "bases" / f"{name}.json"
    if not path.exists():
        raise HTTPException(404, f"base '{name}' not found")
    return BaseLayout.model_validate(json.loads(path.read_text(encoding="utf-8")))


@app.post("/run")
async def run(base: str = "base_01"):
    layout = _load_base(base)
    loop = asyncio.get_running_loop()
    bus.reset()
    count = 0

    def emit(ev: AgentEvent) -> None:
        nonlocal count
        count += 1
        asyncio.run_coroutine_threadsafe(bus.broadcast(ev), loop).result()

    final = await asyncio.to_thread(run_battle, layout, emit, config.STEP_DELAY)
    return {"events": count, "approved": final.get("approved", False),
            "rounds": final.get("round", 0), "briefing": final.get("briefing", "")}


@app.post("/analyze-screen", response_model=ScreenAnalyzeResponse)
async def analyze_screen(req: ScreenAnalyzeRequest):
    try:
        image_bytes, mime_type = decode_screenshot(req.image_base64)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    loop = asyncio.get_running_loop()
    bus.reset()
    count = 0

    def emit(ev: AgentEvent) -> None:
        nonlocal count
        count += 1
        asyncio.run_coroutine_threadsafe(bus.broadcast(ev), loop).result()

    res = await asyncio.to_thread(run_screen_analysis, req, image_bytes, mime_type, emit)
    res.events = count
    return res
