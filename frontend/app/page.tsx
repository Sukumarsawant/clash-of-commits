"use client";

import { useCallback, useEffect, useState } from "react";
import AgentFeed from "@/components/AgentFeed";
import BaseMap from "@/components/BaseMap";
import InputPanel, { type RunBody } from "@/components/InputPanel";
import LiveRaid from "@/components/LiveRaid";
import ScenarioCards from "@/components/ScenarioCards";
import { WS_URL, postJson } from "@/lib/api";
import type { AgentEvent, Analysis, Layout, RunResult, Scenario } from "@/lib/types";

export default function Home() {
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);
  const [paused, setPaused] = useState(false);
  const [layout, setLayout] = useState<Layout | null>(null);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [selected, setSelected] = useState(0);
  const [result, setResult] = useState<RunResult | null>(null);
  const [heat, setHeat] = useState<"none" | "air" | "ground">("none");
  const [nowT, setNowT] = useState<number | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    const connect = () => {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => {
        setConnected(false);
        if (!closed) setTimeout(connect, 1000);
      };
      ws.onmessage = (m) => {
        const e = JSON.parse(m.data) as AgentEvent;
        setEvents((prev) => [...prev, e]);
        // fill the board while agents work
        if (e.agent === "Scout" && e.data?.layout) {
          setLayout(e.data.layout as Layout);
          setAnalysis(e.data.analysis as Analysis);
        }
        if (e.agent === "Tactician" && e.data?.scenarios) {
          setScenarios(e.data.scenarios as Scenario[]);
          setSelected(0);
        }
        if (e.data?.scouting_completed && typeof window !== "undefined" && "speechSynthesis" in window) {
          window.speechSynthesis.speak(new SpeechSynthesisUtterance(e.content));
        }
        if (e.content.startsWith("Scouting started")) {
          setEvents([e]);
          setScenarios([]);
        }
        if (e.content.startsWith("Paused")) setPaused(true);
        if (e.content === "Resumed.") setPaused(false);
      };
    };
    connect();
    return () => {
      closed = true;
      ws?.close();
    };
  }, []);

  const run = async (body: RunBody, endpoint: "run" | "scout" = "run") => {
    setEvents([]);
    setResult(null);
    setScenarios([]);
    setError("");
    setRunning(true);
    try {
      const r = await postJson<RunResult>(`/${endpoint}`, body);
      setResult(r);
      setLayout(r.layout);
      setAnalysis(r.analysis);
      setScenarios(r.scenarios);
      setSelected(0);
    } catch (e) {
      setError(String(e));
    } finally {
      setRunning(false);
      setPaused(false);
    }
  };

  const onTick = useCallback((t: number | null) => setNowT(t), []);
  const scenario = scenarios[selected] ?? null;

  return (
    <main className="min-h-screen bg-zinc-950 p-4 font-sans text-zinc-100">
      <header className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold">CoC AI War Room</h1>
        <span className={connected ? "text-emerald-400" : "text-red-400"}>{connected ? "● live" : "● backend offline"}</span>
      </header>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[300px_1fr_380px]">
        <section className="rounded border border-zinc-800 p-3">
          <InputPanel running={running} onRun={run} paused={paused}
            onPause={() => postJson("/control/pause", {})}
            onResume={() => postJson("/control/resume", {}).then(() => setPaused(false))} />
          {error && <div className="mt-3 rounded border border-red-700 bg-red-950 p-2 text-sm">{error}</div>}
        </section>

        <section className="space-y-3">
          {result?.briefing && (
            <div className={`rounded border p-3 text-sm ${result.approved ? "border-emerald-700 bg-emerald-950/40" : "border-red-700 bg-red-950/40"}`}>
              <div className="mb-1 text-xs uppercase text-zinc-400">Briefing · run #{result.run_id} · {result.rounds} critic round(s)</div>
              {result.briefing}
              {result.framing?.warnings?.map((w, i) => <div key={i} className="mt-1 text-amber-400">⚠ {w}</div>)}
            </div>
          )}
          <div className="flex items-center gap-3 text-xs text-zinc-400">
            Damage map:
            {(["none", "air", "ground"] as const).map((h) => (
              <label key={h} className="flex items-center gap-1">
                <input type="radio" checked={heat === h} onChange={() => setHeat(h)} />{h}
              </label>
            ))}
            {analysis && (
              <span className="ml-auto">
                TH{analysis.town_hall} · air bias {Math.round(analysis.air_share * 100)}% · weakest vs air: {analysis.weakest_side.air} · vs ground: {analysis.weakest_side.ground}
              </span>
            )}
          </div>
          <BaseMap layout={layout} analysis={analysis} scenario={scenario} heat={heat} nowT={nowT} />
          <LiveRaid scenario={scenario} onTick={onTick} />
        </section>

        <section className="flex max-h-[calc(100vh-6rem)] flex-col gap-4">
          <div className="min-h-60 flex-1 overflow-hidden rounded border border-zinc-800 p-3">
            <AgentFeed events={events} />
          </div>
          <div className="max-h-[50%] overflow-y-auto rounded border border-zinc-800 p-3">
            <div className="mb-2 text-xs text-zinc-400">Attack scenarios</div>
            <ScenarioCards scenarios={scenarios} selected={selected} onSelect={setSelected} runId={result?.run_id ?? null} />
          </div>
        </section>
      </div>
    </main>
  );
}
