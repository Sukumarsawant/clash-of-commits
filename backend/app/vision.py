"""Screenshot -> BaseLayout.

1. Gemini vision detects buildings and returns boxes (box_2d, normalised 0-1000).
2. We turn pixel boxes into tiles ourselves, so zoom and pan don't matter:
   - tile size comes from known building footprints (a 3x3 building's box is ~3 tiles wide),
     using the median over all detected buildings;
   - the isometric grid is anchored by centring the detected base on the 44x44 grid.
"""
from __future__ import annotations

import io
import statistics

from app import config, gamedata
from app.schemas import GRID, BaseLayout, Blocker, Calibration, Defense


class VisionError(RuntimeError):
    pass


def _prompt(context: str = "") -> str:
    types = sorted(set(gamedata.defenses()) | set(gamedata._load("gamedata/defenses.json")["other_footprints"]))
    return (
        "This is a Clash of Clans home-village screenshot of an enemy base (isometric view), usually the war "
        "scout screen.\n"
        + (f"Known facts from the official API: {context}\n" if context else "")
        + "Detect every building of the village: defenses, Town Hall, Clan Castle, storages, and also army camps, "
        "barracks, laboratory, factories, collectors, mines, drills, builder huts and pet house (type \"Other\" "
        "for those non-defense ones). Do not list single wall pieces.\n"
        "Ignore traps, decorations, obstacles (trees, rocks), troops and UI elements (buttons, banners, "
        "the emulator's status bar, war/scout overlays).\n"
        f"Allowed type names: {', '.join(types)}. Use \"Other\" if unsure.\n"
        "Also give \"outline\": 4 to 8 points [y, x] (0-1000) tracing the outermost edge of the base, i.e. the "
        "outer wall or the outermost building, going around it; these mark where troops cannot be dropped.\n"
        "Estimate each defense's level from its look (higher levels look bigger, darker, more gold/purple); "
        "levels cannot exceed what the Town Hall level allows. Use null if you cannot tell.\n"
        "Also read the enemy player's name and their war map number if shown on screen.\n"
        "Return compact JSON only: {\"town_hall_level\": int or null, \"enemy_name\": str or null, "
        "\"map_position\": int or null, \"buildings\": [[type, ymin, xmin, ymax, xmax, level or null], ...], "
        "\"outline\": [[y, x], ...]}\n"
        "Box coordinates are normalised to 0-1000. No other text."
    )


def shrink(data: bytes, max_w: int = 1280) -> tuple[bytes, str]:
    """Smaller upload = faster answer. Boxes come back normalised (0-1000), so size doesn't change the maths."""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        if im.width > max_w:
            im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=85)
    return out.getvalue(), "image/jpeg"


def image_size(data: bytes) -> tuple[int, int]:
    from PIL import Image  # lazy import
    with Image.open(io.BytesIO(data)) as im:
        return im.size


def layout_from_detections(resp: dict, width: int, height: int, *, name: str,
                           fallback_th: int | None = None, iso_ratio: float | None = None,
                           calibration: Calibration | None = None) -> BaseLayout:
    """calibration: an exact mapping (from the corners the player fitted); else it is guessed from building sizes."""
    iso = iso_ratio or config.ISO_RATIO
    dets = []
    inner = resp.get("buildings")
    if isinstance(inner, list) and len(inner) == 1 and isinstance(inner[0], dict) and "buildings" in inner[0]:
        resp = inner[0]  # an earlier (cached) reply wrapped in a list
    for b in resp.get("buildings", []):
        if isinstance(b, list) and len(b) >= 5:  # compact form: [type, ymin, xmin, ymax, xmax, level?, conf?]
            b = {"type": b[0], "box_2d": b[1:5], "level": b[5] if len(b) > 5 else None,
                 "confidence": b[6] if len(b) > 6 else 0.8}
        if not isinstance(b, dict):
            continue
        box = b.get("box_2d")
        if not box or len(box) != 4:
            continue
        ymin, xmin, ymax, xmax = (float(v) for v in box)
        w_px = (xmax - xmin) / 1000 * width
        cx = (xmin + xmax) / 2000 * width
        # footprint centre sits lower than the sprite centre: bottom of box minus half a diamond
        cy = ymax / 1000 * height - w_px * iso / 2
        dets.append((gamedata.canonical_building(str(b.get("type", ""))), cx, cy, w_px, b))

    if calibration is not None:
        cal, tile_w = calibration, calibration.tile_w
        if not dets:
            raise VisionError("no buildings were detected on the screenshot")
        pts = [cal.to_grid(cx, cy) for _, cx, cy, _, _ in dets]
    else:
        samples = [w / fp for t, _, _, w, _ in dets if (fp := gamedata.footprint(t)) and w > 0]
        if not samples:
            raise VisionError("no buildings of known size were detected; cannot work out the zoom level")
        tile_w = statistics.median(samples)
        tile_h = tile_w * iso

        raw = Calibration(image_w=width, image_h=height, origin_x=0, origin_y=0, tile_w=tile_w, tile_h=tile_h)
        pts = [raw.to_grid(cx, cy) for _, cx, cy, _, _ in dets]
        sx = GRID / 2 - (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
        sy = GRID / 2 - (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
        cal = Calibration(image_w=width, image_h=height,
                          origin_x=(sy - sx) * tile_w / 2, origin_y=(-sx - sy) * tile_h / 2,
                          tile_w=tile_w, tile_h=tile_h)

    # red-zone blockers: every detected building (incl. "Other") + the outer-wall outline
    blockers = []
    for t, cx, cy, w_px, _ in dets:
        gx, gy = cal.to_grid(cx, cy)
        size = gamedata.footprint(t) or min(max(round(w_px / tile_w), 1), 5)
        blockers.append(Blocker(x=round(gx, 1), y=round(gy, 1), size=size))
    for pt in resp.get("outline") or []:
        if isinstance(pt, (list, tuple)) and len(pt) == 2 and all(isinstance(v, (int, float)) for v in pt):
            gx, gy = cal.to_grid(pt[1] / 1000 * width, pt[0] / 1000 * height)
            if -2 <= gx <= GRID + 2 and -2 <= gy <= GRID + 2:  # ignore wild points
                blockers.append(Blocker(x=round(gx, 1), y=round(gy, 1), size=0))

    defenses = []
    for (t, cx, cy, _, b), _p in zip(dets, pts):
        if t == "Other":
            continue
        gx, gy = cal.to_grid(cx, cy)
        lvl = b.get("level")
        defenses.append(Defense(
            type=t, level=int(lvl) if isinstance(lvl, (int, float)) and lvl > 0 else None,
            x=round(min(max(gx, 0), GRID), 1), y=round(min(max(gy, 0), GRID), 1),
            confidence=float(min(max(b.get("confidence", 0.5) or 0.5, 0), 1))))

    # a village has exactly one Town Hall / Clan Castle: keep the most confident detection
    for unique in ("TownHall", "ClanCastle"):
        dupes = [d for d in defenses if d.type == unique]
        if len(dupes) > 1:
            keep = max(dupes, key=lambda d: d.confidence)
            defenses = [d for d in defenses if d.type != unique or d is keep]

    th = resp.get("town_hall_level")
    th = int(th) if isinstance(th, (int, float)) and 1 <= th <= 20 else (fallback_th or 0)
    if not th:
        raise VisionError("Town Hall level unknown: give a defender tag/profile or a readable screenshot")
    return BaseLayout(name=name, town_hall=th, defenses=defenses, source="vision", calibration=cal,
                      blockers=blockers)


def framing_report(layout: BaseLayout) -> dict:
    """Was the screenshot taken fully zoomed out with the whole base on screen?

    zoom_fill: height of the 44-tile village diamond / screenshot height. At full zoom-out on a
    16:9 emulator the whole village fits (roughly 0.6-1.0); well above 1 means zoomed in.
    """
    cal = layout.calibration
    if cal is None:
        return {"ok": True, "warnings": [], "zoom_fill": None}
    warnings = []
    fill = round(GRID * cal.tile_h / cal.image_h, 2)
    if fill > 1.25:
        warnings.append(f"looks zoomed in (village is {fill:.1f}x the screen height): zoom fully out and scout again")
    margin_x, margin_y = 0.03 * cal.image_w, 0.03 * cal.image_h
    cut = [d.type for d in layout.defenses
           if not (margin_x < cal.to_image(d.x, d.y)[0] < cal.image_w - margin_x
                   and margin_y < cal.to_image(d.x, d.y)[1] < cal.image_h - margin_y)]
    if cut:
        warnings.append(f"{len(cut)} building(s) at the screen edge ({', '.join(sorted(set(cut))[:4])}): "
                        "part of the base may be off screen")
    if len(layout.defenses) < 12:
        warnings.append(f"only {len(layout.defenses)} buildings read: is the whole base visible and in scout view?")
    return {"ok": not warnings, "warnings": warnings, "zoom_fill": fill}


def read_base(image: bytes, mime: str, llm, *, name: str, fallback_th: int | None = None,
              context: str = "", corners: list[list[float]] | None = None) -> BaseLayout:
    layout, _ = read_base_full(image, mime, llm, name=name, fallback_th=fallback_th, context=context, corners=corners)
    return layout


def read_base_full(image: bytes, mime: str, llm, *, name: str, fallback_th: int | None = None,
                   context: str = "", use_cache: bool = True,
                   corners: list[list[float]] | None = None) -> tuple[BaseLayout, dict]:
    """Layout + what Gemini read about the enemy ({"enemy_name", "map_position"}).
    The same screenshot (same bytes) is read only once: replies are cached in data/cache/vision.
    use_cache=False forces a fresh look (the Scout Critic's re-scout with hints); the new reply is cached
    only if the Scout Critic keeps it (see `remember`)."""
    import hashlib
    import json as _json
    key = hashlib.sha256(image).hexdigest()[:24]
    cache = config.CACHE_DIR / "vision" / f"{key}.json"
    was_cached = use_cache and cache.exists()
    if was_cached:
        resp = _json.loads(cache.read_text(encoding="utf-8"))
    else:
        small, small_mime = shrink(image)
        resp = llm.json(_prompt(context), image=small, mime=small_mime, vision=True)
        if use_cache:
            remember(image, resp)
    w, h = image_size(image)
    cal = Calibration.from_corners(corners, w, h) if corners else None
    layout = layout_from_detections(resp, w, h, name=name, fallback_th=fallback_th, calibration=cal)
    layout.image = name
    mp = resp.get("map_position")
    meta = {"enemy_name": resp.get("enemy_name") if isinstance(resp.get("enemy_name"), str) else None,
            "map_position": int(mp) if isinstance(mp, (int, float)) else None, "cached": was_cached,
            "raw": resp}
    return layout, meta


def remember(image: bytes, resp: dict) -> None:
    """Cache a vision reply for this screenshot (the next scout of the same image reuses it)."""
    import hashlib
    import json as _json
    cache = config.CACHE_DIR / "vision" / f"{hashlib.sha256(image).hexdigest()[:24]}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(_json.dumps(resp), encoding="utf-8")


def _hud_prompt() -> str:
    return (
        "This is a Clash of Clans screenshot of the player's OWN home village.\n"
        "Read the resource bar (top right): current Gold, Elixir and Dark Elixir amounts and, if shown, each "
        "storage maximum. Read the builders counter at the top (\"free/total\", e.g. \"2/5\"). Read the Town Hall level if visible.\n"
        "Return compact JSON only: {\"gold\": int|null, \"elixir\": int|null, \"dark_elixir\": int|null, "
        "\"gold_cap\": int|null, \"elixir_cap\": int|null, \"dark_elixir_cap\": int|null, "
        "\"builders_free\": int|null, \"builders_total\": int|null, \"town_hall_level\": int|null}. No other text."
    )


def read_village_hud(image: bytes, llm) -> dict:
    """Resources, storage caps and builders from the home-village screen. Every value is validated:
    anything that isn't a sane non-negative int is dropped (AGENTS.md rule 1)."""
    small, mime = shrink(image)
    resp = llm.json(_hud_prompt(), image=small, mime=mime, vision=True)
    out: dict = {}
    limits = {"gold": 10**9, "elixir": 10**9, "dark_elixir": 10**7, "gold_cap": 10**9, "elixir_cap": 10**9,
              "dark_elixir_cap": 10**7, "builders_free": 8, "builders_total": 8, "town_hall_level": 17}
    for k, hi in limits.items():
        v = resp.get(k) if isinstance(resp, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= hi:
            out[k] = int(v)
    if out.get("builders_free", 0) > out.get("builders_total", 8):
        out.pop("builders_free")
    return out


# ---------- own village: guided Defense flows (read-only; the player does every tap) ----------

def _box(v) -> list[float] | None:
    """A valid [ymin, xmin, ymax, xmax] box in 0-1000, else None."""
    if isinstance(v, list) and len(v) == 4 and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in v):
        ymin, xmin, ymax, xmax = (float(n) for n in v)
        if 0 <= ymin < ymax <= 1000 and 0 <= xmin < xmax <= 1000:
            return [ymin, xmin, ymax, xmax]
    return None


def box_center_uv(box: list[float]) -> dict:
    return {"u": round((box[1] + box[3]) / 2000, 4), "v": round((box[0] + box[2]) / 2000, 4)}


def _grid_prompt() -> str:
    return (
        "Clash of Clans home village or layout editor, isometric. Find the 4 corners of the big diamond-shaped "
        "buildable grass grid (the 44x44 tile area, not the screen): top, right, bottom, left. Also find the "
        "Build button (hammer icon labelled \"Build\", bottom right of the screen) that opens the list of upgrades.\n"
        "Return compact JSON only: {\"top\": [y, x], \"right\": [y, x], \"bottom\": [y, x], \"left\": [y, x], "
        "\"builder_button\": [ymin, xmin, ymax, xmax] or null}. Coordinates normalised to 0-1000. No other text."
    )


def read_grid(image: bytes, llm) -> dict:
    """Calibration from the grid's corners (works on an empty layout-editor grid too) + the builder button."""
    small, mime = shrink(image)
    resp = llm.json(_grid_prompt(), image=small, mime=mime, vision=True)
    w, h = image_size(image)
    out: dict = {}
    pts = {}
    for k in ("top", "right", "bottom", "left"):
        p = resp.get(k) if isinstance(resp, dict) else None
        if isinstance(p, list) and len(p) == 2 and all(isinstance(n, (int, float)) for n in p) \
                and all(0 <= n <= 1000 for n in p):
            pts[k] = (p[1] / 1000 * w, p[0] / 1000 * h)  # (px, py)
    if len(pts) == 4:
        tile_w = (pts["right"][0] - pts["left"][0]) / GRID
        tile_h = (pts["bottom"][1] - pts["top"][1]) / GRID
        if tile_w > 2 and tile_h > 1 and 0.4 < tile_h / tile_w < 1.0:
            out["calibration"] = Calibration(image_w=w, image_h=h, origin_x=pts["top"][0], origin_y=pts["top"][1],
                                             tile_w=tile_w, tile_h=tile_h)
    b = _box(resp.get("builder_button")) if isinstance(resp, dict) else None
    if b:
        out["builder_button"] = box_center_uv(b)
    return out


def _upgrade_list_prompt() -> str:
    return (
        "Clash of Clans: the Builders menu is open (the list of upgrades available, with costs and times). "
        "Read every row that is visible.\n"
        "Return compact JSON only: {\"rows\": [{\"name\": str, \"level\": int|null (the level it upgrades TO), "
        "\"cost\": int|null, \"resource\": \"gold\"|\"elixir\"|\"dark_elixir\"|null, \"hours\": number|null "
        "(upgrade duration in hours), \"box\": [ymin, xmin, ymax, xmax]}], \"builders_free\": int|null, "
        "\"builders_total\": int|null}. The builders numbers are the free/total builders counter shown on this "
        "screen (e.g. \"4/5\" below the list or at the top). Coordinates normalised to 0-1000. No other text."
    )


def read_build_screen(image: bytes, llm) -> dict:
    """One screen of the Build list: its rows plus the free/total builders counter the game shows on it."""
    small, mime = shrink(image)
    resp = llm.json(_upgrade_list_prompt(), image=small, mime=mime, vision=True)
    out = {"rows": _upgrade_rows(resp), "builders_free": None, "builders_total": None}
    if isinstance(resp, dict):
        for k in ("builders_free", "builders_total"):
            v = resp.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 8:
                out[k] = int(v)
    if out["builders_free"] is not None and out["builders_total"] is not None and out["builders_free"] > out["builders_total"]:
        out["builders_free"] = out["builders_total"] = None
    return out


def read_upgrade_list(image: bytes, llm) -> list[dict]:
    small, mime = shrink(image)
    return _upgrade_rows(llm.json(_upgrade_list_prompt(), image=small, mime=mime, vision=True))


def _upgrade_rows(resp) -> list[dict]:
    rows = resp.get("rows") if isinstance(resp, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not _box(r.get("box")):
            continue
        num = lambda k, hi: r[k] if isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool) \
            and 0 < r[k] <= hi else None  # noqa: E731
        out.append({"name": r["name"][:40], "level": int(num("level", 200)) if num("level", 200) else None,
                    "cost": int(num("cost", 10**9)) if num("cost", 10**9) else None,
                    "resource": r.get("resource") if r.get("resource") in ("gold", "elixir", "dark_elixir") else None,
                    "hours": float(num("hours", 24 * 30)) if num("hours", 24 * 30) else None,
                    "box": _box(r["box"])})
    return out[:30]


def _tray_prompt() -> str:
    return (
        "Clash of Clans layout editor: buildings not yet placed sit in a tray/bar at the bottom of the screen "
        "(like the troop bar in an attack). Read every tray item.\n"
        "Return compact JSON only: {\"items\": [{\"name\": str, \"count\": int|null, \"box\": [ymin, xmin, ymax, xmax]}]}."
        " Coordinates normalised to 0-1000. No other text."
    )


def read_tray(image: bytes, llm) -> list[dict]:
    small, mime = shrink(image)
    resp = llm.json(_tray_prompt(), image=small, mime=mime, vision=True)
    items = resp.get("items") if isinstance(resp, dict) else None
    out = []
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict) and isinstance(it.get("name"), str) and _box(it.get("box")):
            out.append({"name": it["name"][:40], "box": _box(it["box"])})
    return out[:60]


# ---------- own-village scout: builders panel and Laboratory ----------

def _hours(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 24 * 60 else None


def read_builders_panel(image: bytes, llm) -> list[dict]:
    """The panel opened by tapping the builder counter: one row per BUSY builder with its remaining time."""
    small, mime = shrink(image)
    resp = llm.json("Clash of Clans: the list of builders (opened from the builder counter at the top). For every "
                    "builder that is busy read what it builds and the time left. Return compact JSON only: "
                    "{\"busy\": [{\"task\": str, \"hours_left\": number}]}. Convert days/hours/minutes to hours. "
                    "No other text.", image=small, mime=mime, vision=True)
    rows = resp.get("busy") if isinstance(resp, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        h = _hours(r.get("hours_left")) if isinstance(r, dict) else None
        if h is not None and isinstance(r.get("task"), str):
            out.append({"task": r["task"][:40], "hours_left": h})
    return out[:8]


def read_lab_screen(image: bytes, llm) -> dict:
    """The Laboratory research screen: what is being researched now (time left) and every troop / spell that can
    be upgraded (level it goes to, cost, resource, duration)."""
    small, mime = shrink(image)
    resp = llm.json("Clash of Clans Laboratory screen. Read (1) the research in progress, if any: its name and time "
                    "left; (2) every troop/spell/siege row that can be upgraded. Return compact JSON only: "
                    "{\"researching\": {\"name\": str, \"hours_left\": number} or null, \"rows\": [{\"name\": str, "
                    "\"level\": int (level it upgrades TO), \"cost\": int, \"resource\": \"elixir\"|\"dark_elixir\", "
                    "\"hours\": number}]}. Convert times to hours. No other text.",
                    image=small, mime=mime, vision=True)
    out: dict = {"researching": None, "rows": []}
    if not isinstance(resp, dict):
        return out
    cur = resp.get("researching")
    if isinstance(cur, dict) and isinstance(cur.get("name"), str) and _hours(cur.get("hours_left")) is not None:
        out["researching"] = {"name": cur["name"][:40], "hours_left": _hours(cur["hours_left"])}
    for r in resp.get("rows") if isinstance(resp.get("rows"), list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str):
            continue
        lv, cost, hrs = r.get("level"), r.get("cost"), _hours(r.get("hours"))
        out["rows"].append({
            "name": r["name"][:40],
            "level": int(lv) if isinstance(lv, (int, float)) and not isinstance(lv, bool) and 0 < lv <= 100 else None,
            "cost": int(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) and 0 < cost <= 10**9 else None,
            "resource": r.get("resource") if r.get("resource") in ("elixir", "dark_elixir") else "elixir",
            "hours": hrs})
    out["rows"] = out["rows"][:60]
    return out
