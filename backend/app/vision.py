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
from app.schemas import GRID, BaseLayout, Calibration, Defense


class VisionError(RuntimeError):
    pass


def _prompt() -> str:
    types = sorted(set(gamedata.defenses()) | set(gamedata._load("gamedata/defenses.json")["other_footprints"]))
    return (
        "This is a Clash of Clans home-village screenshot of an enemy base (isometric view).\n"
        "Detect every defensive building plus the Town Hall, Clan Castle and resource storages.\n"
        "Ignore walls, traps, decorations, obstacles, troops and UI elements.\n"
        f"Allowed type names: {', '.join(types)}. Use \"Other\" if unsure.\n"
        "Return JSON only: {\"town_hall_level\": int or null, \"buildings\": [{\"type\": str, "
        "\"box_2d\": [ymin, xmin, ymax, xmax], \"level\": int or null, \"confidence\": number 0-1}]}\n"
        "box_2d is normalised to 0-1000. Give level only if you can read it reliably."
    )


def image_size(data: bytes) -> tuple[int, int]:
    from PIL import Image  # lazy import
    with Image.open(io.BytesIO(data)) as im:
        return im.size


def layout_from_detections(resp: dict, width: int, height: int, *, name: str,
                           fallback_th: int | None = None, iso_ratio: float | None = None) -> BaseLayout:
    iso = iso_ratio or config.ISO_RATIO
    dets = []
    for b in resp.get("buildings", []):
        box = b.get("box_2d")
        if not box or len(box) != 4:
            continue
        ymin, xmin, ymax, xmax = (float(v) for v in box)
        w_px = (xmax - xmin) / 1000 * width
        cx = (xmin + xmax) / 2000 * width
        # footprint centre sits lower than the sprite centre: bottom of box minus half a diamond
        cy = ymax / 1000 * height - w_px * iso / 2
        dets.append((gamedata.canonical_building(str(b.get("type", ""))), cx, cy, w_px, b))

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

    th = resp.get("town_hall_level")
    th = int(th) if isinstance(th, (int, float)) and 1 <= th <= 20 else (fallback_th or 0)
    if not th:
        raise VisionError("Town Hall level unknown: give a defender tag/profile or a readable screenshot")
    return BaseLayout(name=name, town_hall=th, defenses=defenses, source="vision", calibration=cal)


def read_base(image: bytes, mime: str, llm, *, name: str, fallback_th: int | None = None) -> BaseLayout:
    resp = llm.json(_prompt(), image=image, mime=mime, vision=True)
    w, h = image_size(image)
    layout = layout_from_detections(resp, w, h, name=name, fallback_th=fallback_th)
    layout.image = name
    return layout
