"""Read-only client for the official Clash of Clans API.

Only `GET /v1/players/{tag}` is used. It returns TH level, troops, spells, heroes and hero
equipment with levels. It does NOT return buildings, defense levels or base layouts:
those come from the screenshot (vision.py).
Auth is `Authorization: Bearer <key>`; the key only works from the IPs you listed for it.
"""
from __future__ import annotations

import json
from urllib.parse import quote

import httpx

from app import coc_keys, config

BASE_URL = "https://api.clashofclans.com/v1"


class CocApiError(Exception):
    kind = "error"

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class CocAuthError(CocApiError):
    kind = "auth"


class CocNotFound(CocApiError):
    kind = "not_found"


class CocRateLimited(CocApiError):
    kind = "rate_limited"


def clean_tag(tag: str) -> str:
    clean = tag.strip().upper().lstrip("#").replace("O", "0")  # tags never contain the letter O
    if not clean or not clean.isalnum():
        raise ValueError(f"invalid player tag: {tag!r}")
    return clean


def encode_tag(tag: str) -> str:
    """'#2pp' / '2PP' -> '%232PP' (the '#' must be URL-encoded)."""
    return quote("#" + clean_tag(tag), safe="")


def _api_message(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        return body.get("message") or body.get("reason") or ""
    except ValueError:
        return ""


def get_player(tag: str, *, api_key: str | None = None, client: httpx.Client | None = None) -> dict:
    return _get(f"/players/{encode_tag(tag)}", f"player {tag}", api_key=api_key, client=client)


def _get(path: str, what: str, *, api_key: str | None = None, client: httpx.Client | None = None,
         _retried: bool = False) -> dict:
    managed = api_key is None and coc_keys.enabled()
    try:
        key = api_key if api_key is not None else coc_keys.current_key()
    except coc_keys.KeyManagerError as exc:
        raise CocAuthError(str(exc)) from exc
    if not key:
        raise CocAuthError("no CoC API key: set COC_DEV_EMAIL + COC_DEV_PASSWORD (automatic) or COC_API_KEY in backend/.env")
    url = f"{BASE_URL}{path}"
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    own = client is None
    client = client or httpx.Client(timeout=10)
    try:
        resp = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise CocApiError(f"network error calling CoC API: {exc}") from exc
    finally:
        if own:
            client.close()
    if resp.status_code == 200:
        return resp.json()
    detail = _api_message(resp)
    if resp.status_code == 403:
        if managed and not _retried:  # Wi-Fi changed -> new public IP: get a key for it and try once more
            try:
                coc_keys.on_invalid_ip()
            except coc_keys.KeyManagerError as exc:
                raise CocAuthError(f"403 and automatic key refresh failed: {exc}", 403) from exc
            return _get(path, what, client=client if not own else None, _retried=True)
        raise CocAuthError("403: key invalid or this IP is not allowed for the key. " + detail
                           + " Tip: set COC_DEV_EMAIL/COC_DEV_PASSWORD for automatic keys.", 403)
    if resp.status_code == 404:
        raise CocNotFound(f"404: {what} not found", 404)
    if resp.status_code == 429:
        raise CocRateLimited("429: rate limited by CoC API, slow down", 429)
    raise CocApiError(f"unexpected status {resp.status_code}. {detail}", resp.status_code)


ACTIVE_WAR = ("preparation", "inWar")


def _opponent_side(war: dict, clan_tag: str) -> list[dict] | None:
    """Members of the side that is NOT our clan, in a regular or CWL war JSON."""
    ours = "#" + clean_tag(clan_tag)
    clan, opp = war.get("clan", {}), war.get("opponent", {})
    if clan.get("tag") == ours:
        return opp.get("members", [])
    if opp.get("tag") == ours:
        return clan.get("members", [])
    return None


def war_roster(clan_tag: str, **kw) -> dict | None:
    """Enemy roster of our clan's current war (regular war, else CWL round), or None if not in war.

    Uses only documented endpoints: /clans/{tag}/currentwar, /clans/{tag}/currentwar/leaguegroup,
    /clanwarleagues/wars/{warTag}. Returns {"kind", "state", "enemy_clan", "members": [{tag,name,th,map_position}]}.
    """
    def members(raw: list[dict]) -> list[dict]:
        return sorted(({"tag": m.get("tag"), "name": m.get("name", ""), "th": m.get("townhallLevel"),
                        "map_position": m.get("mapPosition")} for m in raw),
                      key=lambda m: m["map_position"] or 99)

    tag = encode_tag(clan_tag)
    try:
        war = _get(f"/clans/{tag}/currentwar", f"war of clan {clan_tag}", **kw)
        if war.get("state") in ACTIVE_WAR:
            side = _opponent_side(war, clan_tag)
            if side is not None:
                return {"kind": "war", "state": war["state"], "enemy_clan": war.get("opponent", {}).get("name"),
                        "members": members(side)}
    except CocAuthError:
        raise
    except CocApiError:
        pass  # private war log etc.: try CWL
    try:
        group = _get(f"/clans/{tag}/currentwar/leaguegroup", f"CWL group of clan {clan_tag}", **kw)
    except CocNotFound:
        return None
    found = None  # prefer the battle-day war (inWar) over tomorrow's (preparation)
    for rnd in reversed(group.get("rounds", [])):
        for wt in rnd.get("warTags", []):
            if not wt or wt == "#0":
                continue
            war = _get(f"/clanwarleagues/wars/{encode_tag(wt)}", f"CWL war {wt}", **kw)
            side = _opponent_side(war, clan_tag)
            if side is None or war.get("state") not in ACTIVE_WAR:
                continue
            enemy = war["opponent"] if war["clan"].get("tag") == "#" + clean_tag(clan_tag) else war["clan"]
            hit = {"kind": "cwl", "state": war["state"], "enemy_clan": enemy.get("name"), "members": members(side)}
            if war["state"] == "inWar":
                return hit
            found = found or hit
            break  # our clan has one war per round
    return found


def war_schedule(clan_tag: str, **kw) -> dict | None:
    """Times of our clan's current war (regular, else CWL): {type, state, prep_start, battle_start, battle_end}
    in the API's time format, or None when not in a war."""
    tag = encode_tag(clan_tag)

    def times(war: dict, kind: str) -> dict:
        return {"type": kind, "state": war.get("state"), "prep_start": war.get("preparationStartTime"),
                "battle_start": war.get("startTime"), "battle_end": war.get("endTime")}
    try:
        war = _get(f"/clans/{tag}/currentwar", f"war of clan {clan_tag}", **kw)
        if war.get("state") in ACTIVE_WAR:
            return times(war, "regular")
    except CocAuthError:
        raise
    except CocApiError:
        pass
    try:
        group = _get(f"/clans/{tag}/currentwar/leaguegroup", f"CWL group of clan {clan_tag}", **kw)
    except CocNotFound:
        return None
    for rnd in group.get("rounds", []):  # the earliest round not finished yet
        for wt in rnd.get("warTags", []):
            if not wt or wt == "#0":
                continue
            war = _get(f"/clanwarleagues/wars/{encode_tag(wt)}", f"CWL war {wt}", **kw)
            if _opponent_side(war, clan_tag) is not None and war.get("state") in ACTIVE_WAR:
                out = times(war, "CWL")
                out["battle_end"] = None  # CWL runs 7 rounds: let the planner extend the window
                return out
    return None


def get_player_cached(tag: str, **kw) -> tuple[dict, str]:
    """Live call, saved to data/cache; if the API fails, fall back to the last saved copy.
    Returns (player_json, "api" | "cache")."""
    path = config.CACHE_DIR / "players" / f"{clean_tag(tag)}.json"
    try:
        data = get_player(tag, **kw)
    except CocApiError:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8")), "cache"
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return data, "api"
