import { useState } from 'react';
import type { DetectedBuilding, TargetPriority } from '../types/hud';

interface BattlefieldRadarProps {
  buildings: DetectedBuilding[];
  targets: TargetPriority[];
}

type SelectedMarker =
  | { kind: 'target'; title: string; x: number; y: number; detail: string }
  | { kind: 'building'; title: string; x: number; y: number; detail: string };

const CATEGORY_DOT: Record<DetectedBuilding['category'], string> = {
  town_hall: 'bg-amber-400 ring-amber-300/60',
  defense: 'bg-rose-400 ring-rose-300/50',
  resource: 'bg-emerald-400 ring-emerald-300/50',
  cc: 'bg-sky-400 ring-sky-300/50',
  trap_zone: 'bg-orange-400 ring-orange-300/50',
};

export function BattlefieldRadar({ buildings, targets }: BattlefieldRadarProps) {
  const [selected, setSelected] = useState<SelectedMarker | null>(() =>
    targets[0]
      ? {
          kind: 'target',
          title: `#${targets[0].order} ${targets[0].title}`,
          x: targets[0].x_pct,
          y: targets[0].y_pct,
          detail: targets[0].deployment,
        }
      : null,
  );

  return (
    <div className="rounded-xl border border-slate-700/70 bg-slate-900/75 p-2">
      <div className="mb-1.5 flex items-center justify-between text-[10px] text-slate-400">
        <span className="font-semibold uppercase tracking-wider text-amber-300/90">
          Battlefield Radar
        </span>
        <span className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full bg-rose-400" /> Def
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400" /> TH
          </span>
          <span className="inline-flex items-center gap-1 text-cyan-300">
            ① Target
          </span>
        </span>
      </div>

      {/* Compact tactical grid */}
      <div className="relative h-28 w-full overflow-hidden rounded-lg border border-slate-700/80 bg-slate-950/90">
        {/* Grid lines & crosshair */}
        <div
          className="pointer-events-none absolute inset-0 opacity-25"
          style={{
            backgroundImage:
              'linear-gradient(to right, #475569 1px, transparent 1px), linear-gradient(to bottom, #475569 1px, transparent 1px)',
            backgroundSize: '20% 25%',
          }}
        />
        <div className="pointer-events-none absolute inset-x-0 top-1/2 h-px bg-amber-500/15" />
        <div className="pointer-events-none absolute inset-y-0 left-1/2 w-px bg-amber-500/15" />

        {/* Detected buildings */}
        {buildings.map((b) => (
          <button
            key={b.id}
            type="button"
            title={`${b.label} (${b.x_pct}%, ${b.y_pct}%)`}
            onClick={() =>
              setSelected({
                kind: 'building',
                title: b.label,
                x: b.x_pct,
                y: b.y_pct,
                detail: b.note,
              })
            }
            style={{ left: `${b.x_pct}%`, top: `${b.y_pct}%` }}
            className={`absolute -translate-x-1/2 -translate-y-1/2 h-2.5 w-2.5 rounded-full ring-2 transition-transform active:scale-125 ${CATEGORY_DOT[b.category]}`}
          />
        ))}

        {/* Numbered target pins */}
        {targets.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() =>
              setSelected({
                kind: 'target',
                title: `#${t.order} ${t.title}`,
                x: t.x_pct,
                y: t.y_pct,
                detail: t.deployment,
              })
            }
            style={{ left: `${t.x_pct}%`, top: `${t.y_pct}%` }}
            className="absolute -translate-x-1/2 -translate-y-1/2 flex h-5 w-5 items-center justify-center rounded-full border border-cyan-200 bg-cyan-500/90 text-[10px] font-bold text-slate-950 shadow-md shadow-cyan-500/30 transition-transform hover:scale-110 active:scale-95"
          >
            {t.order}
          </button>
        ))}
      </div>

      {/* Selected marker readout */}
      <div className="mt-1.5 flex items-center justify-between gap-2 rounded-md bg-slate-950/80 px-2 py-1 text-[11px]">
        {selected ? (
          <>
            <span className="truncate font-medium text-slate-100">
              {selected.title}{' '}
              <span className="text-slate-400">· {selected.detail}</span>
            </span>
            <span className="shrink-0 font-mono text-[10px] text-cyan-300">
              {selected.x}%,{selected.y}%
            </span>
          </>
        ) : (
          <span className="text-slate-400">Tap any radar pin to inspect coordinates</span>
        )}
      </div>
    </div>
  );
}
