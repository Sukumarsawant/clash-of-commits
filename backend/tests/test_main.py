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
