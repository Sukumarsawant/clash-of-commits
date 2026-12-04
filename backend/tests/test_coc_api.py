import httpx
import pytest

from app import coc_api


def client(status, body=None):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(status, json=body or {})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_encode_tag():
    assert coc_api.encode_tag("#2pp") == "%232PP"
    assert coc_api.encode_tag("2PP") == "%232PP"


def test_success_encodes_hash_and_sends_bearer():
    c, seen = client(200, {"name": "Bob"})
    assert coc_api.get_player("#2PP", api_key="k", client=c) == {"name": "Bob"}
    assert seen["url"].endswith("/v1/players/%232PP")
    assert seen["auth"] == "Bearer k"


@pytest.mark.parametrize("status,exc", [(403, coc_api.CocAuthError), (404, coc_api.CocNotFound),
                                        (429, coc_api.CocRateLimited), (500, coc_api.CocApiError)])
def test_error_mapping(status, exc):
    c, _ = client(status)
    with pytest.raises(exc):
        coc_api.get_player("#2PP", api_key="k", client=c)


def test_missing_key():
    with pytest.raises(coc_api.CocAuthError):
        coc_api.get_player("#2PP", api_key="")


def test_403_includes_api_reason():
    c, _ = client(403, {"reason": "accessDenied.invalidIp", "message": "Invalid authorization: IP not allowed"})
    with pytest.raises(coc_api.CocAuthError, match="IP not allowed"):
        coc_api.get_player("#2PP", api_key="k", client=c)


def test_cached_fallback_when_api_fails():
    ok, _ = client(200, {"name": "Bob", "townHallLevel": 16})
    assert coc_api.get_player_cached("#2PP", api_key="k", client=ok) == ({"name": "Bob", "townHallLevel": 16}, "api")
    down, _ = client(500)
    assert coc_api.get_player_cached("#2PP", api_key="k", client=down)[1] == "cache"
    with pytest.raises(coc_api.CocApiError):
        coc_api.get_player_cached("#9QQ", api_key="k", client=down)


def test_bad_tag():
    with pytest.raises(ValueError):
        coc_api.encode_tag("#")
