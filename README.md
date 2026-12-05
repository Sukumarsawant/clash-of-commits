# Vizzard — CoC AI War Room

> **Vision + Wizardry for Clash of Clans.** Like a Clash Wizard reading the battlefield before the first troop drops.

[![CI](https://github.com/Sukumarsawant/clash-of-commits/actions/workflows/ci.yml/badge.svg)](https://github.com/Sukumarsawant/clash-of-commits/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Next.js 16](https://img.shields.io/badge/Next.js-16.5-000000?logo=next.js&logoColor=white)](https://nextjs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An AI-powered tactical war-room and multi-agent decision-support system for Clash of Clans. It scouts an enemy base, models air/ground damage across a 44×44 tile grid, proposes and adversarially critiques attack plans, and talks you through the live 3-minute raid. It also scouts your own village and plans what to upgrade (builders, Laboratory, heroes, loot) around your war schedule, and shows a base layout with full air and ground coverage.

> **Decision support only.** Vizzard never taps, clicks, injects input, or reads game memory. It operates strictly on user-supplied or read-only screenshots and the official Clash of Clans API.

---

## Demo & Media

| Resource | Link |
|---|---|
| **Demo Video, Screenshots & Presentation** | [**Open Google Drive Folder**](https://drive.google.com/drive/folders/1ihNSnoFhDRjWFyIs3ji0_g9N9_ELig6T?usp=sharing) |
| **Interactive API Docs (local)** | `http://localhost:8000/docs` |
| **Website and War Room (local)** | `http://localhost:3000` (landing page with the APK download, live agent feed at `/war-room`) |
| **Android app** | Download from the website (`/vizzard.apk`) or build it with `python android/build_apk.py` |

---

## Problem Statement & Solution

### The Problem
Competitive Clash of Clans war and CWL attacks require synthesizing complex spatial threat geometry (Air Defenses, Inferno Towers, Scattershots, Monolith, Eagle Artillery, Clan Castle lure radius), matching an attacker's exact troop/hero/spell levels, and timing funneling and spell drops within a strict 3-minute raid window. Furthermore, the official Clash of Clans API intentionally does **not** expose enemy base layouts—players must scout visually from screenshots of varying zoom levels and screen crops.

### Our Solution
**Vizzard** pairs a **deterministic spatial & tactical engine** with two **LangGraph agent teams**: the *attack team* (`Scout → Scout Critic → Tactician ⇄ Critic → Reviewer`) and the *village team* (`Architect → Economist → Chief Reviewer`):
1. **Zoom- and pan-invariant scouting:** Vision detections are normalized onto a canonical 44×44 isometric tile grid using median building-footprint calibration, eliminating sensitivity to screen resolution, zoom level, or camera pan.
2. **Explainable threat & army modeling:** Every tile's air/ground DPS, per-side weakness, key threats, and logistic win-probability estimates (`P(1★)`, `P(2★)`, `P(3★)`) are computed deterministically with itemized `reasons`—language models re-rank and personalize without ever fabricating unit counts or coordinates.
3. **Adversarial Critic loop:** Plans that violate player rules (e.g., `no air attacks`), exceed troop/spell housing capacity, omit Freeze/Poison against kill zones or central Clan Castles, or repeat recorded past failures are rejected and revised automatically (up to 3 rounds).
4. **Live raid execution & learning:** Streams timed deployment phases, map-highlighted spell targets and voice callouts through a read-only Android overlay (or the optional Windows overlay), then learns from recorded attack outcomes in SQLite.
5. **Village planning:** Scouts your own village from screenshots, saves it in the *Village Finder*, and schedules upgrades onto every builder and the Laboratory around the war attack window. Defenses are placed so that every base tile is covered against air and ground.

---

## Components

The repository is organized into modular subsystems with clear contracts ([`AGENTS.md`](AGENTS.md)):

| Component | Location | Responsibility |
|---|---|---|
| **Deterministic Engine** | `backend/app/analysis.py`, `tactics.py`, `army.py`, `guardrails.py`, `deploy.py` | 44×44 air/ground DPS heatmaps, base-shape features, army fitting, 10-tactic scoring, rule parsing, timed deployment generation |
| **Attack Agent Team** | `backend/app/graph.py`, `backend/app/agents/` | LangGraph orchestration for `Scout`, `Scout Critic`, `Tactician`, `Critic` and `Reviewer` with pause/resume human override and token budgets |
| **Village Planner & Finder** | `backend/app/village.py`, `village_finder.py`, `agents/architect.py`, `economist.py`, `village_chief.py` | Building placement with air/ground coverage and walls, storage/builder/Laboratory status, upgrade queue with war timing, reminders, and the saved snapshot of your own village |
| **Vision & Multi-LLM Chain** | `backend/app/vision.py`, `backend/app/llm.py` | Isometric sprite-to-tile calibration, SHA-256 cached screenshot parsing, multi-provider Gemini + OpenAI-compatible fallback chain |
| **API, Memory & CoC Client** | `backend/app/main.py`, `memory.py`, `sessions.py`, `coc_api.py`, `enemy.py` | FastAPI REST & `/ws` WebSocket event bus, SQLite runs, outcomes and agent conversations, official CoC API client with war/CWL roster matching |
| **Android App & Overlay** | `android/` | Native app (setup screen, War Discussion Room) and read-only overlay that draws circles and the ghost base, built without Gradle by `build_apk.py` |
| **Desktop Overlay (optional)** | `backend/overlay.py`, `backend/app/capture.py` | Always-on-top Windows overlay capturing LDPlayer 9 via read-only `adb screencap` or `PrintWindow` |
| **Website** | `frontend/` | Next.js 16 + React 19 landing page with the APK download, and the live War Room feed |
| **Reference Game Data** | `data/gamedata/`, `data/tactics/`, `inputs/` | Defense footprints/ranges/TH16 max levels, troop/spell housing tables, 10 meta tactics, and sample layouts/profiles |

---

## Architecture

```mermaid
flowchart LR
    I["Screenshot or Layout JSON<br/>Army Profile & Player Rules"] --> S["Scout Agent<br/>(Vision + 44x44 Analysis)"]
    S --> T["Tactician Agent<br/>(10 Tactics + Army Fit)"]
    T --> C["Critic Agent<br/>(Guardrails + Failure Memory)"]
    C -- "Reject & revise (up to 3 rounds)" --> T
    C -- "Approve" --> R["Reviewer Agent<br/>(Briefing + Persistence)"]
    R --> M[("SQLite Memory<br/>warroom.db")]
    R --> D["Next.js Dashboard &<br/>Live 3:00 Voice Raid"]
    M -. "Historical win-rate adjustment" .-> T
```

Each agent pairs a **deterministic core** (always runs offline) with an **optional LLM layer** (activated when an API key is configured). See [`AGENTS.md`](AGENTS.md) for schema contracts and agent invariants.

---

## Key Features

- **Own-village scout (Village Finder):** A guided, read-only tour of 9 screenshots (home screen, 4 Build list screens, 4 Laboratory screens). The result is saved in the database and reused by every plan; a reminder asks you to scout again every 2 days.
- **Upgrade planning:** Loot against storage caps, free builders, Laboratory status and the war schedule decide what to start now. Defense, Clan Castle and Town Hall upgrades that would still run on war day are pushed back, hero upgrades never overlap war day, and Laboratory research waits when the war is near unless it finishes first.
- **Base layout with full coverage:** A ghost base is drawn on your grid (building art, walls), placed so that every tile is reached by air and ground defenses.
- **War Discussion Room:** The agents' conversation (proposals, critiques, rejections, verdicts) live and for every past run.

- **Base scouting:** Reads a war screenshot via vision AI—or a layout JSON offline—onto an invariant 44×44 tile grid with framing quality checks.
- **Threat analysis:** Air and ground DPS heatmaps, per-side weakness ranking, air bias ratio, and key defense threat rings.
- **Attack planning:** Scores 10 meta strategies (`QC LaLo`, `QC Hybrid`, `E-Drag`, `Dragons`, `Dragon Riders`, `Root Riders`, `Yeti`, `Super Archer Blimp`, `PEKKA Bowler`, `Mass Hog`) against the base and your exact armory.
- **Adversarial Critic loop:** Enforces housing/spell limits, player constraints, spell-counter checks, and blocks tactics with repeated recorded failures.
- **Live raid guide:** 3:00 interactive countdown with voice callouts, highlighted spell drops, and timed deployment steps (`POST /attack/start`).
- **Human-in-the-loop control:** Pause and resume agent execution mid-run via `/control/pause` and `/control/resume`.
- **Resilient multi-provider AI chain:** Automatic fallback across up to 3 providers (`LLM1` → `LLM2` → `LLM3`) and model tiers (Gemini and OpenAI-compatible endpoints).
- **Read-only overlays:** The Android overlay and the optional Windows overlay only take screenshots and draw; they never tap, zoom or play for you.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Backend & Orchestration** | Python 3.12+, FastAPI, Uvicorn, LangGraph, Pydantic v2, SQLite |
| **AI & Vision** | Google Gemini (`google-genai`), OpenAI-compatible fallback chain, Pillow |
| **Frontend** | Next.js 16.5 (Turbopack), React 19, TypeScript 5, Tailwind CSS 4 |
| **Game Integration** | Official Clash of Clans REST API + local JSON reference tables |
| **Quality & CI** | Pytest (192 offline tests, 88% coverage), Ruff, pip-audit, ESLint, TypeScript compiler, GitHub Actions |

---

## Getting Started

**Prerequisites:** Python 3.12 or newer, Node.js 20.9 or newer.

### 1. Clone the repository

```bash
git clone https://github.com/Sukumarsawant/clash-of-commits.git
cd clash-of-commits
```

### 2. Backend Setup

```bash
cd backend
python -m venv .venv
# Windows (PowerShell / CMD):
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env          # Windows CMD: copy .env.example .env
python scripts/check_env.py   # Add --live to verify configured API keys
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend Setup (second terminal)

```bash
cd frontend
npm install
npm run dev                   # Opens on http://localhost:3000
```

> **Windows note:** If Next.js reports `"Failed to load SWC binary"`, run `npm i --no-save @next/swc-win32-x64-msvc@16.5.0` inside `frontend/`.

The site serves the Android build at `/vizzard.apk` (`python android/build_apk.py` refreshes it).

### 4. Desktop & Android Overlays (optional, LDPlayer 9)

With the backend running on port `8000` (`--host 0.0.0.0` for the Android APK) and LDPlayer 9 open:

```bash
# Windows desktop overlay
cd backend
python overlay.py

# Or build/install the native Android APK overlay (no Gradle required)
python android/build_apk.py --install
```

See [`EMULATOR.md`](EMULATOR.md) and [`android/README.md`](android/README.md) for full emulator & APK overlay setup.

### 5. Hosting the website (optional)

`frontend/` is a standard Next.js app with no server-side secrets. To host it, import the repository into a platform such as Vercel and set the **Root Directory** to `frontend`. The landing page and the APK download work as-is; the War Room page needs `NEXT_PUBLIC_API_URL` to point at a reachable backend, because the agents run on your own PC.

---

## Configuration

All backend configuration is loaded from `backend/.env`. See [`backend/.env.example`](backend/.env.example) for the complete reference.

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` or `LLM1_API_KEY` | Enables vision screenshot parsing, LLM re-ranking, extra critique, and natural-language briefings ([Get a Gemini key](https://aistudio.google.com/apikey)). |
| `LLM2_*` / `LLM3_*` | Optional fallback providers (`gemini` or `openai`-compatible endpoints such as Groq/OpenRouter). |
| `COC_API_KEY` | Live player, clan, and war-roster lookups from [developer.clashofclans.com](https://developer.clashofclans.com) (bound to your public IP). |
| `USE_LLM` | Set to `0` to force deterministic mode even when API keys are present. |
| `RUN_TOKEN_BUDGET` | Maximum token budget per war-room run (default `60000`). |
| `VILLAGE_AUTOPILOT_MINUTES` | Every N minutes the backend re-plans your village and queues reminders for the overlay (default `30`, `0` turns it off). |
| `VILLAGE_FILE` | Optional `inputs/villages/<name>.json` used when no scouted village is saved yet. |
| `SCOUT_REMINDER_DAYS` | Remind you to scout your own village again after this many days (default `2`). |
| `NEXT_PUBLIC_API_URL` | Frontend-only override for the backend base URL (default `http://localhost:8000`). |

**Zero-key operation:** Without any API keys, planning, analysis, guardrails, memory, and the full dashboard work immediately using layout JSON files in `inputs/layouts/`.

---

## Usage Walkthrough

1. Start the backend (`uvicorn app.main:app --host 0.0.0.0 --port 8000`) and install the Android app (download it from the website, or `python android/build_apk.py --install`).
2. Open the app, tap **Check connection**, allow the overlay, press **Start overlay** and go back to the game.
3. **Attack:** open an enemy base fully zoomed out, press **Scout this base**, review the plans and press **Start attack** for the circles and spoken steps. Add a rule such as `no air attacks` and re-run to watch the Critic reject air plans.
4. **Village:** open **Defense** and choose **Scout My Village** (9 screens), then **Upgrade Suggestions** for what to start now, or **Layout Overlay** for the ghost base.
5. Open the **War Discussion Room** in the app, or `/war-room` on the website, to follow the agents live and look back at past runs.
6. Record the raid outcome (stars and destruction %) to calibrate future win-probability estimates.

---

## Testing and Verification

Following production repository standards, every core subsystem has automated tests that run **completely offline with zero API keys or network access**. All LLM and API interactions are deterministically stubbed via `FakeLLM` and monkeypatched fixtures in [`backend/tests/conftest.py`](backend/tests/conftest.py).

### Running the Full Test Suite

```bash
# Backend: all 192 automated tests with coverage, then the static check CI also runs
cd backend
pip install -r requirements-dev.txt
python -m pytest -q --cov
ruff check app scripts tests overlay.py

# Website: linter and production build
cd ../frontend
npm run lint
npm run build
```

### Backend Test Suites (`backend/tests/`)

| Test Suite | Tests | Scope & Verified Invariants |
|---|---|---|
| [`test_security_perf.py`](backend/tests/test_security_perf.py) | 20 | Path-traversal rejection on every endpoint that takes a file name, hardening headers, no secrets in `/status`, time bounds for placement, analysis and ranking |
| [`test_village.py`](backend/tests/test_village.py) | 38 | Placement coverage and walls, storages, builders, Laboratory, upgrade queue and war timing, own-village scout and Village Finder, scroll-scan, reminders, overlay endpoints, agent sessions |
| [`test_matchups.py`](backend/tests/test_matchups.py) | 17 | Troop fit against the base (splash, Infernos, Air Sweepers, chain lightning on packed bases), composed armies, scout critic |
| [`test_llm_fallback.py`](backend/tests/test_llm_fallback.py) | 13 | Primary/fallback model and multi-provider failover, bad-key circuit breaking, retries, token-budget and deadline guards |
| [`test_attack.py`](backend/tests/test_attack.py) | 12 | `POST /attack/start` deployment scripts, Queen Charge ordering, army-bar classification, scenario matching |
| [`test_graph.py`](backend/tests/test_graph.py) | 11 | Full LangGraph pipeline, Critic rejection and revision, `FakeLLM` validation, pause/resume, malformed-reply resilience |
| [`test_vision.py`](backend/tests/test_vision.py) | 10 | Isometric projection recovery across zoom/pan scales, calibration round-trip, deduplication |
| [`test_main.py`](backend/tests/test_main.py) | 10 | `/health`, `/status`, `/inputs`, `/run` + `/ws`, `/events`, `/upload` sanitization and path-traversal rejection |
| [`test_enemy.py`](backend/tests/test_enemy.py) | 10 | War and CWL roster resolution, enemy matching, screenshot cache reuse |
| [`test_coc_api.py`](backend/tests/test_coc_api.py) | 10 | `#tag` URL encoding, Bearer headers, typed error mapping, stale-cache fallback |
| [`test_engine.py`](backend/tests/test_engine.py) | 9 | Air/ground DPS bias, weakest side, capacity bounds, rule parsing, memory failure blocking |
| [`test_scout.py`](backend/tests/test_scout.py) | 8 | End-to-end `/scout`, missing-key handling, ADB capture mocking, framing warnings |
| [`test_coc_keys.py`](backend/tests/test_coc_keys.py) | 7 | Automatic developer-portal key management |
| [`test_redline.py`](backend/tests/test_redline.py) | 6 | Red-zone (no-deploy area) detection for drop spots |
| [`test_gamedata.py`](backend/tests/test_gamedata.py) | 4 | Tactics against troop/spell tables and capacity, alias canonicalization, level caps |
| [`test_deploy_rules.py`](backend/tests/test_deploy_rules.py) | 4 | Deployment rules for spell and hero placement |
| [`test_plan_checks.py`](backend/tests/test_plan_checks.py) | 3 | Plan sanity checks before they reach the player |

### Diagnostic & Evaluation Scripts (`backend/scripts/`)

```bash
cd backend
python scripts/check_env.py            # Inspect configured env vars without printing secrets
python scripts/check_env.py --live     # Run live smoke checks against Gemini/OpenAI & CoC APIs
python scripts/check_emulator.py       # Probe LDPlayer ADB & Win32 window capture readiness
python scripts/eval_vision.py          # Measure vision precision/recall against labeled layouts
```

Continuous Integration runs the backend syntax and environment checks, a static check for unused code, the full offline test suite with a coverage gate, a dependency audit, and the website's `eslint` + `next build` on every push and pull request via [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health`, `/status` | Liveness probe and boolean integration / LLM-chain status |
| `GET` | `/inputs`, `/tactics`, `/player/{tag}` | Available local layouts/profiles, meta tactics, and cached/live player armories |
| `POST` | `/upload` | Upload a base screenshot (`.png`, `.jpg`, `.webp`, max 10 MB) |
| `POST` | `/run` | Execute the attack agent team and return ranked scenarios & briefing |
| `WS / GET` | `/ws`, `/events` | Real-time WebSocket event stream and HTTP polling endpoint |
| `POST` | `/control/pause`, `/control/resume` | Mid-run human-in-the-loop pause/resume controls |
| `GET` | `/emulator/status` | Check LDPlayer ADB and Win32 capture availability |
| `POST` | `/capture`, `/scout` | Capture emulator screenshot and run full scouting pipeline |
| `POST` | `/attack/start` | Generate timed deployment steps and screen coordinates for a scouted base |
| `GET` | `/runs`, `/runs/{id}` | Retrieve historical planning runs and recorded outcomes |
| `POST` | `/runs/{id}/outcome` | Record attack stars and destruction % to calibrate future predictions |
| `POST` | `/village/plan`, `/village/advice` | Upgrade plan and "what to start now" from a village file or your saved village |
| `POST` | `/village/self-scout`, `GET /village/snapshot` | Read the screens of your own village, save it (Village Finder), and read the latest snapshot |
| `POST` | `/village/scout`, `/village/upgrade-pick`, `/village/layout-guide` | Overlay calls: placement and moves, best upgrade from the Build list, ghost base on your grid |
| `POST` | `/village/scan` | Read-only capture for the scrolled Build list and Laboratory |
| `POST` | `/village/watch`, `GET /village/alerts` | Start the autopilot and read its reminders |
| `GET` | `/jobs/{id}` | Progress and result of a long overlay request (polled, never one long connection) |
| `GET` | `/sessions`, `/sessions/{id}` | Past agent conversations for the War Discussion Room |

---

## Project Structure

```text
clash-of-commits/
├── .github/                 # CI workflow, issue templates, PR template
├── android/                 # Android app and overlay (Java, zero-Gradle build_apk.py)
├── backend/
│   ├── app/
│   │   ├── agents/          # Scout, Scout Critic, Tactician, Critic, Reviewer, Architect, Economist, Chief Reviewer
│   │   ├── analysis.py      # 44x44 air/ground DPS grid & weakness calculation
│   │   ├── army.py          # Player profile & custom army normalization
│   │   ├── capture.py       # Read-only ADB / Win32 LDPlayer capture
│   │   ├── coc_api.py       # Official Clash of Clans API client + cache
│   │   ├── composer.py      # Troop fit and armies built for a specific base
│   │   ├── deploy.py        # Timed deployment step generator & troop-bar matcher
│   │   ├── enemy.py         # War/CWL roster lookup & enemy hero summary
│   │   ├── graph.py         # LangGraph state machines (attack team, village team)
│   │   ├── guardrails.py    # Rule parser, safety checks & pause/resume control
│   │   ├── llm.py           # Multi-provider Gemini / OpenAI fallback chain
│   │   ├── main.py          # FastAPI routes, WebSocket bus, overlay jobs, autopilot
│   │   ├── memory.py        # SQLite persistence for runs, attacks & outcomes
│   │   ├── schemas.py       # Shared Pydantic models (mirrored in frontend)
│   │   ├── sessions.py      # Saved agent conversations
│   │   ├── tactics.py       # Tactic scoring & logistic win-rate model
│   │   ├── village.py       # Placement, storages, builders, Laboratory, upgrade queue, war timing
│   │   ├── village_finder.py# Saved snapshot of your own village and the re-scout reminder
│   │   └── vision.py        # Zoom/pan-invariant sprite-to-tile calibration
│   ├── scripts/             # check_env.py, check_emulator.py, eval_vision.py
│   ├── tests/               # 192 offline unit, graph, vision, API, security and efficiency tests
│   ├── overlay.py           # Optional always-on-top Windows overlay
│   └── requirements.txt
├── frontend/
│   ├── app/                 # Next.js App Router: landing page and /war-room
│   ├── components/          # Reveal (scroll animation) and the war-room widgets
│   ├── lib/                 # API client & TypeScript types
│   └── public/              # Optimised images and the downloadable vizzard.apk
├── data/                    # Defense tables, army capacities, village costs, meta tactics JSON
├── inputs/                  # Sample layouts, attacker/defender profiles, armies, villages
├── docs/                    # Engineering quality notes, reference repo & licensing review
├── AGENTS.md                # Multi-agent architecture & development invariants
├── EMULATOR.md              # LDPlayer 9 read-only scouting & test checklist
├── PLAN.md                  # Technical design, team split & roadmap
├── CONTRIBUTING.md          # Contribution guide & testing standards
├── SECURITY.md              # Local-first security & fair-play policy
└── LICENSE                  # MIT License
```

---

## Limitations & Roadmap

- **Heuristic probability model:** Win probabilities come from a hand-tuned logistic model calibrated by recorded SQLite outcomes, not yet a large-scale trained classifier.
- **Approximate TH16 tables:** Defense DPS values in `data/gamedata/defenses.json` are planning approximations; TH17 defenses (e.g., Firespitter, Multi-Gear Tower) are planned next.
- **Screenshot visibility:** Official API restrictions mean enemy layouts rely on a fully zoomed-out, unobstructed war-scout screenshot.
- **Local workstation scope:** The backend has no user authentication and is intended for `localhost` use only (see [`SECURITY.md`](SECURITY.md)).
- **Village planning is approximate:** Upgrade costs and times in `data/gamedata/village.json` are planning estimates. When you scout your own village the real costs and times read from the game replace them. Buildings and builders come from screenshots because the official API does not expose them.
- **Roadmap:** TH17 defenses, interactive building-correction tools and a trained win-probability model. See [`PLAN.md`](PLAN.md).

---

## Contributing & Community

How the project meets common review criteria (structure, security, efficiency, testability) is summarised in [`docs/QUALITY.md`](docs/QUALITY.md).

Contributions are welcome! Please review [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), and [`AGENTS.md`](AGENTS.md) before opening a pull request.

## Team

- **Ankush Kapoor** — [@ankushhKapoor](https://github.com/ankushhKapoor)
- **Sukumar Sawant** — [@Sukumarsawant](https://github.com/Sukumarsawant)
- **Rohit** — [@SwiftByte6](https://github.com/SwiftByte6)
- **Soham Pashilkar** — [@sohamnp06](https://github.com/sohamnp06)

## License

Licensed under the [MIT License](LICENSE).

## Disclaimer

This material is unofficial and is not endorsed by Supercell. For more information, see [Supercell's Fan Content Policy](https://supercell.com/en/fan-content-policy/).
