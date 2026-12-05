"""Security and efficiency guards: file-name handling, response headers, and generous time bounds."""
import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app import village as vg
from app.analysis import analyze
from app.schemas import Village
from conftest import layout

BAD_NAMES = ["../../etc/passwd", "..\\..\\secret.json", "a/b.json", "x.json/../y.json", "name with spaces.json",
             "village_01.json%00.png", "x.py"]   # no "" here: no name means "capture the emulator", by design


@pytest.fixture
def client(monkeypatch):
    from app import capture
    monkeypatch.setattr(main, "get_llm", lambda: None)

    def no_screen(source=None):   # a test must never touch a real emulator
        raise capture.CaptureError("no screen in tests")
    monkeypatch.setattr(capture, "capture", no_screen)
    return TestClient(main.app)


@pytest.mark.parametrize("name", BAD_NAMES)
def test_village_file_names_are_whitelisted(client, name):
    r = client.post("/village/plan", json={"village_file": name})
    assert r.status_code in (400, 404)


@pytest.mark.parametrize("name", BAD_NAMES)
def test_screenshot_names_are_whitelisted_on_every_overlay_endpoint(client, name):
    for path, body in (("/village/upgrade-pick", {"image_files": [name]}),
                       ("/village/self-scout", {"home_file": name}),
                       ("/village/self-scout", {"build_files": [name]}),
                       ("/village/layout-guide", {"image_file": name, "village_file": "village_01.json"})):
        r = client.post(path, json=body)
        assert r.status_code in (400, 404, 422), (path, name, r.status_code)


def test_input_download_cannot_leave_the_inputs_folder(client):
    for url in ("/inputs/villages/..%2f..%2fREADME.md", "/inputs/layouts/..%5c..%5cLICENSE", "/inputs/secrets/x.json"):
        assert client.get(url).status_code in (400, 404)


def test_responses_carry_hardening_headers(client):
    h = client.get("/health").headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"


def test_status_never_returns_secrets(client, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaSyDoNotLeakThisKey0000000000000000")
    monkeypatch.setattr(config, "COC_API_KEY", "coc-secret-token-value")
    text = client.get("/status").text
    assert "AIzaSy" not in text and "coc-secret" not in text


# ---------- efficiency: bounds are far above the measured times (placement ~0.5 s, analysis ~5 ms),
# so they only trip on a real regression, not on a slow CI machine ----------

def _took(fn) -> float:
    t = time.perf_counter()
    fn()
    return time.perf_counter() - t


def test_building_placement_stays_fast():
    assert _took(lambda: vg.place(Village(town_hall=16))) < 6.0


def test_base_analysis_stays_fast():
    lay = layout("anti_ground_th16")
    assert _took(lambda: analyze(lay)) < 0.3


def test_ranking_a_long_build_list_stays_fast():
    v = Village(town_hall=16, resources={"gold": 9_000_000, "elixir": 9_000_000, "dark_elixir": 200_000})
    rows = [{"name": "Cannon", "level": 21, "cost": 1_000_000 + i, "resource": "gold", "hours": 10 + i, "box": [1, 1, 9, 9]}
            for i in range(60)]
    from datetime import datetime, timezone
    now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    assert _took(lambda: vg.rank_upgrade_rows(rows, v, now)) < 2.0
