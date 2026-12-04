"use client";

import { useEffect, useRef } from "react";
import type { AgentEvent } from "@/lib/types";

const AGENT_COLOR: Record<string, string> = {
  Scout: "text-sky-400",
  Tactician: "text-amber-400",
  Critic: "text-fuchsia-400",
  Reviewer: "text-emerald-400",
  "Village Scout": "text-sky-300",
  Economist: "text-orange-400",
  "Chief Reviewer": "text-emerald-300",
  System: "text-zinc-400",
  Human: "text-zinc-200",
};

export default function AgentFeed({ events }: { events: AgentEvent[] }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [events.length]);
  const tokens = events.reduce((m, e) => Math.max(m, e.tokens), 0);

  return (
    <div className="flex h-full flex-col">
      <div className="mb-2 flex justify-between text-xs text-zinc-400">
        <span>Agent debate (live)</span>
        <span>LLM tokens this run: {tokens}</span>
      </div>
      <ul className="flex-1 space-y-2 overflow-y-auto pr-1">
        {events.length === 0 && <li className="text-sm text-zinc-500">Waiting for a run…</li>}
        {events.map((e, i) => {
          const approved = e.agent === "Critic" && !e.rejected;
          const cls = e.rejected || e.type === "error"
            ? "border-red-500 bg-red-950/60"
            : approved
              ? "border-emerald-600 bg-emerald-950/40"
              : "border-zinc-800 bg-zinc-900";
          return (
            <li key={i} className={`rounded border p-2 text-sm ${cls}`}>
              <div className="mb-1 text-[11px] uppercase tracking-wide">
                <span className={AGENT_COLOR[e.agent] ?? "text-zinc-300"}>{e.agent}</span>
                <span className="text-zinc-500"> · {e.type}{e.round ? ` · round ${e.round}` : ""}</span>
              </div>
              <div className="whitespace-pre-wrap text-zinc-100">{e.content}</div>
            </li>
          );
        })}
        <div ref={end} />
      </ul>
    </div>
  );
}
