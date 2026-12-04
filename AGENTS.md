# AGENTS.md

How the War Room's agents work, and the rules for anyone (human or AI coding assistant) changing them.

## The team (battle mode)

```
           screenshot / layout JSON        player profile (API) or custom army      rules
                     │                                   │                            │
                     ▼                                   ▼                            │
   ┌────────┐  layout+analysis  ┌───────────┐  top 3 scenarios  ┌────────┐            │
   │ Scout  │ ───────────────▶  │ Tactician │ ────────────────▶ │ Critic │ ◀──────────┘
   └────────┘                   └───────────┘ ◀──── reject ──── └────────┘
                                                                     │ approve (or max rounds)
                                                                     ▼
                                                               ┌──────────┐ ─▶ SQLite memory
                                                               │ Reviewer │ ─▶ briefing
                                                               └──────────┘
```

| Agent | File | Deterministic part (always runs) | Gemini part (only with a key) |
|---|---|---|---|
| **Scout** | `backend/app/agents/scout.py` | `analysis.analyze`: damage maps (44×44, air/ground), air bias, per-side weakness, key threats, Clan Castle position | `vision.read_base`: screenshot → building boxes. We convert boxes to tiles ourselves (`vision.layout_from_detections`). |
| **Tactician** | `agents/tactician.py` | `tactics.rank`: scores every preloaded tactic for this base and army, fits the army to camp size, picks the entry side, plans spell drops and timed phases | Re-ranks the candidates and adds position-specific advice (`notes`) |
| **Critic** | `agents/critic.py` | `guardrails.check`: army/spell capacity, missing key units, player rules, memory of failures, kill zones without Freeze, central CC without Poison | Extra issues (`block`/`warn`) for things like trap zones and funnel problems; max 3 |
| **Reviewer** | `agents/reviewer.py` | Template briefing and `memory.save_run` | A plain-English briefing of up to 120 words |

Orchestration is `backend/app/graph.py` (LangGraph). The Critic can reject up to `MAX_CRITIC_ROUNDS` (3) times. A rejected tactic is excluded. A rejected *style* (from a "no air"/"no ground" rule) excludes every tactic of that style. After the last round, any plans that survived are approved.

### Shared contract
Everything that crosses an agent, API or UI boundary is a Pydantic model in `backend/app/schemas.py`:
`AgentEvent`, `BaseLayout`/`Defense`/`Calibration`, `Armory`, `Analysis`, `Scenario`, `Issue`, `RunRequest`, `OutcomeRequest`.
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

- **A tactic:** add an entry to `data/tactics/tactics.json`. Use `army_ref` for 320 housing and `spells_ref` for 11 spell slots. `test_gamedata.py` checks names and housing.
- **A defense type:** add it to `data/gamedata/defenses.json` with footprint, range, targets and dps. Add aliases so vision output maps onto it.
- **A rule type:** add it to `guardrails.parse_rules` and `guardrails.check`, plus a test.
- **A new agent (e.g. the village Upgrade agent):** add `agents/<name>.py` with `run(state, ctx) -> dict`, a node and edges in a graph, and its events. Keep the same pattern: deterministic core plus optional LLM.

## Planned: village mode agents (phase 2)
- **Economy agent:** builders, lab, heroes and equipment, using the village state plus the API.
- **Chief Reviewer (village):** checks rules like "no hero upgrades during CWL" against the war schedule.

These reuse the same Critic/guardrail and memory pattern. See PLAN.md.
