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
