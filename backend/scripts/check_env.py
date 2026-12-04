"""Check the API setup without printing secrets.

    python scripts/check_env.py           # what is configured
    python scripts/check_env.py --live    # also make one Gemini call and one CoC call
    python scripts/check_env.py --live --tag "#2PP"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import coc_api, config  # noqa: E402


def mark(ok: bool) -> str:
    return "OK " if ok else "-- "


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="call Gemini and the CoC API once")
    ap.add_argument("--tag", default=config.COC_PLAYER_TAG, help="player tag for the CoC test call")
    args = ap.parse_args()

    env = config.ROOT / "backend" / ".env"
    print(f"{mark(env.exists())}backend/.env {'found' if env.exists() else 'missing (copy .env.example)'}")
    from app.llm import providers_from_config
    provs = providers_from_config()
    print(f"{mark(bool(provs))}AI chain: " + (" -> ".join(f"{p.name}[{p.kind}] {'/'.join(p.models)}" for p in provs)
                                               or "no provider (set LLM1_API_KEY or GEMINI_API_KEY)"))
    from app import coc_keys
    if coc_keys.enabled():
        print("OK CoC key: automatic (developer login set; a key for your current IP is made on first use)")
    else:
        print(f"{mark(bool(config.COC_API_KEY))}COC_API_KEY {'set (fixed IPs only)' if config.COC_API_KEY else 'not set'}"
              "  tip: set COC_DEV_EMAIL/COC_DEV_PASSWORD for any-IP keys")
    print(f"   inputs: {config.INPUTS_DIR}  db: {config.DB_PATH}")
    if not args.live:
        print("\nRun with --live to test the keys.")
        return 0

    failures = 0
    import time
    for p in provs:  # test every API and model of the fallback chain on its own
        for m in p.models:
            t0 = time.time()
            try:
                text, _ = p.call(m, 'Reply with {"ok": true}', None, None, "image/png", 30)
                print(f"OK  {p.name}[{p.kind}] {m}: {text.strip()[:40]}  ({time.time() - t0:.1f}s)")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"--  {p.name}[{p.kind}] {m}: {str(exc)[:160]}")
    if config.COC_API_KEY or coc_keys.enabled():
        if not args.tag:
            print("-- CoC: give --tag or set COC_PLAYER_TAG")
        else:
            try:
                p = coc_api.get_player(args.tag)
                print(f"OK CoC API: {p.get('name')} TH{p.get('townHallLevel')}, "
                      f"{len(p.get('troops', []))} troops, {len(p.get('heroes', []))} heroes")
            except coc_api.CocAuthError as exc:
                failures += 1
                print(f"-- CoC auth: {exc}\n   Fix: create a key for your current public IP at developer.clashofclans.com")
            except coc_api.CocApiError as exc:
                failures += 1
                print(f"-- CoC: {exc}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
