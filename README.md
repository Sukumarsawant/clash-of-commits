# CoC AI War Room

Multi-agent decision-support for Clash of Clans (battle plans + village upgrades). No game automation.
Stack: Python, FastAPI, LangGraph, Gemini (google-genai), SQLite (later), Next.js.

## Run
```bash
# backend
cd backend
python -m venv .venv && .venv/Scripts/activate   # Windows; use source .venv/bin/activate elsewhere
pip install -r requirements.txt
cp .env.example .env          # add COC_API_KEY / GEMINI_API_KEY when needed
pytest
uvicorn app.main:app --reload --port 8000

# frontend (second terminal)
cd frontend && npm install && npm run dev   # http://localhost:3000
```
Open the page and click **Run battle plan**: Scout → Tactician → Critic (rejects, red) → Tactician (revised) → Critic (approves) → Reviewer.

## Layout
- `backend/app/` — `main.py` (/health, /ws, POST /run), `graph.py` (LangGraph), `agents/` (stubs + prompts), `schemas.py`, `events.py`, `llm.py` (Gemini), `coc_api.py`
- `data/bases`, `data/villages` — synthetic sample inputs
- `docs/REFERENCES.md` — reviewed reference repos and what we borrowed

## Notes
- Agents are stubs; the graph runs without any API key. `llm.py` is not wired in yet.
- Secrets live in `backend/.env` (gitignored). Never commit keys.
