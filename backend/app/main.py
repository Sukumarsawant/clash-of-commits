import asyncio
from contextlib import asynccontextmanager
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError

from app import army, capture, coc_api, config, deploy, enemy, gamedata, memory, redline, tactics, vision
from app import village as village_mod
from app import sessions, village_finder
from app.analysis import analyze
from app.agents.base import Ctx
from app.events import bus
from app.graph import run_battle, run_village
from app.guardrails import RunCancelled, control
from app.llm import get_llm, llm_configured, providers_from_config
from app.schemas import AgentEvent, AttackRequest, BaseLayout, Calibration, OutcomeRequest, RunRequest, Scenario, ScoutRequest, SelfScoutRequest, VillageRequest, VillageBuilding, VillagePlan, VillageScoutRequest, WarSchedule

app = FastAPI(title="CoC AI War Room")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def _hardening_headers(request, call_next):
    """Defence in depth for every HTTP response: no MIME sniffing, no framing, no referrer leakage."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response

IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SUBDIRS = {"bases": set(IMAGE_EXT), "layouts": {".json"}, "profiles": {".json"}, "armies": {".json"}, "villages": {".json"}}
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
    provs = providers_from_config() if config.USE_LLM else []
    return {"gemini": bool(provs), "gemini_model": " → ".join(f"{p.name}:{'/'.join(p.models)}" for p in provs),
            "llm_chain": [{"name": p.name, "kind": p.kind, "models": p.models} for p in provs],
            "coc_api": bool(config.COC_API_KEY), "paused": control.paused,
            "run_token_budget": config.RUN_TOKEN_BUDGET}


@app.get("/events")
def events(after: int = 0):
    """Agent events of the current/last run, for clients that poll instead of using /ws (APK, overlay)."""
    hist = bus.history[after:]
    return {"next": after + len(hist), "running": _run_lock.locked(),
            "events": [e.model_dump(exclude={"data"}) for e in hist]}


@app.get("/sessions")
def sessions_list(limit: int = 30):
    """Past runs for the dashboard: who took part and how many messages / rejections each agent had."""
    return {"sessions": sessions.list_sessions(limit)}


@app.get("/sessions/{session_id}")
def session_detail(session_id: int):
    """The whole conversation of one past run."""
    s = sessions.get(session_id)
    if s is None:
        raise HTTPException(404, "unknown session")
    return s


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
    try:
        from io import BytesIO

        with Image.open(BytesIO(data)) as image:
            image.verify()
            expected_format = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}[Path(name).suffix.lower()]
            if image.format != expected_format:
                raise HTTPException(400, "image contents do not match the file extension")
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "uploaded file is not a valid image")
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
    origin = ws.headers.get("origin")
    if origin and origin.rstrip("/") not in {item.rstrip("/") for item in config.CORS_ORIGINS}:
        await ws.close(code=1008)
        return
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
        if not llm_configured():
            raise HTTPException(400, "reading a screenshot needs an AI key (LLM1_API_KEY or GEMINI_API_KEY) in backend/.env; "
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


_run_seq = 0


@app.post("/cancel")
async def cancel_run():
    """Stop the scouting run in progress (the overlay's CANCEL button)."""
    was = _run_lock.locked()
    control.cancel()
    if was:
        await bus.broadcast(AgentEvent(agent="Human", type="system", content="Scouting cancelled"))
    return {"cancelled": was}


async def _execute(inputs: dict) -> dict:
    global _run_seq
    async with _run_lock:
        loop = asyncio.get_running_loop()
        control.reset()
        _run_seq += 1
        mine = _run_seq
        bus.reset()

        def emit(ev: AgentEvent) -> None:
            if mine == _run_seq:  # a cancelled run that is still winding down must stay silent
                asyncio.run_coroutine_threadsafe(bus.broadcast(ev), loop).result()

        ctx = Ctx(emit=emit, llm=get_llm(), rounds=config.MAX_CRITIC_ROUNDS, stats_fn=memory.tactic_stats,
                  deadline=time.time() + config.RUN_TIME_LIMIT, cancelled=lambda: control.cancelled or mine != _run_seq,
                  fetch_player=lambda tag: coc_api.get_player_cached(tag)[0])
        if ctx.llm is not None:
            ctx.llm.cancelled = ctx.cancelled
        task = asyncio.ensure_future(asyncio.to_thread(run_battle, inputs, ctx, control, config.STEP_DELAY))
        try:
            while not task.done():  # wake up often so CANCEL answers at once, not when Gemini finally replies
                await asyncio.wait({task}, timeout=0.3)
                if control.cancelled:
                    _run_seq += 1  # silence the orphaned thread; it stops at its next checkpoint
                    task.add_done_callback(lambda t: t.exception())
                    raise HTTPException(409, "scouting cancelled")
            final = task.result()
        except HTTPException:
            raise
        except RunCancelled:
            raise HTTPException(409, "scouting cancelled")
        except Exception as exc:  # surface agent failures on the board and to the caller
            await bus.broadcast(AgentEvent(agent="System", type="error", content=str(exc)))
            raise HTTPException(500, f"run failed: {exc}")

    scenarios_out = []
    for s in final.get("scenarios", []):
        sd = s.model_dump()
        sd["units"] = deploy.format_army_for_overlay(s.army, s.spells, s.heroes, s.siege)
        for step in sd.get("deploy", []):
            asset = deploy.unit_asset(step.get("unit", ""), step.get("kind"))
            step["unit"] = asset["name"]
            step["slug"] = asset["slug"]
            step["image_url"] = asset["image_url"]
        scenarios_out.append(sd)

    sessions.save("battle", f"{final['layout'].name}: {len(final.get('scenarios', []))} plan(s)"
                  + ("" if final.get("approved") else ", none approved"), [e.model_dump() for e in bus.history])
    return {
        "run_id": final.get("run_id"),
        "approved": bool(final.get("approved")),
        "rounds": final.get("round", 0),
        "briefing": final.get("briefing", ""),
        "layout": final["layout"].model_dump(),
        "analysis": final["analysis"].model_dump(),
        "scenarios": scenarios_out,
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
    if not llm_configured():
        raise HTTPException(400, "scouting reads the screenshot with AI: set LLM1_API_KEY (or GEMINI_API_KEY) in backend/.env")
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


@app.post("/attack/start")
async def attack_start(req: AttackRequest):
    """START ATTACK on the overlay: read which troops you brought, pick the matching scouted plan (or build the
    best plan for a custom army) and return the deployment script with screen positions."""
    run_id = req.run_id or memory.latest_run_id()
    run = memory.get_run(run_id) if run_id else None
    if not run or not run.get("layout"):
        raise HTTPException(404, "no scouting run found: scout the base first")
    layout = BaseLayout.model_validate(run["layout"])
    summary = run.get("analysis_summary") or {}
    notes: list[str] = []

    brought = req.brought
    image = req.image_file
    if brought is None and not image:
        try:
            png, _ = await asyncio.to_thread(capture.capture, req.capture_source)
        except capture.CaptureError as exc:
            raise HTTPException(503, f"capture failed: {exc}")
        image = _save_capture(png)
    # Positions: the scout screenshot's grid (same zoomed-out view, kept steady by the overlay's corner guides).
    # Safety: the red no-deploy line read straight off the attack screenshot (fast OpenCV, no AI).
    # A full AI re-read of the base is only done if the player sent fitted corners (slower, opt-in).
    screen_layout = layout
    line = None
    if image:
        shot = _input_path("bases", image).read_bytes()
        jobs = [asyncio.to_thread(_find_red_line, shot)]
        if req.corners:
            jobs.append(asyncio.to_thread(_read_attack_base, shot, image, layout.town_hall, req.corners))
        if brought is None:
            jobs.append(asyncio.to_thread(_read_army_bar, shot, notes))
        got = list(await asyncio.gather(*jobs))
        line = got.pop(0)
        if req.corners:
            reread = got.pop(0)
            if reread is not None:
                screen_layout = reread
                notes.append("Positions read from the attack screen using the corners you fitted.")
        if brought is None:
            brought = got.pop(0)
    a_now = analyze(screen_layout)  # the base on the screen you attack on (grid of the fitted corners if given)
    a_now.enemy = summary.get("enemy")

    if not (brought.get("troops") or brought.get("heroes") or brought.get("spells")):
        raise HTTPException(422, "No troops, spells or heroes found on screen. Open the attack screen "
                                 "(the army bar must be visible at the bottom), then press START ATTACK again.")
    scenarios = run["scenarios"]
    best, score = deploy.match_scenario(brought.get("troops", {}), scenarios)
    if best and score >= 0.7:
        mode = "suggested"
        sc = deploy.sync_brought(Scenario.model_validate(best), brought)
        notes.append(f"You brought the '{sc.name}' army ({score:.0%} match): following that plan.")
    else:
        mode = "custom"
        th = (summary.get("attacker") or {}).get("town_hall") or layout.town_hall
        armory = army.from_custom({"town_hall": th, "troops": brought.get("troops", {}), "spells": brought.get("spells", {}),
                                   "heroes": brought.get("heroes", []), "siege": brought.get("siege"),
                                   "capacity_troops": 999, "capacity_spells": 99})
        a = a_now
        ranked = tactics.rank(a, armory, memory.tactic_stats, top=1)
        if ranked:
            sc = ranked[0]
        else:  # nothing in the library resembles this army: plan it generically
            entry, funnel, phases, drops, warn = tactics.plan_geometry(gamedata.tactics()[1], a, armory.fixed_spells or {},
                                                                        a.weakest_side["ground"])
            sc = Scenario(id="custom", name="Custom army", style="mixed", path="ground", army=armory.fixed_army or {},
                          spells=armory.fixed_spells or {}, heroes=list(armory.heroes), siege=armory.fixed_siege,
                          housing=0, spell_housing=0, capacity_troops=0, capacity_spells=0,
                          entry_side=a.weakest_side["ground"], entry_point=entry, funnel=funnel, spell_drops=drops,
                          phases=phases, availability=1, p1=0.0, p2=0.0, p3=0.0, reasons=[], warnings=warn)
        sc.deploy = deploy.build(sc, a)
        notes.append(f"Custom army: best use of what you brought is '{sc.name}'"
                     + (f" (1★ {sc.p1:.0%}, 2★ {sc.p2:.0%}, 3★ {sc.p3:.0%})." if sc.p1 else "."))
    if mode == "suggested":
        if screen_layout is not layout:
            # same army, tactic and side as scouted, but entry/funnel/spell spots worked out on the attack screen's grid
            t = gamedata.tactic(sc.id)
            if t:
                entry, funnel, phases, drops, _ = tactics.plan_geometry(t, a_now, sc.spells, sc.entry_side)
                sc = sc.model_copy(update={"entry_point": entry, "funnel": funnel, "phases": phases, "spell_drops": drops})
                sc = deploy.sync_brought(sc, brought)
        sc.deploy = deploy.build(sc, a_now)
    if sc.entry_side not in tactics.TAPPABLE_SIDES:  # lower sides hide under the troop bar: use the weaker upper side
        t = gamedata.tactic(sc.id) or next((x for x in gamedata.tactics() if x["path"] == sc.path), None)
        if t:
            side = min(tactics.TAPPABLE_SIDES, key=lambda k: a_now.sides[k]["air" if sc.path == "air" else "ground"])
            entry, funnel, phases, drops, _ = tactics.plan_geometry(t, a_now, sc.spells, side)
            notes.append(f"Attacking from the {side} side: the {sc.entry_side} side is hidden behind your troop bar.")
            sc = sc.model_copy(update={"entry_side": side, "entry_point": entry, "funnel": funnel, "phases": phases,
                                       "spell_drops": drops})
            sc.deploy = deploy.build(sc, a_now)
    # only what is on the troop bar: no steps for heroes left at home, the siege machine actually brought
    sc.deploy, fixed = deploy.fit_to_brought(sc.deploy, brought)
    notes += fixed
    # keep every troop/hero/siege drop out of the red zone of the base as seen right now
    sc.deploy = deploy.make_safe(sc.deploy, screen_layout, a_now.core, sc.entry_side)
    steps = deploy.with_screen(sc.deploy, screen_layout)
    if line:
        moved = redline.snap_to_line(steps, line, sc.entry_side)
        notes.append(f"Red line found on screen: {moved} drop spot(s) placed just outside it." if moved
                     else "Red line found on screen: all drop spots are already just outside it.")
    elif image and not req.corners:
        for s in steps:  # no line read = no drop circles: a guessed circle can sit in the red area
            if s.get("kind") != "spell":
                s["u"] = s["v"] = None
        notes.append("Red line not readable: no drop circles shown. Press START ATTACK again during the countdown.")
    plan = {"scenario": sc.name, "tactic_id": sc.id, "entry_side": sc.entry_side,
            "p1": sc.p1, "p2": sc.p2, "p3": sc.p3, "steps": steps}
    attack_id = memory.save_attack(run_id, mode, sc.id, score, brought, plan)
    await bus.broadcast(AgentEvent(agent="Tactician", type="proposal",
                                   content=f"Attack #{attack_id} ({mode}): {sc.name} from {sc.entry_side}, "
                                           f"{len(steps)} deploy steps. " + " ".join(notes)))
    units_overlay = deploy.format_army_for_overlay(
        brought.get("troops"), brought.get("spells"), brought.get("heroes"), brought.get("siege")
    )
    return {"attack_id": attack_id, "run_id": run_id, "mode": mode, "match": score, "brought": brought,
            "units": units_overlay, "notes": notes, "screen_mapped": screen_layout.calibration is not None,
            # x/y are tiles of the player's fitted corners: the overlay may re-map them itself after a re-fit
            "corner_grid": bool(req.corners) and screen_layout is not layout, **plan}


def _find_red_line(png: bytes) -> dict | None:
    try:
        return redline.find(png)
    except Exception:  # OpenCV missing or an odd image: fall back to the tile-based safety rule
        return None


def _read_attack_base(png: bytes, name: str, th: int, corners: list[list[float]] | None = None) -> BaseLayout | None:
    """Re-read the base on the attack screenshot (the camera may differ from scouting). None if it fails."""
    llm = get_llm()
    if llm is None:
        return None
    llm.deadline = time.time() + 90
    try:
        mime = "image/png" if png.startswith(b"\x89PNG") else "image/jpeg"
        return vision.read_base(png, mime, llm, name=name, fallback_th=th, corners=corners)
    except Exception:
        return None


def _read_army_bar(png: bytes, notes: list[str]) -> dict:
    """Crop the troop bar and let the AI chain list what was brought (fast: small image, short answer)."""
    from PIL import Image
    import io as _io
    llm = get_llm()
    if llm is None:
        raise HTTPException(400, "reading the troop bar needs an AI key (LLM1_API_KEY or GEMINI_API_KEY)")
    llm.deadline = time.time() + 60
    with Image.open(_io.BytesIO(png)) as im:
        im = im.convert("RGB")
        bar = im.crop((0, int(im.height * 0.78), im.width, im.height))
        if bar.width > 1280:
            bar = bar.resize((1280, round(bar.height * 1280 / bar.width)))
        buf = _io.BytesIO()
        bar.save(buf, format="JPEG", quality=85)
    try:
        reply = llm.json(deploy.army_bar_prompt(), image=buf.getvalue(), mime="image/jpeg", vision=True)
    except Exception as exc:
        raise HTTPException(502, f"could not read the troop bar: {exc}")
    units = reply.get("units") if isinstance(reply.get("units"), list) else reply.get("buildings", [])
    brought = deploy.classify(units)
    notes.append("Brought: " + ", ".join([f"{n}× {k}" for k, n in brought["troops"].items()]
                                         + [f"{n}× {k}" for k, n in brought["spells"].items()]
                                         + brought["heroes"] + ([brought["siege"]] if brought["siege"] else [])))
    return brought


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

# ---------- village mode: the Defense section ----------

def _resolve_village(req: VillageRequest, allow_empty: bool = False) -> dict:
    notes: list[str] = []
    try:
        if req.village is not None:
            v = req.village
        elif req.village_file:
            v = village_mod.load(_read_json("villages", req.village_file))
        else:
            snap = village_finder.latest()      # the Village Finder: your last scout of your own village
            if snap is not None:
                v = village_mod.Village.model_validate(snap["village"])
                notes.append(f"Village from your last scout ({village_finder.age_days(snap):.1f} days old).")
            elif config.VILLAGE_FILE:
                v = village_mod.load(_read_json("villages", config.VILLAGE_FILE))
            elif allow_empty:  # the overlay reads the village from the screen
                v = village_mod.Village(town_hall=1)
            else:
                raise HTTPException(400, "give a village: village_file or village (or scout your village first)")
    except ValueError as exc:
        raise HTTPException(400, f"village invalid: {exc}")
    if req.player_tag:  # live TH / heroes / troops, and the real war schedule of the player's clan
        player, source = _player(req.player_tag)
        v = village_mod.refresh_from_player(v, player)
        notes.append(f"Heroes and troops from the official API ({source}).")
        clan = (player.get("clan") or {}).get("tag") or config.COC_CLAN_TAG
        if clan:
            try:
                war = coc_api.war_schedule(clan)
                ws = WarSchedule(**{k: war[k] for k in ("type", "prep_start", "battle_start", "battle_end")})                     if war else WarSchedule()
                v = v.model_copy(update={"war": ws})
                notes.append("War schedule from the API: " + (f"{war['type']} ({war['state']})" if war else "no war"))
            except coc_api.CocApiError as exc:
                notes.append(f"War schedule lookup failed ({exc}); using the village file's war.")
    now = village_mod.parse_time(req.now) if req.now else None
    return {"village": v, "rules": [r for r in req.rules if r.strip()], "notes": notes,
            **({"now": now} if now else {})}


@app.post("/village/plan")
async def village_plan(req: VillageRequest):
    """Defense section: placement with full air/ground coverage, resources, builders and the upgrade queue."""
    inputs = _resolve_village(req)
    return await _run_village(inputs, inputs.pop("notes"))


# Overlay calls can take a minute (vision + agents). A single long HTTP request gets cut by Wi-Fi,
# firewalls or the phone's read timeout, so overlays start a job and poll it every second instead.
_jobs: dict[str, dict] = {}


def _start_job(make) -> dict:
    import uuid
    jid = uuid.uuid4().hex[:12]
    _jobs[jid] = {"state": "running", "progress": "starting…", "result": None, "error": None, "ts": time.time()}

    async def runner():
        try:
            _jobs[jid]["result"] = await make(lambda msg: _jobs[jid].update(progress=msg))
            _jobs[jid]["state"] = "done"
        except HTTPException as exc:
            _jobs[jid].update(state="error", error=str(exc.detail))
        except Exception as exc:  # noqa: BLE001 - reported to the overlay
            _jobs[jid].update(state="error", error=f"{type(exc).__name__}: {exc}")
    for old in [k for k, j in _jobs.items() if time.time() - j["ts"] > 3600]:
        _jobs.pop(old, None)
    asyncio.get_running_loop().create_task(runner())
    return {"job": jid}


@app.get("/jobs/{jid}")
def job(jid: str):
    if jid not in _jobs:
        raise HTTPException(404, "unknown job")
    j = _jobs[jid]
    return {"job": jid, "state": j["state"], "progress": j["progress"], "result": j["result"], "error": j["error"]}


async def _say(progress, msg: str) -> None:
    progress(msg)
    await bus.broadcast(AgentEvent(agent="System", mode="village", type="system", content=msg))


async def _own_village_image(req: VillageScoutRequest, progress) -> tuple[str, bytes]:
    image, method = req.image_file, "given"
    if not image:
        await _say(progress, "Capturing your screen…")
        try:
            png, method = await asyncio.to_thread(capture.capture, req.capture_source)
        except capture.CaptureError as exc:
            raise HTTPException(503, f"capture failed: {exc}")
        image = _save_capture(png)
    await _say(progress, f"Working on this screenshot: {image} ({method})")
    return image, _input_path("bases", image).read_bytes()


async def _none():
    return None, None


async def _vision(fn, *args, what: str, **kw):
    """One vision read; None (with the reason) instead of failing the whole plan."""
    try:
        return await asyncio.to_thread(lambda: fn(*args, **kw)), None
    except Exception as exc:  # noqa: BLE001
        return None, f"Could not read {what} ({str(exc)[:120]})."


def _uv(cal, x: float, y: float) -> dict:
    px, py = cal.to_image(x, y)
    return {"u": round(min(max(px / cal.image_w, 0), 1), 4), "v": round(min(max(py / cal.image_h, 0), 1), 4)}


@app.post("/village/scout")
async def village_scout(req: VillageScoutRequest):
    """Overlay SUGGESTIONS / BASE PLAN on the player's own village: capture (read-only), read buildings,
    resource bar, builders and the grid with vision when an AI key is set, run the Defense agents, return
    the text, footprint markers for every building and the moves (from -> to) for the current layout."""
    if req.background:
        return _start_job(lambda progress: _village_scout(req, progress))
    return await _village_scout(req, lambda _m: None)


async def _village_scout(req: VillageScoutRequest, progress) -> dict:
    image, img_bytes = await _own_village_image(req, progress)
    inputs = _resolve_village(req, allow_empty=True)
    notes = inputs.pop("notes") + [f"Screenshot: {image}"]
    v = inputs["village"]
    now = inputs.get("now") or datetime.now(timezone.utc)
    w, h = vision.image_size(img_bytes)
    cal = village_mod.default_calibration(w, h)
    ui_marks: dict = {}
    seen: list = []
    from_screen = False
    llm = get_llm()
    if llm is not None:
        await _say(progress, "Reading your village: buildings, resource bar, builders and grid (AI vision)…")
        (hud, e1), (grid, e2), (layout, e3) = await asyncio.gather(
            _vision(vision.read_village_hud, img_bytes, llm, what="the resource bar"),
            _vision(vision.read_grid, img_bytes, llm, what="the grid corners"),
            _vision(vision.read_base, img_bytes, IMAGE_EXT[Path(image).suffix.lower()], llm, name=image,
                    fallback_th=v.town_hall if v.town_hall > 1 else None, what="the buildings"))
        notes += [e for e in (e1, e2, e3) if e]
        if hud:
            v, hud_notes = village_mod.apply_hud(v, hud, now)
            notes += hud_notes
        if layout is not None:
            cal = layout.calibration or cal
            seen = [VillageBuilding(type=d.type, level=d.level or 1, x=d.x, y=d.y) for d in layout.defenses]
            if not v.buildings:  # no village file: what's on screen is the village (Architect grades it)
                v = v.model_copy(update={"buildings": seen, "town_hall": layout.town_hall})
                from_screen = True
            notes.append(f"Read {len(seen)} buildings of your TH{layout.town_hall} village from the screen.")
        if grid and grid.get("calibration") and layout is None:
            cal = grid["calibration"]
        if grid and grid.get("builder_button"):
            ui_marks["builder_button"] = grid["builder_button"]
    else:
        notes.append("No AI key: storages/builders come from the village file; markers assume a centred, "
                     "fully zoomed-out view.")
    if v.town_hall <= 1:
        raise HTTPException(400, "no village: pick your village file in the overlay settings, or set an AI key "
                                 "so the screen can be read")
    inputs["village"] = v
    await _say(progress, "Agents planning placement and upgrades…")
    result = await _run_village(inputs, notes)
    plan = VillagePlan.model_validate(result["plan"])
    if seen and not from_screen:
        cur = village_mod.coverage([(b.type, b.x, b.y) for b in seen], v.town_hall)
        plan.current_coverage = cur
        result["plan"]["current_coverage"] = cur.model_dump()
    moves = village_mod.plan_moves(seen, plan.placement) if seen else []
    result["moves"] = [{**m, "from_uv": _uv(cal, m["from"]["x"], m["from"]["y"]),
                        "to_uv": _uv(cal, m["to"]["x"], m["to"]["y"])} for m in moves]
    result["markers"] = village_mod.screen_markers(plan.placement, cal)
    result["ui"] = ui_marks
    lines = notes + [""] + village_mod.overlay_lines(plan)
    if seen:
        lines += ["", f"MOVES  {len(moves)} buildings are not where they should be"
                  + (" (many: easier in the Layout Editor)" if len(moves) > 15 else "")]
        lines += [f"  {i + 1}. {m['type']}: move {m['dist']:.0f} tiles ({m['ring']})" for i, m in enumerate(moves[:10])]
    result["lines"] = lines
    result["summary"] = plan.briefing
    result["image"] = image
    return result


@app.post("/village/upgrade-pick")
async def village_upgrade_pick(req: VillageScoutRequest):
    """Overlay START DEFENSE, step 2: the Builders menu is open on screen. Read its rows and say which one
    to tap (circle on it), or that it's better to wait."""
    if req.background:
        return _start_job(lambda progress: _upgrade_pick(req, progress))
    return await _upgrade_pick(req, lambda _m: None)


async def _upgrade_pick(req: VillageScoutRequest, progress) -> dict:
    inputs = _resolve_village(req, allow_empty=True)
    v = inputs["village"]
    now = inputs.get("now") or datetime.now(timezone.utc)
    llm = get_llm()
    if llm is None:
        raise HTTPException(400, "reading the Builders menu needs an AI key (LLM1_API_KEY or GEMINI_API_KEY)")
    names = list(req.image_files or [])
    if not names:
        image, img_bytes = await _own_village_image(req, progress)
        names = [image]
    shots = [_input_path("bases", n).read_bytes() for n in names]
    image = names[-1]
    if req.target and len(shots) == 1:  # "find it": circle the row of the chosen upgrade on this screen
        await _say(progress, f"Looking for {req.target} on this screen…")
        rows, e1 = await _vision(vision.read_upgrade_list, shots[0], llm, what="the Builders menu")
        if rows is None:
            raise HTTPException(502, e1 or "could not read the Builders menu")
        row = village_mod.find_row(rows, req.target)
        if row is None:
            return {"found": False, "marker": None, "image": image,
                    "lines": [f"{req.target} is not on this screen: scroll the list until you see it, then press NEXT."],
                    "advice": f"Scroll until {req.target} is visible, then press NEXT."}
        return {"found": True, "marker": {**vision.box_center_uv(row["box"]), "label": "TAP: " + row["name"]},
                "image": image, "lines": [f"Tap {row['name']}, then Upgrade and confirm."],
                "advice": f"Tap {row['name']}."}
    await _say(progress, f"Reading {len(shots)} screen(s) of the Builders menu and your resource bar (AI vision)…")
    reads = await asyncio.gather(*[_vision(vision.read_build_screen, sh, llm, what=f"Builders menu screen {i + 1}")
                                   for i, sh in enumerate(shots)],
                                 _vision(vision.read_village_hud, shots[0], llm, what="the resource bar"))
    screens = [r[0] for r in reads[:-1] if r[0] is not None]
    hud = reads[-1][0]
    if not screens:
        raise HTTPException(502, reads[0][1] or "could not read the Builders menu")
    pages = [p["rows"] for p in screens]
    counters = [(p["builders_free"], p["builders_total"]) for p in screens if p["builders_total"]]
    if counters:   # the free/total builders counter the game shows on the Build list wins over the resource bar
        free, total = max(set(counters), key=counters.count)
        hud = {**(hud or {}), "builders_free": free, "builders_total": total}
    rows = village_mod.merge_rows(pages)
    if hud:
        v, _n = village_mod.apply_hud(v, hud, now)
    if v.town_hall <= 1:
        v = v.model_copy(update={"town_hall": (hud or {}).get("town_hall_level") or 16})
    await _say(progress, f"Scoring {len(rows)} possible upgrades from {len(pages)} screen(s)…")
    out = village_mod.rank_upgrade_rows(rows, v, now)
    best = out["best"]
    last = len(pages) - 1
    out["pages"] = len(pages)
    out["best_name"] = best["name"] if best and out["verdict"] == "upgrade" else None
    on_last = best is not None and best.get("page", 0) == last
    out["marker"] = ({**vision.box_center_uv(best["box"]), "label": "TAP: " + best["name"]}
                     if best and out["verdict"] == "upgrade" and on_last else None)
    lines = [("✔ UPGRADE: " if out["verdict"] == "upgrade" else "✋ WAIT: ") + out["advice"]]
    if out["best_name"] and not out["marker"]:
        lines.append(f"{best['name']} was on screen {best.get('page', 0) + 1} of {len(pages)}: scroll the list back to "
                     "it, then press NEXT and it will be circled.")
    lines += [f"({len(rows)} upgrades read from {len(pages)} screen{'s' if len(pages) != 1 else ''})", ""]
    nd = out.get("needs")
    if nd:
        weakest = min(nd, key=nd.get)
        lines.append("BASE vs max for TH" + str(v.town_hall) + ": " + ", ".join(
            f"{k} {n:.0%}" for k, n in nd.items()) + f"  -> weakest: {weakest}")
    else:
        lines.append("Pick your village file in settings so the base's air/ground/troop levels can be analysed.")
    st = {r.resource: r for r in village_mod.resource_status(v)}
    lines.append("STORAGE: " + ", ".join(f"{village_mod.LABEL[k]} {village_mod._fmt_amount(r.amount)}/"
                                         f"{village_mod._fmt_amount(r.cap)}" for k, r in st.items()))
    war = village_mod.normalize_war(v.war)
    lines.append("WAR: " + (f"attacks start {war.battle_start[5:16].replace('T', ' ')} UTC (defense/CC upgrades must finish before)"
                            if war.type != "none" else "none scheduled"))
    lines.append("")
    for i, r in enumerate(out["ranked"][:6], 1):
        lines.append(f"{i}. {r['name']} -> {r['to_level']}  {village_mod._fmt_amount(r['cost'])} "
                     f"{village_mod.LABEL[r['resource']]}, {village_mod._fmt_hours(r['hours'])}  score {r['score']:.1f}")
        lines += [f"     {x}" for x in r["reasons"][:3]]
    out["lines"] = lines
    out["image"] = image
    await _say(progress, out["advice"])
    return out


# ---------- scrolling the Builders list: read-only scan session ----------
# We can't scroll the game (no input, ever). The player scrolls the list by hand while the overlay takes
# read-only screenshots; every screen that is new (the list moved) is kept, then all are read together.
_scan: dict = {"hashes": [], "names": []}
SCAN_MAX_PAGES = 12


def _ahash(png: bytes) -> list[int]:
    """16x9 grey average-hash (144 bits) of a screenshot: tiny changes (animations) differ by a few bits,
    a scrolled list by many."""
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(png)).convert("L").resize((16, 9))
    px = list(im.tobytes())   # mode "L": one byte per pixel
    mean = sum(px) / len(px)
    return [1 if p > mean else 0 for p in px]


def _differs(a: list[int], b: list[int], bits: int = 10) -> bool:
    return sum(x != y for x, y in zip(a, b)) >= bits


@app.post("/village/scan")
async def village_scan(reset: bool = False, source: str | None = None, max_pages: int = SCAN_MAX_PAGES):
    """One read-only capture for the scroll-scan. Returns whether the screen is new (the list moved)."""
    if reset:
        _scan["hashes"].clear()
        _scan["names"].clear()
    try:
        png, _how = await asyncio.to_thread(capture.capture, source)
    except capture.CaptureError as exc:
        raise HTTPException(503, f"capture failed: {exc}")
    h = _ahash(png)
    new = len(_scan["names"]) < min(max_pages, SCAN_MAX_PAGES) and all(_differs(h, x) for x in _scan["hashes"])
    if new:
        _scan["hashes"].append(h)
        _scan["names"].append(_save_capture(png))
    return {"new": new, "pages": len(_scan["names"]), "names": list(_scan["names"])}


# ---------- autopilot: re-plan on a timer, remind the player ----------
_watch: dict = {"req": None, "last": 0.0, "interval": 0.0}
_alerts: list[dict] = []
_sent: dict[str, float] = {}


def _push_alerts(found: list[dict]) -> int:
    now = time.time()
    for k in [k for k, t in _sent.items() if now - t > 6 * 3600]:
        _sent.pop(k, None)
    n = 0
    for a in found:
        if a["key"] in _sent:
            continue
        _sent[a["key"]] = now
        _alerts.append({"id": len(_alerts) + 1, "ts": now, "kind": a["kind"], "text": a["text"]})
        n += 1
    return n


def _watch_plan_blocking(req: VillageRequest) -> list[dict]:
    inputs = _resolve_village(req, allow_empty=False)
    notes = inputs.pop("notes", [])
    del notes
    ctx = Ctx(emit=lambda ev: None, llm=None, deadline=time.time() + 60)
    final = run_village(inputs, ctx)
    return village_mod.make_alerts(final["plan"], inputs.get("now") or datetime.now(timezone.utc))


async def _watch_tick() -> int:
    req = _watch["req"]
    if req is None:
        return 0
    _watch["last"] = time.time()
    try:
        found = await asyncio.to_thread(_watch_plan_blocking, req)
    except Exception:  # noqa: BLE001 - a failed API call or no village yet must never kill the loop
        found = []
    found += village_finder.scout_alert()    # "scout your village again" every SCOUT_REMINDER_DAYS
    return _push_alerts(found)


async def _autopilot_loop() -> None:
    while True:
        await asyncio.sleep(30)
        if _watch["req"] is not None and _watch["interval"] > 0 and time.time() - _watch["last"] >= _watch["interval"] * 60:
            await _watch_tick()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    task = asyncio.get_running_loop().create_task(_autopilot_loop()) if config.VILLAGE_AUTOPILOT_MINUTES > 0 else None
    yield
    if task is not None:
        task.cancel()


app.router.lifespan_context = _lifespan


@app.post("/village/watch")
async def village_watch(req: VillageRequest, interval_min: float | None = None):
    """Start (or change) the autopilot: re-plan this village every `interval_min` minutes (default from
    VILLAGE_AUTOPILOT_MINUTES, min 5) and queue reminders for GET /village/alerts. Plans once right away."""
    _resolve_village(req, allow_empty=True)   # a bad village file is rejected now; none at all is fine (reminds to scout)
    iv = config.VILLAGE_AUTOPILOT_MINUTES if interval_min is None else interval_min
    _watch.update(req=req, interval=max(5.0, iv) if iv > 0 else 0.0, last=0.0)
    return {"ok": True, "interval_min": _watch["interval"], "new_alerts": await _watch_tick()}


@app.get("/village/alerts")
def village_alerts(after: int = 0):
    return {"alerts": [a for a in _alerts if a["id"] > after], "next": len(_alerts),
            "watching": _watch["req"] is not None}


# ---------- Village Finder: scout MY village and keep it ----------

@app.post("/village/self-scout")
async def village_self_scout(req: SelfScoutRequest):
    """Overlay 'Scout My Village'. Reads the screens taken during the guided scout (home screen, builder panel,
    Build list, Laboratory) with AI vision, builds one snapshot of your village and saves it in the database
    (Village Finder). Expensive (several vision reads), so it is done on demand and every ~2 days."""
    if req.background:
        return _start_job(lambda progress: _self_scout(req, progress))
    return await _self_scout(req, lambda _m: None)


async def _self_scout(req: SelfScoutRequest, progress) -> dict:
    llm = get_llm()
    if llm is None:
        raise HTTPException(400, "scouting your village reads screenshots with AI: set LLM1_API_KEY (or GEMINI_API_KEY)")
    if not (req.home_file or req.builders_file or req.build_files or req.lab_files):
        raise HTTPException(400, "no screens to read")
    inputs = _resolve_village(req, allow_empty=True)
    base = inputs["village"]
    now = inputs.get("now") or datetime.now(timezone.utc)

    def img(name: str) -> bytes:
        return _input_path("bases", name).read_bytes()
    notes: list[str] = list(inputs.pop("notes", []))
    jobs: dict[str, object] = {}
    if req.home_file:
        home = img(req.home_file)
        jobs["hud"] = _vision(vision.read_village_hud, home, llm, what="the resource bar")
        jobs["layout"] = _vision(vision.read_base, home, IMAGE_EXT[Path(req.home_file).suffix.lower()], llm,
                                 name=req.home_file, fallback_th=base.town_hall if base.town_hall > 1 else None,
                                 what="the buildings")
    if req.builders_file:
        jobs["busy"] = _vision(vision.read_builders_panel, img(req.builders_file), llm, what="the builder panel")
    for i, n in enumerate(req.build_files):
        jobs[f"build{i}"] = _vision(vision.read_build_screen, img(n), llm, what=f"Build list screen {i + 1}")
    for i, n in enumerate(req.lab_files):
        jobs[f"lab{i}"] = _vision(vision.read_lab_screen, img(n), llm, what=f"Laboratory screen {i + 1}")
    await _say(progress, f"Reading {len(jobs)} screen(s) of your village (AI vision, this is the slow part)…")
    done = dict(zip(jobs, await asyncio.gather(*jobs.values())))
    for _k, (_res, err) in done.items():
        if err:
            notes.append(err)
    get = lambda k: done[k][0] if k in done else None  # noqa: E731
    layout = get("layout")
    seen = [VillageBuilding(type=d.type, level=d.level or 1, x=d.x, y=d.y) for d in layout.defenses] if layout else None
    build_screens = [get(f"build{i}") for i in range(len(req.build_files)) if get(f"build{i}") is not None]
    build_rows = village_mod.merge_rows([p["rows"] for p in build_screens]) if build_screens else []
    counters = [(p["builders_free"], p["builders_total"]) for p in build_screens if p["builders_total"]]
    builders_seen = max(set(counters), key=counters.count) if counters else None   # most common reading
    lab_pages = [get(f"lab{i}") for i in range(len(req.lab_files)) if get(f"lab{i}") is not None]
    lab = None
    if lab_pages:
        rows = village_mod.merge_rows([[{**r, "name": r["name"]} for r in p["rows"]] for p in lab_pages])
        lab = {"researching": next((p["researching"] for p in lab_pages if p["researching"]), None),
               "rows": [{k: r.get(k) for k in ("name", "level", "cost", "resource", "hours")} for r in rows]}
    await _say(progress, "Saving your village in the Village Finder…")
    v, summary = village_mod.build_snapshot(base, get("hud"), seen, layout.town_hall if layout else None,
                                            get("busy"), build_rows, lab, now, builders_seen)
    if v.town_hall <= 1:
        raise HTTPException(422, "couldn't read your Town Hall level: scout from the home screen first")
    sid = village_finder.save(v.model_dump(), summary)
    lines = village_mod.scout_lines(v, summary, now)
    await _say(progress, f"Village saved (snapshot #{sid}). Checking the war and planning what to upgrade…")
    adv_lines, speech = await asyncio.to_thread(_advice_blocking, v, req, now)
    return {"id": sid, "summary": summary, "lines": lines + [""] + adv_lines, "notes": notes,
            "speech": ("Village scouted and saved. " + speech)}


def _advice_blocking(v, req: VillageRequest, now: datetime) -> tuple[list[str], str]:
    """Plan (no AI) for this village and turn it into the post-scout advice: war, loot, builders, lab."""
    ctx = Ctx(emit=lambda ev: None, llm=None, deadline=time.time() + 60)
    final = run_village({"village": v, "now": now, "rules": [r for r in req.rules if r.strip()]}, ctx)
    return village_mod.advice(final["plan"], now, war_known=bool(req.player_tag) or v.war.type != "none")


@app.post("/village/advice")
async def village_advice(req: VillageRequest):
    """No screenshots, no AI: what to upgrade now from your saved village (Village Finder) or a village file,
    using the current war schedule (from the CoC API when a player tag is given)."""
    inputs = _resolve_village(req)
    now = inputs.get("now") or datetime.now(timezone.utc)
    lines, speech = await asyncio.to_thread(_advice_blocking, inputs["village"], req, now)
    return {"lines": lines, "speech": speech, "notes": inputs.get("notes", [])}


@app.get("/village/snapshot")
def village_snapshot():
    """The Village Finder's latest scout of your own village (summary + how old it is), or none."""
    snap = village_finder.latest()
    if snap is None:
        return {"snapshot": None, "scout_due": True}
    age = village_finder.age_days(snap)
    return {"snapshot": {"id": snap["id"], "ts": snap["ts"], "age_days": round(age, 2), **snap["summary"]},
            "scout_due": age >= config.SCOUT_REMINDER_DAYS}


@app.get("/village/snapshots")
def village_snapshots(limit: int = 20):
    return {"snapshots": village_finder.history(limit)}


@app.post("/village/layout-guide")
async def village_layout_guide(req: VillageScoutRequest):
    """Overlay LAYOUT EDITOR: empty layout with buildings in the bottom tray. Returns one step per building:
    circle on its tray item, outline where to drop it. The player drags; we only draw."""
    if req.background:
        return _start_job(lambda progress: _layout_guide(req, progress))
    return await _layout_guide(req, lambda _m: None)


async def _layout_guide(req: VillageScoutRequest, progress) -> dict:
    image, img_bytes = await _own_village_image(req, progress)
    inputs = _resolve_village(req, allow_empty=True)
    v = inputs["village"]
    w, h = vision.image_size(img_bytes)
    cal = village_mod.default_calibration(w, h)
    tray: list = []
    notes = []
    fixed = bool(req.corners)
    if fixed:  # the player lined the grid up with the corner guides: exact, no AI grid read
        cal = Calibration.from_corners(req.corners, w, h)
        notes.append("Ghost base placed on the corner guides.")
    llm = get_llm()
    if llm is not None:
        await _say(progress, "Reading the building tray" + ("" if fixed else " and the editor grid") + " (AI vision)…")
        (grid, e1), (tray_r, e2) = await asyncio.gather(
            _vision(vision.read_grid, img_bytes, llm, what="the grid corners") if not fixed else _none(),
            _vision(vision.read_tray, img_bytes, llm, what="the building tray"))
        notes += [e for e in (e1, e2) if e]
        if not fixed:
            if grid and grid.get("calibration"):
                cal = grid["calibration"]
            else:
                notes.append("Grid corners not found: targets assume a centred, fully zoomed-out grid.")
        tray = tray_r or []
    else:
        notes.append("No AI key: targets assume a centred, fully zoomed-out grid; find each building in the tray yourself.")
    if v.town_hall <= 1:
        raise HTTPException(400, "pick your village file in the overlay settings (it says which buildings you have)")
    await _say(progress, "Planning where every building goes (full air + ground coverage)…")
    placed, cov = await asyncio.to_thread(village_mod.place, v)
    steps = village_mod.layout_steps(placed, tray)
    out_steps = []
    for st in steps:
        hfp = st["footprint"] / 2
        x, y = st["to"]["x"], st["to"]["y"]
        poly = [_uv(cal, a, b) for a, b in ((x - hfp, y - hfp), (x + hfp, y - hfp), (x + hfp, y + hfp), (x - hfp, y + hfp))]
        if st.get("walls"):
            st = {**st, "polys": [[[q["u"], q["v"]] for q in (_uv(cal, wx - .5, wy - .5), _uv(cal, wx + .5, wy - .5),
                                                             _uv(cal, wx + .5, wy + .5), _uv(cal, wx - .5, wy + .5))]
                                  for wx, wy in ((w_["x"], w_["y"]) for w_ in st["walls"])]}
            st.pop("walls")
        out_steps.append({**st, "to_uv": _uv(cal, x, y), "poly": [[p["u"], p["v"]] for p in poly],
                          "tray_uv": vision.box_center_uv(st["tray"]) if st["tray"] else None})
    await _say(progress, f"{len(out_steps)} buildings to place. Coverage air {cov.air_pct:.0f}% / ground {cov.ground_pct:.0f}%.")
    return {"steps": out_steps, "markers": village_mod.screen_markers(placed, cal), "notes": notes, "coverage": cov.model_dump(exclude={"air_grid", "ground_grid"}),
            "image": image}


async def _run_village(inputs: dict, notes: list[str]) -> dict:
    if _run_lock.locked():
        raise HTTPException(409, "a run is already in progress")
    async with _run_lock:
        loop = asyncio.get_running_loop()
        bus.reset()

        def emit(ev: AgentEvent) -> None:
            asyncio.run_coroutine_threadsafe(bus.broadcast(ev), loop).result()

        ctx = Ctx(emit=emit, llm=get_llm(), deadline=time.time() + config.RUN_TIME_LIMIT)
        for n in notes:  # we are on the event loop here: await, never block on it (that deadlocks)
            await bus.broadcast(AgentEvent(agent="System", mode="village", type="system", content=n))
        try:
            final = await asyncio.to_thread(run_village, inputs, ctx)
        except Exception as exc:
            await bus.broadcast(AgentEvent(agent="System", mode="village", type="error", content=str(exc)))
            raise HTTPException(500, f"village plan failed: {exc}")
    plan = final["plan"]
    sessions.save("village", f"TH{plan.town_hall} upgrade plan: {len(plan.sequence)} steps",
                  [e.model_dump() for e in bus.history])
    return {"plan": plan.model_dump(), "tokens": ctx.tokens()}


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
