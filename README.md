# CoC AI Overlay — Clash of Clans Tactical Assistant

A lightweight, floating tactical HUD for **Clash of Clans** built with **React + TypeScript + Tailwind CSS**, packaged with **Capacitor**, and rendered above the live game via a minimal **Kotlin Android `SYSTEM_ALERT_WINDOW` + `MediaProjection` overlay**.

> **Current Phase:** **Frontend-Only Interactive Prototype.** All battlefield scans, building detections, target coordinates, and tactical plans inside `mobile-overlay/` run locally with realistic mock gameplay datasets—no FastAPI, Gemini, HTTP, or WebSocket dependencies required.

---

## 1. Project Overview

**CoC AI Overlay** lets Clash of Clans players inspect base layouts, view priority targets on a compact battlefield radar, and follow step-by-step attack checklists **without leaving the game screen**.

Opening the Android app from the app drawer displays a full-screen **Control Panel** for permissions, overlay management, BlueStacks/device telemetry, HUD settings, and frontend diagnostics. Starting the overlay places a draggable **`AI`** floating bubble above Clash of Clans that expands into a compact, translucent tactical HUD (`?mode=hud`).

---

## 2. Problem Statement

Switching between Clash of Clans and external strategy guides or note apps during a 30-second raid scout or Clan War attack breaks focus and risks timing out. Players need a non-intrusive, manual decision-support assistant directly over gameplay—without violating game policies through automated taps or bots.

---

## 3. Features

### Separate Full-Screen Control Panel (App Drawer Entry)
- **Header:** CoC AI branding, app version (`0.1.0`), and live overlay state badge (`Stopped` / `Running` / `Preview Active`).
- **Overlay Management:** Start/Stop Floating Overlay, `SYSTEM_ALERT_WINDOW` permission status + Android Settings shortcut, and `MediaProjection` status.
- **BlueStacks / Device Status:** Live Android version/SDK (or explicit `Web Browser (Android N/A)` outside APK), actual screen resolution, orientation (`landscape` / `portrait`), and overlay capability.
- **HUD Configuration:** Persisted in `localStorage` (`coc_ai_hud_settings_v1`) and synced to the native service:
  - Enable/disable floating assistant
  - Default HUD position (`Center`, `Top Right`, `Bottom Right`, `Top Left`) + **Reset Overlay Position**
  - Launch behavior (`Compact Bubble First` vs `Open Expanded HUD`)
  - Toggle optional sections (**Army Composition**, **Builders & Lab**, **Clan War & Resources**)
- **Diagnostics:** One-click frontend diagnostic runner verifying overlay UI, bubble expand/collapse, HUD expansion, mock analysis pipeline, navigation, and `localStorage` persistence.

### Floating Tactical HUD (`?mode=hud` Overlay)
- **Top Bar:** `CoC AI` branding, local status indicator (`Standby`, `Scanning`, `Ready`, `Overlay Live`), Minimize (`–`), and Close (`×`).
- **Capture & Analyze (Mock AI Pipeline):** Triggers native `MediaProjection` screen capture (when inside Android `OverlayService`) or simulated capture in browser preview, animates radar scan stages, and renders realistic local tactical intel.
- **Overview Tab:** Current game status (`War Scout`, `Multiplayer Raid`, `Home Village`), Town Hall estimate, Gold/Elixir/Dark Elixir summary, available troops, and compact accordions for Army Composition, Builders & Lab timers, and Clan War & Resources.
- **Strategy Tab:** Recommended strategy + star estimate, interactive **Battlefield Radar** with tappable `(x_pct, y_pct)` pins, expandable **Target Priorities**, deployment cues, and checkable **Step-by-Step Attack Plan**.

---

## 4. System Architecture

```text
┌────────────────────────────────────────────────────────────────┐
│ Android / BlueStacks                                           │
│                                                                │
│  [App Drawer Launch] ──▶ ControlPanel.tsx (Full-Screen Setup)  │
│        │                                                       │
│        │ Capacitor OverlayPlugin.kt                            │
│        ▼                                                       │
│  OverlayService.kt (Foreground Service · MediaProjection)      │
│   ├── Draggable "AI" Bubble (TYPE_APPLICATION_OVERLAY)         │
│   └── Expanded WebView (?mode=hud via WebViewAssetLoader)      │
│         └── TacticalHud.tsx + BattlefieldRadar.tsx             │
│               └── Local Mock Scenarios (src/data/mockScenarios)│
└────────────────────────────────────────────────────────────────┘
```

---

## 5. Technology Stack

- **Frontend HUD & Control Panel:** React 19, TypeScript 5.7, Tailwind CSS v4, Vite 6
- **Native Mobile Wrapper:** Capacitor 7 (`@capacitor/core`, `@capacitor/cli`, `@capacitor/android`)
- **Minimal Android Native Layer:** Kotlin (`MainActivity.kt`, `OverlayPlugin.kt`, `OverlayService.kt`), `WindowManager` (`TYPE_APPLICATION_OVERLAY`), `MediaProjection` + `ImageReader`, `androidx.webkit:webkit` (`WebViewAssetLoader`)
- **Automated Frontend Tests:** Node.js built-in test runner (`node --experimental-strip-types --test`)

---

## 6. Repository Structure

```text
clash-of-commits/
├── README.md                          # Project documentation (this file)
├── track.md                           # Master overlay checklist & notes
├── mobile-overlay/                    # Primary Capacitor + React HUD project
│   ├── package.json
│   ├── capacitor.config.ts
│   ├── vite.config.ts
│   ├── tsconfig.json
│   ├── index.html
│   ├── src/
│   │   ├── App.tsx                    # Routes ?mode=hud vs ControlPanel
│   │   ├── bridge/overlay.ts          # Capacitor OverlayPlugin + AndroidOverlay bridge
│   │   ├── state/hudStore.ts          # Settings persistence, state machine & diagnostics
│   │   ├── data/mockScenarios.ts      # Local Clash of Clans tactical datasets
│   │   ├── types/hud.ts               # TypeScript contracts
│   │   └── components/
│   │       ├── ControlPanel.tsx       # Full-screen Android Control Panel dashboard
│   │       ├── TacticalHud.tsx        # Compact floating CoC AI HUD
│   │       └── BattlefieldRadar.tsx   # Interactive miniature coordinate radar
│   ├── android-overlay-src/           # Minimal Kotlin + Manifest overlay files
│   │   ├── AndroidManifest.xml
│   │   ├── MainActivity.kt
│   │   ├── OverlayPlugin.kt
│   │   └── OverlayService.kt
│   └── tests/
│       └── hud.test.ts                # Automated frontend & native contract tests
├── frontend/                          # Original Next.js War Room starter (legacy)
├── backend/                           # FastAPI backend scaffold (unused in frontend-only phase)
└── data/                              # Sample JSON layouts
```

---

## 7. Android Overlay & BlueStacks Setup

### Prerequisites
- **Node.js 22+** & **npm**
- **Android Studio** (JDK 17+, Android SDK Platform 34/35, Build-Tools, Platform-Tools `adb`)
- **BlueStacks 5** (with **ADB** enabled in **Settings → Advanced**) or a physical Android phone with **USB Debugging**

### 1. Run Frontend Tests & Build Bundle
```powershell
cd mobile-overlay
npm test
npm install
npm run build
```

### 2. Initialize Capacitor Android & Copy Native Overlay Layer
```powershell
cd mobile-overlay
npx cap add android
Copy-Item android-overlay-src\AndroidManifest.xml android\app\src\main\AndroidManifest.xml -Force
Copy-Item android-overlay-src\*.kt android\app\src\main\java\com\clashofcommits\overlay\ -Force
```
Add `implementation("androidx.webkit:webkit:1.12.1")` inside `dependencies { ... }` in `mobile-overlay/android/app/build.gradle`, then sync:
```powershell
npm run cap:sync
```

### 3. Build Debug APK & Install on BlueStacks
```powershell
cd android
.\gradlew assembleDebug
adb connect 127.0.0.1:5555
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

### 4. Gameplay Verification Flow
1. Launch **CoC AI Overlay** in BlueStacks → full-screen **Control Panel** opens.
2. Under **Overlay**, tap **Open Settings** and grant **Display over other apps**.
3. Tap **Start Floating Overlay** and accept Android's screen-capture prompt.
4. Open **Clash of Clans** → drag the **`AI`** bubble anywhere within screen bounds → tap to expand the HUD.
5. Tap **Capture & Analyze**, explore **Overview** / **Strategy** / **Battlefield Radar**, minimize back to the **`AI`** pill, and reopen **CoC AI Overlay** anytime to adjust settings or stop the service.
