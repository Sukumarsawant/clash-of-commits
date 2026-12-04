import base64

from fastapi.testclient import TestClient

from app import config, main


def test_health():
    assert TestClient(main.app).get("/health").json() == {"status": "ok"}


def test_run_streams_events_over_ws(monkeypatch):
    monkeypatch.setattr(config, "STEP_DELAY", 0)
    with TestClient(main.app) as client:
        with client.websocket_connect("/ws") as ws:
            r = client.post("/run")
            assert r.status_code == 200 and r.json()["approved"] is True
            events = [ws.receive_json() for _ in range(r.json()["events"])]
    assert [e["agent"] for e in events][0] == "System"
    assert sum(1 for e in events if e["rejected"]) == 1


def test_run_unknown_base():
    assert TestClient(main.app).post("/run?base=nope").status_code == 404


def test_run_rejects_path_traversal():
    assert TestClient(main.app).post("/run?base=..%2Fx").status_code == 400


def test_analyze_screen_stub_and_ws(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    # 1x1 JPEG-like bytes encoded as base64 data URL
    b64 = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0test").decode()
    with TestClient(main.app) as client:
        with client.websocket_connect("/ws") as ws:
            r = client.post("/analyze-screen", json={"image_base64": b64, "mode": "battle"})
            assert r.status_code == 200
            body = r.json()
            assert body["analyzer"] == "demo-stub"
            assert body["approved"] is True
            assert len(body["entities"]) >= 1
            assert len(body["targets"]) >= 1
            events = [ws.receive_json() for _ in range(body["events"])]
    assert [e["agent"] for e in events][0] == "System"
    assert events[-1]["content"] == "Screen analysis finished"


def test_analyze_screen_rejects_bad_base64():
    r = TestClient(main.app).post("/analyze-screen", json={"image_base64": "!!!not-base64!!!"})
    assert r.status_code == 400
