> **Archived design note.** This was the plan for a Capacitor/React overlay. The overlay that ships is the native Android app in [`android/`](android/README.md).

# Clash of Clans AI Mobile Overlay — Master Plan & Task Tracker (`track.md`)

> **Goal:** Run a floating React + Tailwind HUD over the real Clash of Clans Android app, capture the battlefield via `MediaProjection`, send screenshots over Wi-Fi to the laptop's FastAPI AI backend, and display strategic recommendations + target coordinates without switching apps or automating gameplay.

---

## 1. Architecture Overview (Why This Works Fast for a Hackathon)

```
┌─────────────────────────────────────────────────────────────┐
│ Android Phone (Clash of Clans open in background)           │
│                                                             │
│  ┌──────────────────┐   tap   ┌──────────────────────────┐  │
│  │ Floating Bubble  │ ──────▶ │ Floating WebView HUD     │  │
│  │ (WindowManager)  │         │ (React + Tailwind CSS)   │  │
│  └──────────────────┘         └────────────┬─────────────┘  │
│                                            │ JS Bridge      │
│  ┌─────────────────────────────────────────▼─────────────┐  │
│  │ OverlayService.kt (Foreground Service)                │  │
│  │  • TYPE_APPLICATION_OVERLAY (SYSTEM_ALERT_WINDOW)     │  │
│  │  • MediaProjection + VirtualDisplay + ImageReader     │  │
│  │  • Hides HUD 80ms -> grabs CoC frame -> JPEG base64   │  │
│  └─────────────────────────────────────────┬─────────────┘  │
└────────────────────────────────────────────┼────────────────┘
                                             │ Wi-Fi (HTTP + WS)
                                             ▼
┌─────────────────────────────────────────────────────────────┐
│ Laptop Backend (FastAPI + LangGraph + Gemini Vision)        │
│  • uvicorn app.main:app --host 0.0.0.0 --port 8000          │
│  • POST /analyze-screen  (Vision + multi-agent plan)        │
│  • WS   /ws              (Live Scout/Tactician/Critic/Rev)  │
└─────────────────────────────────────────────────────────────┘
```

**Why keep the HUD in React instead of Kotlin XML/Compose?**
- `OverlayService.kt` opens a floating `android.webkit.WebView` loaded from Capacitor's local bundle (`https://appassets.androidplatform.net/assets/public/index.html?mode=hud`).
- You write **100% of the HUD UI and Wi-Fi API logic in React + Tailwind**.
- Kotlin is kept minimal (~3 files: `MainActivity.kt`, `OverlayPlugin.kt`, `OverlayService.kt`) solely for permissions, floating window, and `MediaProjection` screen capture.

---

## 2. Task Checklist

### Phase 1: Required Software & Environment Check
- [x] Verify Node.js & npm (`node v22.16.0`, `npm 11.16.0` detected)
- [x] Verify Python (`Python 3.14.8` detected)
- [ ] **Install JDK 17 or 21** (Eclipse Temurin / Android Studio bundled JBR) — *not yet installed on this PC*
- [ ] **Install Android Studio + Android SDK (API 34/35) + Platform-Tools (`adb`)** — *not yet installed on this PC*
- [ ] Enable **Developer Options** & **USB Debugging** on your Android phone
- [ ] Connect phone & laptop to the **same Wi-Fi network**

### Phase 2: Laptop AI Backend (Wi-Fi + Screen Analysis)
- [ ] Create `backend/.venv` and install Python dependencies (`pip install -r backend/requirements.txt`)
- [ ] Add `POST /analyze-screen` endpoint (accepts JPEG base64 screenshot + mode)
- [ ] Add Gemini Vision analyzer with automatic fallback to demo mode when `GEMINI_API_KEY` is empty
- [ ] Stream Scout → Tactician → Critic → Reviewer events over `/ws` during screen analysis
- [ ] Enable mobile WebView CORS (`*` / Capacitor / `appassets.androidplatform.net` origins)
- [ ] Run `pytest` on backend tests and verify `uvicorn --host 0.0.0.0 --port 8000`
- [ ] Allow TCP port `8000` in Windows Defender Firewall for Private/Local Wi-Fi

### Phase 3: React + Tailwind + Capacitor Mobile Overlay Project (`mobile-overlay/`)
- [ ] Scaffold Vite + React + TypeScript + Tailwind CSS project in `mobile-overlay/`
- [ ] Build **Launcher Screen** (Backend IP config, `/health` test, Overlay permission button, Start Overlay button, Browser Screenshot Simulator)
- [ ] Build **Floating HUD Screen (`?mode=hud`)** (Capture & Analyze button, Target Pins & Coordinates, Tactical Steps, Live Agent Feed, Minimize/Stop)
- [ ] Install `@capacitor/core`, `@capacitor/cli`, `@capacitor/android` and initialize `android/` project
- [ ] Build production bundle (`npm run build`) and sync (`npx cap sync android`)

### Phase 4: Minimal Kotlin Native Android Integration (`mobile-overlay/android/`)
- [ ] Configure `AndroidManifest.xml` (`SYSTEM_ALERT_WINDOW`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PROJECTION`, `POST_NOTIFICATIONS`, `INTERNET`, `usesCleartextTraffic="true"`)
- [ ] Add `androidx.webkit:webkit` dependency in `app/build.gradle` for `WebViewAssetLoader`
- [ ] Create `OverlayService.kt` (draggable floating bubble + expandable React WebView HUD + `MediaProjection` capture)
- [ ] Create `OverlayPlugin.kt` (Capacitor bridge for overlay permissions, start/stop service)
- [ ] Wire `MainActivity.kt` (`MediaProjectionManager` consent launcher + notification permission + plugin registration)

### Phase 5: Build APK, Install on Phone & Live Test over Clash of Clans
- [ ] Open `mobile-overlay/android` in Android Studio (or run `.\gradlew assembleDebug`)
- [ ] Install APK on phone (`adb install -r app/build/outputs/apk/debug/app-debug.apk`)
- [ ] Start laptop backend on `0.0.0.0:8000` and note laptop Wi-Fi IP (`ipconfig`)
- [ ] Grant **Display over other apps** permission to **CoC AI Overlay**
- [ ] Enter `http://<LAPTOP_IP>:8000` in the app and verify **Connected**
- [ ] Tap **Start Overlay & Screen Capture** and accept the Android screen recording prompt
- [ ] Open **Clash of Clans**, tap the floating **AI** bubble, tap **Analyze Screen**, and verify tactical HUD updates

---

## 3. Complete Mobile Procedure (Once Android Studio is Installed)

### Step A — Install Android Studio & Verify `adb`
1. Download and install **Android Studio** (includes JDK + Android SDK + `adb`).
2. In Android Studio → **More Actions → SDK Manager**:
   - Install **Android SDK Platform 34** (or 35)
   - Under **SDK Tools**, ensure **Android SDK Build-Tools** and **Android SDK Platform-Tools** are checked.
3. Add Android SDK & Java to Windows PATH (or use Android Studio's **Build → Build APK(s)** button):
   - `%LOCALAPPDATA%\Android\Sdk\platform-tools`
4. On your Android phone:
   - **Settings → About phone → Tap "Build number" 7 times**
   - **Settings → System → Developer options → Enable "USB debugging"**
   - Plug in USB cable and accept **"Allow USB debugging"** prompt on phone.
   - Verify on laptop PowerShell: `adb devices` (should show `<serial> device`).

### Step B — Start Laptop AI Backend for Wi-Fi
1. Find your laptop Wi-Fi IPv4 address:
   ```powershell
   ipconfig
   ```
   Look for **Wireless LAN adapter Wi-Fi → IPv4 Address** (e.g., `192.168.1.42`).
2. Start FastAPI listening on all interfaces (`0.0.0.0`):
   ```powershell
   cd backend
   .venv\Scripts\activate
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
3. If the phone cannot reach `http://<LAPTOP_IP>:8000/health`, run once in an **Administrator** PowerShell to open port 8000 on local Wi-Fi:
   ```powershell
   New-NetFirewallRule -DisplayName "CoC AI Backend 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
   ```

### Step C — Build & Install the APK
```powershell
cd mobile-overlay
npm run build
npx cap sync android
cd android
.\gradlew assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
```
*(Or open `mobile-overlay/android` in Android Studio and click **Run ▶** directly onto your connected phone.)*

### Step D — Demo Flow on Phone
1. Open **CoC AI Overlay** on your phone.
2. Tap **Grant Overlay Permission** → enable **Allow display over other apps** → press Back.
3. Enter your laptop IP URL (`http://192.168.1.42:8000`) → tap **Test Connection** → confirm green **Connected**.
4. Tap **Start Floating Overlay** → allow notifications (if asked) → tap **Start now** (Entire screen) on the Android screen capture dialog.
5. Minimize the launcher and open **Clash of Clans** (go to an attack scout screen or village).
6. Tap the floating **`AI`** bubble on the edge of the screen → HUD expands over Clash of Clans.
7. Tap **Analyze Screen** → HUD briefly hides for 80ms to capture a clean CoC screenshot, sends it over Wi-Fi to your laptop, and displays detected buildings/troops, target coordinates, and the multi-agent attack recommendation!
