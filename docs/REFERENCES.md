# Reference repos review

Reviewed 2026-12-04 by reading GitHub pages / raw files remotely (nothing cloned, no code copied).
Facts below come from those pages; anything marked *unverified* was not confirmed.

| Repo | License | Last commit | What it actually does | What we can borrow | Verdict |
|---|---|---|---|---|---|
| [Royz2123/Clash-of-Clans-AI](https://github.com/Royz2123/Clash-of-Clans-AI) | **None found** (LICENSE 404) | 2019-06-09 | Offline attack simulator + genetic algorithms / simulated annealing for army and base optimisation. Not a bot. | Ideas only: int-grid base encoding (building→int code), per-tick attack loop, star scoring (TH / 50% / 100%). | Ideas only. No license, so no code, datasets or `.h5` model. |
| [JawadAhmadKhan04/COC](https://github.com/JawadAhmadKhan04/COC) | **Apache-2.0** | 2025-08-18 | Flask app: screenshot → YOLO detections → Town-Hall-relative coordinates → nearest training layouts (Hungarian + Procrustes). Not a bot. | **Base-layout format idea:** offsets relative to the Town Hall, per-type point sets. Apache-2.0 would allow small code reuse with notices. | Adopted the TH-relative idea (`BaseLayout.relative_to_town_hall`). Don't reuse weights/images (rights *unverified*); `hungarian_procrustes.py` unread. |
| [saurabh18082005-cyber/COC-AI](https://github.com/saurabh18082005-cyber/COC-AI) | MIT | 2026-08-05 | v0.1 YOLOv8 single-class Town Hall detector for TH18 screenshots. No game-state model; roadmap unimplemented. | Idea: a Town Hall anchor detector as step 1 of vision. Scripts are generic Ultralytics boilerplate. | Idea only. No dataset/weights shipped; YOLOv8 base weights are AGPL-3.0 (*unverified*). |
| [just-anuj/COC_war_attack_predictor](https://github.com/just-anuj/COC_war_attack_predictor) | **None found** | 2026-08-20 | Collects war data via official API, trains LogReg/RandomForest to predict 3-star attacks (claims 75.9%, *unverified*). | Ideas: war-attack row fields (attacker/defender TH, stars, destruction %, order, duration); avoid destruction % leakage. | Ideas only; no license. Useful for the memory/history schema later. |
| [tonybenoy/cocapi](https://github.com/tonybenoy/cocapi) | **GPL-3.0** | 2026-11-15 | Python wrapper for the official CoC API (sync/async, cache, retries, pagination). | **API patterns (ideas):** `Authorization: Bearer`, tag encoded as `%23…`, typed error kinds, 403 `accessDenied.invalidIp` hint, CWL fallback chain (`currentwar` → `leaguegroup`). | Re-implemented from the API docs in `coc_api.py`; no GPL code copied. Its `from_credentials` login flow is not used. |

## Avoided (gameplay automation, out of scope)
Listed only, not opened or used:
- xucongzhenshen/COC-bot
- Lokistark/COC-Automation
- anugrhaswi/Coc-Auto-Farm

## What changed in our code because of this
- `schemas.py`: `BaseLayout.relative_to_town_hall()` (TH-relative offsets) added; defenses stay on an integer tile grid.
- `coc_api.py`: tag encoded as `%23…`; failures mapped to typed errors (`CocAuthError`, `CocNotFound`, `CocRateLimited`) with a stable `kind`.
- No datasets, weights or code were taken from any repo. All sample data in `data/` is hand-written and marked `synthetic`.
