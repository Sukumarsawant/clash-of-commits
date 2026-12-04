# Security Policy

## Supported Scope

CoC AI War Room is designed as a **local-first decision-support workstation** running on `localhost` (`127.0.0.1:8000` for the FastAPI backend and `localhost:3000` for the Next.js dashboard).

- **Do not expose the backend publicly** without placing it behind an authenticating reverse proxy; the local API does not implement user authentication.
- **Never commit `.env` files, API keys, or SQLite databases.** All secrets belong in `backend/.env` (ignored by `.gitignore`).
- **Status endpoint safety:** `GET /status` returns integration booleans and configured model chains only; secret keys are never logged or returned in API responses.
- **No game automation:** The emulator capture module (`backend/app/capture.py`) performs read-only screen capture (`adb exec-out screencap -p` or Win32 `PrintWindow`) and never sends touch, click, or memory-write commands.

## Reporting a Vulnerability

If you discover a security issue (such as accidental secret exposure, path traversal in upload/input resolution, or unsafe command execution), please open a private security advisory on GitHub or contact the maintainers directly rather than posting exploit details in a public issue.
