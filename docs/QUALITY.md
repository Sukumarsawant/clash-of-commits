# Engineering quality

How the project meets the usual review criteria, and where to look for the evidence.

## Code quality and structure

- **Deterministic core, optional AI.** Every agent has an offline engine that always runs and an optional LLM layer that can only reorder and comment. LLM replies are validated (unknown ids dropped, text truncated). See [`AGENTS.md`](../AGENTS.md).
- **One contract.** Everything that crosses an agent, API or UI boundary is a Pydantic model in `backend/app/schemas.py`, mirrored in `frontend/lib/types.ts`.
- **Data, not code.** Game numbers live in `data/` (JSON), not in functions.
- **Small modules with one job.** `analysis.py` (grid maths), `composer.py` (troop fit), `tactics.py` (scoring), `village.py` (placement and upgrade planning), `village_finder.py` (saved village), `sessions.py` (agent conversations), `vision.py` (screenshots), `llm.py` (providers).
- **Explained numbers.** Every score term adds a line to `reasons`, so any recommendation can be traced.
- **Style gates.** `ruff` (unused code, undefined names), ESLint and the TypeScript compiler run in CI. `.editorconfig` and `backend/pyproject.toml` keep settings in one place.

## Security

- **No game automation, ever.** Capture is read-only (`adb screencap`, `PrintWindow`); the app and overlay only draw and speak. See [`SECURITY.md`](../SECURITY.md).
- **File names are whitelisted.** Every file a request names goes through one function (`_input_path`): letters, digits, `_`, `.`, `-` only, no `..`, fixed extensions per folder, must exist. Tests in `backend/tests/test_security_perf.py` try traversal on every endpoint that takes a name.
- **Parameterised SQL.** All database access uses `?` placeholders.
- **Secrets stay local.** Keys live in `backend/.env` (git-ignored); `/status` returns booleans only, and a test checks that no key appears in it.
- **Origin checks.** CORS is limited to configured origins and the WebSocket checks the `Origin` header.
- **Response hardening.** Backend and website send `X-Content-Type-Options`, `X-Frame-Options` and a strict referrer policy; the website also sends a `Permissions-Policy` and hides the framework header.
- **Dependencies are audited.** CI runs `pip-audit`; `npm audit --omit=dev` reports no known vulnerabilities.
- **Bounded input.** Uploads are capped at 10 MB, the screen scan keeps at most 12 screens, and per-run LLM spend is capped by `RUN_TOKEN_BUDGET`.

## Efficiency

- **Cached reference data.** Game tables are loaded once (`lru_cache`); screenshot readings are cached by content hash, so the same image is never read twice.
- **Fast engines.** Building placement for a full TH16 village takes about 0.5 s and analysing a base a few milliseconds on a laptop. `backend/tests/test_security_perf.py` fails only if they slow down by an order of magnitude.
- **No long-lived requests.** Overlay calls that take a minute run as background jobs that the overlay polls, so nothing depends on one open connection. Finished jobs are discarded after an hour.
- **Bounded memory.** The live event history is reset per run, scan sessions are capped, and optional LLM calls are skipped when the run deadline is near.
- **Lean website.** Images are WebP (about 0.3 MB in total), the logo is served through `next/image`, and scroll animations are CSS only (no script).

## Testability and maintainability

- **192 offline tests, 88% line coverage.** No network and no API keys: every LLM call goes through a `FakeLLM`, the emulator and CoC API are stubbed, and each test gets a fresh database. CI fails below 80% coverage.
- **Layered tests.** Unit (engine, placement, scoring), agent graph, API and WebSocket, vision calibration, and security/efficiency guards.
- **Deterministic by design.** Anything random or time-dependent is injected (`now` is a parameter), so tests are repeatable.
- **Docs next to code.** `README.md` (setup, API, tests), `AGENTS.md` (agent rules), `PLAN.md` (design and roadmap), `android/README.md` (app and overlay), `frontend/README.md` (website).

## Fit to the problem

The official Clash of Clans API does not expose enemy bases, builders or loot, so Vizzard reads screenshots, models the base, plans and critiques attacks, and plans your own village around the war schedule, while staying strictly read-only. See the Problem Statement in the [README](../README.md).
