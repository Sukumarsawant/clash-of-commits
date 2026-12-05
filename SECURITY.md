# Security Policy

## Supported Scope

CoC AI War Room is designed as a **local-first decision-support workstation** running on `localhost` (`127.0.0.1:8000` for the FastAPI backend and `localhost:3000` for the Next.js dashboard).

- **Do not expose the backend publicly** without placing it behind an authenticating reverse proxy; the local API does not implement user authentication.
- **Never commit `.env` files, API keys, or SQLite databases.** All secrets belong in `backend/.env` (ignored by `.gitignore`).
- **Status endpoint safety:** `GET /status` returns integration booleans and configured model chains only; secret keys are never logged or returned in API responses.
- **No game automation:** The emulator capture module (`backend/app/capture.py`) performs read-only screen capture (`adb exec-out screencap -p` or Win32 `PrintWindow`) and never sends touch, click, or memory-write commands.

## Hardening in place

- Every file name in a request is whitelisted by one function and covered by traversal tests.
- SQL uses parameter placeholders only; `/status` never returns keys.
- Backend and website send `X-Content-Type-Options`, `X-Frame-Options` and referrer policies.
- CI audits Python dependencies with `pip-audit`. See [`docs/QUALITY.md`](docs/QUALITY.md).

## Reporting a Vulnerability

If you discover a security issue (such as accidental secret exposure, path traversal in upload/input resolution, or unsafe command execution), please open a private security advisory on GitHub or contact the maintainers directly rather than posting exploit details in a public issue.

## Privacy

- **Everything stays on your machine.** Scouted bases, your saved village (Village Finder), agent conversations, run history and outcomes live in the local SQLite database (`data/warroom.db`, ignored by git). The only outbound calls are the ones you configure: the AI providers that read screenshots, and the official Clash of Clans API.
- **Screenshots** are saved under `inputs/bases/` (ignored by git) and sent only to the AI provider you set a key for. Use a throw-away or consenting account for demos.
- **Personal settings** (`data/overlay_settings.json`, `.env`, the debug keystore and `android/build/`) are ignored by git. Player tags are public in-game identifiers, but keep them out of commits anyway.
- **The website** has no analytics, cookies or tracking. The APK it serves is debug-signed and only talks to your own backend.
