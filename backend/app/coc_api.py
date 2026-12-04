"""Thin client for the official Clash of Clans API (read-only).

Only `GET /v1/players/{tag}` is implemented. Auth is `Authorization: Bearer <key>`;
the key is bound to the caller's public IP (403 usually means wrong key or IP).
"""
from __future__ import annotations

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


def encode_tag(tag: str) -> str:
    """'#2PP' / '2pp' -> '%232PP' (the '#' must be URL-encoded)."""
    clean = tag.strip().upper().lstrip("#")
    if not clean:
        raise ValueError("empty player tag")
    return quote("#" + clean, safe="")


def get_player(tag: str, *, api_key: str | None = None, client: httpx.Client | None = None) -> dict:
    key = api_key if api_key is not None else config.COC_API_KEY
    if not key:
        raise CocAuthError("COC_API_KEY is not set")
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
    if resp.status_code == 403:
        raise CocAuthError("403: invalid API key or request IP not whitelisted for this key", 403)
    if resp.status_code == 404:
        raise CocNotFound(f"404: player {tag} not found", 404)
    if resp.status_code == 429:
        raise CocRateLimited("429: rate limited by CoC API, slow down", 429)
    raise CocApiError(f"unexpected status {resp.status_code}", resp.status_code)
