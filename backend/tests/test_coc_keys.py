"""Automatic CoC API key per public IP via the developer portal (mocked portal + API)."""
import base64
import json

import httpx
import pytest

from app import coc_api, coc_keys, config


def token_for(ip: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(
        {"limits": [{"tier": "developer/silver", "type": "throttling"}, {"cidrs": [f"{ip}/32"], "type": "client"}]}
    ).encode()).decode().rstrip("=")
    return f"h.{payload}.s"


class Portal:
    """Fake developer.clashofclans.com + api.clashofclans.com sharing one 'current IP'."""

    def __init__(self, ip, keys=None):
        self.ip, self.keys, self.created, self.revoked = ip, list(keys or []), [], []

    def handler(self, req: httpx.Request):
        path = req.url.path
        if path == "/api/login":
            body = json.loads(req.content)
            if body["password"] != "pw":
                return httpx.Response(403, json={"error": "invalid"})
            return httpx.Response(200, json={"temporaryAPIToken": token_for(self.ip)})
        if path == "/api/apikey/list":
            return httpx.Response(200, json={"keys": self.keys})
        if path == "/api/apikey/create":
            b = json.loads(req.content)
            k = {"id": f"id{len(self.keys) + 1}", "name": b["name"], "cidrRanges": b["cidrRanges"],
                 "key": f"KEY-{b['cidrRanges'][0]}"}
            self.keys.append(k)
            self.created.append(k)
            return httpx.Response(200, json={"key": k})
        if path == "/api/apikey/revoke":
            kid = json.loads(req.content)["id"]
            self.keys = [k for k in self.keys if k["id"] != kid]
            self.revoked.append(kid)
            return httpx.Response(200, json={})
        if path.startswith("/v1/players/"):  # the real API checks key <-> caller IP
            key = req.headers["authorization"].split()[1]
            if key != f"KEY-{self.ip}":
                return httpx.Response(403, json={"reason": "accessDenied.invalidIp"})
            return httpx.Response(200, json={"name": "Bob", "townHallLevel": 12})
        return httpx.Response(404)


@pytest.fixture
def portal(monkeypatch):
    p = Portal("1.1.1.1")
    monkeypatch.setattr(config, "COC_DEV_EMAIL", "me@example.com")
    monkeypatch.setattr(config, "COC_DEV_PASSWORD", "pw")
    monkeypatch.setattr(config, "COC_API_KEY", "")
    coc_keys._cache.clear()
    real = httpx.Client

    def client(*a, **kw):
        kw.pop("timeout", None)
        return real(transport=httpx.MockTransport(p.handler))
    monkeypatch.setattr(httpx, "Client", client)
    return p


def test_ip_from_token():
    assert coc_keys.ip_from_token(token_for("203.0.113.7")) == "203.0.113.7"
    with pytest.raises(coc_keys.KeyManagerError):
        coc_keys.ip_from_token("garbage")


def test_creates_key_for_current_ip_and_uses_it(portal):
    assert coc_api.get_player("#2PP")["name"] == "Bob"
    assert [k["cidrRanges"] for k in portal.created] == [["1.1.1.1"]]
    coc_api.get_player("#2PP")  # cached: no new key
    assert len(portal.created) == 1


def test_wifi_change_gets_new_key_and_revokes_old(portal):
    coc_api.get_player("#2PP")
    portal.ip = "2.2.2.2"  # new network
    assert coc_api.get_player("#2PP")["name"] == "Bob"
    assert [k["cidrRanges"][0] for k in portal.keys] == ["2.2.2.2"]
    assert portal.revoked == ["id1"]


def test_reuses_existing_key_for_same_ip(portal):
    portal.keys = [{"id": "x", "name": config.COC_KEY_NAME, "cidrRanges": ["1.1.1.1"], "key": "KEY-1.1.1.1"}]
    coc_api.get_player("#2PP")
    assert portal.created == []


def test_never_deletes_keys_it_did_not_create(portal):
    portal.keys = [{"id": f"u{i}", "name": f"yours{i}", "cidrRanges": ["9.9.9.9"], "key": "k"} for i in range(10)]
    with pytest.raises(coc_api.CocAuthError, match="10 keys"):
        coc_api.get_player("#2PP")
    assert portal.revoked == []


def test_bad_password(portal, monkeypatch):
    monkeypatch.setattr(config, "COC_DEV_PASSWORD", "nope")
    with pytest.raises(coc_api.CocAuthError, match="login failed"):
        coc_api.get_player("#2PP")


def test_without_credentials_static_key_is_used(monkeypatch):
    monkeypatch.setattr(config, "COC_DEV_EMAIL", "")
    monkeypatch.setattr(config, "COC_API_KEY", "static")
    assert coc_keys.current_key() == "static"
