"""Village Scout: reads the village state (export or official API) and memory, reports what is idle and when war is."""
from __future__ import annotations

from app import economy, memory

AGENT = "Village Scout"


def _hours(t: float, now: float) -> str:
    h = (t - now) / 3600
    return f"{h:.1f}h" if h < 48 else f"{h / 24:.1f} days"


def run(state: dict, ctx) -> dict:
    v: economy.VillageState = state["village"]
    say = lambda c, **kw: ctx.say(AGENT, "thought", c, mode="village", **kw)  # noqa: E731
    for n in v.notes:
        say(n)

    idle_b = [b.id for b in v.builders if not b.busy_until]
    busy = sorted((b for b in v.builders if b.busy_until), key=lambda b: b.busy_until)
    txt = f"TH{v.town_hall} village {v.name or v.tag}. Builders: {len(idle_b)} idle of {len(v.builders)}"
    if busy:
        txt += "; next free: " + ", ".join(f"{b.id} in {_hours(b.busy_until, v.now)} ({b.task})" for b in busy[:3])
    lab = v.lab
    txt += ". Laboratory: " + ("IDLE" if not lab or not lab.busy_until else
                               f"busy {_hours(lab.busy_until, v.now)} ({lab.task})") + "."
    say(txt)

    heroes = [u for u in v.units if u.kind == "hero"]
    if heroes:
        say("Heroes: " + ", ".join(f"{h.name} {h.level}/{h.max_level}" for h in heroes) + ".")
    if v.war.start:
        say(f"Next {v.war.type} war starts in {_hours(v.war.start, v.now)} ({economy.iso(v.war.start)}). "
            "Heroes upgrading during preparation or battle day cannot attack.")
    else:
        say("No war scheduled: hero upgrades are safe now.")
    if v.magic_items:
        say("Magic items: " + ", ".join(f"{n}x {k}" for k, n in v.magic_items.items() if n) + ".")
    for res, have in v.resources.items():
        cap = v.storage.get(res)
        if cap:
            say(f"{res.title()}: {have:,.0f} / {cap:,.0f} ({have / cap:.0%}).")

    # memory: compare with the last plan for this village
    last = memory.last_village_plan(v.tag or v.name) if (v.tag or v.name) else None
    hist: dict = {"last": None}
    if last:
        old = last.get("levels") or {}
        ups = [f"{n} {old[n]}→{u.level}" for u in v.units for n in [u.name] if n in old and u.level > old[n]]
        planned = [a["upgrade"]["name"] for a in (last.get("plan") or {}).get("assignments", [])
                   if a["start"] <= last["created"] + 60]
        not_done = [n for n in planned if not any(u.name == n and u.level > old.get(n, u.level) for u in v.units)]
        msg = f"Memory: last plan #{last['id']}."
        if ups:
            msg += " Levelled since then: " + ", ".join(ups[:6]) + "."
        if not_done:
            msg += " Still not started from last plan: " + ", ".join(not_done[:5]) + "."
        say(msg)
        hist = {"last": last["id"], "not_done": not_done}
    failed = memory.failed_army_units()
    if failed:
        top = sorted(failed.items(), key=lambda x: -x[1])[:4]
        say("Memory: units in your failed war attacks: " + ", ".join(f"{n} ({c}x)" for n, c in top)
            + ". The economist will level them first.")
    return {"history": hist, "failed_units": failed}
