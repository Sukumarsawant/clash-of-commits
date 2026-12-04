"""Scout Critic, deterministic part: does the base reading make sense for this Town Hall?

Checks a BaseLayout against data/gamedata/th_caps.json and fixes what is safe to fix:
  - buildings this Town Hall cannot have yet (misread type)        -> dropped
  - more of a building than this Town Hall allows                   -> lowest-confidence extras dropped
  - two detections of the same building on top of each other       -> lower-confidence one dropped
  - a level above this Town Hall's cap                              -> clamped
  - no level read                                                   -> typical level for the TH assumed (counted)
and reports what it cannot fix: buildings a base of this TH should have but that were not seen.
Hidden Teslas are not shown on the war scout screen, so they are never reported missing.
"""
from __future__ import annotations

import math

from app import gamedata
from app.schemas import BaseLayout, ScoutReport

# how much a missing building of this type matters for planning (others count 0.3)
KEY_WEIGHT = {"AirDefense": 1.0, "InfernoTower": 1.0, "Scattershot": 1.0, "EagleArtillery": 1.0, "Monolith": 1.0,
              "XBow": 0.8, "BombTower": 0.7, "WizardTower": 0.6, "AirSweeper": 0.6, "TownHall": 1.0, "ClanCastle": 0.8}
NOT_VISIBLE_IN_SCOUT = {"HiddenTesla"}
RESCOUT_BELOW = 0.6  # a screenshot reading under this confidence is worth one more look


def _group_of(btype: str) -> str:
    for head, members in gamedata.merge_groups().items():
        if btype in members:
            return head
    return btype


def _expected_in_group(head: str, th: int, seen: dict[str, int]) -> int | None:
    """Expected buildings in a merge group: each merged building replaces two of the originals."""
    members = gamedata.merge_groups().get(head)
    if not members:
        return gamedata.expected_count(head, th)
    base = gamedata.expected_count(head, th)
    if base is None:
        return None
    merged = sum(seen.get(m, 0) for m in members if m != head)
    return base - merged


def review(layout: BaseLayout) -> tuple[BaseLayout, ScoutReport]:
    th = layout.town_hall
    trusted = layout.source == "json"
    rep = ScoutReport(trusted_source=trusted)
    defs = list(layout.defenses)
    known = set(gamedata.th_buildings())

    def issue(sev: str, msg: str) -> None:
        rep.issues.append({"severity": sev, "message": msg})

    # 1. buildings not unlocked at this Town Hall: a misread type
    keep = []
    for d in defs:
        exp = gamedata.expected_count(d.type, th) if d.type in known else None
        if exp == 0:
            rep.extra[d.type] = rep.extra.get(d.type, 0) + 1
            rep.fixes.append(f"dropped {d.type} at ({d.x:.0f},{d.y:.0f}): TH{th} cannot have it (misread?)")
            continue
        keep.append(d)
    defs = keep

    # 2. the same building detected twice (centres closer than a tile and a half)
    keep = []
    for d in sorted(defs, key=lambda d: -d.confidence):
        if any(k.type == d.type and math.hypot(k.x - d.x, k.y - d.y) < 1.5 for k in keep):
            rep.fixes.append(f"dropped a duplicate {d.type} at ({d.x:.0f},{d.y:.0f})")
            continue
        keep.append(d)
    order = {id(d): i for i, d in enumerate(layout.defenses)}
    defs = sorted(keep, key=lambda d: order[id(d)])

    # 3. more than the Town Hall allows: keep the most confident ones
    for btype in sorted({d.type for d in defs}):
        cap = gamedata.expected_count(btype, th) if btype in known else None
        if btype in gamedata.merge_groups():  # originals: cap shrinks with each merged building present
            cap = _expected_in_group(btype, th, _counts(defs))
        mine = [d for d in defs if d.type == btype]
        if cap is not None and len(mine) > cap:
            drop = sorted(mine, key=lambda d: d.confidence)[:len(mine) - cap]
            ids = {id(d) for d in drop}
            defs = [d for d in defs if id(d) not in ids]
            rep.extra[btype] = rep.extra.get(btype, 0) + len(drop)
            rep.fixes.append(f"dropped {len(drop)} extra {btype}: TH{th} has at most {cap}")

    # 4. levels: clamp to the Town Hall cap, count what we had to assume
    fixed = []
    for d in defs:
        mx = gamedata.max_level_at(d.type, th)
        if d.level and mx and d.level > mx:
            rep.fixes.append(f"{d.type} level {d.level} is above the TH{th} cap; using {mx}")
            d = d.model_copy(update={"level": mx})
        if d.level:
            rep.read_levels += 1
        elif d.type in gamedata.defenses() and gamedata.typical_level(d.type, th):
            rep.estimated_levels += 1
        fixed.append(d)
    defs = fixed

    # 5. what a base of this TH should have but we did not see
    seen = _counts(defs)
    groups: dict[str, int] = {}
    for b, n in seen.items():
        groups[_group_of(b)] = groups.get(_group_of(b), 0) + n
    miss_w = total_w = 0.0
    for btype in known:
        if btype in NOT_VISIBLE_IN_SCOUT or _group_of(btype) != btype:
            continue
        exp = _expected_in_group(btype, th, seen)
        if not exp:
            continue
        w = KEY_WEIGHT.get(btype, 0.3)
        total_w += w * exp
        got = groups.get(btype, 0)
        if got < exp:
            rep.missing[btype] = exp - got
            miss_w += w * (exp - got)
    if "TownHall" in rep.missing:
        issue("block", "no Town Hall found: the reading is unreliable (is this the scout screen?)")
    key_missing = {k: v for k, v in rep.missing.items() if KEY_WEIGHT.get(k, 0) >= 0.6 and k != "TownHall"}
    if key_missing:
        what = ", ".join(f"{v}x {k}" for k, v in sorted(key_missing.items()))
        if trusted:
            issue("warn", f"layout lists fewer than a full TH{th}: {what} (rushed base or partial layout)")
        else:
            issue("warn", f"not seen on the screenshot: {what} (off screen, misread or not built). "
                          "Plans that walk into these may be harder than shown")

    # 6. confidence in the reading
    low = sum(1 for d in defs if d.confidence < 0.5)
    low_share = low / len(defs) if defs else 1.0
    lvl_share = rep.read_levels / max(1, rep.read_levels + rep.estimated_levels)
    conf = 1.0 - 0.6 * (miss_w / total_w if total_w else 0) - 0.25 * low_share - 0.03 * len(rep.extra)
    if not trusted:
        conf -= 0.1 * (1 - lvl_share)  # levels guessed from TH, not read
    if "TownHall" in rep.missing:
        conf -= 0.3
    rep.confidence = round(max(0.0, min(1.0, conf)), 2)
    if low:
        issue("warn", f"{low} building(s) read with low confidence")
    if rep.estimated_levels and not trusted:
        issue("warn", f"{rep.estimated_levels} defense level(s) not readable: assumed typical TH{th} levels")
    return layout.model_copy(update={"defenses": defs}), rep


def _counts(defs) -> dict[str, int]:
    out: dict[str, int] = {}
    for d in defs:
        out[d.type] = out.get(d.type, 0) + 1
    return out


def rescout_hint(rep: ScoutReport, th: int) -> str:
    """What to tell the vision model on a second look."""
    parts = []
    if rep.missing:
        parts.append("The first reading missed buildings a TH%d base should have: %s. Look again carefully, "
                     "including the base edges and buildings partly hidden behind others."
                     % (th, ", ".join(f"{v}x {k}" for k, v in sorted(rep.missing.items()))))
    if rep.extra:
        parts.append("It also reported buildings TH%d cannot have (%s): check those types."
                     % (th, ", ".join(sorted(rep.extra))))
    return " ".join(parts)


def unseen_pressure(rep: ScoutReport | None, path: str) -> tuple[float, list[str]]:
    """Share of path-relevant key defenses that were expected but unseen (0 = none). Only for screenshots."""
    if rep is None or rep.trusted_source or not rep.missing:
        return 0.0, []
    table = gamedata.defenses()
    hit, names = 0.0, []
    for btype, n in rep.missing.items():
        info = table.get(btype)
        if not info or KEY_WEIGHT.get(btype, 0) < 0.6:
            continue
        if info["targets"] in ("both", path):
            hit += KEY_WEIGHT[btype] * n
            names.append(f"{n}x {btype}")
    return min(1.0, hit / 4), names
