# CoC AI War Room

A team of AI agents (Scout, Tactician, Critic, Reviewer) that reads an enemy Clash of Clans base and plans the attack. They debate the plan live and guide you through the raid. Decision support only: no game automation.

Stack: Python, FastAPI, LangGraph, Gemini (google-genai), SQLite, Next.js.
Read **PLAN.md** (what, why, how we test) and **AGENTS.md** (agent roles and rules for changing them).

## Setup

```bash
# backend
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # add GEMINI_API_KEY and COC_API_KEY
python scripts/check_env.py       # shows what's configured; add --live to test the keys
pytest                            # 40 tests, no keys or network needed
uvicorn app.main:app --reload --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev                       # http://localhost:3000
```
Point your editor at `backend/.venv` as the Python interpreter.

On Windows, if `next` fails with "Failed to load SWC binary", run `npm i --no-save @next/swc-win32-x64-msvc@16.5.0`.

### API keys
- **Gemini:** https://aistudio.google.com/apikey → `GEMINI_API_KEY`. Without a key everything still runs in deterministic mode, except reading screenshots.
- **Clash of Clans:** https://developer.clashofclans.com → create a key for your **current public IP** → `COC_API_KEY`. New network = new key. A 403 error message tells you which IP the API saw.

## Try it
1. Open http://localhost:3000.
2. Choose base `anti_ground_th16.json`, army `sample_attacker_th16.json`, then click **Plan the attack**.
3. Add the rule `no air attacks` and run again. The Critic rejects (red) and the Tactician revises.
4. Pick a scenario, then click **Start attack timer** for the live callouts.
5. Record the result. The next estimate uses it.

With a Gemini key: upload a screenshot (zoomed out, whole base visible) and pick it as the base.

## Layout
- `backend/app/`: `main.py` (API + WebSocket), `graph.py` (LangGraph), `agents/`, `analysis.py`, `vision.py`, `tactics.py`, `guardrails.py`, `memory.py`, `coc_api.py`, `llm.py`, `schemas.py`
- `backend/scripts/`: `check_env.py`, `eval_vision.py`
- `data/gamedata`, `data/tactics`: reference data (approximate; verify against the wiki)
- `inputs/`: screenshots, layouts, profiles, custom armies (see `inputs/README.md`)
- `frontend/`: dashboard (`components/`: BaseMap, AgentFeed, ScenarioCards, LiveRaid, InputPanel)
- `docs/REFERENCES.md`: reviewed reference repos

## API
`GET /health` · `GET /status` · `GET /inputs` · `POST /upload` · `GET /tactics` · `GET /player/{tag}` ·
`POST /run` · `WS /ws` · `POST /control/pause|resume` · `GET /runs` · `GET /runs/{id}` · `POST /runs/{id}/outcome`
