"""Find the red no-deploy line on the ATTACK screenshot and keep drop markers outside it.

During a battle the game draws a thin red line around the area where troops cannot be dropped.
We find it with OpenCV (same idea as the open-source MyBot's red-line search, but read-only:
we only move the markers we draw, we never tap):

1. red pixels (HSV) in the play area, minus the UI at the top and the troop bar at the bottom;
2. keep only THIN, LONG pieces: the lava/fire scenery is red too, but comes in thick blobs;
3. convex hull of the line = the no-deploy area (conservative: a hull never cuts into it);
4. every troop/hero/siege marker inside or near the hull slides straight outward until it is clear.
"""
from __future__ import annotations

import io
import math

TOP_UI, BOTTOM_UI = 0.12, 0.79      # screen fractions hidden by the banner / the troop bar
MIN_LINE_PX = 250                   # fewer red line pixels than this = no line found
MARGIN = 0.018                      # how far outside the line a marker goes (fraction of screen width, ~1 tile)


def _mask(png: bytes):
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None, 0, 0
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    # The line is solid red once troops are down, but fainter (blended with the ground, hue ~10) during the
    # 30 s countdown. So: red-to-orange hue AND clearly redder than the pixels around it (a thin ridge of R-G).
    red = cv2.inRange(hsv, (0, 120, 120), (13, 255, 255)) | cv2.inRange(hsv, (170, 120, 120), (180, 255, 255))
    b, g, r = cv2.split(img.astype(np.int16))
    rg = np.clip(r - g, 0, 255).astype(np.uint8)
    ridge = cv2.morphologyEx(rg, cv2.MORPH_TOPHAT, np.ones((9, 9), np.uint8))
    m = red & ((ridge > 28).astype(np.uint8) * 255)
    m[: int(h * TOP_UI)] = 0
    m[int(h * BOTTOM_UI):] = 0
    # thick blobs (lava, fire, red UI) survive an opening with a 5x5 kernel; a 1-3 px line does not
    blobs = cv2.dilate(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), np.ones((7, 7), np.uint8))
    thin = cv2.bitwise_and(m, cv2.bitwise_not(blobs))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    keep = np.zeros_like(thin)
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if not (max(bw, bh) >= 0.03 * w and area <= 4 * (bw + bh)):  # long and thin (a line's length <= bw + bh)
            continue
        # the line runs along the isometric axes (screen slope ~ +-0.75), so any piece of it - a straight run, a
        # corner, the whole closed outline - has a box about 0.75 as tall as wide; red scenery bits come any shape
        if 0.45 <= bh / bw <= 1.2:
            keep[labels == i] = 255
    return keep, w, h


def _faint_mask(png: bytes):
    """Second pass for green bases: a warm-coloured ridge in the green-to-red channel (Lab a*), kept only where
    it forms long straight segments at the isometric angle."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    ridge = cv2.morphologyEx(cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 1], cv2.MORPH_TOPHAT, np.ones((7, 7), np.uint8))
    m = ((ridge > 6) & (hsv[:, :, 0] <= 30) & (hsv[:, :, 1] > 110) & (hsv[:, :, 2] > 90)).astype(np.uint8) * 255
    for u0, v0, u1, v1 in UI_BOXES:
        m[int(v0 * h):int(v1 * h), int(u0 * w):int(u1 * w)] = 0
    out = np.zeros_like(m)
    segs = cv2.HoughLinesP(m, 1, np.pi / 360, 40, minLineLength=int(0.044 * w), maxLineGap=6)
    for x1, y1, x2, y2 in (segs.reshape(-1, 4) if segs is not None else []):
        if x2 != x1 and 0.68 <= abs((y2 - y1) / (x2 - x1)) <= 0.82:
            cv2.line(out, (int(x1), int(y1)), (int(x2), int(y2)), 255, 1)
    return out


def find(png: bytes) -> dict | None:
    """The red line as a convex hull in screen fractions, or None if it isn't visible."""
    import cv2
    import numpy as np
    keep, w, h = _mask(png)
    if keep is None:
        return None
    ys, xs = np.nonzero(keep)
    if len(xs) < MIN_LINE_PX:
        keep = _faint_mask(png)  # grass sceneries: the line is thin and barely redder than the ground
        ys, xs = np.nonzero(keep)
    if len(xs) < MIN_LINE_PX:
        return None
    pts = np.stack([xs, ys], axis=1).astype(np.int32)
    hull = cv2.convexHull(pts).reshape(-1, 2)
    if len(hull) < 3 or cv2.contourArea(hull) < 0.05 * w * h:  # a few stray pieces, not a base outline
        return None
    hull = [(float(x), float(y)) for x, y in hull]
    # Parts of the line hide under the banner, the troop bar and the countdown buttons. The line runs along the
    # two isometric axes, so fit the tightest diamond around what we see and add its hidden corners.
    dia = _diamond(xs.astype(float), ys.astype(float))
    extra = [(x, y) for x, y in dia if not visible(x / w, y / h)]
    hull = [(x / w, y / h) for x, y in hull + extra]
    return {"hull": hull, "diamond": [(x / w, y / h) for x, y in dia], "pixels": int(len(xs)), "w": w, "h": h}


# The 44x44 tile grid: (0,0) is the top corner, (44,0) the right, (44,44) the bottom, (0,44) the left corner.
# Each side of the base, as (start corner, end corner) indexes into the diamond [top, right, bottom, left]
# and the tile coordinate that runs along it.
_SIDES = {"top-right": (0, 1, "x"), "bottom-right": (1, 2, "y"), "bottom-left": (3, 2, "x"), "top-left": (0, 3, "y")}


def _side_target(line: dict, side: str, x: float, y: float) -> tuple[float, float] | None:
    """Where a drop planned at tile (x, y) on this side sits along the red line seen on screen: same share of the way
    along that side. (The camera is never exactly the scouting one: the line itself is the reliable reference.)"""
    if side not in _SIDES or not line.get("diamond"):
        return None
    i, j, axis = _SIDES[side]
    s = min(max((x if axis == "x" else y) / 44.0, 0.0), 1.0)
    (au, av), (bu, bv) = line["diamond"][i], line["diamond"][j]
    # spread the lanes over the part of this side you can tap, so they never pile up on one spot
    mid_u = sum(p[0] for p in line["diamond"]) / 4
    mid_v = sum(p[1] for p in line["diamond"]) / 4
    shown = [k / 50 for k in range(51)
             if visible(au + (bu - au) * k / 50 + (0.025 if au + bu > 2 * mid_u else -0.025),
                        av + (bv - av) * k / 50 + (0.04 if av + bv > 2 * mid_v else -0.04))]
    if shown:
        s = shown[0] + (shown[-1] - shown[0]) * (0.1 + 0.8 * s)
    return au + (bu - au) * s, av + (bv - av) * s


def _diamond(xs, ys, q: float = 0.002) -> list[tuple[float, float]]:
    """Corners (top, right, bottom, left) of the smallest isometric diamond around the line pixels.
    Its sides are y - kx = const and y + kx = const; k (the screen slope of the tile axes) is fitted."""
    import numpy as np
    best = None
    for k in np.arange(0.55, 1.0, 0.01):
        a0, a1 = np.quantile(ys - k * xs, [q, 1 - q])
        b0, b1 = np.quantile(ys + k * xs, [q, 1 - q])
        area = (a1 - a0) * (b1 - b0) / (2 * k)
        if best is None or area < best[0]:
            best = (area, k, a0, a1, b0, b1)
    _, k, a0, a1, b0, b1 = best

    def corner(a, b):
        return float((b - a) / (2 * k)), float((a + b) / 2)
    return [corner(a0, b0), corner(a0, b1), corner(a1, b1), corner(a1, b0)]


def _intersect(p1, p2, p3, p4):
    """Where line p1-p2 meets line p3-p4 (None if parallel)."""
    d = (p1[0] - p2[0]) * (p3[1] - p4[1]) - (p1[1] - p2[1]) * (p3[0] - p4[0])
    if abs(d) < 1e-9:
        return None
    a = p1[0] * p2[1] - p1[1] * p2[0]
    b = p3[0] * p4[1] - p3[1] * p4[0]
    return ((a * (p3[0] - p4[0]) - (p1[0] - p2[0]) * b) / d, (a * (p3[1] - p4[1]) - (p1[1] - p2[1]) * b) / d)


def _signed_dist(hull, x, y, aspect):
    """Distance (in screen-width units) from the hull edge: + outside, - inside. Hull is in screen fractions."""
    from app.deploy import _signed_dist as sd
    # work in a square space so 'margin' means the same distance in x and y
    return sd([(px, py / aspect) for px, py in hull], x, y / aspect)


def keep_outside(steps: list[dict], line: dict) -> int:
    """Move troop/hero/siege markers (u, v) outside the red line. Returns how many were moved."""
    from app.deploy import _hull
    aspect = line["w"] / line["h"]
    hull = _hull([(u, v / aspect) for u, v in line["hull"]])  # counter-clockwise, square space
    cx = sum(p[0] for p in hull) / len(hull)
    cy = sum(p[1] for p in hull) / len(hull)
    from app.deploy import _signed_dist as sd
    moved = 0
    for s in steps:
        if s.get("kind") == "spell" or s.get("u") is None:
            continue
        x, y = s["u"], s["v"] / aspect
        if sd(hull, x, y) >= MARGIN:
            continue
        base = math.atan2(y - cy, x - cx)
        best = None
        # the closest safe spot on the usable screen, searching every direction (straight out is tried first)
        for turn in range(0, 360, 15):
            a = base + math.radians(turn)
            px, py = x, y
            for step in range(1, 300):
                px, py = x + math.cos(a) * 0.004 * step, y + math.sin(a) * 0.004 * step
                if not visible(px, py * aspect):
                    continue  # off the usable screen here; keep going, it may come back into view
                if sd(hull, px, py) >= MARGIN:
                    d = math.hypot(px - x, py - y)
                    if best is None or d < best[0]:
                        best = (d, px, py)
                    break
        if best is None:
            continue  # nowhere safe on screen: leave it, the step text still says which side
        _, x, y = best
        s["u"] = round(x, 4)
        s["v"] = round(y * aspect, 4)
        s["moved_off_red"] = True
        moved += 1
    return moved


# Parts of the attack screen you cannot tap the battlefield through (screen fractions u0, v0, u1, v1):
# name/timer banner, troop bar, and the Surrender/Boost buttons shown during the 30 s countdown.
UI_BOXES = [(0.0, 0.0, 1.0, TOP_UI), (0.0, BOTTOM_UI - 0.02, 1.0, 1.0), (0.0, 0.69, 0.48, 1.0)]


def visible(u: float, v: float) -> bool:
    """A spot on the battlefield the player can actually tap (on screen, not under the game's buttons)."""
    if not (0.03 < u < 0.97 and 0.0 < v < 1.0):
        return False
    return not any(u0 <= u <= u1 and v0 <= v <= v1 for u0, v0, u1, v1 in UI_BOXES)


def _line_spots(line: dict) -> list[tuple[float, float]]:
    """Tappable spots just outside the red line, all the way round (screen fractions)."""
    from app.deploy import _hull
    from app.deploy import _signed_dist as sd
    aspect = line["w"] / line["h"]
    hull = _hull([(u, v / aspect) for u, v in line["hull"]])  # square space: same distance in x and y
    cx = sum(p[0] for p in hull) / len(hull)
    cy = sum(p[1] for p in hull) / len(hull)
    spots = []
    for i in range(len(hull)):
        (ax, ay), (bx, by) = hull[i], hull[(i + 1) % len(hull)]
        length = math.hypot(bx - ax, by - ay)
        if length < 1e-6:
            continue
        nx, ny = (by - ay) / length, -(bx - ax) / length
        mx, my = (ax + bx) / 2, (ay + by) / 2
        if nx * (mx - cx) + ny * (my - cy) < 0:
            nx, ny = -nx, -ny  # point away from the base
        for k in range(max(1, int(length / 0.004)) + 1):
            t = k / max(1, int(length / 0.004))
            px, py = ax + (bx - ax) * t + nx * MARGIN * 1.2, ay + (by - ay) * t + ny * MARGIN * 1.2
            if sd(hull, px, py) >= MARGIN * 0.9 and visible(px, py * aspect):
                spots.append((px, py * aspect))
    return spots


def snap_to_line(steps: list[dict], line: dict, side: str | None = None) -> int:
    """Put every troop/hero/siege marker where a player drops: just outside the red line, at the tappable spot
    closest to the planned one (planned spots can be deep in the grass, inside the base, or under the troop bar).
    With the attacked side known, the planned spot is first placed at the same share of the way along that side
    of the red line. Returns how many markers moved noticeably."""
    spots = _line_spots(line)
    if not spots:
        return keep_outside(steps, line)
    aspect = line["w"] / line["h"]
    moved = 0
    for s in steps:
        if s.get("kind") == "spell" or s.get("u") is None:
            continue
        on_side = _side_target(line, side, s["x"], s["y"]) if side and "x" in s else None
        u, v = on_side or (s["u"], s["v"])
        bu, bv = min(spots, key=lambda p: (p[0] - u) ** 2 + ((p[1] - v) / aspect) ** 2)
        if math.hypot(bu - u, (bv - v) / aspect) > 0.01:
            s["moved_off_red"] = True
            moved += 1
        s["u"], s["v"] = round(bu, 4), round(bv, 4)
    return moved


def keep_visible(steps: list[dict]) -> int:
    """No red line found: at least never put a marker under the troop bar / buttons / off screen
    (slide it toward the middle of the screen until it can be tapped)."""
    moved = 0
    for s in steps:
        if s.get("u") is None or visible(s["u"], s["v"]):
            continue
        u, v = s["u"], s["v"]
        for k in range(1, 101):
            nu, nv = u + (0.5 - u) * k / 100, v + (0.45 - v) * k / 100
            if visible(nu, nv):
                s["u"], s["v"] = round(nu, 4), round(nv, 4)
                s["moved_off_red"] = True
                moved += 1
                break
    return moved


def debug_image(png: bytes, steps: list[dict] | None = None) -> bytes:
    """The screenshot with the detected line (cyan), its hull (yellow) and the markers (green), for checking."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    keep, w, h = _mask(png)
    img[keep > 0] = (255, 255, 0)
    line = find(png)
    if line:
        from app.deploy import _hull
        poly = np.array([(u * w, v * h) for u, v in _hull(line["hull"])], np.int32)
        cv2.polylines(img, [poly], True, (0, 255, 255), 2)
        dia = np.array([(u * w, v * h) for u, v in line["diamond"]], np.int32)
        cv2.polylines(img, [dia], True, (255, 128, 0), 1)
    for u0, v0, u1, v1 in UI_BOXES:
        cv2.rectangle(img, (int(u0 * w), int(v0 * h)), (int(u1 * w) - 1, int(v1 * h) - 1), (80, 80, 80), 1)
    for s in steps or []:
        if s.get("u") is not None:
            c = (int(s["u"] * w), int(s["v"] * h))
            cv2.circle(img, c, 14, (0, 255, 0) if s.get("kind") != "spell" else (255, 0, 255), 3)
            cv2.putText(img, f"{s.get('t')}s {s.get('unit', '')[:12]}", (c[0] + 16, c[1] + 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", img)
    return io.BytesIO(buf.tobytes()).getvalue()
