# AGENTS.md

How the War Room's agents work, and the rules for anyone (human or AI coding assistant) changing them.

## The team (battle mode)

```
  screenshot / layout JSON                 player profile (API) or custom army            rules
          │                                              │                                  │
          ▼              second look (once, with hints)  │                                  │
     ┌────────┐ ◀────────────────────┐                   ▼                                  │
     │ Scout  │ ──── reading ──▶ ┌──────────────┐  fixed base + intel  ┌───────────┐ top 3 ┌────────┐
     └────────┘                  │ Scout Critic │ ───────────────────▶ │ Tactician │ ────▶ │ Critic │
                                 └──────────────┘                      └───────────┘ ◀──── └────────┘
                                                                                     reject     │ approve
                                                                                                ▼
                                                                         SQLite memory ◀─ ┌──────────┐
                                                                         briefing      ◀─ │ Reviewer │
                                                                                          └──────────┘
```

| Agent | File | Deterministic part (always runs) | Gemini part (only with a key) |
|---|---|---|---|
| **Scout** | `backend/app/agents/scout.py` | `analysis.analyze`: damage maps (44×44, air/ground), air bias, per-side weakness, key threats, Clan Castle position, and **defense intel** (`Analysis.defenses`): every armed building's level (read, or the typical level for this TH), range, targets, dps at that level, splash / anti-tank / pushback profile, side, and whether it covers the core | `vision.read_base`: screenshot → building boxes. We convert boxes to tiles ourselves (`vision.layout_from_detections`). |
| **Scout Critic** | `agents/scout_critic.py` | `scout_check.review`: checks the reading against `th_caps.json` (counts, unlocks, level caps). It drops misread types, duplicates and extras, clamps impossible levels, lists expected-but-unseen buildings and scores a reading confidence (`Analysis.scout_report`) | If a *screenshot* reading is poor (confidence < 0.6), it sends the Scout back **once** with hints ("missed 2x AirDefense…"). The better reading is kept and cached |
| **Tactician** | `agents/tactician.py` | `composer.troop_fits`: rates every owned troop against these exact defenses (a full base of this TH is the yardstick), using splash vs small units, Infernos/Monolith vs tanks, Sweepers vs flyers, base shape, the troop's API level and war strength. `composer.compose` builds base-specific armies around the best fits (main, tank, Queen walk, wall-breaking, funnel, base-driven spells, siege). `tactics.rank` scores these **together with the famous presets** in one model (the troop-matchup term is what lets either win) and plans entry, spells and timed phases | Re-ranks the candidates and adds position-specific advice (`notes`). It sees the defense intel and the troop matchups |
| **Critic** | `agents/critic.py` | `guardrails.check`: army/spell capacity, missing key units, player rules, memory of failures, kill zones without Freeze, central CC without Poison. `guardrails.check_matchup`: army or key troop countered by this base, under-levelled key troops (API), Freeze count vs Infernos/Monolith/Scattershots on the actual path, ground armies with no way through walls, hot entry side, empty camp/spell space, scouting gaps | Extra issues (`block`/`warn`) for things like trap zones and funnel problems (max 3). It also sees each plan's troop fit and the attacker's levels |
| **Reviewer** | `agents/reviewer.py` | Template briefing (preset vs built-for-this-base, best matchups, scouting confidence) and `memory.save_run` | A plain-English briefing of up to 120 words |

Orchestration is `backend/app/graph.py` (LangGraph). The Scout Critic can send the Scout back once (`MAX_RESCOUTS`). The Critic can reject up to `MAX_CRITIC_ROUNDS` (3) times. A rejected tactic is excluded. A rejected *style* (from a "no air"/"no ground" rule) excludes every tactic of that style, composed ones included. After the last round, any plans that survived are approved.

### Shared contract
Everything that crosses an agent, API or UI boundary is a Pydantic model in `backend/app/schemas.py`:
`AgentEvent`, `BaseLayout`/`Defense`/`Calibration`, `Armory`, `Analysis`/`DefenseIntel`/`ScoutReport`, `Scenario`, `Issue`, `RunRequest`, `OutcomeRequest`.
TypeScript mirrors live in `frontend/lib/types.ts`. **Change both together.**

Every agent emits `AgentEvent`s through `ctx.say(...)`. They are streamed to `/ws` and drawn live on the dashboard. Put structured payloads in `data`; for example the Scout sends `layout` and `analysis`, and the Tactician sends `scenarios`.

## Rules for changing agents

1. **The deterministic engine is the source of truth.** The LLM may reorder, comment and raise issues. It must never invent units, numbers or positions that reach the player. Validate every LLM reply: unknown ids are dropped and text is truncated.
2. **No key = still works.** Every LLM call goes through `ctx.ask(...)`. On failure or an exhausted budget it returns `None` and the agent falls back. Tests run without a key.
3. **Budget.** One `GeminiLLM` per run with `RUN_TOKEN_BUDGET`. Token use is shown on every event.
4. **Explain numbers.** Any score term you add to `tactics.score_tactic` must also add a line to `reasons`.
5. **Game data lives in JSON** (`data/gamedata/*.json`, `data/tactics/tactics.json`), not in code. Values are approximate. Mark anything you have verified against the wiki.
6. **No game automation.** No taps, clicks, input injection, emulator control or memory reading. We read screenshots the player gives us and the official read-only API. This is a hard project rule.
7. **Secrets.** Keys only in `backend/.env` (gitignored). Never log or return them. `/status` reports booleans only.
8. **Tests.** New logic needs a test in `backend/tests/` that runs with no network or key. Use `FakeLLM` from `conftest.py` for LLM paths.

## Adding things

- **A troop:** add it to `data/gamedata/army.json` with `housing`, `flying`, `hp`, `role` (main/tank/support/wallbreak/cleanup/loot), `power` and `tags`. The composer picks it up automatically.
- **Town Hall caps:** counts and max levels per TH live in `data/gamedata/th_caps.json`. The Scout Critic and the level estimates depend on them.
- **A tactic:** add an entry to `data/tactics/tactics.json`. Use `army_ref` for 320 housing and `spells_ref` for 11 spell slots. `test_gamedata.py` checks names and housing.
- **A defense type:** add it to `data/gamedata/defenses.json` with footprint, range, targets, dps and its profile (`splash`, `anti_tank`, `pushback`), plus its counts/levels in `th_caps.json`. Add aliases so vision output maps onto it.
- **A rule type:** add it to `guardrails.parse_rules` and `guardrails.check`, plus a test.
- **A new agent (e.g. the village Upgrade agent):** add `agents/<name>.py` with `run(state, ctx) -> dict`, a node and edges in a graph, and its events. Keep the same pattern: deterministic core plus optional LLM.

## Village mode: the Defense section (overlay "🛡 DEFENSE PLAN")

Graph `graph.run_village`: **Architect → Economist → Chief Reviewer** (the Chief Reviewer can send the queue back up to 2 times without the blocked steps).

| Agent | File | Deterministic part (always runs) | LLM part (only with a key) |
|---|---|---|---|
| **Architect** | `agents/architect.py` | `village.place`: TH in the centre, rings (core/inner/outer/edge); each defense goes to the free spot that covers the most still-uncovered base tiles, then a repair pass moves outer defenses until **every base tile is reached by an air-hitting and a ground-hitting defense** (`Coverage`). Grades the current layout too when positions are known | none: positions never come from the LLM |
| **Economist** | `agents/economist.py` | `resource_status` (gold/elixir/dark vs storage cap), `builder_status` (free/busy, free time), `weights` (category priority computed per village: how far behind defense/army/heroes are, full storages, war soon, player rules), `lab_status` + `sequence` (greedy queue scheduled onto every builder **and the Laboratory** (troop research, its own slot) and money; a hero upgrade that would still run on war day is delayed until the war is over; the Economist opens with a one-line situation: lab idle, builders finishing soon, war day; each step's `war_impact`: finishes before battle day or not, hero out for the attacks, lab paused, home defense offline) | May reorder steps and add a note per step; unknown ids dropped, notes truncated |
| **Chief Reviewer (village)** | `agents/village_chief.py` | Blocks hero upgrades during CWL/"no hero upgrades during war", costs above storage cap, rushing the TH; warns on coverage gaps, full storages not being spent, buildings still upgrading at battle day; writes the briefing | none |

Inputs: `/village/scout` (overlay: captures the player's own village; vision reads buildings, resource bar and builder counter) or `/village/plan` (JSON). Village JSON in `inputs/villages/` gives levels and builder timers (the API has no buildings). With a player tag, heroes/troops and the clan's war times come from the API. Your own village is scouted from screenshots by the overlay's *Scout My Village* (`/village/self-scout`, vision reads of the home screen, builder list, Build list and Laboratory) and kept in the SQLite **Village Finder** (`app/village_finder.py`); plans and the autopilot use the latest snapshot when no village file is given, and the autopilot reminds you to scout again every `SCOUT_REMINDER_DAYS` (2). Game data: `data/gamedata/village.json` (approximate costs, times, storage caps).
