# Vizzard — CoC AI War Room

> **Vision + Wizardry for Clash of Clans.** Like a Clash Wizard reading the battlefield before the first troop drops.

[![CI](https://img.shields.io/badge/CI-passing-2ea44f?logo=githubactions&logoColor=white)](https://github.com/Sukumarsawant/clash-of-commits/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Next.js 16](https://img.shields.io/badge/Next.js-16.5-000000?logo=next.js&logoColor=white)](https://nextjs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An AI-powered tactical war-room and multi-agent decision-support system that scouts an enemy Clash of Clans base, models air/ground damage across a 44×44 tile grid, proposes and adversarially critiques attack plans, and talks you through the live 3-minute raid.

> **Decision support only.** Vizzard never taps, clicks, injects input, or reads game memory. It operates strictly on user-supplied or read-only screenshots and the official Clash of Clans API.

---

## Demo & Media

| Resource | Link |
|---|---|
| **Demo Video, Screenshots & Presentation** | [**Open Google Drive Folder**](https://drive.google.com/drive/folders/1ihNSnoFhDRjWFyIs3ji0_g9N9_ELig6T?usp=sharing) |
| **Interactive API Docs (local)** | `http://localhost:8000/docs` |
| **Live War Room Dashboard (local)** | `http://localhost:3000` |

---

## Problem Statement & Solution

### The Problem
Competitive Clash of Clans war and CWL attacks require synthesizing complex spatial threat geometry (Air Defenses, Inferno Towers, Scattershots, Monolith, Eagle Artillery, Clan Castle lure radius), matching an attacker's exact troop/hero/spell levels, and timing funneling and spell drops within a strict 3-minute raid window. Furthermore, the official Clash of Clans API intentionally does **not** expose enemy base layouts—players must scout visually from screenshots of varying zoom levels and screen crops.

### Our Solution
**Vizzard** pairs a **deterministic spatial & tactical engine** with a **four-agent LangGraph pipeline** (`Scout → Tactician ⇄ Critic → Reviewer`):
1. **Zoom- and pan-invariant scouting:** Vision detections are normalized onto a canonical 44×44 isometric tile grid using median building-footprint calibration, eliminating sensitivity to screen resolution, zoom level, or camera pan.
2. **Explainable threat & army modeling:** Every tile's air/ground DPS, per-side weakness, key threats, and logistic win-probability estimates (`P(1★)`, `P(2★)`, `P(3★)`) are computed deterministically with itemized `reasons`—language models re-rank and personalize without ever fabricating unit counts or coordinates.
3. **Adversarial Critic loop:** Plans that violate player rules (e.g., `no air attacks`), exceed troop/spell housing capacity, omit Freeze/Poison against kill zones or central Clan Castles, or repeat recorded past failures are rejected and revised automatically (up to 3 rounds).
4. **Live raid execution & learning:** Streams timed deployment phases, map-highlighted spell targets, browser TTS voice callouts, and an optional Windows read-only emulator overlay, then learns from recorded attack outcomes in SQLite.

---

## Components

The repository is organized into modular subsystems with clear contracts ([`AGENTS.md`](AGENTS.md)):

| Component | Location | Responsibility |
|---|---|---|
| **Deterministic Engine** | `backend/app/analysis.py`, `tactics.py`, `army.py`, `guardrails.py`, `deploy.py` | 44×44 air/ground DPS heatmaps, base-shape features, army fitting, 10-tactic scoring, rule parsing, timed deployment generation |
| **Multi-Agent Pipeline** | `backend/app/graph.py`, `backend/app/agents/` | LangGraph orchestration for `Scout`, `Tactician`, `Critic`, and `Reviewer` with pause/resume human override and token budgets |
| **Vision & Multi-LLM Chain** | `backend/app/vision.py`, `backend/app/llm.py` | Isometric sprite-to-tile calibration, SHA-256 cached screenshot parsing, multi-provider Gemini + OpenAI-compatible fallback chain |
| **API, Memory & CoC Client** | `backend/app/main.py`, `memory.py`, `coc_api.py`, `enemy.py` | FastAPI REST & `/ws` WebSocket event bus, SQLite run/outcome persistence, official CoC API client with war/CWL roster matching |
| **Read-Only Overlays (PC & Android)** | `backend/overlay.py`, `backend/app/capture.py`, `android/` | Always-on-top Windows overlay & native Android APK overlay (`OverlayService.java`) capturing LDPlayer 9 via read-only `adb screencap` or `PrintWindow` |
| **War Room Dashboard** | `frontend/` | Next.js 16 + React 19 + TypeScript + Tailwind CSS UI with live agent feed, interactive base/heatmap canvas, scenario cards, and TTS raid timer |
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

- **Base scouting:** Reads a war screenshot via vision AI—or a layout JSON offline—onto an invariant 44×44 tile grid with framing quality checks.
- **Threat analysis:** Air and ground DPS heatmaps, per-side weakness ranking, air bias ratio, and key defense threat rings.
- **Attack planning:** Scores 10 meta strategies (`QC LaLo`, `QC Hybrid`, `E-Drag`, `Dragons`, `Dragon Riders`, `Root Riders`, `Yeti`, `Super Archer Blimp`, `PEKKA Bowler`, `Mass Hog`) against the base and your exact armory.
- **Adversarial Critic loop:** Enforces housing/spell limits, player constraints, spell-counter checks, and blocks tactics with repeated recorded failures.
- **Live raid guide:** 3:00 interactive countdown with voice callouts, highlighted spell drops, and timed deployment steps (`POST /attack/start`).
- **Human-in-the-loop control:** Pause and resume agent execution mid-run via `/control/pause` and `/control/resume`.
- **Resilient multi-provider AI chain:** Automatic fallback across up to 3 providers (`LLM1` → `LLM2` → `LLM3`) and model tiers (Gemini and OpenAI-compatible endpoints).
- **Read-only emulator overlay (Windows):** One-click LDPlayer 9 screen capture and war-roster enemy lookup.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Backend & Orchestration** | Python 3.12+, FastAPI, Uvicorn, LangGraph, Pydantic v2, SQLite |
| **AI & Vision** | Google Gemini (`google-genai`), OpenAI-compatible fallback chain, Pillow |
| **Frontend** | Next.js 16.5 (Turbopack), React 19, TypeScript 5, Tailwind CSS 4 |
| **Game Integration** | Official Clash of Clans REST API + local JSON reference tables |
| **Quality & CI** | Pytest (84 automated tests), ESLint, TypeScript compiler, GitHub Actions |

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
| `NEXT_PUBLIC_API_URL` | Frontend-only override for the backend base URL (default `http://localhost:8000`). |

**Zero-key operation:** Without any API keys, planning, analysis, guardrails, memory, and the full dashboard work immediately using layout JSON files in `inputs/layouts/`.

---

## Usage Walkthrough

1. Open `http://localhost:3000` (verify the header displays `● live`).
2. Select base layout `anti_ground_th16.json` and attacker profile `sample_attacker_th16.json`, then click **Plan the attack**.
3. Add a rule such as `no air attacks` and re-run to watch the **Critic** reject air tactics in red and the **Tactician** revise to a ground strategy.
4. Choose an approved scenario and click **Start attack timer** to follow the timed voice callouts and highlighted spell drops.
5. Submit the raid outcome (stars and destruction %) to observe future win-probability calibration and failure blocking.

---

## Testing and Verification

Following production repository standards, every core subsystem has automated tests that run **completely offline with zero API keys or network access**. All LLM and API interactions are deterministically stubbed via `FakeLLM` and monkeypatched fixtures in [`backend/tests/conftest.py`](backend/tests/conftest.py).

### Running the Full Test Suite

```bash
# Backend: run all 84 automated tests
cd backend
pytest -v

# Frontend: run linter and production build check
cd ../frontend
npm run lint
npm run build
```

### Backend Test Suites (`backend/tests/`)

| Test Suite | Tests | Scope & Verified Invariants |
|---|---|---|
| [`test_engine.py`](backend/tests/test_engine.py) | 9 | Spatial air/ground DPS bias, weakest-side detection, Builder Base filtering, housing/spell capacity bounds, tactic directionality, rule parsing, memory failure blocking |
| [`test_graph.py`](backend/tests/test_graph.py) | 8 | Full LangGraph pipeline, Critic rejection & style-aware Tactician revision, `FakeLLM` strategist validation/clamping, pause/resume human override, malformed-reply resilience |
| [`test_vision.py`](backend/tests/test_vision.py) | 9 | Synthetic isometric projection recovery across 3 zoom/pan scales (`< 0.6` tile error), calibration round-trip, unique TH/CC deduplication, compact boxes, image shrinking |
| [`test_llm_fallback.py`](backend/tests/test_llm_fallback.py) | 13 | Primary/fallback model & multi-provider failover, bad-key circuit breaking, overload/network retries, token-budget & deadline guards, OpenAI-compatible client formatting |
| [`test_enemy.py`](backend/tests/test_enemy.py) | 10 | War & CWL roster resolution, name/map-position enemy matching, home-hero summarization, SHA-256 screenshot cache reuse, defense-level DPS scaling |
| [`test_coc_api.py`](backend/tests/test_coc_api.py) | 8 | `#tag` URL encoding (`%23`), Bearer headers, 403/404/429/500 typed error mapping, stale-cache fallback on API failure |
| [`test_scout.py`](backend/tests/test_scout.py) | 8 | End-to-end `/scout` pipeline, missing-key 400 handling, ADB screencap mocking, framing warnings (zoomed-in / edge-cut detection), SQLite schema migration |
| [`test_main.py`](backend/tests/test_main.py) | 7 | FastAPI `/health`, `/status`, `/inputs`, `/run` + `/ws` WebSocket streaming, `/events` polling, `/runs/{id}/outcome` validation, `/upload` sanitization & path-traversal rejection |
| [`test_attack.py`](backend/tests/test_attack.py) | 6 | `POST /attack/start` deployment script generation, Queen Charge opener ordering, army-bar classification & scenario matching |
| [`test_gamedata.py`](backend/tests/test_gamedata.py) | 4 | Cross-validation of all 10 tactics against troop/spell tables & 320/11 capacity, building alias canonicalization, TH clamping, defense `max_level` integrity |

### Diagnostic & Evaluation Scripts (`backend/scripts/`)

```bash
cd backend
python scripts/check_env.py            # Inspect configured env vars without printing secrets
python scripts/check_env.py --live     # Run live smoke checks against Gemini/OpenAI & CoC APIs
python scripts/check_emulator.py       # Probe LDPlayer ADB & Win32 window capture readiness
python scripts/eval_vision.py          # Measure vision precision/recall against labeled layouts
```

Continuous Integration runs backend syntax/environment checks and frontend `eslint` + `next build` on every push and pull request via [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health`, `/status` | Liveness probe and boolean integration / LLM-chain status |
| `GET` | `/inputs`, `/tactics`, `/player/{tag}` | Available local layouts/profiles, meta tactics, and cached/live player armories |
| `POST` | `/upload` | Upload a base screenshot (`.png`, `.jpg`, `.webp`, max 10 MB) |
| `POST` | `/run` | Execute the 4-agent planning graph and return ranked scenarios & briefing |
| `WS / GET` | `/ws`, `/events` | Real-time WebSocket event stream and HTTP polling endpoint |
| `POST` | `/control/pause`, `/control/resume` | Mid-run human-in-the-loop pause/resume controls |
| `GET` | `/emulator/status` | Check LDPlayer ADB and Win32 capture availability |
| `POST` | `/capture`, `/scout` | Capture emulator screenshot and run full scouting pipeline |
| `POST` | `/attack/start` | Generate timed deployment steps and screen coordinates for a scouted base |
| `GET` | `/runs`, `/runs/{id}` | Retrieve historical planning runs and recorded outcomes |
| `POST` | `/runs/{id}/outcome` | Record attack stars and destruction % to calibrate future predictions |

---

## Project Structure

```text
clash-of-commits/
├── .github/                 # CI workflow, issue templates, PR template
├── android/                 # Native Android overlay APK (Java + zero-Gradle build_apk.py)
├── backend/
│   ├── app/
│   │   ├── agents/          # Scout, Tactician, Critic, Reviewer, shared Ctx
│   │   ├── analysis.py      # 44x44 air/ground DPS grid & weakness calculation
│   │   ├── army.py          # Player profile & custom army normalization
│   │   ├── capture.py       # Read-only ADB / Win32 LDPlayer capture
│   │   ├── coc_api.py       # Official Clash of Clans API client + cache
│   │   ├── deploy.py        # Timed deployment step generator & troop-bar matcher
│   │   ├── enemy.py         # War/CWL roster lookup & enemy hero summary
│   │   ├── graph.py         # LangGraph state machine & Critic loop
│   │   ├── guardrails.py    # Rule parser, safety checks & pause/resume control
│   │   ├── llm.py           # Multi-provider Gemini / OpenAI fallback chain
│   │   ├── main.py          # FastAPI routes & WebSocket broadcast bus
│   │   ├── memory.py        # SQLite persistence for runs, attacks & outcomes
│   │   ├── schemas.py       # Shared Pydantic models (mirrored in frontend)
│   │   ├── tactics.py       # 10-tactic scoring & logistic win-rate model
│   │   └── vision.py        # Zoom/pan-invariant sprite-to-tile calibration
│   ├── scripts/             # check_env.py, check_emulator.py, eval_vision.py
│   ├── tests/               # 84 offline unit, graph, vision, and API tests
│   ├── overlay.py           # Optional always-on-top Windows overlay
│   └── requirements.txt
├── frontend/
│   ├── app/                 # Next.js App Router dashboard
│   ├── components/          # AgentFeed, BaseMap, InputPanel, LiveRaid, ScenarioCards
│   └── lib/                 # API client & TypeScript types
├── data/                    # Defense tables, army capacities, meta tactics JSON
├── inputs/                  # Sample layouts, attacker/defender profiles, armies
├── docs/                    # Reference repo & licensing review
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
- **Phase 2 roadmap:** Village upgrade planning (`Economy` agent + `Chief Reviewer` for CWL hero-upgrade guardrails) and interactive map building-correction tools. See [`PLAN.md`](PLAN.md) for details.

---

## Contributing & Community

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
