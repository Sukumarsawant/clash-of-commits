"""Check that we can read the LDPlayer 9 screen (read-only) and save one screenshot.

    python scripts/check_emulator.py              # auto: adb first, then window grab
    python scripts/check_emulator.py --source adb
    python scripts/check_emulator.py --scout --profile sample_attacker_th16.json
        # also runs the full war room on the capture (needs GEMINI_API_KEY + backend running)
"""
from __future__ import annotations

import argparse
import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import capture, config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=None, help="auto | adb | window")
    ap.add_argument("--scout", action="store_true", help="POST /scout to the running backend with this capture")
    ap.add_argument("--profile", default="sample_attacker_th16.json")
    args = ap.parse_args()

    env = capture.environment()
    print("adb:", env["adb_path"] or "not found", "| devices:", env["adb_devices"] or "none",
          "| LDPlayer window:", "found" if env["window_found"] else "not found")
    if env["adb_path"] and not env["adb_devices"]:
        print("   tip: LDPlayer > Settings > Other settings > ADB debugging > 'Open local connection' (then restart)")
    try:
        png, how = capture.capture(args.source)
    except capture.CaptureError as exc:
        print("FAIL:", exc)
        return 1
    from PIL import Image
    w, h = Image.open(io.BytesIO(png)).size
    out = config.INPUTS_DIR / "bases" / time.strftime("check_%Y%m%d_%H%M%S.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)
    print(f"OK  captured {w}x{h} via {how} -> {out}")

    if args.scout:
        import httpx
        r = httpx.post("http://localhost:8000/scout", timeout=300,
                       json={"image_file": out.name, "attacker_file": args.profile})
        if r.status_code != 200:
            print("SCOUT FAIL:", r.status_code, r.text[:500])
            return 1
        print(r.json()["summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
