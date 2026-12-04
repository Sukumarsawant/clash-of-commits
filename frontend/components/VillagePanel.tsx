"use client";

import { useEffect, useState } from "react";
import { api, postJson } from "@/lib/api";
import type { VillageResult } from "@/lib/types";

const SLOT_COLOR: Record<string, string> = {
  hero: "#f59e0b",
  troop: "#38bdf8",
  spell: "#a78bfa",
  pet: "#f472b6",
  equipment: "#34d399",
  defense: "#ef4444",
  resource: "#a3a3a3",
};
const DAY = 86400;

export default function VillagePanel({ disabled }: { disabled: boolean }) {
  const [files, setFiles] = useState<string[]>([]);
  const [file, setFile] = useState("");
  const [tag, setTag] = useState("");
  const [rules, setRules] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [res, setRes] = useState<VillageResult | null>(null);

  useEffect(() => {
    api<{ villages?: string[] }>("/inputs")
      .then((d) => {
        setFiles(d.villages ?? []);
        setFile((d.villages ?? [])[0] ?? "");
      })
      .catch(() => {});
  }, []);

  const run = async () => {
    setBusy(true);
    setError("");
    try {
      const body: Record<string, unknown> = tag ? { player_tag: tag } : { village_file: file };
      const r = rules.split("\n").map((x) => x.trim()).filter(Boolean);
      if (r.length) body.rules = r;
      setRes(await postJson<VillageResult>("/village/run", body));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const v = res?.village;
  const items = res?.plan.assignments.filter((a) => a.slot_id !== "blacksmith") ?? [];
  const smith = res?.plan.assignments.filter((a) => a.slot_id === "blacksmith") ?? [];
  const slots = Array.from(new Set(items.map((a) => a.slot_id))).sort();
  const t0 = v?.now ?? 0;
  const span = 14 * DAY;
  const pct = (t: number) => `${Math.max(0, Math.min(100, ((t - t0) / span) * 100))}%`;

  return (
    <section className="war-room__controls" style={{ flexDirection: "column", alignItems: "stretch", gap: 12 }}>
      <div>
        <span className="eyebrow eyebrow--dark">VILLAGE MODE</span>
        <h2>Upgrade &amp; economy plan</h2>
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <select value={file} onChange={(e) => setFile(e.target.value)} disabled={!!tag} className="rounded border px-2 py-1">
          {files.map((f) => <option key={f}>{f}</option>)}
        </select>
        <input placeholder="or player tag #ABC (API)" value={tag} onChange={(e) => setTag(e.target.value)}
          className="rounded border px-2 py-1" />
        <textarea placeholder={"rules, one per line\nno hero upgrades during CWL"} value={rules} rows={2}
          onChange={(e) => setRules(e.target.value)} className="rounded border px-2 py-1" style={{ minWidth: 260 }} />
        <button onClick={run} disabled={disabled || busy} className="button button--primary war-room__button">
          {busy ? "Planning…" : "Plan upgrades"}
        </button>
      </div>
      {error && <p className="war-room__error" role="alert">{error}</p>}
      {res && v && (
        <div style={{ display: "grid", gap: 12 }}>
          <p><b>{res.approved ? "Approved by Chief Reviewer" : "Not approved"}</b> · rounds {res.rounds} · tokens {res.tokens}</p>
          <p>{res.briefing}</p>
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, opacity: 0.7 }}>
              <span>now</span><span>+7d</span><span>+14d</span>
            </div>
            {slots.map((s) => (
              <div key={s} style={{ display: "flex", alignItems: "center", gap: 8, margin: "4px 0" }}>
                <span style={{ width: 90, fontSize: 12 }}>{s}</span>
                <div style={{ position: "relative", flex: 1, height: 26, background: "rgba(127,127,127,.15)", borderRadius: 4 }}>
                  {v.war.start && (
                    <div title={`${v.war.type} battle day`} style={{ position: "absolute", left: pct(v.war.start),
                      width: `calc(${pct(v.war.start + DAY)} - ${pct(v.war.start)})`, top: 0, bottom: 0,
                      background: "rgba(239,68,68,.25)", borderLeft: "2px solid #ef4444" }} />
                  )}
                  {items.filter((a) => a.slot_id === s).map((a, i) => (
                    <div key={i} title={`${a.upgrade.name} ${a.upgrade.from_level}→${a.upgrade.to_level}\n${a.upgrade.reasons.join("\n")}`}
                      style={{ position: "absolute", left: pct(a.start), width: `max(6px, calc(${pct(a.end)} - ${pct(a.start)}))`,
                        top: 3, bottom: 3, background: SLOT_COLOR[a.upgrade.kind] ?? "#888", borderRadius: 3,
                        fontSize: 11, color: "#111", overflow: "hidden", whiteSpace: "nowrap", padding: "0 4px" }}>
                      {a.upgrade.name} {a.upgrade.to_level}{a.boost ? ` ⚡${a.boost}` : ""}
                    </div>
                  ))}
                </div>
              </div>
            ))}
            {v.war.start && <p style={{ fontSize: 12, color: "#ef4444" }}>Red band: {v.war.type} battle day (heroes must be ready)</p>}
          </div>
          {smith.length > 0 && <p><b>Blacksmith (ore):</b> {smith.map((a) => `${a.upgrade.name} → ${a.upgrade.to_level}`).join(", ")}</p>}
          {res.plan.skipped.length > 0 && <p><b>Held back:</b> {res.plan.skipped.map((s) => `${s.name} (${s.why})`).join("; ")}</p>}
          {[...res.plan.magic, ...res.plan.loot].map((m, i) => <p key={i}>• {m}</p>)}
        </div>
      )}
    </section>
  );
}
