"""Automatic Clash of Clans API key for whatever IP you are on right now.

Supercell binds every API key to fixed IPs, so one key can't work everywhere. Instead we log in to your
developer.clashofclans.com account (COC_DEV_EMAIL / COC_DEV_PASSWORD in backend/.env), read your current
public IP from the login reply, and reuse or create a key for exactly that IP. Old keys this app created
for other IPs are revoked, so the account stays under its 10-key limit. No VPN, no hosting, no IP service.

This is the same developer-portal flow used by the cocapi and coc.py libraries. The password is only
sent to developer.clashofclans.com and is never logged or cached; only the resulting key is cached.
"""
from __future__ import annotations

import base64
import json
import threading
import time

import httpx

from app import config

PORTAL = "https://developer.clashofclans.com/api"
MAX_KEYS = 10
_lock = threading.Lock()
_cache: dict = {}   # {"key": ..., "ip": ...}


class KeyManagerError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(config.COC_DEV_EMAIL and config.COC_DEV_PASSWORD)


def _cache_file():
    return config.CACHE_DIR / "coc_key.json"


def _load_cache() -> dict:
    if not _cache:
        try:
            _cache.update(json.loads(_cache_file().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return _cache


def _save_cache(key: str, ip: str) -> None:
    _cache.clear()
    _cache.update({"key": key, "ip": ip, "at": time.time()})
    try:
        _cache_file().parent.mkdir(parents=True, exist_ok=True)
        _cache_file().write_text(json.dumps(_cache), encoding="utf-8")
    except OSError:
        pass


def ip_from_token(token: str) -> str:
    """The login reply's temporary token is a JWT whose 'limits' contain the caller's public IP."""
    try:
        payload = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8"))
        for lim in data.get("limits", []):
            for cidr in lim.get("cidrs") or []:
                return cidr.split("/")[0]
    except (IndexError, ValueError, AttributeError):
        pass
    raise KeyManagerError("could not read your public IP from the developer portal login")


def refresh(client: httpx.Client | None = None) -> str:
    """Log in, find/create a key for the current IP, revoke this app's keys for old IPs. Returns the key."""
    if not enabled():
        raise KeyManagerError("set COC_DEV_EMAIL and COC_DEV_PASSWORD in backend/.env for automatic keys")
    own = client is None
    c = client or httpx.Client(timeout=20)
    try:
        r = c.post(f"{PORTAL}/login", json={"email": config.COC_DEV_EMAIL, "password": config.COC_DEV_PASSWORD})
        if r.status_code != 200:
            raise KeyManagerError(f"developer portal login failed ({r.status_code}): check COC_DEV_EMAIL / COC_DEV_PASSWORD")
        ip = ip_from_token(r.json().get("temporaryAPIToken", ""))

        keys = c.post(f"{PORTAL}/apikey/list").json().get("keys", [])
        name = config.COC_KEY_NAME
        for k in keys:
            if k.get("name") == name and ip in (k.get("cidrRanges") or []):
                _save_cache(k["key"], ip)
                _revoke_stale(c, keys, ip)
                return k["key"]

        mine_old = [k for k in keys if k.get("name") == name]
        # make room: the account allows 10 keys; only ever delete keys this app created
        while len(keys) >= MAX_KEYS and mine_old:
            victim = mine_old.pop(0)
            c.post(f"{PORTAL}/apikey/revoke", json={"id": victim["id"]})
            keys = [k for k in keys if k["id"] != victim["id"]]
        if len(keys) >= MAX_KEYS:
            raise KeyManagerError("your developer account already has 10 keys; delete one at developer.clashofclans.com")
        r = c.post(f"{PORTAL}/apikey/create", json={
            "name": name, "description": f"auto key for {ip} ({time.strftime('%Y-%m-%d %H:%M')})",
            "cidrRanges": [ip], "scopes": ["clash"]})
        body = r.json() if r.status_code == 200 else {}
        key = (body.get("key") or {}).get("key")
        if not key:
            raise KeyManagerError(f"could not create an API key ({r.status_code}): {str(body)[:200]}")
        _save_cache(key, ip)
        _revoke_stale(c, keys, ip)
        return key
    except httpx.HTTPError as exc:
        raise KeyManagerError(f"network error talking to developer.clashofclans.com: {exc}") from exc
    finally:
        if own:
            c.close()


def _revoke_stale(c: httpx.Client, keys: list[dict], ip: str) -> None:
    for k in keys:
        if k.get("name") == config.COC_KEY_NAME and ip not in (k.get("cidrRanges") or []):
            try:
                c.post(f"{PORTAL}/apikey/revoke", json={"id": k["id"]})
            except httpx.HTTPError:
                pass


def current_key() -> str:
    """The key to use now: managed (cached, refreshed on demand) if credentials are set, else COC_API_KEY."""
    if not enabled():
        return config.COC_API_KEY
    with _lock:
        cached = _load_cache().get("key")
        return cached or refresh()


def on_invalid_ip() -> str | None:
    """Called after a 403 'invalid IP': your network changed. Get a key for the new IP (once)."""
    if not enabled():
        return None
    with _lock:
        _cache.clear()
        return refresh()
