"use client";

import { useEffect, useRef, useState } from "react";
import type { Scenario } from "@/lib/types";

const BATTLE_SECONDS = 180;

/** Step-by-step callouts on a battle timer. The player starts it when the attack starts. */
export default function LiveRaid({ scenario, onTick }: { scenario: Scenario | null; onTick: (t: number | null) => void }) {
  const [t, setT] = useState<number | null>(null);
  const [voice, setVoice] = useState(true);
  const spoken = useRef<Set<number>>(new Set());

  useEffect(() => {
    if (t === null) return;
    const id = setInterval(() => setT((v) => (v === null || v >= BATTLE_SECONDS ? null : v + 1)), 1000);
    return () => clearInterval(id);
  }, [t === null]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    onTick(t);
    if (t === null || !scenario) return;
    scenario.phases.forEach((p, i) => {
      if (p.t <= t && !spoken.current.has(i)) {
        spoken.current.add(i);
        if (voice && typeof window !== "undefined" && "speechSynthesis" in window) {
          window.speechSynthesis.speak(new SpeechSynthesisUtterance(p.text));
        }
      }
    });
  }, [t, scenario, voice, onTick]);

  if (!scenario) return null;
  const start = () => {
    spoken.current = new Set();
    setT(0);
  };
  const stop = () => {
    setT(null);
    if (typeof window !== "undefined") window.speechSynthesis?.cancel();
  };
  const current = t === null ? -1 : scenario.phases.reduce((acc, p, i) => (p.t <= t ? i : acc), -1);
  const next = scenario.phases[current + 1];

  return (
    <div className="rounded border border-zinc-800 p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="font-semibold">Live raid: {scenario.name}</div>
        <div className="flex items-center gap-2 text-xs">
          <label className="flex items-center gap-1">
            <input type="checkbox" aria-label="Enable voice callouts" checked={voice} onChange={(e) => setVoice(e.target.checked)} /> voice
          </label>
          {t === null ? (
            <button onClick={start} className="rounded bg-red-600 px-3 py-1 font-semibold">Start attack timer</button>
          ) : (
            <button onClick={stop} className="rounded bg-zinc-700 px-3 py-1">Stop</button>
          )}
        </div>
      </div>
      {t !== null && (
        <div className="mb-2 text-sm">
          <span className="font-mono text-2xl" role="timer" aria-label={`${Math.floor((BATTLE_SECONDS - t) / 60)} minutes ${String((BATTLE_SECONDS - t) % 60).padStart(2, "0")} seconds remaining`}>{Math.floor((BATTLE_SECONDS - t) / 60)}:{String((BATTLE_SECONDS - t) % 60).padStart(2, "0")}</span>
          {next && <span className="ml-3 text-zinc-400">next call in {next.t - t}s</span>}
        </div>
      )}
      <ol className="space-y-1 text-sm">
        {scenario.phases.map((p, i) => (
          <li key={i} className={`rounded px-2 py-1 ${i === current ? "bg-red-900/70 font-semibold" : i < current ? "text-zinc-500" : ""}`}>
            <span className="mr-2 font-mono text-xs text-zinc-400">{p.t}s</span>{p.text}
          </li>
        ))}
      </ol>
    </div>
  );
}
