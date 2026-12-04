"""Measure how well Gemini vision reads real screenshots (needs GEMINI_API_KEY).

For every inputs/bases/<name>.<png|jpg|webp> that has a hand-labelled inputs/layouts/<name>.json,
read the screenshot and compare with the labels:
  - a detection matches a label if the type is the same and it is within --tol tiles
    (positions compared relative to the Town Hall, so the grid offset doesn't matter)
  - prints precision / recall per building type and overall

    python scripts/eval_vision.py [--tol 2.0] [--save]   # --save writes the vision layout next to it
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, vision  # noqa: E402
from app.llm import get_llm  # noqa: E402
from app.schemas import BaseLayout  # noqa: E402

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def match(truth: BaseLayout, got: BaseLayout, tol: float) -> tuple[Counter, Counter, Counter]:
    tp, fp, fn = Counter(), Counter(), Counter()
    left = list(got.relative_to_town_hall())
    for t, x, y in truth.relative_to_town_hall():
        best = min((g for g in left if g[0] == t), key=lambda g: math.hypot(g[1] - x, g[2] - y), default=None)
        if best and math.hypot(best[1] - x, best[2] - y) <= tol:
            tp[t] += 1
            left.remove(best)
        else:
            fn[t] += 1
    for t, _, _ in left:
        fp[t] += 1
    return tp, fp, fn


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tol", type=float, default=2.0)
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()
    llm = get_llm()
    if llm is None:
        print("GEMINI_API_KEY not set (backend/.env)")
        return 1
    pairs = [(img, config.INPUTS_DIR / "layouts" / f"{img.stem}.json")
             for img in sorted((config.INPUTS_DIR / "bases").glob("*")) if img.suffix.lower() in MIME]
    pairs = [(i, l) for i, l in pairs if l.exists()]
    if not pairs:
        print("No screenshot has a same-named label in inputs/layouts/. Label one first.")
        return 1

    TP, FP, FN = Counter(), Counter(), Counter()
    for img, lab in pairs:
        truth = BaseLayout.model_validate(json.loads(lab.read_text(encoding="utf-8")))
        got = vision.read_base(img.read_bytes(), MIME[img.suffix.lower()], llm, name=img.name,
                               fallback_th=truth.town_hall)
        tp, fp, fn = match(truth, got, args.tol)
        TP += tp; FP += fp; FN += fn  # noqa: E702
        p = sum(tp.values()) / max(1, sum(tp.values()) + sum(fp.values()))
        r = sum(tp.values()) / max(1, sum(tp.values()) + sum(fn.values()))
        print(f"{img.name}: precision {p:.0%} recall {r:.0%}  (TH read: {got.town_hall}, truth {truth.town_hall})")
        if args.save:
            out = lab.with_name(f"{img.stem}.vision.json")
            out.write_text(got.model_dump_json(indent=1), encoding="utf-8")
    print("\nper type (tp/fp/fn):")
    for t in sorted(set(TP) | set(FP) | set(FN)):
        print(f"  {t:18} {TP[t]:3} {FP[t]:3} {FN[t]:3}")
    p = sum(TP.values()) / max(1, sum(TP.values()) + sum(FP.values()))
    r = sum(TP.values()) / max(1, sum(TP.values()) + sum(FN.values()))
    print(f"\nOVERALL precision {p:.0%} recall {r:.0%} at {args.tol} tiles; tokens used {llm.used}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
