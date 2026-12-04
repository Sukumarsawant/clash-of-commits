import asyncio
import json
import re
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app import army, capture, coc_api, config, enemy, gamedata, memory
from app.agents.base import Ctx
from app.events import bus
from app.graph import run_battle
from app.guardrails import control
from app.llm import get_llm
from app.schemas import AgentEvent, BaseLayout, OutcomeRequest, RunRequest, ScoutRequest

app = FastAPI(title="CoC AI War Room")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_methods=["*"], allow_headers=["*"])

IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SUBDIRS = {"bases": set(IMAGE_EXT), "layouts": {".json"}, "profiles": {".json"}, "armies": {".json"}}
MAX_UPLOAD = 10 * 1024 * 1024
_run_lock = asyncio.Lock()


def _input_path(sub: str, name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name or "") or ".." in name:
        raise HTTPException(400, f"invalid file name: {name!r}")
    path = config.INPUTS_DIR / sub / name
    if path.suffix.lower() not in SUBDIRS[sub]:
        raise HTTPException(400, f"{sub} files must be one of {sorted(SUBDIRS[sub])}")
    if not path.is_file():
        raise HTTPException(404, f"inputs/{sub}/{name} not found")
    return path


def _read_json(sub: str, name: str) -> dict:
    try:
        return json.loads(_input_path(sub, name).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"inputs/{sub}/{name} is not valid JSON: {exc}")


def _player(tag: str) -> tuple[dict, str]:
    try:
        return coc_api.get_player_cached(tag)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except coc_api.CocApiError as exc:
        raise HTTPException(502, f"CoC API: {exc}")


# ---------- info ----------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/status")
def status():
    """Which integrations are configured (booleans only, never the keys)."""
    return {"gemini": bool(config.GEMINI_API_KEY) and config.USE_LLM, "gemini_model": config.GEMINI_MODEL,
            "coc_api": bool(config.COC_API_KEY), "paused": control.paused,
            "run_token_budget": config.RUN_TOKEN_BUDGET}


@app.get("/events")
def events(after: int = 0):
    """Agent events of the current/last run, for clients that poll instead of using /ws (APK, overlay)."""
    hist = bus.history[after:]
    return {"next": after + len(hist), "running": _run_lock.locked(),
            "events": [e.model_dump(exclude={"data"}) for e in hist]}


@app.get("/inputs")
def list_inputs():
    out = {}
    for sub, exts in SUBDIRS.items():
        d = config.INPUTS_DIR / sub
        out[sub] = sorted(p.name for p in d.glob("*") if p.is_file() and p.suffix.lower() in exts) if d.exists() else []
    return out


@app.get("/inputs/bases/{name}")
def base_image(name: str):
    path = _input_path("bases", name)
    return FileResponse(path, media_type=IMAGE_EXT[path.suffix.lower()])


@app.get("/inputs/{sub}/{name}")
def input_json(sub: str, name: str):
    if sub not in SUBDIRS or sub == "bases":
        raise HTTPException(404)
    return _read_json(sub, name)


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    name = re.sub(r"[^A-Za-z0-9_.\-]", "_", Path(file.filename or "upload.png").name)
    if Path(name).suffix.lower() not in IMAGE_EXT:
        raise HTTPException(400, "upload a .png, .jpg or .webp screenshot")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "image larger than 10 MB")
    dest = config.INPUTS_DIR / "bases" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return {"name": name}


@app.get("/tactics")
def tactics_list():
    return gamedata.tactics()


@app.get("/player/{tag}")
def player(tag: str):
    data, source = _player(tag)
    return {"source": source, "player": data}


# ---------- live channel + control ----------

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await bus.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        bus.disconnect(ws)


@app.post("/control/pause")
async def pause():
    control.pause()
    await bus.broadcast(AgentEvent(agent="Human", type="system", content="Pause requested"))
    return {"paused": True}


@app.post("/control/resume")
async def resume():
    control.resume()
    return {"paused": False}


# ---------- the war room run ----------

def _resolve(req: RunRequest) -> dict:
    inputs: dict = {"rules": [r for r in req.rules if r.strip()]}

    # defender (optional): TH level + heroes from the API or a saved profile
    defender = None
    if req.defender_tag:
        defender, _ = _player(req.defender_tag)
    elif req.defender_file:
        defender = _read_json("profiles", req.defender_file)
    inputs["defender_th"] = int(defender["townHallLevel"]) if defender else None

    # base
    if req.layout is not None:
        inputs["layout"] = req.layout
    elif req.layout_file:
        try:
            inputs["layout"] = BaseLayout.model_validate(_read_json("layouts", req.layout_file))
        except ValueError as exc:
            raise HTTPException(400, f"layout invalid: {exc}")
    elif req.image_file:
        path = _input_path("bases", req.image_file)
        if not (config.GEMINI_API_KEY and config.USE_LLM):
            raise HTTPException(400, "reading a screenshot needs GEMINI_API_KEY in backend/.env; "
                                     "or pick a layout JSON from inputs/layouts")
        inputs["layout"] = None
        inputs["image"] = {"name": req.image_file, "bytes": path.read_bytes(), "mime": IMAGE_EXT[path.suffix.lower()]}
    else:
        raise HTTPException(400, "give a base: layout_file, image_file or layout")

    # attacker
    attacker_json: dict | None = None
    try:
        if req.custom_army is not None:
            inputs["armory"] = army.from_custom(req.custom_army)
        elif req.custom_army_file:
            inputs["armory"] = army.from_custom(_read_json("armies", req.custom_army_file))
        elif req.attacker_tag:
            attacker_json, source = _player(req.attacker_tag)
            inputs["armory"] = army.from_player(attacker_json, source=source)
        elif req.attacker_file:
            attacker_json = _read_json("profiles", req.attacker_file)
            inputs["armory"] = army.from_player(attacker_json, source="file")
        else:
            raise HTTPException(400, "give an attacker: attacker_tag, attacker_file or a custom army")
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, f"attacker data invalid: {exc}")

    # enemy facts from the official API: explicit profile, else the war roster to identify the scouted base
    inputs["enemy"] = enemy.summarize(defender) if defender else None
    inputs["roster"] = None
    inputs["pre_notes"] = []
    if defender is None and inputs.get("image"):
        clan_tag = ((attacker_json or {}).get("clan") or {}).get("tag") or config.COC_CLAN_TAG
        if not clan_tag:
            inputs["pre_notes"].append("No clan known (use your player tag or set COC_CLAN_TAG), so the enemy "
                                       "can't be looked up in the war roster; reading the screenshot only.")
        else:
            try:
                inputs["roster"] = enemy.roster_for(clan_tag)
                if inputs["roster"] is None:
                    inputs["pre_notes"].append(f"Clan {clan_tag} is not in a war or CWL right now: no enemy roster.")
            except coc_api.CocApiError as exc:
                inputs["pre_notes"].append(f"War roster lookup failed ({exc}); reading the screenshot only.")
    return inputs


@app.post("/run")
async def run(req: RunRequest):
    if _run_lock.locked():
        raise HTTPException(409, "a run is already in progress")
    return await _execute(_resolve(req))


async def _execute(inputs: dict) -> dict:
    async with _run_lock:
        loop = asyncio.get_running_loop()
        bus.reset()

        def emit(ev: AgentEvent) -> None:
            asyncio.run_coroutine_threadsafe(bus.broadcast(ev), loop).result()

        ctx = Ctx(emit=emit, llm=get_llm(), rounds=config.MAX_CRITIC_ROUNDS, stats_fn=memory.tactic_stats,
                  deadline=time.time() + config.RUN_TIME_LIMIT,
                  fetch_player=lambda tag: coc_api.get_player_cached(tag)[0])
        try:
            final = await asyncio.to_thread(run_battle, inputs, ctx, control, config.STEP_DELAY)
        except Exception as exc:  # surface agent failures on the board and to the caller
            await bus.broadcast(AgentEvent(agent="System", type="error", content=str(exc)))
            raise HTTPException(500, f"run failed: {exc}")

    return {
        "run_id": final.get("run_id"),
        "approved": bool(final.get("approved")),
        "rounds": final.get("round", 0),
        "briefing": final.get("briefing", ""),
        "layout": final["layout"].model_dump(),
        "analysis": final["analysis"].model_dump(),
        "scenarios": [s.model_dump() for s in final.get("scenarios", [])],
        "issues": [i.model_dump() for i in final.get("issues", [])],
        "events": len(bus.history),
        "tokens": ctx.tokens(),
        "framing": final.get("framing"),
    }


# ---------- emulator scouting (LDPlayer 9) ----------

def _save_capture(png: bytes) -> str:
    name = time.strftime("scout_%Y%m%d_%H%M%S.png")
    dest = config.INPUTS_DIR / "bases" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(png)
    return name


@app.get("/emulator/status")
def emulator_status():
    return capture.environment()


@app.post("/capture")
async def capture_now(source: str | None = None):
    """Read-only screenshot of the emulator, saved to inputs/bases/."""
    try:
        png, how = await asyncio.to_thread(capture.capture, source)
    except capture.CaptureError as exc:
        raise HTTPException(503, str(exc))
    return {"name": _save_capture(png), "method": how, "bytes": len(png)}


@app.post("/scout")
async def scout(req: ScoutRequest):
    """The overlay's Start-scouting button: capture (unless image_file given) -> agents -> DB -> 'Scouting completed'."""
    if _run_lock.locked():
        raise HTTPException(409, "a scouting run is already in progress")
    if not (config.GEMINI_API_KEY and config.USE_LLM):
        raise HTTPException(400, "scouting reads the screenshot with Gemini: set GEMINI_API_KEY in backend/.env")
    image, method = req.image_file, "given"
    if not image:
        try:
            png, method = await asyncio.to_thread(capture.capture, req.capture_source)
        except capture.CaptureError as exc:
            raise HTTPException(503, f"capture failed: {exc}")
        image = _save_capture(png)
    await bus.broadcast(AgentEvent(agent="System", type="system",
                                   content=f"Scouting started: captured {image} via {method}"))
    run_req = RunRequest(**req.model_dump(exclude={"capture_source", "image_file"}), image_file=image)
    result = await _execute(_resolve(run_req))
    result["image"] = image
    result["capture_method"] = method
    result["summary"] = _scout_summary(result)
    await bus.broadcast(AgentEvent(agent="System", type="verdict", content=result["summary"],
                                   data={"scouting_completed": True, "run_id": result["run_id"]}))
    return result


def _scout_summary(r: dict) -> str:
    if not r["scenarios"] or not r["approved"]:
        return f"Scouting completed (run #{r['run_id']}). No approved plan for this base."
    s = r["scenarios"][0]
    train = ", ".join(f"{n} {k}" for k, n in s["army"].items())
    text = (f"Scouting completed (run #{r['run_id']}). Best plan: {s['name']} from the {s['entry_side']} side. "
            f"One star {s['p1']:.0%}, two stars {s['p2']:.0%}, three stars {s['p3']:.0%}. Train: {train}.")
    warn = (r.get("framing") or {}).get("warnings") or []
    if warn:
        text += " Note: " + warn[0]
    return text


# ---------- memory ----------

@app.get("/runs")
def runs():
    return memory.list_runs()


@app.get("/runs/{run_id}")
def run_detail(run_id: int):
    r = memory.get_run(run_id)
    if r is None:
        raise HTTPException(404, "run not found")
    return r


@app.post("/runs/{run_id}/outcome")
def outcome(run_id: int, body: OutcomeRequest):
    try:
        memory.record_outcome(run_id, body.scenario_id, body.stars, body.destruction, body.notes)
    except KeyError:
        raise HTTPException(404, "run not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "stats": memory.tactic_stats(body.scenario_id, memory.get_run(run_id)["defender_th"])}
