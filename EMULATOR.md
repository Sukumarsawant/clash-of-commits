# v0: scouting on LDPlayer 9

The flow: scout an enemy base in the game, press **START SCOUTING** on the overlay, and the War Room does the rest.
1. It takes a read-only screenshot of LDPlayer.
2. Gemini reads the base and converts it to the 44×44 tile grid. A zoom check warns if you're zoomed in or the base is cut off.
3. It loads your troops from your saved profile or your tag (API).
4. Scout → Tactician → Critic → Reviewer plan the attack: the army to train, spells, entry side, spell drops and timed steps, with **1★ / 2★ / 3★** chances.
5. It saves the run to SQLite (`data/warroom.db`).
6. It shows "✔ Scouting completed" and speaks the result in both the overlay and the dashboard.

**We never send input to the game.** No taps, no zoom gestures, no macros: Supercell's terms ban automation, and it's a project rule. **You zoom out yourself** (mouse wheel down in LDPlayer) before pressing the button. Our grid maths doesn't depend on zoom, and the zoom check tells you if the base was cut off.

## One-time setup
1. In `backend/.env`: `GEMINI_API_KEY`, plus `COC_API_KEY` if you use your tag. Check with `python scripts/check_env.py --live`.
2. LDPlayer 9 running, Clash of Clans open, window **not minimised**.
3. Optional, but more reliable: **LDPlayer → Settings → Other settings → ADB debugging → "Open local connection"**, then restart LDPlayer. Without ADB we grab the LDPlayer window. That works, but it briefly brings LDPlayer to the front.
   - `adb.exe` is found automatically in `D:\LDPlayer\LDPlayer9` or `C:\LDPlayer\LDPlayer9`. Otherwise set `LDPLAYER_ADB`.
4. Fill in your army: either a profile in `inputs/profiles/` (API JSON) or a custom army in `inputs/armies/`. Or just type your tag in the overlay.

## Run it
```bash
cd backend
.venv/Scripts/python -m uvicorn app.main:app --port 8000     # terminal 1
.venv/Scripts/python scripts/check_emulator.py               # 1) can we see LDPlayer? saves one capture
.venv/Scripts/python overlay.py                              # terminal 2: the overlay
cd ../frontend && npm run dev                                # optional: dashboard on :3000
```

## Test checklist on LDPlayer
| # | Do | Expect |
|---|---|---|
| 1 | `check_emulator.py` | `OK captured WxH via adb/window`, and the PNG in `inputs/bases/` shows the game |
| 2 | Overlay opens | Status line shows backend ok, Gemini on, LDPlayer `adb …` or `window` |
| 3 | War map → scout an enemy base → zoom fully out → **START SCOUTING** | Overlay hides about 1s, then shows "Agents are working…". The dashboard feed fills live |
| 4 | Wait for Gemini (~10–60s) | **✔ Scouting completed** with a beep and voice. The top 3 plans each show 1★/2★/3★, Train list, Spells, Siege, first steps |
| 5 | Scout while zoomed **in** | ⚠ "looks zoomed in…" or "building(s) at the screen edge" |
| 6 | Dashboard → Runs / DB | New run saved with `base_name = scout_<time>.png`. Record stars afterwards to train the estimates |
| 7 | Rule `no air attacks` in the overlay | Critic rejects (red on the dashboard) and the Tactician revises |

Without the emulator: `pytest tests/test_scout.py` covers the same flow with a fake capture and a fake Gemini.

## Known limits (v0)
- **Vision accuracy on real bases is not measured yet.** Label a few screenshots and run `scripts/eval_vision.py`.
- **Game data is approximate**, and TH17 buildings are missing.
- **Gemini overload:** models can return 503 or be retired. The overlay switches through `GEMINI_FALLBACK_MODELS`, retries overloaded ones once, and every call has a timeout (`LLM_TIMEOUT`, `LLM_VISION_TIMEOUT`).
