# CoC War Room overlay (Android APK)

A semi-transparent overlay drawn on top of Clash of Clans. It runs in the background as a foreground service with a notification. You tap **SCOUT THIS BASE** and get attack plans with **1★ / 2★ / 3★** chances, the army to train, spells and timed steps.

```
 LDPlayer (Android)                                 Your PC
 ┌──────────────────────────────┐      HTTP     ┌──────────────────────────────┐
 │ Clash of Clans               │  10.0.2.2:8000│ War Room backend (FastAPI)   │
 │   ┌───────────────┐ overlay  │ ────────────▶ │ /capture: screenshot LDPlayer│
 │   │ ⚔ War Room    │ 30-100%  │               │ /scout: Gemini + agents      │
 │   │ SCOUT ▶       │ opacity  │ ◀──────────── │ /events: live progress       │
 │   │ 1★ 2★ 3★ ...  │          │   plans       │ SQLite memory                │
 │   └───────────────┘          │               └──────────────────────────────┘
 └──────────────────────────────┘
```

The heavy work (Gemini, agents, database, your API keys) stays on the PC. The APK is only the UI. When you tap SCOUT, the panel turns fully transparent for a moment while the PC grabs the emulator screen, then comes back and streams the agents' progress until the plan arrives.

**It never sends input to the game.** No taps, no zoom, no auto-attack. You zoom out yourself before scouting.

## Build
```bash
# once: Android SDK command-line tools + platform 34 + build-tools 34 (see EMULATOR.md), JDK 17+
backend/.venv/Scripts/python android/build_apk.py            # -> android/build/coc-war-room.apk
backend/.venv/Scripts/python android/build_apk.py --install  # + install & launch on LDPlayer (ldconsole)
```
No Gradle. The script runs aapt2 → javac → d8 → zipalign → apksigner (debug key in `android/debug.keystore`).
Alternatively, drag `coc-war-room.apk` onto the LDPlayer window to install it.

## Use
1. On the PC: `cd backend && .venv/Scripts/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000`
2. In LDPlayer, open **CoC War Room**, then:
   - Backend URL `http://10.0.2.2:8000` (that's the PC as seen from LDPlayer) → **Test connection**
   - Pick your army profile, or type your tag. Optionally add the enemy tag and rules.
   - Set the opacity (30–100%).
   - **1) Allow "display over other apps"** (one time).
   - **2) Start overlay**. The app goes to the background.
3. In Clash of Clans: war map → open the enemy base → **zoom fully out** → tap **SCOUT THIS BASE**.
4. Watch the agents' live steps. In 30–120s you get **✔ Scouting completed** (also spoken) with the top 3 plans.

Panel buttons: **◐** cycles opacity (40/55/70/90%), **—** collapses it to a draggable ⚔ bubble (tap the bubble to reopen), **✕** stops the overlay. Drag the panel by its title.

## Attacking: ⚔ START ATTACK
1. After **Scouting completed**, train your army and start the attack. Stay fully zoomed out and don't pan.
2. Tap **⚔ START ATTACK**. The overlay hides for a moment while the PC reads your troop bar:
   - **Your army matches a scouted plan (≥70%):** that plan's deployment script is used.
   - **Anything else (custom army):** the engine builds the best plan from exactly what you brought.
3. Rings and labels on screen show **what to drop where**. The timer starts at your **first touch** on the game. If the panel doesn't react to it, tap the timer line.
4. Each step lights up at its time and is spoken aloud ("Deploy 22× Hog Rider"). The next one shows a countdown. The panel ends with "Attack plan finished", and **■ STOP ATTACK** ends it early.

Positions reuse the scout screenshot's grid, so keep the same zoom as when you scouted.

## Your village: 🛡 DEFENSE
Tap **🛡 DEFENSE ▾** for two actions. Each captures the screen, runs as a job on the PC (live progress in the panel) and never taps for you.

- **💡 UPGRADE SUGGESTIONS.** A circle marks the **Build** button (bottom right). Tap it so the list of possible upgrades opens, then press **NEXT**. The Build list scrolls and the overlay may never touch the game, so **you scroll**: the panel shrinks to the wizard and the overlay takes read-only screenshots every couple of seconds, keeping every screen where the list moved (it says "Screen 2", "Screen 3"). Scroll slowly to the end. When the list stops moving, or you tap the wizard, the agents read all screens together, check your base (air defense, ground defense, troop capacity), your storages against each cost, and when the war attacks start. Defense, Clan Castle and Town Hall upgrades that would still be running when the attacks begin are pushed down; army and similar upgrades stay fine. The best upgrade is circled if its screen is showing; otherwise scroll to it and press **NEXT** ("find it") and it is circled. **RESCAN** starts over.
- **Scout My Village (Village Finder).** A guided, read-only tour of your own village: **9 screens**, each taken when you press NEXT so it is always exactly this many: **1 home screen** (resource bar, all buildings with levels), **4 screens of the Build list** (scroll it down one screen between captures; the game shows how many builders are free right there, and that counter is what is used) and **4 screens of the Laboratory**. A short list? Use the left button to skip the rest of it. The PC reads every screen with AI vision (the slow, expensive part) and saves one snapshot in the backend database: loot against storage caps, free builders, Laboratory status, every building and troop upgrade the game offers, with the real costs and times. A building is only suggested as "new" when the game's own Build list shows it as new, so something a screenshot merely missed (an Eagle Artillery you already own) is never suggested. With your player tag the CoC API adds your Town Hall level, hero and troop levels and your clan's war: when preparation starts, when the attacks start and end (the API has no buildings, builders or loot, which is why those come from screenshots). It then tells you what to start **now** (free builders and an idle lab, only what you can afford), what comes next, and why (defense vs troops vs heroes, loot, time before the war attacks), and speaks a short summary. Scout any time; a reminder comes every 2 days (`SCOUT_REMINDER_DAYS`).
- **You don't re-enter anything.** After a scout, **Upgrade Suggestions > USE SAVED** gives the same advice from the saved village with no screenshots. Scan the Build list again only when you want fresh costs. `GET /village/snapshot` shows the latest scout and its age.
- **Laboratory.** Troop research is scheduled in its own slot. It starts when the lab is idle, and when the war is within 3 days it only starts research that finishes before the attacks (or waits until the war is over).
- **Reminders (autopilot).** The PC re-plans your village every 30 minutes (`VILLAGE_AUTOPILOT_MINUTES`, `VILLAGE_FILE` in `backend/.env`) and the overlay tells you without being asked, by notification, voice and the status line: the lab is idle, a builder is free, a builder or the lab finishes in under 30 minutes, a defense upgrade will clash with the war. Each situation is announced once.
- **🧩 LAYOUT OVERLAY.** Open an existing layout or a new empty one in the Layout Editor and zoom out. A low-opacity ghost of the full ideal base is drawn on the grid: every building as a named block (red defense, purple army, yellow resource, green CC, white TH) and cyan wall tiles. Drag your real buildings under their ghosts. **↻ REALIGN** re-reads the grid if the ghost is off.

**👁** (panel header) hides or shows only the building overlay, while **—** minimizes only the panel. **✖ END** removes the overlay. In settings, pick your village file for building levels, builder timers and war times (the API has no buildings).

## Dashboard: the agents at work
Open the app and tap **Open dashboard**. It shows the agent team, what each one said, what the critics rejected, and the whole conversation in order:
- **Agents:** the team for the run (attack plan: Scout, Scout Critic, Tactician, Critic, Reviewer; village plan: Architect, Economist, Chief Reviewer), with what each does, how many messages it sent and how many were rejected. The agent speaking right now is marked amber.
- **Verdict:** the final briefing, plus totals: messages, rejections, rounds, tokens.
- **Conversation:** every message as a card with the agent, the kind (thought, proposal, critique, verdict) and the round. Critiques are outlined amber, rejections red. When a plan is rejected you see the Tactician revise in the next round. **Critiques & verdicts** filters the list to just the critics.
- **Live / History:** Live follows the run on the PC as it happens. History lists past runs (every scout and upgrade plan is kept in the backend database) and opens any of them to look back at who said what.

## Enemy data from the official API
- **War / CWL:** with your player tag set, the backend reads your clan's current war roster. Gemini reads the enemy's name and map number from the scout screen, and the backend fetches that enemy's profile: TH level and hero levels.
- **Any other enemy:** type their tag in "Enemy player tag".
- **Multiplayer battles:** the API can't say who the enemy is, so only the screenshot is used.

The API's TH level always wins over the screenshot's guess. Enemy heroes lower the star chances, ground attacks more than air.

## On a real phone
Run the backend with `--host 0.0.0.0` and set the URL to your PC's LAN IP (e.g. `http://192.168.1.20:8000`). Capture still happens on the PC through LDPlayer. Reading a phone's own screen (MediaProjection) is a next step.
