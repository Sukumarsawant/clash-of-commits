"use client";

import Link from "next/link";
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

export default function WarRoom() {
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    const connect = () => {
      ws = new WebSocket(WS);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => {
        setConnected(false);
        if (!closed) retryTimer = setTimeout(connect, 1000);
      };
      ws.onmessage = (m) => setEvents((prev) => [...prev, JSON.parse(m.data)]);
    };
    connect();
    return () => {
      closed = true;
      if (retryTimer) clearTimeout(retryTimer);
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
    <div className="landing-page war-room-shell">
      <main className="war-room">
        <header className="war-room__header">
          <div>
            <Link className="war-room__back" href="/">
              ← Back to Vizzard
            </Link>
            <h1>CoC AI War Room</h1>
            <p>Live multi-agent scouting, Critic debate, and tactical briefing stream.</p>
          </div>
          <div className="war-room__header-actions">
            <a
              className="header-cta header-cta--apk"
              href="/vizzard.apk"
              download="vizzard.apk"
            >
              Download APK
            </a>
            <span
              role="status"
              aria-live="polite"
              className={connected ? "war-room__status is-connected" : "war-room__status"}
            >
              <span aria-hidden="true" />
              {connected ? "Live connection" : "Backend offline"}
            </span>
          </div>
        </header>

        <section className="war-room__controls" aria-label="Battle controls">
          <div>
            <h2>Agent Activity Feed</h2>
          </div>
          <button
            type="button"
            onClick={run}
            disabled={!connected || running}
            className="button button--primary war-room__button"
          >
            {running ? "Scouting…" : "Run battle plan"}
            {!running && <span aria-hidden="true">→</span>}
          </button>
        </section>

        {error && (
          <p className="war-room__error" role="alert">
            {error}
          </p>
        )}

        {events.length === 0 ? (
          <div className="war-room__empty">
            <span className="war-room__empty-mark" aria-hidden="true">
              ◎
            </span>
            <h2>Ready to scout.</h2>
            <p>
              Start the FastAPI backend on port 8000 and click Run battle plan to stream Scout,
              Tactician, Critic, and Reviewer updates.
            </p>
          </div>
        ) : (
          <ul className="war-room__events" aria-live="polite">
            {events.map((event, index) => (
              <li
                key={`${event.ts}-${index}`}
                className={event.rejected ? "war-room__event is-rejected" : "war-room__event"}
              >
                <div className="war-room__event-meta">
                  <span className="war-room__agent">{event.agent}</span>
                  <span>{event.type}</span>
                  {event.round > 0 && <span>Round {event.round}</span>}
                </div>
                <p>{event.content}</p>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
