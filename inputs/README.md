# inputs/

Static inputs for now. Later the profiles come live from the official API.

| Folder | What goes here | Used by |
|---|---|---|
| `bases/` | Enemy base screenshots (`.png/.jpg/.webp`). Take them in war scouting, fully zoomed out, whole base visible. Uploads from the dashboard land here too. | Scout (Gemini vision) |
| `layouts/` | Base layouts as JSON (`BaseLayout`). Either hand-labelled or saved from vision. A file with the **same stem** as a screenshot (`foo.png` / `foo.json`) is its ground truth for `scripts/eval_vision.py`. | Scout without Gemini; vision accuracy tests |
| `profiles/` | Player JSON in the shape of `GET /v1/players/{tag}` (your account and the enemy's). | Attacker armory, defender TH |
| `armies/` | Custom armies (see `custom_qc_hybrid.json`). | "Plan with exactly this army" |
| `villages/` | Your village (`Village`): building levels, resources, builders' timers, war times, rules. | Defense plan (Architect, Economist, Chief Reviewer) |

Everything with `synthetic` / `_synthetic` in it is hand-written test data, not a real account or base.

Why screenshots and not the API for the enemy base: the official API returns troops, spells, heroes and
TH level, but **no buildings, defense levels or layouts**.
