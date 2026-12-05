"use client";

import { useState } from "react";
import { postJson } from "@/lib/api";
import type { Scenario } from "@/lib/types";

function Bar({ label, p, tone }: { label: string; p: number; tone: string }) {
  return (
    <div className="flex items-center gap-2 text-xs">
      <span className="w-10 text-zinc-400">{label}</span>
      <div className="h-2 flex-1 rounded bg-zinc-800" role="meter" aria-label={`${label} success estimate`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p * 100)}>
        <div aria-hidden="true" className={`h-2 rounded ${tone}`} style={{ width: `${Math.round(p * 100)}%` }} />
      </div>
      <span className="w-9 text-right">{Math.round(p * 100)}%</span>
    </div>
  );
}

function Outcome({ runId, scenarioId }: { runId: number; scenarioId: string }) {
  const [stars, setStars] = useState(2);
  const [pct, setPct] = useState(80);
  const [msg, setMsg] = useState("");
  const send = async () => {
    try {
      const r = await postJson<{ stats: { n: number; avg_stars: number } }>(`/runs/${runId}/outcome`,
        { scenario_id: scenarioId, stars, destruction: pct });
      setMsg(`Saved. This tactic vs this TH: ${r.stats.n} attack(s), avg ${r.stats.avg_stars.toFixed(1)}★`);
    } catch (e) {
      setMsg(String(e));
    }
  };
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-zinc-800 pt-2 text-xs">
      <span className="text-zinc-400">Result after attacking:</span>
      <label className="sr-only" htmlFor={`stars-${scenarioId}`}>Attack result stars</label>
      <select id={`stars-${scenarioId}`} value={stars} onChange={(e) => setStars(+e.target.value)} className="rounded bg-zinc-800 px-1">
        {[0, 1, 2, 3].map((s) => <option key={s} value={s}>{s}★</option>)}
      </select>
      <label className="sr-only" htmlFor={`destruction-${scenarioId}`}>Destruction percentage</label>
      <input id={`destruction-${scenarioId}`} type="number" min={0} max={100} value={pct} onChange={(e) => setPct(Math.max(0, Math.min(100, +e.target.value)))}
        className="w-14 rounded bg-zinc-800 px-1" />%
      <button onClick={send} className="rounded bg-zinc-700 px-2 py-0.5 hover:bg-zinc-600">Save to memory</button>
      {msg && <span className="text-zinc-400">{msg}</span>}
    </div>
  );
}

type Props = { scenarios: Scenario[]; selected: number; onSelect: (i: number) => void; runId: number | null };

export default function ScenarioCards({ scenarios, selected, onSelect, runId }: Props) {
  if (!scenarios.length) return <div className="text-sm text-zinc-500">No scenarios yet.</div>;
  return (
    <div className="space-y-3">
      {scenarios.map((s, i) => (
        <article key={s.id} aria-labelledby={`scenario-${s.id}`} aria-current={i === selected ? "true" : undefined}
          className={`rounded border p-3 ${i === selected ? "border-amber-500 bg-zinc-900" : "border-zinc-800 bg-zinc-950"}`}>
          <div className="mb-1 flex items-center justify-between">
            <h3 id={`scenario-${s.id}`} className="font-semibold">{i + 1}. {s.name}</h3>
            <button type="button" onClick={() => onSelect(i)} aria-pressed={i === selected}
              className="rounded border border-zinc-600 px-2 py-1 text-xs focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-400">
              {i === selected ? "Selected" : "Select plan"}
            </button>
            <span className={`rounded px-2 text-xs ${s.style === "air" ? "bg-sky-900 text-sky-200" : "bg-amber-900 text-amber-200"}`}>
              {s.style} · enter {s.entry_side}
            </span>
          </div>
          <Bar label="1★" p={s.p1} tone="bg-zinc-400" />
          <Bar label="2★" p={s.p2} tone="bg-sky-600" />
          <Bar label="3★" p={s.p3} tone="bg-emerald-500" />
          <div className="mt-2 flex flex-wrap gap-1 text-xs">
            {Object.entries(s.army).map(([k, n]) => <span key={k} className="rounded bg-zinc-800 px-1.5">{n}× {k}</span>)}
            {Object.entries(s.spells).map(([k, n]) => <span key={k} className="rounded bg-fuchsia-950 px-1.5">{n}× {k.replace(" Spell", "")}</span>)}
            {s.siege && <span className="rounded bg-zinc-700 px-1.5">{s.siege}</span>}
          </div>
          <div className="mt-1 text-xs text-zinc-400">Heroes: {s.heroes.join(", ") || "none"} · {s.housing}/{s.capacity_troops} space · {s.spell_housing}/{s.capacity_spells} spells</div>
          {s.notes && <div className="mt-1 text-xs text-amber-200">Tactician: {s.notes}</div>}
          {s.warnings.length > 0 && (
            <ul className="mt-1 list-disc pl-4 text-xs text-amber-400">{s.warnings.map((w, k) => <li key={k}>{w}</li>)}</ul>
          )}
          {i === selected && (
            <>
              <details className="mt-2 text-xs text-zinc-300">
                <summary className="cursor-pointer text-zinc-400">Why this estimate</summary>
                <ul className="mt-1 space-y-0.5 pl-2">{s.reasons.map((r, k) => <li key={k}>{r}</li>)}</ul>
              </details>
              {runId !== null && <Outcome runId={runId} scenarioId={s.id} />}
            </>
          )}
        </article>
      ))}
    </div>
  );
}
