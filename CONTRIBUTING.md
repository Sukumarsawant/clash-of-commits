# Contributing to CoC AI War Room

Thank you for contributing! CoC AI War Room is an open-source, decision-support multi-agent tactical planner for Clash of Clans.

## Ground Rules

1. **Decision support only (no automation).** Never add taps, clicks, input injection, macro playback, or memory reading. The system only reads user-supplied or read-only screenshots and the official Clash of Clans API.
2. **Deterministic core is the source of truth.** Language models may re-rank candidates, add base-specific commentary, or raise additional warnings, but must never invent troop counts, tile coordinates, or bypass guardrails.
3. **Zero-key reproducibility.** Every new agent behavior, guardrail, tactic, or API route must continue working cleanly with `USE_LLM=0` and no API keys.
4. **Keep shared contracts synchronized.** Any schema change in `backend/app/schemas.py` must be mirrored in `frontend/lib/types.ts`.
5. **Never commit secrets.** Keep keys inside `backend/.env` (gitignored).

## Development Setup

### Backend (FastAPI + LangGraph)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python scripts/check_env.py
```

### Frontend (Next.js + TypeScript)

```bash
cd frontend
npm install
npm run dev
```

## Running Tests & Checks

All contributions must pass the full backend and frontend checks before opening a pull request:

```bash
# Backend unit, agent-graph, vision, and API tests (no network or API keys required)
cd backend
pip install -r requirements-dev.txt
python -m pytest -q --cov                     # coverage gate: 80%
ruff check app scripts tests overlay.py       # unused code

# Frontend lint & production build
cd ../frontend
npm run lint
npm run build
```

## Adding Features

- **New tactics:** Add entries to `data/tactics/tactics.json` using `army_ref` (320 housing) and `spells_ref` (11 spell slots). `backend/tests/test_gamedata.py` validates unit names and housing totals.
- **New defenses:** Add definitions and aliases to `data/gamedata/defenses.json` with `footprint`, `range`, `targets`, `dps`, and `max_level`.
- **New critic rules:** Implement in `guardrails.parse_rules` and `guardrails.check`, and add unit tests in `backend/tests/test_engine.py`.
- **New agents:** Add `backend/app/agents/<name>.py` exposing `run(state, ctx) -> dict`, wire it into `backend/app/graph.py`, and add integration tests using `FakeLLM` from `backend/tests/conftest.py`.

See [AGENTS.md](AGENTS.md) for detailed agent design conventions.
