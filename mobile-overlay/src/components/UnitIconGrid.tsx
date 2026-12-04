import { useState } from 'react';
import { getClashAssetUrl, splitNoisyUnits } from '../data/clashAssets';
import type { UnitBadge } from '../types/hud';

function UnitIconTile({ unit }: { unit: UnitBadge }) {
  const [failed, setFailed] = useState(false);
  const src = unit.imageUrl ?? getClashAssetUrl(unit.name, unit.kind);
  const shortName = unit.name.replace(/ Spell$/i, '');

  return (
    <div
      title={`${unit.name} (${unit.count})`}
      className="flex w-[52px] shrink-0 flex-col items-center overflow-hidden rounded-md border border-white/10 bg-black/55 p-1 sm:w-[58px]"
    >
      <div className="aspect-square w-full overflow-hidden rounded bg-black/40">
        {!failed ? (
          <img
            src={src}
            alt={unit.name}
            loading="lazy"
            onError={() => setFailed(true)}
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center text-[10px] font-semibold text-zinc-300">
            {shortName.slice(0, 3).toUpperCase()}
          </div>
        )}
      </div>
      <span className="mt-0.5 font-mono text-[10px] font-semibold leading-none text-white sm:text-[10.5px]">
        {unit.count}
      </span>
    </div>
  );
}

interface UnitSectionProps {
  title: string;
  units: UnitBadge[];
}

export function UnitColumnSection({ title, units }: UnitSectionProps) {
  if (!units.length) return null;
  const expanded = units.flatMap<UnitBadge>((u) => {
    const parsed = splitNoisyUnits(u.name, u.kind, u.count);
    if (parsed.length > 1) return parsed;
    return [u];
  });
  return (
    <div className="min-w-0">
      <div className="mb-1 text-[9.5px] font-medium uppercase tracking-wider text-zinc-400 sm:text-[10px]">
        {title}
      </div>
      <div className="hud-scroll flex flex-nowrap gap-1.5 overflow-x-auto pb-0.5">
        {expanded.map((u, idx) => (
          <UnitIconTile key={`${u.kind}-${u.name}-${idx}`} unit={u} />
        ))}
      </div>
    </div>
  );
}
