"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import VillagePanel from "@/components/VillagePanel";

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

export default function WarRoom() {
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");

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
    setError("");
    setRunning(true);
    try {
      const response = await fetch(`${API}/scout`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (!response.ok) {
        throw new Error(`Scouting failed (${response.status}): ${await response.text()}`);
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : String(requestError));
    } finally {
      setRunning(false);
    }
  };

  return (
    <main className="war-room">
      <header className="war-room__header">
        <div>
          <Link className="war-room__back" href="/">← Back to CoC AI</Link>
          <h1>CoC AI War Room</h1>
          <p>Live tactical analysis and agent activity.</p>
        </div>
        <span className={connected ? "war-room__status is-connected" : "war-room__status"}>
          <span />{connected ? "Live connection" : "Disconnected"}
        </span>
      </header>
      <section className="war-room__controls" aria-label="Battle controls">
        <div>
          <span className="eyebrow eyebrow--dark">BATTLE SESSION</span>
          <h2>Agent activity</h2>
        </div>
        <button
          onClick={run}
          disabled={!connected || running}
          className="button button--primary war-room__button"
        >
          {running ? "Running…" : "Run battle plan"}
          {!running && <span aria-hidden="true">→</span>}
        </button>
      </section>
      <section className="war-room__controls" aria-label="Human override">
        <div>
          <span className="eyebrow eyebrow--dark">HUMAN OVERRIDE</span>
          <h2>Pause the agents between steps</h2>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="button war-room__button" onClick={() => fetch(`${API}/control/pause`, { method: "POST" })}>Pause</button>
          <button className="button war-room__button" onClick={() => fetch(`${API}/control/resume`, { method: "POST" })}>Resume</button>
        </div>
      </section>
      <VillagePanel disabled={!connected} />
      {error && <p className="war-room__error" role="alert">{error}</p>}
      {events.length === 0 ? (
        <div className="war-room__empty">
          <span className="war-room__empty-mark">◎</span>
          <h2>Ready when you are.</h2>
          <p>Start a battle plan to see live analysis appear here.</p>
        </div>
      ) : (
        <ul className="war-room__events">
          {events.map((event, index) => (
            <li
              key={`${event.ts}-${index}`}
              className={event.rejected ? "war-room__event is-rejected" : "war-room__event"}
            >
              <div className="war-room__event-meta">
                <span>{event.agent}</span>
                <span>{event.type}</span>
                {event.round > 0 && <span>Round {event.round}</span>}
              </div>
              <p>{event.content}</p>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
