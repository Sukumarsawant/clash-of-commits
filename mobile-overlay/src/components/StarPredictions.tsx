import { Star } from 'lucide-react';
import type { StarChances } from '../types/hud';

interface StarPredictionsProps {
  chances: StarChances;
}

export function StarPredictions({ chances }: StarPredictionsProps) {
  const rows = [
    { stars: 1, pct: chances.oneStar },
    { stars: 2, pct: chances.twoStar },
    { stars: 3, pct: chances.threeStar },
  ];

  return (
    <div className="grid grid-cols-3 gap-1 sm:gap-1.5">
      {rows.map((row) => (
        <div
          key={row.stars}
          className="flex min-w-0 items-center justify-between gap-1 rounded-md border border-white/10 bg-black/50 px-1.5 py-1 sm:px-2 sm:py-1.5"
        >
          <div className="flex shrink-0 items-center gap-0.5" aria-label={`${row.stars} star chance`}>
            {Array.from({ length: row.stars }).map((_, idx) => (
              <Star
                key={idx}
                className="h-2.5 w-2.5 fill-yellow-400 text-yellow-400 sm:h-3 sm:w-3"
              />
            ))}
          </div>
          <span className="font-mono text-[11px] font-semibold text-yellow-400 sm:text-xs">
            {row.pct}%
          </span>
        </div>
      ))}
    </div>
  );
}
