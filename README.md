# CoC AI War Room

A team of AI agents that reads an enemy Clash of Clans base, proposes an attack plan, argues against it, and talks you through the raid.

**Decision support only.** It never taps, clicks or sends any input to the game.

## Demo

| Resource | Link |
|---|---|
| Demo video | _Coming soon_ |
| Screenshots and slides (Drive) | _Coming soon_ |

## Features

- **Base scouting:** reads a screenshot with a vision model, or a layout JSON, onto a 44×44 tile grid.
- **Threat analysis:** air and ground damage maps, weakest side, key defenses.
- **Attack planning:** scores 10 preset tactics against the base and your army, with the reasons behind each estimate.
- **Critic loop:** rejects plans that break your rules, exceed capacity or repeat past failures.
- **Live raid guide:** 3:00 timer with voice callouts and spell locations.
- **Learning from results:** recorded outcomes adjust later estimates.
- **Human override:** pause and resume the agents mid-run.
- **Emulator overlay (Windows):** one button takes a read-only LDPlayer screenshot and plans the attack.

## Architecture

```mermaid
flowchart LR
    I[Screenshot or layout<br/>Army and rules] --> S[Scout]
    S --> T[Tactician]
    T --> C[Critic]
    C -- reject, up to 3 rounds --> T
    C -- approve --> R[Reviewer]
    R --> M[(SQLite memory)]
    R --> D[Dashboard and live raid]
    M -. past results .-> T
```

Each agent has a deterministic core. A language model, when configured, adds screenshot reading, re-ranking, extra critique and the written briefing. See [AGENTS.md](AGENTS.md).

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, LangGraph, SQLite |
| AI | Gemini (google-genai), or any OpenAI-compatible API as fallback |
| Frontend | Next.js, React, TypeScript, Tailwind CSS |
| Game data | Official Clash of Clans API and local JSON tables |

## Getting started

Requirements: Python 3.12 and Node.js 20.9 or newer.

### Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add your keys
python scripts/check_env.py   # add --live to test the keys
uvicorn app.main:app --reload --port 8000
```

### Frontend (second terminal)

```bash
cd frontend
npm install
npm run dev                   # http://localhost:3000
```

If Windows reports "Failed to load SWC binary", run `npm i --no-save @next/swc-win32-x64-msvc@16.5.0`.

### Overlay (optional, Windows)

With the backend running and LDPlayer 9 open:

```bash
cd backend
python overlay.py
```

## Configuration

Settings live in `backend/.env`. [.env.example](backend/.env.example) documents all of them.

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` or `LLM1_API_KEY` | AI features. Needed to read screenshots. [Get a Gemini key](https://aistudio.google.com/apikey). |
| `COC_API_KEY` | Live player and war data. The [key](https://developer.clashofclans.com) is tied to your public IP. |
| `USE_LLM` | `0` forces deterministic mode. |
| `NEXT_PUBLIC_API_URL` | Frontend only. Backend address, default `http://localhost:8000`. |

Without any key, planning still works from layout JSON files.

## Usage

1. Open http://localhost:3000.
2. Choose base `anti_ground_th16.json` and army `sample_attacker_th16.json`, then **Plan the attack**.
3. Add the rule `no air attacks` and run again to see the Critic reject and the Tactician revise.
4. Pick a scenario and **Start attack timer**.
5. Record the result.

## API

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health`, `/status` | Service and integration status |
| GET | `/inputs`, `/tactics`, `/player/{tag}` | Available data |
| POST | `/upload` | Upload a base screenshot |
| POST | `/run` | Plan an attack |
| WS / GET | `/ws`, `/events` | Agent events |
| POST | `/control/pause`, `/control/resume` | Human override |
| GET | `/emulator/status` | Emulator detection |
| POST | `/capture`, `/scout` | Capture and plan from the emulator |
| POST | `/attack/start` | Timed deployment steps for a scouted base |
| GET | `/runs`, `/runs/{id}` | Run history |
| POST | `/runs/{id}/outcome` | Record a result |

Interactive docs: http://localhost:8000/docs

## Project structure

```
backend/    FastAPI app, agents, overlay, scripts, tests
frontend/   Next.js dashboard
data/       Defense, army and tactic tables
inputs/     Sample layouts, profiles and armies
docs/       Reference review
```

## Testing

```bash
cd backend
pytest
```

Tests need no API keys or network.

## Limitations

- Win probabilities come from a hand-tuned model, not a trained one.
- Game data values are approximate.
- The official API does not expose enemy base layouts, so these come from screenshots.
- Screenshot accuracy depends on a fully zoomed-out, unobstructed view.
- Village upgrade planning is not built yet.
- Designed to run locally. The API has no authentication, so do not expose it publicly.

## Roadmap

See [PLAN.md](PLAN.md).

## Team

- [@ankushhkapoor](https://github.com/ankushhkapoor)
- [@Sukumarsawant](https://github.com/Sukumarsawant)
- [@SwiftByte6](https://github.com/SwiftByte6)
- [@sohamnp06](https://github.com/sohamnp06)

## Disclaimer

This material is unofficial and is not endorsed by Supercell. For more information see [Supercell's Fan Content Policy](https://supercell.com/en/fan-content-policy/).
