"use client";

import { useEffect, useState } from "react";
import { API, api } from "@/lib/api";
import type { Inputs, Status } from "@/lib/types";

export type RunBody = Record<string, unknown>;

type Props = { running: boolean; onRun: (body: RunBody, endpoint?: "run" | "scout") => void; paused: boolean; onPause: () => void; onResume: () => void };

const sel = "w-full rounded bg-zinc-800 px-2 py-1 text-sm";

export default function InputPanel({ running, onRun, paused, onPause, onResume }: Props) {
  const [inputs, setInputs] = useState<Inputs>({ bases: [], layouts: [], profiles: [], armies: [] });
  const [status, setStatus] = useState<Status | null>(null);
  const [base, setBase] = useState("layout:anti_ground_th16.json");
  const [atkMode, setAtkMode] = useState<"file" | "tag" | "army">("file");
  const [atkFile, setAtkFile] = useState("sample_attacker_th16.json");
  const [atkTag, setAtkTag] = useState("");
  const [armyFile, setArmyFile] = useState("custom_qc_hybrid.json");
  const [defMode, setDefMode] = useState<"none" | "file" | "tag">("file");
  const [defFile, setDefFile] = useState("sample_defender_th16.json");
  const [defTag, setDefTag] = useState("");
  const [rules, setRules] = useState("");
  const [err, setErr] = useState("");

  const refresh = () => {
    api<Inputs>("/inputs").then(setInputs).catch((e) => setErr(String(e)));
    api<Status>("/status").then(setStatus).catch(() => setStatus(null));
  };
  useEffect(() => {
    refresh();
  }, []);

  const upload = async (f: File) => {
    const fd = new FormData();
    fd.append("file", f);
    try {
      const r = await fetch(`${API}/upload`, { method: "POST", body: fd });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail);
      setBase(`image:${j.name}`);
      refresh();
    } catch (e) {
      setErr(String(e));
    }
  };

  const submit = (endpoint: "run" | "scout" = "run") => {
    setErr("");
    const cut = base.indexOf(":");
    const kind = base.slice(0, cut);
    const name = base.slice(cut + 1);
    const body: RunBody = { rules: rules.split("\n").map((r) => r.trim()).filter(Boolean) };
    if (endpoint === "run") body[kind === "image" ? "image_file" : "layout_file"] = name;
    if (atkMode === "file") body.attacker_file = atkFile;
    if (atkMode === "tag") body.attacker_tag = atkTag;
    if (atkMode === "army") body.custom_army_file = armyFile;
    if (defMode === "file") body.defender_file = defFile;
    if (defMode === "tag") body.defender_tag = defTag;
    onRun(body, endpoint);
  };

  return (
    <div className="space-y-3 text-sm">
      <div className="flex gap-2 text-xs">
        <span className={status?.gemini ? "text-emerald-400" : "text-zinc-500"}>● Gemini {status?.gemini ? status.gemini_model : "off"}</span>
        <span className={status?.coc_api ? "text-emerald-400" : "text-zinc-500"}>● CoC API {status?.coc_api ? "on" : "off"}</span>
      </div>

      <div>
        <label htmlFor="enemy-base" className="mb-1 block text-xs text-zinc-400">Enemy base</label>
        <select id="enemy-base" className={sel} value={base} onChange={(e) => setBase(e.target.value)}>
          <optgroup label="Layouts (JSON)">
            {inputs.layouts.map((l) => <option key={l} value={`layout:${l}`}>{l}</option>)}
          </optgroup>
          <optgroup label={`Screenshots${status?.gemini ? "" : " (need Gemini key)"}`}>
            {inputs.bases.map((b) => <option key={b} value={`image:${b}`}>{b}</option>)}
          </optgroup>
        </select>
        <label htmlFor="base-image" className="sr-only">Upload enemy base screenshot</label>
        <input id="base-image" type="file" accept=".png,.jpg,.jpeg,.webp" className="mt-1 text-xs"
          onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
      </div>

      <div>
        <div className="mb-1 text-xs text-zinc-400">Your army</div>
        <div className="mb-1 flex gap-3 text-xs">
          {(["file", "tag", "army"] as const).map((m) => (
            <label key={m} className="flex items-center gap-1">
              <input type="radio" name="attacker-mode" checked={atkMode === m} onChange={() => setAtkMode(m)} />
              {m === "file" ? "saved profile" : m === "tag" ? "player tag (API)" : "custom army"}
            </label>
          ))}
        </div>
        {atkMode === "file" && (
          <>
            <label htmlFor="attacker-profile" className="sr-only">Saved attacker profile</label>
            <select id="attacker-profile" className={sel} value={atkFile} onChange={(e) => setAtkFile(e.target.value)}>
              {inputs.profiles.map((p) => <option key={p}>{p}</option>)}
            </select>
          </>
        )}
        {atkMode === "tag" && <input aria-label="Your player tag" className={sel} placeholder="#YOURTAG" value={atkTag} onChange={(e) => setAtkTag(e.target.value)} />}
        {atkMode === "army" && (
          <>
            <label htmlFor="custom-army" className="sr-only">Custom army</label>
            <select id="custom-army" className={sel} value={armyFile} onChange={(e) => setArmyFile(e.target.value)}>
              {inputs.armies.map((p) => <option key={p}>{p}</option>)}
            </select>
          </>
        )}
      </div>

      <div>
        <div className="mb-1 text-xs text-zinc-400">Enemy profile (TH + heroes)</div>
        <div className="mb-1 flex gap-3 text-xs">
          {(["none", "file", "tag"] as const).map((m) => (
            <label key={m} className="flex items-center gap-1">
              <input type="radio" name="defender-mode" checked={defMode === m} onChange={() => setDefMode(m)} />
              {m === "none" ? "none" : m === "file" ? "saved profile" : "player tag (API)"}
            </label>
          ))}
        </div>
        {defMode === "file" && (
          <>
            <label htmlFor="defender-profile" className="sr-only">Saved enemy profile</label>
            <select id="defender-profile" className={sel} value={defFile} onChange={(e) => setDefFile(e.target.value)}>
              {inputs.profiles.map((p) => <option key={p}>{p}</option>)}
            </select>
          </>
        )}
        {defMode === "tag" && <input aria-label="Enemy player tag" className={sel} placeholder="#ENEMYTAG" value={defTag} onChange={(e) => setDefTag(e.target.value)} />}
      </div>

      <div>
        <div className="mb-1 text-xs text-zinc-400">Your rules (one per line), e.g. &quot;no air attacks&quot;, &quot;avoid lalo&quot;, &quot;no heroes&quot;</div>
        <textarea aria-label="Your attack rules" className={`${sel} h-16`} value={rules} onChange={(e) => setRules(e.target.value)} />
      </div>

      <div className="flex gap-2">
        <button onClick={() => submit("run")} disabled={running}
          className="flex-1 rounded bg-amber-600 px-3 py-2 font-semibold text-black disabled:opacity-50">
          {running ? "War room running…" : "Plan the attack"}
        </button>
        {running && (paused
          ? <button onClick={onResume} className="rounded bg-emerald-700 px-3">Resume</button>
          : <button onClick={onPause} className="rounded bg-zinc-700 px-3">Pause</button>)}
      </div>
      <button onClick={() => submit("scout")} disabled={running || !status?.gemini}
        title={status?.gemini ? "Screenshot LDPlayer now and plan" : "needs GEMINI_API_KEY"}
        className="w-full rounded bg-red-700 px-3 py-2 font-semibold disabled:opacity-50">
        📷 Scout from emulator (LDPlayer)
      </button>
      {err && <div className="text-xs text-red-400" role="alert">{err}</div>}
    </div>
  );
}
