from fastapi.testclient import TestClient
from io import BytesIO
from PIL import Image

from app import main

BODY = {"layout_file": "anti_ground_th16.json", "attacker_file": "sample_attacker_th16.json",
        "defender_file": "sample_defender_th16.json"}


def client():
    return TestClient(main.app)


def png_bytes():
    image = Image.new("RGB", (8, 8), "navy")
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def test_health_status_inputs():
    c = client()
    assert c.get("/health").json() == {"status": "ok"}
    st = c.get("/status").json()
    assert st["gemini"] is False and st["coc_api"] is False and "key" not in str(st).lower().replace("_key", "")
    inp = c.get("/inputs").json()
    assert "anti_air_th16.json" in inp["layouts"] and "sample_attacker_th16.json" in inp["profiles"]


def test_run_streams_events_and_returns_scenarios():
    with client() as c, c.websocket_connect("/ws") as ws:
        r = c.post("/run", json={**BODY, "rules": ["no air attacks"]})
        assert r.status_code == 200, r.text
        body = r.json()
        events = [ws.receive_json() for _ in range(body["events"])]
    assert body["approved"] and body["scenarios"] and body["run_id"]
    assert sum(e["rejected"] for e in events) == 1
    assert events[1]["agent"] == "Scout"
    assert any(e["agent"] == "Scout" and e["data"] and "analysis" in e["data"] for e in events)


def test_events_polling():
    c = client()
    c.post("/run", json=BODY)
    first = c.get("/events").json()
    assert first["events"][0]["agent"] == "System" and first["running"] is False
    assert c.get(f"/events?after={first['next']}").json()["events"] == []


def test_outcome_roundtrip_and_validation():
    c = client()
    body = c.post("/run", json=BODY).json()
    sid = body["scenarios"][0]["id"]
    ok = c.post(f"/runs/{body['run_id']}/outcome", json={"scenario_id": sid, "stars": 2, "destruction": 87})
    assert ok.status_code == 200 and ok.json()["stats"]["n"] == 1
    assert c.post(f"/runs/{body['run_id']}/outcome",
                  json={"scenario_id": "not_suggested", "stars": 2, "destruction": 50}).status_code == 400
    assert c.post("/runs/9999/outcome", json={"scenario_id": sid, "stars": 2, "destruction": 50}).status_code == 404
    assert c.get("/runs").json()[0]["id"] == body["run_id"]


def test_custom_army_run():
    c = client()
    r = c.post("/run", json={"layout_file": "anti_air_th16.json", "custom_army_file": "custom_qc_hybrid.json"})
    assert r.status_code == 200 and r.json()["scenarios"][0]["id"] == "qc_hybrid"


def test_bad_inputs(tmp_path, monkeypatch):
    import shutil
    from app import config
    shutil.copytree(config.INPUTS_DIR, tmp_path / "inputs")
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path / "inputs")
    c = client()
    assert c.post("/run", json={"layout_file": "nope.json", "attacker_file": "sample_attacker_th16.json"}).status_code == 404
    assert c.post("/run", json={"layout_file": "..%2Fx.json", "attacker_file": "a.json"}).status_code == 400
    assert c.post("/run", json={"layout_file": "anti_air_th16.json"}).status_code == 400  # no attacker
    # screenshot without a Gemini key -> clear 400, not a crash
    r = c.post("/upload", files={"file": ("shot.png", png_bytes(), "image/png")})
    assert r.status_code == 200
    r = c.post("/run", json={"image_file": "shot.png", "attacker_file": "sample_attacker_th16.json"})
    assert r.status_code == 400 and "GEMINI_API_KEY" in r.json()["detail"]
    assert c.post("/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 400


def test_upload_lands_in_inputs(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    r = client().post("/upload", files={"file": ("my base!.png", png_bytes(), "image/png")})
    assert r.json()["name"] == "my_base_.png" and (tmp_path / "bases" / "my_base_.png").exists()


def test_upload_rejects_invalid_and_mismatched_images():
    c = client()
    assert c.post("/upload", files={"file": ("fake.png", b"not an image", "image/png")}).status_code == 400
    assert c.post("/upload", files={"file": ("fake.jpg", png_bytes(), "image/jpeg")}).status_code == 400


def test_websocket_rejects_untrusted_origin():
    with client() as c:
        try:
            with c.websocket_connect("/ws", headers={"origin": "https://attacker.example"}):
                assert False, "untrusted WebSocket origin should be rejected"
        except Exception:
            pass


def test_cancel_stops_a_running_scout_and_next_run_works(monkeypatch):
    import threading
    import time
    from app import config
    monkeypatch.setattr(config, "STEP_DELAY", 2.0)  # slow agents so there is something to cancel
    c = client()
    out = {}

    def go():
        out["r"] = c.post("/run", json=BODY)

    t = threading.Thread(target=go)
    t.start()
    time.sleep(1.0)
    t0 = time.time()
    assert c.post("/cancel").json() == {"cancelled": True}
    t.join(5)
    assert not t.is_alive() and out["r"].status_code == 409 and time.time() - t0 < 3
    monkeypatch.setattr(config, "STEP_DELAY", 0)
    time.sleep(2.5)  # let the orphaned thread reach its checkpoint
    assert c.post("/run", json=BODY).status_code == 200
