# PLAN.md: CoC AI War Room

## Goal
A team of AI agents that scouts an enemy base, proposes and critiques attack plans, and guides the raid live. It also plans village upgrades later. It is decision support only: **no game automation**.

Judging weights we optimise for: Battle intelligence 30, Upgrade planning 25, Agent teamwork and guardrails 25, Dashboard 20.

---

## Data sources: what we can actually get

| Need | Source | Status |
|---|---|---|
| My troops, spells, heroes, sieges + levels, TH | Official API `GET /v1/players/{tag}` | ✅ `coc_api.py`, with cache fallback |
| Enemy TH level + heroes | Same endpoint with the enemy tag | ✅ |
| **Enemy buildings, positions, defense levels** | **Not in the API.** Must come from a screenshot | ✅ Gemini vision → `vision.py` |
| Defense range / dps / air-or-ground | Our reference table `data/gamedata/defenses.json` | ✅ approximate, verify |
| Army capacity per TH | `data/gamedata/army.json` | ✅ approximate, overridable |
| War schedule (for village mode) | API: `/clans/{tag}/currentwar`, `/currentwar/leaguegroup` | ⏳ phase 2 |

The original idea was "fetch the enemy's defense levels from the API". **That is not possible.** The screenshot is the only source for the enemy base. Vision reads levels only when it is confident. Otherwise we scale damage by the defender's TH level.

## How it works (battle mode, built)

1. **Input.** Pick a screenshot (`inputs/bases/`) or a layout JSON (`inputs/layouts/`). Then pick your army: player tag (API), a saved profile, or a custom army. The enemy profile and your rules are optional.
2. **Scout reads the base.** Gemini returns building boxes. We convert them to the 44×44 tile grid ourselves:
   - **Zoom-proof:** tile size = median of (box width ÷ known footprint) over all detected buildings.
   - **Pan-proof:** the detected base is centred on the grid. Positions are compared relative to the Town Hall.
   - Footprint centre = bottom of the sprite minus half a diamond, which corrects for building height.
   - Tested at three zoom levels with synthetic projections (`tests/test_vision.py`).
3. **Analysis ("divide into blocks").** For each of the 44×44 tiles we compute air and ground dps from every defense's range and targets. From that we get:
   - **Air bias**, from air-only vs ground-only damage. It decides air vs ground attacks.
   - Per-side weakness for the four sides of the diamond, which picks the entry side.
   - Key threats (Infernos, Scattershots, ADs, Eagle, Monolith, CC) and kill zones on the main path.
4. **Tactician.** Scores 10 preloaded meta tactics (`data/tactics/tactics.json`): QC LaLo, QC Hybrid, E-Drag, Dragons, Dragon Riders, Root Riders, Yeti, Super Archer Blimp, PEKKA Bowler and Mass Hog.
   - It fits each tactic's army to your camps, using only troops you have.
   - It picks the entry side, funnel points, spell drops on real buildings, and timed phase callouts.
   - It estimates **P(3★)** and **P(≥2★)**, listing every factor in `reasons`.
   - A custom army is kept as given and matched to the tactic it resembles.
5. **Critic.** Checks capacity, missing key units, your rules, past failures, a kill zone without Freeze, and a central CC without Poison. Gemini can add issues. Rejected plans are dropped, and the Tactician revises (up to 3 rounds).
6. **Reviewer.** Writes the briefing and saves the run and its scenarios to SQLite.
7. **Live raid.** The dashboard has a 3:00 timer with step-by-step callouts, spoken aloud by browser TTS. Each spell lights up on the map when it's due.
8. **Learning.** After attacking, the player enters stars and %. The next estimates blend in those real results. Repeated failures are blocked by the Critic.

### About the win probability
It is a **hand-tuned logistic model**, not a trained one. The terms are: tactic baseline, base air/ground lean, entry-side weakness, troop/hero level ratio, TH difference, counters on the base, and army availability. It becomes data-driven as outcomes are recorded. With more time, fit the weights to the outcomes table with logistic regression. Avoid destruction-% leakage (see REFERENCES.md).

## Live game: input and output
- **Input = a screenshot during war preparation or scouting.** There is no timer there, so the player has time to upload. Multiplayer gives only 30s to scout, which is too short for upload plus analysis. War / CWL is the main use case.
- **Output = the dashboard on a second screen** (laptop, or a tablet next to the phone). It shows the plan, the overlay, and the live raid timer with voice callouts. The player presses "Start attack timer" when the battle starts.
- We never read or touch the game while it runs.

## Should we test on an emulator?
**Not needed, and not as a bot.** Recommendation:
- Use the **phone's own screenshots** (war map → scout base → screenshot). Real resolution, real UI.
- An emulator (BlueStacks/LDPlayer) is fine **only as a screenshot source** during development: fixed resolution, easy capture on the laptop. **No macros, auto-tap or input scripts.** That is gameplay automation and breaks both Supercell's terms and our scope.
- The live demo uses a phone (or emulator) screenshot uploaded to the dashboard.

## How we test

| Level | What | How |
|---|---|---|
| Unit (no keys) | Game data consistency, grid maths at different zooms, analysis, army fitting, scoring direction, rules, memory, API error mapping | `cd backend && python -m pytest -q` (192 tests) |
| Agent team (no keys) | Full LangGraph run, rule rejection → style-aware revision, LLM critic block (FakeLLM), pause/resume, impossible rules | `tests/test_graph.py` |
| API | `/run` streams events over `/ws`, outcome roundtrip, uploads, bad inputs, no-key screenshot error | `tests/test_main.py` |
| Keys | Gemini + CoC actually reachable | `python scripts/check_env.py --live` |
| Vision accuracy | Precision/recall per building type vs hand-labelled screenshots | Put `x.png` in `inputs/bases` and its labels in `inputs/layouts/x.json`, then run `python scripts/eval_vision.py` |
| Plan quality | Do players agree, and do we get the stars? | Record outcomes in the UI. Compare predicted P(3★) with actual stars per tactic |
| End to end | Upload screenshot → plan → live raid | Run both servers and follow the demo script below |

## Team split (4 people)

| Person | Owns | Next tasks |
|---|---|---|
| **A: Vision / Scout** | `vision.py`, `analysis.py`, `inputs/bases` + labels | Collect 10+ real screenshots and label 5. Run `eval_vision.py`. Tune the prompt and `ISO_RATIO`. Try `GEMINI_VISION_MODEL` = a pro model. Add a "correct a building" edit on the map. |
| **B: Tactics / Data** | `tactics.json`, `defenses.json`, `army.json`, `tactics.py` | Verify numbers against the wiki. Add TH17 buildings. Tune weights. Add tactics (Blizzard, Smash variants). Add per-tactic hero equipment hints. |
| **C: Agents / Guardrails / Memory** | `graph.py`, `agents/`, `guardrails.py`, `memory.py`, `llm.py` | More rule types. Critic "trap zone" heuristic (open gaps in the core). Use memory of similar bases, not only same TH. Village mode graph (phase 2). |
| **D: Dashboard** | `frontend/` | Polish the map (building icons, hover info). Run history page. Upgrade timeline (phase 2). Mobile-friendly live raid view. |

## Phases
1. **Battle core.** ✅ Built: scout, analysis, tactics, critic loop, memory, dashboard, live raid.
2. **Real data hardening.** Real screenshots, vision eval, wiki-verified numbers, real API profiles.
3. **Village mode.** ✅ Built: the Architect places buildings with full air and ground coverage, the Economist schedules upgrades onto every builder and the Laboratory around the war window, and the Chief Reviewer verifies the schedule (heroes never overlap war day). The player's own village is scouted from screenshots and saved in the Village Finder. Remaining: equipment and magic items.
4. **Polish and demo.** Demo script, cached runs for an offline fallback, slides.

## Demo script (5 min)
1. Upload a real enemy screenshot. The Scout fills the map live and the heatmap shows the weak side.
2. The Tactician proposes 3 plans with probabilities and reasons.
3. Add the rule "no air attacks". The Critic rejects in red and the Tactician revises.
4. Start the live raid: voice callouts play and the spells light up on the map.
5. Record "1★, 55%". Re-run, and the estimate for that tactic drops. Two failures block it.
6. Press Pause mid-run to show human override.
