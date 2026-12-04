"use client";

import { useEffect, useState } from "react";

type AgentEvent = {
  agent: string;
  mode: string;
  type: string;
  content: string;
  rejected: boolean;
  round: number;
  ts: number;
};

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const WS = API.replace(/^http/, "ws") + "/ws";

export default function Home() {
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    const connect = () => {
      ws = new WebSocket(WS);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => {
        setConnected(false);
        if (!closed) setTimeout(connect, 1000);
      };
      ws.onmessage = (m) => setEvents((prev) => [...prev, JSON.parse(m.data)]);
    };
    connect();
    return () => {
      closed = true;
      ws?.close();
    };
  }, []);

  const run = async () => {
    setEvents([]);
    setRunning(true);
    try {
      await fetch(`${API}/run`, { method: "POST" });
    } finally {
      setRunning(false);
    }
  };

  return (
    <main className="mx-auto max-w-3xl p-6 font-sans">
      <header className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold">CoC AI War Room</h1>
        <span className={connected ? "text-green-600" : "text-red-600"}>
          {connected ? "● live" : "● disconnected"}
        </span>
      </header>
      <button
        onClick={run}
        disabled={!connected || running}
        className="mb-4 rounded bg-blue-600 px-4 py-2 text-white disabled:opacity-50"
      >
        {running ? "Running…" : "Run battle plan"}
      </button>
      <ul className="space-y-2">
        {events.map((e, i) => (
          <li
            key={i}
            className={`rounded border p-3 ${
              e.rejected
                ? "border-red-500 bg-red-50 text-red-800"
                : "border-zinc-300 bg-white text-zinc-900"
            }`}
          >
            <div className="text-xs uppercase tracking-wide opacity-70">
              {e.agent} · {e.type}
              {e.round ? ` · round ${e.round}` : ""}
            </div>
            <div>{e.content}</div>
          </li>
        ))}
      </ul>
    </main>
  );
}
