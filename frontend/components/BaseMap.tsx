"use client";

import type { Analysis, Layout, Pt, Scenario } from "@/lib/types";
import { API } from "@/lib/api";

const AIR_ONLY = new Set(["AirDefense", "AirSweeper"]);
const GROUND_ONLY = new Set(["Cannon", "Mortar", "BombTower", "EagleArtillery", "RicochetCannon"]);
const SHORT: Record<string, string> = {
  AirDefense: "AD", AirSweeper: "SW", InfernoTower: "INF", Scattershot: "SS", EagleArtillery: "EA",
  Monolith: "MON", XBow: "XB", TownHall: "TH", ClanCastle: "CC", WizardTower: "WT", BombTower: "BT",
  HiddenTesla: "HT", ArcherTower: "AT", Cannon: "C", Mortar: "M", SpellTower: "ST", BuilderHut: "BH",
  MultiArcherTower: "MAT", RicochetCannon: "RC",
};
const SPELL_COLOR: Record<string, string> = {
  "Rage Spell": "#d946ef", "Freeze Spell": "#38bdf8", "Healing Spell": "#facc15", "Poison Spell": "#f97316",
  "Haste Spell": "#f472b6", "Jump Spell": "#a3e635", "Earthquake Spell": "#a16207", "Invisibility Spell": "#e5e7eb",
};

function color(type: string) {
  if (type === "TownHall") return "#f8fafc";
  if (type === "ClanCastle") return "#22c55e";
  if (AIR_ONLY.has(type)) return "#38bdf8";
  if (GROUND_ONLY.has(type)) return "#f59e0b";
  return "#a78bfa";
}

type Props = {
  layout: Layout | null;
  analysis: Analysis | null;
  scenario: Scenario | null;
  heat: "none" | "air" | "ground";
  nowT: number | null;
};

export default function BaseMap({ layout, analysis, scenario, heat, nowT }: Props) {
  if (!layout) {
    return (
      <div className="flex h-[420px] items-center justify-center rounded border border-zinc-800 text-zinc-500">
        Run the war room to see the base map
      </div>
    );
  }
  const cal = layout.calibration;
  const useImage = !!(cal && layout.image);
  const tw = useImage ? cal!.tile_w : 20;
  const th = useImage ? cal!.tile_h : 15;
  const ox = useImage ? cal!.origin_x : 440;
  const oy = useImage ? cal!.origin_y : 10;
  const W = useImage ? cal!.image_w : 880;
  const H = useImage ? cal!.image_h : 680;
  const P = (x: number, y: number): [number, number] => [ox + ((x - y) * tw) / 2, oy + ((x + y) * th) / 2];
  const poly = (pts: [number, number][]) => pts.map((p) => p.join(",")).join(" ");
  const ell = (c: Pt, r: number) => ({ cx: P(c.x, c.y)[0], cy: P(c.x, c.y)[1], rx: (r * tw) / Math.SQRT2, ry: (r * th) / Math.SQRT2 });

  const grid = heat === "air" ? analysis?.air_grid : heat === "ground" ? analysis?.ground_grid : null;
  const gmax = grid ? Math.max(1, ...grid.flat()) : 1;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded border border-zinc-800 bg-zinc-900">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" fill="#ef4444" />
        </marker>
      </defs>
      {useImage && <image href={`${API}/inputs/bases/${layout.image}`} width={W} height={H} opacity={0.85} />}
      {!useImage && <polygon points={poly([P(0, 0), P(44, 0), P(44, 44), P(0, 44)])} fill="#14532d" opacity={0.35} stroke="#3f6212" />}

      {grid &&
        grid.flatMap((row, i) =>
          row.map((v, j) =>
            v > 0 ? (
              <polygon key={`h${i}-${j}`} points={poly([P(i, j), P(i + 1, j), P(i + 1, j + 1), P(i, j + 1)])}
                fill={heat === "air" ? "#0ea5e9" : "#f97316"} opacity={0.08 + 0.55 * (v / gmax)} />
            ) : null,
          ),
        )}

      {analysis?.key_threats.filter((t) => t.range_max < 40).map((t, k) => (
        <ellipse key={`r${k}`} {...ell(t, t.range_max)} fill="none" stroke={color(t.type)} strokeOpacity={0.35} strokeDasharray="4 4" />
      ))}

      {layout.defenses.map((d, k) => {
        const [x, y] = P(d.x, d.y);
        return (
          <g key={`d${k}`}>
            <circle cx={x} cy={y} r={tw * 0.55} fill={color(d.type)} fillOpacity={useImage ? 0.35 : 0.9} stroke="#0a0a0a" />
            <text x={x} y={y + tw * 0.2} fontSize={tw * 0.5} textAnchor="middle" fill={useImage ? "#fff" : "#111"} fontWeight={700}>
              {SHORT[d.type] ?? d.type.slice(0, 2)}
            </text>
          </g>
        );
      })}

      {scenario && analysis && (
        <g>
          <line x1={P(scenario.entry_point.x, scenario.entry_point.y)[0]} y1={P(scenario.entry_point.x, scenario.entry_point.y)[1]}
            x2={P(analysis.core.x, analysis.core.y)[0]} y2={P(analysis.core.x, analysis.core.y)[1]}
            stroke="#ef4444" strokeWidth={tw * 0.3} markerEnd="url(#arrow)" opacity={0.85} />
          {scenario.funnel.map((f, k) => {
            const [x, y] = P(f.x, f.y);
            return (
              <g key={`f${k}`}>
                <circle cx={x} cy={y} r={tw * 0.9} fill="none" stroke="#fb923c" strokeWidth={3} />
                <text x={x} y={y - tw} fontSize={tw * 0.7} textAnchor="middle" fill="#fb923c" fontWeight={700}>FUNNEL</text>
              </g>
            );
          })}
          {scenario.spell_drops.map((s, k) => {
            const active = nowT !== null && nowT >= s.t && nowT < s.t + 12;
            return (
              <g key={`s${k}`}>
                <ellipse {...ell(s, 3.5)} fill={SPELL_COLOR[s.spell] ?? "#fff"} fillOpacity={active ? 0.55 : 0.2}
                  stroke={SPELL_COLOR[s.spell] ?? "#fff"} strokeWidth={active ? 4 : 2} />
                <text x={P(s.x, s.y)[0]} y={P(s.x, s.y)[1] - tw * 1.4} fontSize={tw * 0.6} textAnchor="middle"
                  fill={SPELL_COLOR[s.spell] ?? "#fff"} fontWeight={700}>
                  {s.spell.replace(" Spell", "")} @{s.t}s
                </text>
              </g>
            );
          })}
        </g>
      )}
    </svg>
  );
}
