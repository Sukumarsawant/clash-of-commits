"""War Room overlay for LDPlayer 9: an always-on-top panel with a Start-scouting button.

    cd backend && .venv\\Scripts\\python overlay.py      (backend must be running on :8000)

Flow: open the enemy base in the game (war map -> scout), zoom fully out, press START SCOUTING.
The overlay hides itself, the backend takes a read-only screenshot of LDPlayer, the agents plan the
attack with your saved profile, the run is saved to the DB and the overlay says "Scouting completed".
It never clicks, taps or zooms inside the game.
"""
from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

import httpx

API = "http://localhost:8000"
DASHBOARD = "http://localhost:3000"
SETTINGS = Path(__file__).resolve().parents[1] / "data" / "overlay_settings.json"
NO_VILLAGE = "(read from screen)"
BG, FG, MUTED, ACCENT, OK, BAD = "#111827", "#f3f4f6", "#9ca3af", "#f59e0b", "#22c55e", "#ef4444"


def beep(ok: bool) -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK if ok else winsound.MB_ICONHAND)
    except Exception:  # noqa: BLE001 - sound is optional
        pass


def speak(text: str) -> None:
    """Windows text-to-speech via SAPI, in the background; silently skipped elsewhere."""
    import subprocess
    import sys
    if sys.platform != "win32":
        return
    safe = text.replace("'", " ").replace("\n", " ")[:400]
    cmd = ("Add-Type -AssemblyName System.Speech; "
           f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe}')")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-Command", cmd], creationflags=0x08000000)
    except OSError:
        pass


class Overlay:
    def __init__(self) -> None:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:  # noqa: BLE001
            pass
        self.root = tk.Tk()
        self.root.title("CoC War Room")
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.94)
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"430x800+{sw - 450}+40")
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.settings = self._load_settings()
        self._build()
        self.root.after(100, self._poll)
        self.root.after(300, self.refresh)

    # ---------- settings ----------
    def _load_settings(self) -> dict:
        try:
            return json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"army": "profile: sample_attacker_th16.json", "tag": "", "enemy_tag": "", "rules": "",
                    "source": "auto", "voice": True}

    def _save_settings(self) -> None:
        self.settings.update(village=self.village.get(), army=self.army.get(), tag=self.tag.get().strip(), enemy_tag=self.enemy.get().strip(),
                             rules=self.rules.get().strip(), source=self.source.get(), voice=bool(self.voice.get()))
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(self.settings, indent=1), encoding="utf-8")

    # ---------- UI ----------
    def _label(self, text, **kw):
        return tk.Label(self.root, text=text, bg=BG, fg=kw.pop("fg", MUTED), anchor="w", justify="left", **kw)

    def _build(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground="#1f2937", background="#1f2937", foreground=FG)
        pad = {"padx": 12, "sticky": "we"}
        self.root.columnconfigure(0, weight=1)
        tk.Label(self.root, text="⚔ CoC AI War Room", bg=BG, fg=ACCENT, font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, pady=(10, 0), **pad)
        self.status = self._label("checking backend…", font=("Segoe UI", 9))
        self.status.grid(row=1, column=0, **pad)

        self._label("Your army (filled profile / custom army):").grid(row=2, column=0, pady=(8, 0), **pad)
        self.army = ttk.Combobox(self.root, state="readonly", values=[])
        self.army.grid(row=3, column=0, **pad)
        self._label("…or your player tag (live from the CoC API, overrides the profile):").grid(row=4, column=0, **pad)
        self.tag = tk.Entry(self.root, bg="#1f2937", fg=FG, insertbackground=FG, relief="flat")
        self.tag.grid(row=5, column=0, **pad)
        self._label("Enemy player tag (optional, gives TH + heroes):").grid(row=6, column=0, **pad)
        self.enemy = tk.Entry(self.root, bg="#1f2937", fg=FG, insertbackground=FG, relief="flat")
        self.enemy.grid(row=7, column=0, **pad)
        self._label("Rules (comma separated), e.g. no air attacks, avoid lalo:").grid(row=8, column=0, **pad)
        self.rules = tk.Entry(self.root, bg="#1f2937", fg=FG, insertbackground=FG, relief="flat")
        self.rules.grid(row=9, column=0, **pad)

        vrow = tk.Frame(self.root, bg=BG)
        vrow.grid(row=16, column=0, pady=(0, 10), **pad)
        tk.Label(vrow, text="My village:", bg=BG, fg=MUTED).pack(side="left")
        self.village = ttk.Combobox(vrow, state="readonly", width=22, values=[NO_VILLAGE])
        self.village.pack(side="left", padx=4)
        self.def_btn = tk.Button(vrow, text="🛡 DEFENSE PLAN", command=self.defense, bg="#1d4ed8", fg=FG,
                                 relief="flat", font=("Segoe UI", 10, "bold"))
        self.def_btn.pack(side="left", padx=4)

        row = tk.Frame(self.root, bg=BG)
        row.grid(row=10, column=0, pady=(6, 0), **pad)
        tk.Label(row, text="Capture:", bg=BG, fg=MUTED).pack(side="left")
        self.source = ttk.Combobox(row, state="readonly", width=8, values=["auto", "adb", "window"])
        self.source.pack(side="left", padx=4)
        self.voice = tk.IntVar(value=1 if self.settings.get("voice", True) else 0)
        tk.Checkbutton(row, text="voice", variable=self.voice, bg=BG, fg=MUTED, selectcolor=BG,
                       activebackground=BG).pack(side="left", padx=8)

        self._label("1) War map → tap the enemy base to scout it\n"
                    "2) Zoom FULLY out (mouse wheel down / pinch) so the whole base is visible\n"
                    "3) Press START SCOUTING", fg=FG, font=("Segoe UI", 9)).grid(row=11, column=0, pady=(10, 4), **pad)
        self.btn = tk.Button(self.root, text="▶  START SCOUTING", command=self.start, bg=ACCENT, fg="black",
                             activebackground="#fbbf24", relief="flat", font=("Segoe UI", 13, "bold"), height=2)
        self.btn.grid(row=12, column=0, pady=4, **pad)
        self.banner = tk.Label(self.root, text="", bg=BG, fg=OK, font=("Segoe UI", 12, "bold"))
        self.banner.grid(row=13, column=0, **pad)

        self.out = tk.Text(self.root, bg="#0b1220", fg=FG, relief="flat", wrap="word", height=20,
                           font=("Consolas", 9))
        self.out.grid(row=14, column=0, pady=(4, 6), **pad)
        self.root.rowconfigure(14, weight=1)
        bar = tk.Frame(self.root, bg=BG)
        bar.grid(row=15, column=0, pady=(0, 10), **pad)
        tk.Button(bar, text="Open dashboard", command=lambda: webbrowser.open(DASHBOARD), bg="#374151", fg=FG,
                  relief="flat").pack(side="left")
        tk.Button(bar, text="Refresh", command=self.refresh, bg="#374151", fg=FG, relief="flat").pack(side="left", padx=6)

        self.tag.insert(0, self.settings.get("tag", ""))
        self.enemy.insert(0, self.settings.get("enemy_tag", ""))
        self.rules.insert(0, self.settings.get("rules", ""))
        self.source.set(self.settings.get("source", "auto"))

    def write(self, text: str, clear: bool = False) -> None:
        if clear:
            self.out.delete("1.0", "end")
        self.out.insert("end", text + "\n")
        self.out.see("end")

    # ---------- background work ----------
    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                getattr(self, f"_on_{kind}")(payload)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _bg(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def refresh(self) -> None:
        def work():
            try:
                with httpx.Client(timeout=10) as c:
                    st = c.get(f"{API}/status").json()
                    em = c.get(f"{API}/emulator/status").json()
                    inp = c.get(f"{API}/inputs").json()
                self.q.put(("status", (st, em, inp)))
            except httpx.HTTPError as exc:
                self.q.put(("status", exc))
        self._bg(work)

    def _on_status(self, payload) -> None:
        if isinstance(payload, Exception):
            self.status.config(text=f"● backend offline ({API}). Start uvicorn first.", fg=BAD)
            return
        st, em, inp = payload
        emu = ("adb " + ", ".join(em["adb_devices"])) if em["adb_devices"] else \
              ("window" if em["window_found"] else "not found")
        self.status.config(
            text=f"● backend ok   ● Gemini {'on' if st['gemini'] else 'OFF'}   ● CoC API {'on' if st['coc_api'] else 'off'}"
                 f"\n● LDPlayer: {emu}",
            fg=OK if st["gemini"] and emu != "not found" else ACCENT)
        values = [f"profile: {p}" for p in inp["profiles"]] + [f"army: {a}" for a in inp["armies"]]
        self.army.config(values=values)
        vals = [NO_VILLAGE] + inp.get("villages", [])
        self.village.config(values=vals)
        self.village.set(self.settings.get("village") if self.settings.get("village") in vals else vals[0])
        want = self.settings.get("army")
        self.army.set(want if want in values else (values[0] if values else ""))

    def _body(self) -> dict:
        body: dict = {"rules": [r.strip() for r in self.rules.get().split(",") if r.strip()],
                      "capture_source": self.source.get() or "auto"}
        if self.tag.get().strip():
            body["attacker_tag"] = self.tag.get().strip()
        else:
            kind, _, name = self.army.get().partition(": ")
            body["attacker_file" if kind == "profile" else "custom_army_file"] = name
        if self.enemy.get().strip():
            body["defender_tag"] = self.enemy.get().strip()
        return body

    def start(self) -> None:
        if self.busy:
            return
        if not self.army.get() and not self.tag.get().strip():
            self.write("Pick a profile or enter your tag first.", clear=True)
            return
        self._save_settings()
        self.busy = True
        self.btn.config(state="disabled", text="⏳  SCOUTING…")
        self.banner.config(text="")
        self.write("Capturing the emulator screen…", clear=True)
        body = self._body()
        self.root.withdraw()  # don't photograph ourselves
        self.root.after(250, lambda: self._bg(lambda: self._capture_then_scout(body)))

    def _capture_then_scout(self, body: dict) -> None:
        try:
            with httpx.Client(timeout=30) as c:
                r = c.post(f"{API}/capture", params={"source": body.pop("capture_source")})
            self.q.put(("show", None))
            if r.status_code != 200:
                raise RuntimeError(r.json().get("detail", r.text))
            cap = r.json()
            self.q.put(("log", f"Captured {cap['name']} via {cap['method']}. Agents are working…"))
            done = threading.Event()
            threading.Thread(target=self._follow_events, args=(done,), daemon=True).start()
            try:
                with httpx.Client(timeout=300) as c:
                    r = c.post(f"{API}/scout", json={**body, "image_file": cap["name"]})
            finally:
                done.set()
            if r.status_code != 200:
                raise RuntimeError(r.json().get("detail", r.text))
            self.q.put(("done", r.json()))
        except Exception as exc:  # noqa: BLE001 - show any failure in the panel
            self.q.put(("show", None))
            self.q.put(("fail", str(exc)))

    def _follow_events(self, done: threading.Event) -> None:
        """Show each agent step while the run is going, so a slow Gemini call is visible, not 'stuck'."""
        after = 0
        with httpx.Client(timeout=5) as c:
            while not done.wait(1.0):
                try:
                    r = c.get(f"{API}/events", params={"after": after}).json()
                except (httpx.HTTPError, ValueError):
                    continue
                after = r["next"]
                for e in r["events"]:
                    self.q.put(("log", f"[{e['agent']}] {e['content'][:160]}"))

    # ---------- defense plan (your own village) ----------
    def defense(self) -> None:
        """Open YOUR village in the game, zoom fully out, press DEFENSE PLAN: storages, builders, upgrade
        queue with war timing, and where every building should go (as text; the Android overlay draws it)."""
        if self.busy:
            return
        self._save_settings()
        self.busy = True
        self.def_btn.config(state="disabled", text="⏳ PLANNING…")
        self.banner.config(text="")
        self.write("Capturing your village…", clear=True)
        body: dict = {"rules": [r.strip() for r in self.rules.get().split(",") if r.strip()]}
        if self.tag.get().strip():
            body["player_tag"] = self.tag.get().strip()
        if self.village.get() and self.village.get() != NO_VILLAGE:
            body["village_file"] = self.village.get()
        source = self.source.get() or "auto"
        self.root.withdraw()
        self.root.after(250, lambda: self._bg(lambda: self._capture_then_defense(body, source)))

    def _capture_then_defense(self, body: dict, source: str) -> None:
        try:
            with httpx.Client(timeout=30) as c:
                r = c.post(f"{API}/capture", params={"source": source})
            self.q.put(("show", None))
            if r.status_code != 200:
                raise RuntimeError(r.json().get("detail", r.text))
            done = threading.Event()
            threading.Thread(target=self._follow_events, args=(done,), daemon=True).start()
            try:
                with httpx.Client(timeout=300) as c:
                    r = c.post(f"{API}/village/scout", json={**body, "image_file": r.json()["name"]})
            finally:
                done.set()
            if r.status_code != 200:
                raise RuntimeError(r.json().get("detail", r.text))
            self.q.put(("defense", r.json()))
        except Exception as exc:  # noqa: BLE001
            self.q.put(("show", None))
            self.q.put(("defense_fail", str(exc)))

    def _on_defense(self, r: dict) -> None:
        self.busy = False
        self.def_btn.config(state="normal", text="🛡 DEFENSE PLAN")
        self.banner.config(text="✔ Defense plan ready", fg=OK)
        self.write("", clear=True)
        for ln in r.get("lines", []):
            self.write(ln)
        self.out.see("1.0")
        beep(True)
        if self.voice.get():
            speak(r.get("summary", "Defense plan ready"))

    def _on_defense_fail(self, msg: str) -> None:
        self.busy = False
        self.def_btn.config(state="normal", text="🛡 DEFENSE PLAN")
        self.banner.config(text="Defense plan failed", fg=BAD)
        self.write("ERROR: " + msg)
        beep(False)

    def _on_show(self, _):
        self.root.deiconify()
        self.root.attributes("-topmost", True)

    def _on_log(self, text):
        self.write(text)

    def _on_fail(self, msg):
        self.busy = False
        self.btn.config(state="normal", text="▶  START SCOUTING")
        self.banner.config(text="Scouting failed", fg=BAD)
        self.write("ERROR: " + msg)
        beep(False)

    def _on_done(self, r: dict) -> None:
        self.busy = False
        self.btn.config(state="normal", text="▶  START SCOUTING")
        self.banner.config(text="✔ Scouting completed", fg=OK)
        self.write(f"Run #{r['run_id']} saved · TH{r['analysis']['town_hall']} base · "
                   f"{len(r['layout']['defenses'])} buildings read · {r['tokens']} tokens", clear=True)
        en = r["analysis"].get("enemy")
        if en:
            heroes = ", ".join(f"{h['name']} {h['level']}" for h in en.get("heroes", []))
            self.write(f"Enemy: {en.get('name')} {en.get('tag')} · TH{en.get('town_hall')} · {heroes} (API)")
        for w in (r.get("framing") or {}).get("warnings", []):
            self.write("⚠ " + w)
        rep = r["analysis"].get("scout_report")
        if rep:  # Scout Critic: how much of the base we trust
            line = f"Scouting confidence {rep['confidence']:.0%}"
            if rep.get("rescouted"):
                line += " (after a second look)"
            if rep.get("missing") and not rep.get("trusted_source"):
                line += " · not seen: " + ", ".join(f"{n}× {k}" for k, n in rep["missing"].items())
            self.write(line)
        if not r["scenarios"]:
            self.write("\nNo approved plan. " + r.get("briefing", ""))
        for i, s in enumerate(r["scenarios"]):
            kind = "built for this base" if s.get("custom") else "proven preset"
            self.write(f"\n{i + 1}. {s['name']}  [{kind}]  (enter {s['entry_side']})")
            self.write(f"   1★ {s['p1']:.0%}   2★ {s['p2']:.0%}   3★ {s['p3']:.0%}")
            if s.get("notes"):
                self.write("   Why this base: " + s["notes"])
            if s.get("matchup"):  # + suits these defenses, - countered by them
                self.write("   Vs this base: " + ", ".join(
                    f"{k} {f:+.1f}" for k, f in sorted(s["matchup"].items(), key=lambda kv: -kv[1])))
            self.write("   Train: " + ", ".join(f"{n}× {k}" for k, n in s["army"].items()))
            self.write("   Spells: " + ", ".join(f"{n}× {k.replace(' Spell', '')}" for k, n in s["spells"].items())
                       + (f" · Siege: {s['siege']}" if s.get("siege") else ""))
            if i == 0:
                for p in s["phases"][:5]:
                    self.write(f"   [{p['t']:>3}s] {p['text']}")
            for w in s["warnings"][:2]:
                self.write("   ⚠ " + w)
        beep(True)
        if self.voice.get():
            speak(r.get("summary", "Scouting completed"))

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    Overlay().run()
