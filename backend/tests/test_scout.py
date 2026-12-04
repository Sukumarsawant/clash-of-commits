"""Emulator scouting v0: capture -> vision -> agents -> DB -> 'Scouting completed' (no real emulator/Gemini)."""
import io
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import capture, config, main, memory, vision
from conftest import FakeLLM, layout
from test_vision import fake_detections

W, H = 1800, 1200


def png(w=W, h=H, color=(40, 120, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def scout_env(tmp_path, monkeypatch):
    shutil.copytree(config.INPUTS_DIR, tmp_path / "inputs")
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path / "inputs")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    truth = layout("anti_ground_th16")
    llm = FakeLLM({"vision": [fake_detections(truth, 22, (900, 80), W, H)]})
    monkeypatch.setattr(main, "get_llm", lambda: llm)
    monkeypatch.setattr(capture, "capture", lambda source=None: (png(), "window"))
    return llm


def test_scout_end_to_end(scout_env):
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        r = c.post("/scout", json={"attacker_file": "sample_attacker_th16.json"})
        assert r.status_code == 200, r.text
        body = r.json()
        events = [ws.receive_json() for _ in range(body["events"] + 2)]  # + started + completed
    assert body["image"].startswith("scout_") and body["capture_method"] == "window"
    assert (config.INPUTS_DIR / "bases" / body["image"]).exists()
    s = body["scenarios"][0]
    assert 0 < s["p3"] <= s["p2"] <= s["p1"] < 1
    assert body["summary"].startswith("Scouting completed") and "One star" in body["summary"]
    assert events[0]["content"].startswith("Scouting started")
    assert events[-1]["data"]["scouting_completed"] is True
    saved = memory.get_run(body["run_id"])
    assert saved["base_name"] == body["image"] and saved["scenarios"][0]["p1"] == s["p1"]
    assert scout_env.calls[0] == "vision"
    assert body["framing"]["zoom_fill"] is not None


def test_scout_needs_gemini(scout_env, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    r = TestClient(main.app).post("/scout", json={"attacker_file": "sample_attacker_th16.json"})
    assert r.status_code == 400 and "GEMINI_API_KEY" in r.json()["detail"]


def test_capture_failure_is_clear(scout_env, monkeypatch):
    def boom(source=None):
        raise capture.CaptureError("LDPlayer window not found. Is the emulator running?")
    monkeypatch.setattr(capture, "capture", boom)
    c = TestClient(main.app)
    assert c.post("/capture").status_code == 503
    r = c.post("/scout", json={"attacker_file": "sample_attacker_th16.json"})
    assert r.status_code == 503 and "LDPlayer" in r.json()["detail"]


def test_capture_endpoint_saves_png(scout_env):
    r = TestClient(main.app).post("/capture")
    assert r.status_code == 200 and (config.INPUTS_DIR / "bases" / r.json()["name"]).exists()


def test_adb_screencap_with_fake_adb(monkeypatch):
    monkeypatch.setattr(capture, "find_adb", lambda: "adb.exe")
    calls = []

    def runner(args, timeout=15):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=png(16, 9), stderr=b"")

    data = capture.adb_screencap("emulator-5554", runner=runner)
    assert data.startswith(b"\x89PNG") and calls[-1][-3:] == ["exec-out", "screencap", "-p"]


def test_adb_screencap_rejects_non_png(monkeypatch):
    monkeypatch.setattr(capture, "find_adb", lambda: "adb.exe")
    runner = lambda args, timeout=15: subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b"error: closed")  # noqa: E731
    with pytest.raises(capture.CaptureError, match="screencap failed"):
        capture.adb_screencap("emulator-5554", runner=runner)


def test_framing_flags_zoomed_in_and_cut_off():
    truth = layout("anti_ground_th16")
    good = vision.layout_from_detections(fake_detections(truth, 22, (900, 80), W, H), W, H, name="ok")
    assert vision.framing_report(good)["ok"], vision.framing_report(good)
    zoomed = vision.layout_from_detections(fake_detections(truth, 60, (900, -900), W, H), W, H, name="zoom")
    rep = vision.framing_report(zoomed)
    assert not rep["ok"] and any("zoomed in" in w for w in rep["warnings"])


def test_one_star_memory_migration(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE suggestions (id INTEGER PRIMARY KEY, run_id INTEGER, rank INTEGER, tactic_id TEXT,"
                " name TEXT, p3 REAL, p2 REAL, entry_side TEXT, army TEXT, spells TEXT, scenario TEXT)")
    con.commit()
    con.close()
    monkeypatch.setattr(config, "DB_PATH", db)
    cols = {r["name"] for r in memory.connect().execute("PRAGMA table_info(suggestions)")}
    assert "p1" in cols
