import asyncio
import json
import re
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app import army, capture, coc_api, config, deploy, economy, enemy, gamedata, memory, tactics, vision
from app.analysis import analyze
from app.agents.base import Ctx
from app.events import bus
from app.graph import run_battle, run_village
from app.guardrails import RunCancelled, control
from app.llm import get_llm, llm_configured, providers_from_config
from app.schemas import AgentEvent, AttackRequest, BaseLayout, OutcomeRequest, RunRequest, Scenario, ScoutRequest, VillageRequest

app = FastAPI(title="CoC AI War Room")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_methods=["*"], allow_headers=["*"])

IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SUBDIRS = {"bases": set(IMAGE_EXT), "layouts": {".json"}, "profiles": {".json"}, "armies": {".json"},
           "villages": {".json"}}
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
    final, ctx = await _run_threaded(run_battle, inputs)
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


async def _run_threaded(runner, inputs: dict):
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
        task = asyncio.ensure_future(asyncio.to_thread(runner, inputs, ctx, control, config.STEP_DELAY))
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
    return final, ctx


# ---------- village mode ----------

@app.post("/village/run")
async def village_run(req: VillageRequest):
    if _run_lock.locked():
        raise HTTPException(409, "a run is already in progress")
    if req.village is not None:
        raw = req.village
    elif req.village_file:
        raw = _read_json("villages", req.village_file)
    elif req.player_tag:
        raw, source = _player(req.player_tag)
        raw = {**raw, "source": source}
    else:
        raise HTTPException(400, "give a village: village_file, player_tag or village")
    try:
        v = economy.normalize(raw, now=economy._ts(req.now), rules=req.rules,
                              war_start=req.war_start, war_type=req.war_type)
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, f"village data invalid: {exc}")
    final, ctx = await _run_threaded(run_village, {"village": v})
    plan = final.get("plan") or economy.VillagePlan()
    return {
        "plan_id": final.get("plan_id"),
        "approved": bool(final.get("approved")),
        "rounds": final.get("round", 0),
        "briefing": final.get("briefing", ""),
        "village": v.model_dump(),
        "plan": plan.model_dump(),
        "candidates": final.get("candidates", []),
        "issues": final.get("issues", []),
        "tokens": ctx.tokens(),
    }


@app.get("/village/plans")
def village_plans():
    return memory.list_village_plans()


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
    screen_layout = layout  # where the base is on screen + its red zone; best read from the attack screen itself
    if image:
        shot = _input_path("bases", image).read_bytes()
        jobs = [asyncio.to_thread(_read_attack_base, shot, image, layout.town_hall, req.corners)]
        if brought is None:
            jobs.append(asyncio.to_thread(_read_army_bar, shot, notes))
        got = await asyncio.gather(*jobs)
        if got[0] is not None:
            screen_layout = got[0]
            notes.append("Positions read from the attack screen"
                         + (" using the corners you fitted." if req.corners else "."))
        else:
            notes.append("Could not re-read the base on the attack screen: using the scout screenshot's positions.")
        if brought is None:
            brought = got[1]
    a_now = analyze(screen_layout)  # the base on the screen you attack on (grid of the fitted corners if given)
    a_now.enemy = summary.get("enemy")

    if not (brought.get("troops") or brought.get("heroes") or brought.get("spells")):
        raise HTTPException(422, "No troops, spells or heroes found on screen. Open the attack screen "
                                 "(the army bar must be visible at the bottom), then press START ATTACK again.")
    scenarios = run["scenarios"]
    best, score = deploy.match_scenario(brought.get("troops", {}), scenarios)
    if best and score >= 0.7:
        mode, sc = "suggested", Scenario.model_validate(best)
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
    if mode == "suggested" and screen_layout is not layout:
        # same army, tactic and side as scouted, but entry/funnel/spell spots worked out on the attack screen's grid
        t = gamedata.tactic(sc.id)
        if t:
            entry, funnel, phases, drops, _ = tactics.plan_geometry(t, a_now, sc.spells, sc.entry_side)
            sc = sc.model_copy(update={"entry_point": entry, "funnel": funnel, "phases": phases, "spell_drops": drops})
        sc.deploy = deploy.build(sc, a_now)
    # keep every troop/hero/siege drop out of the red zone of the base as seen right now
    sc.deploy = deploy.make_safe(sc.deploy, screen_layout, a_now.core)
    steps = deploy.with_screen(sc.deploy, screen_layout)
    plan = {"scenario": sc.name, "tactic_id": sc.id, "entry_side": sc.entry_side,
            "p1": sc.p1, "p2": sc.p2, "p3": sc.p3, "steps": steps}
    attack_id = memory.save_attack(run_id, mode, sc.id, score, brought, plan)
    await bus.broadcast(AgentEvent(agent="Tactician", type="proposal",
                                   content=f"Attack #{attack_id} ({mode}): {sc.name} from {sc.entry_side}, "
                                           f"{len(steps)} deploy steps. " + " ".join(notes)))
    return {"attack_id": attack_id, "run_id": run_id, "mode": mode, "match": score, "brought": brought,
            "notes": notes, "screen_mapped": screen_layout.calibration is not None,
            # x/y are tiles of the player's fitted corners: the overlay may re-map them itself after a re-fit
            "corner_grid": bool(req.corners) and screen_layout is not layout, **plan}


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
