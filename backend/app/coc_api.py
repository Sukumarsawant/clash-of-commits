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

from app import config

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
    key = api_key if api_key is not None else config.COC_API_KEY
    if not key:
        raise CocAuthError("COC_API_KEY is not set (backend/.env)")
    url = f"{BASE_URL}/players/{encode_tag(tag)}"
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
        raise CocAuthError("403: key invalid or this IP is not allowed for the key. " + detail, 403)
    if resp.status_code == 404:
        raise CocNotFound(f"404: player {tag} not found", 404)
    if resp.status_code == 429:
        raise CocRateLimited("429: rate limited by CoC API, slow down", 429)
    raise CocApiError(f"unexpected status {resp.status_code}. {detail}", resp.status_code)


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
