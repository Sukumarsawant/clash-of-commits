import { useEffect, useState } from 'react';
import {
  hasNativeWebViewBridge,
  minimizeNativeHud,
  requestOverlayCapture,
  stopNativeOverlay,
} from '../bridge/overlay';
import { MOCK_SCENARIOS } from '../data/mockScenarios';
import {
  loadHudSettings,
  saveHudSettings,
  type HudSettings,
} from '../state/hudStore';
import type { HudSection, ScanState, TacticalScenario } from '../types/hud';
import { BattlefieldRadar } from './BattlefieldRadar';

interface TacticalHudProps {
  settings?: HudSettings;
  onUpdateSettings?: (next: HudSettings) => void;
  onMinimizeLocal?: () => void;
  onCloseLocal?: () => void;
}

type AccordionKey = 'army' | 'timers' | 'war' | null;

const ANALYZE_PHASES = [
  'Hiding overlay briefly…',
  'Capturing game frame…',
  'Detecting defenses & TH…',
  'Computing attack plan…',
];

const ROLE_BADGE: Record<string, string> = {
  tank: 'border-sky-500/40 bg-sky-500/15 text-sky-200',
  funnel: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200',
  core: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
  spell: 'border-violet-500/40 bg-violet-500/15 text-violet-200',
  hero: 'border-rose-500/40 bg-rose-500/15 text-rose-200',
  siege: 'border-orange-500/40 bg-orange-500/15 text-orange-200',
};

export function TacticalHud({
  settings: externalSettings,
  onUpdateSettings,
  onMinimizeLocal,
  onCloseLocal,
}: TacticalHudProps) {
  const [internalSettings, setInternalSettings] = useState<HudSettings>(() =>
    loadHudSettings(),
  );
  const activeSettings = externalSettings ?? internalSettings;

  const initialIdx = Math.max(
    0,
    MOCK_SCENARIOS.findIndex((s) => s.id === activeSettings.selectedScenarioId),
  );
  const [scenarioIdx, setScenarioIdx] = useState(initialIdx);
  const [scanState, setScanState] = useState<ScanState>('idle');
  const [phaseIdx, setPhaseIdx] = useState(0);
  const [section, setSection] = useState<HudSection>('overview');
  const [openAccordion, setOpenAccordion] = useState<AccordionKey>('army');
  const [expandedTargetId, setExpandedTargetId] = useState<string | null>(null);
  const [checkedSteps, setCheckedSteps] = useState<Record<string, boolean>>({});
  const [captureSource, setCaptureSource] = useState<string>('Mock Frame');

  const scenario: TacticalScenario = MOCK_SCENARIOS[scenarioIdx] ?? MOCK_SCENARIOS[0];
  const isNative = hasNativeWebViewBridge();

  useEffect(() => {
    if (scanState !== 'analyzing') return;
    const id = window.setInterval(() => {
      setPhaseIdx((prev) => Math.min(prev + 1, ANALYZE_PHASES.length - 1));
    }, 260);
    return () => window.clearInterval(id);
  }, [scanState]);

  const handleCaptureAndAnalyze = async () => {
    if (scanState === 'analyzing') return;
    setScanState('analyzing');
    setPhaseIdx(0);

    const frame = await requestOverlayCapture();
    setCaptureSource(
      frame.source === 'android-mediaprojection'
        ? `Live Frame (${frame.width}×${frame.height})`
        : `Simulated (${frame.width}×${frame.height})`,
    );

    window.setTimeout(() => {
      setCheckedSteps({});
      setExpandedTargetId(scenario.targetPriorities[0]?.id ?? null);
      setScanState('ready');
    }, 1050);
  };

  const handleSwitchScenario = (idx: number) => {
    const nextScenario = MOCK_SCENARIOS[idx];
    setScenarioIdx(idx);
    setCheckedSteps({});
    setExpandedTargetId(nextScenario.targetPriorities[0]?.id ?? null);
    const updated: HudSettings = {
      ...activeSettings,
      selectedScenarioId: nextScenario.id,
    };
    if (onUpdateSettings) {
      onUpdateSettings(updated);
    } else {
      setInternalSettings(updated);
      saveHudSettings(updated);
    }
  };

  const handleMinimize = () => {
    if (!minimizeNativeHud()) {
      onMinimizeLocal?.();
    }
  };

  const handleClose = async () => {
    await stopNativeOverlay();
    onCloseLocal?.();
  };

  const toggleStep = (id: string) => {
    setCheckedSteps((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const toggleAccordion = (key: Exclude<AccordionKey, null>) => {
    setOpenAccordion((prev) => (prev === key ? null : key));
  };

  const statusText =
    scanState === 'analyzing'
      ? 'Scanning'
      : isNative
        ? 'Overlay Live'
        : scanState === 'ready'
          ? 'Ready'
          : 'Standby';

  const statusDotClass =
    scanState === 'analyzing'
      ? 'bg-amber-400 animate-pulse'
      : scanState === 'ready'
        ? 'bg-emerald-400'
        : 'bg-cyan-400';

  return (
    <div className="flex max-h-[82vh] w-full max-w-[380px] flex-col overflow-hidden rounded-2xl border border-amber-500/35 bg-slate-950/90 text-slate-100 shadow-2xl shadow-black/80 backdrop-blur-md">
      {/* Top Bar */}
      <header className="flex shrink-0 items-center justify-between border-b border-slate-800/90 bg-slate-900/75 px-3 py-2">
        <div className="flex items-center gap-2">
          <div className="flex h-6 w-6 items-center justify-center rounded-md border border-amber-400/50 bg-amber-500/20 text-[11px] font-black tracking-tight text-amber-300">
            AI
          </div>
          <div className="leading-tight">
            <div className="text-xs font-bold tracking-wide text-amber-100">
              CoC AI
            </div>
            <div className="text-[10px] text-slate-400">Tactical HUD</div>
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700/80 bg-slate-950/75 px-2 py-0.5 text-[10px] font-medium text-slate-300">
            <span className={`h-1.5 w-1.5 rounded-full ${statusDotClass}`} />
            {statusText}
          </span>
          <button
            type="button"
            onClick={handleMinimize}
            aria-label="Minimize HUD"
            title="Minimize to bubble"
            className="flex h-6 w-6 items-center justify-center rounded-md border border-slate-700/80 bg-slate-800/70 text-xs font-bold text-slate-300 transition hover:border-amber-400/50 hover:text-amber-200"
          >
            –
          </button>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Close HUD"
            title="Close overlay"
            className="flex h-6 w-6 items-center justify-center rounded-md border border-slate-700/80 bg-slate-800/70 text-xs font-bold text-slate-300 transition hover:border-rose-400/60 hover:text-rose-300"
          >
            ×
          </button>
        </div>
      </header>

      {/* Action + Scenario Strip */}
      <div className="shrink-0 space-y-2 border-b border-slate-800/80 bg-slate-950/60 px-3 py-2.5">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleCaptureAndAnalyze}
            disabled={scanState === 'analyzing'}
            className="flex-1 rounded-xl border border-amber-400/60 bg-amber-500 px-3 py-2 text-xs font-bold tracking-wide text-slate-950 shadow-md shadow-amber-500/20 transition hover:bg-amber-400 active:scale-[0.98] disabled:cursor-wait disabled:opacity-70"
          >
            {scanState === 'analyzing' ? 'Analyzing Battlefield…' : 'Capture & Analyze'}
          </button>

          {scanState === 'ready' && (
            <button
              type="button"
              onClick={() => setScanState('idle')}
              className="rounded-xl border border-slate-700/80 bg-slate-900/80 px-2.5 py-2 text-[11px] font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
            >
              Reset
            </button>
          )}
        </div>

        {/* Scenario presets for quick offline/BlueStacks demoing */}
        <div className="flex items-center gap-1 overflow-x-auto pb-0.5">
          {MOCK_SCENARIOS.map((item, idx) => {
            const active = idx === scenarioIdx;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSwitchScenario(idx)}
                className={`shrink-0 rounded-md px-2 py-1 text-[10px] font-medium transition ${
                  active
                    ? 'border border-amber-400/50 bg-amber-500/15 text-amber-200'
                    : 'border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Main Scrollable Content */}
      <div className="hud-scroll flex-1 overflow-y-auto px-3 py-2.5">
        {scanState === 'idle' && (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-700/80 bg-slate-900/40 px-4 py-7 text-center">
            <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full border border-amber-400/40 bg-amber-500/10 text-xs font-bold text-amber-300">
              SCAN
            </div>
            <p className="text-xs font-semibold text-slate-200">
              Ready to observe {scenario.label}
            </p>
            <p className="mt-1 max-w-[250px] text-[11px] leading-relaxed text-slate-400">
              Tap <span className="font-semibold text-amber-300">Capture & Analyze</span> to run local tactical recognition and map attack priorities.
            </p>
          </div>
        )}

        {scanState === 'analyzing' && (
          <div className="flex flex-col items-center justify-center rounded-xl border border-amber-500/30 bg-slate-900/60 px-4 py-7 text-center">
            <div className="relative mb-3 flex h-12 w-12 items-center justify-center rounded-full border border-amber-400/40 bg-slate-950">
              <div className="animate-radar absolute inset-1 rounded-full border-t-2 border-amber-400" />
              <span className="text-[10px] font-bold text-amber-300">AI</span>
            </div>
            <p className="text-xs font-semibold text-amber-200">
              {ANALYZE_PHASES[phaseIdx]}
            </p>
            <p className="mt-1 text-[10px] text-slate-400">
              Local vision pipeline · {scenario.gameStatus}
            </p>
          </div>
        )}

        {scanState === 'ready' && (
          <div className="space-y-2.5">
            {/* Section Switcher */}
            <div className="grid grid-cols-2 gap-1 rounded-xl border border-slate-800 bg-slate-900/80 p-1">
              <button
                type="button"
                onClick={() => setSection('overview')}
                className={`rounded-lg py-1.5 text-[11px] font-semibold transition ${
                  section === 'overview'
                    ? 'bg-amber-500/20 text-amber-200 shadow-inner'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                Overview
              </button>
              <button
                type="button"
                onClick={() => setSection('strategy')}
                className={`rounded-lg py-1.5 text-[11px] font-semibold transition ${
                  section === 'strategy'
                    ? 'bg-cyan-500/20 text-cyan-200 shadow-inner'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                Strategy ({scenario.targetPriorities.length})
              </button>
            </div>

            {section === 'overview' ? (
              <div className="space-y-2">
                {/* Status + TH Estimate Card */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-amber-300/90">
                        {scenario.gameStatus}
                      </div>
                      <div className="text-xs font-bold text-slate-100">
                        {scenario.baseArchetype}
                      </div>
                    </div>
                    <div className="shrink-0 rounded-lg border border-amber-400/40 bg-amber-500/15 px-2 py-1 text-right">
                      <div className="text-xs font-black text-amber-300">
                        TH {scenario.townHallEstimate}
                      </div>
                      <div className="text-[9px] text-amber-200/80">
                        {scenario.thConfidence} match
                      </div>
                    </div>
                  </div>
                  <div className="mt-1.5 text-[10px] text-slate-400">
                    {captureSource}
                  </div>
                </div>

                {/* Resource Strip */}
                <div className="grid grid-cols-3 gap-1.5 rounded-xl border border-slate-800 bg-slate-900/75 p-2 text-center">
                  <div>
                    <div className="text-[9px] uppercase text-amber-300/80">Gold</div>
                    <div className="text-xs font-bold text-amber-200">{scenario.resources.gold}</div>
                  </div>
                  <div className="border-x border-slate-800">
                    <div className="text-[9px] uppercase text-fuchsia-300/80">Elixir</div>
                    <div className="text-xs font-bold text-fuchsia-200">{scenario.resources.elixir}</div>
                  </div>
                  <div>
                    <div className="text-[9px] uppercase text-violet-300/80">Dark E.</div>
                    <div className="text-xs font-bold text-violet-200">{scenario.resources.darkElixir}</div>
                  </div>
                </div>

                {/* Available Troops */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-2.5">
                  <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Available Troops
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {scenario.availableTroops.map((troop) => (
                      <span
                        key={troop}
                        className="rounded-md border border-slate-700/80 bg-slate-950/75 px-1.5 py-0.5 text-[10px] font-medium text-slate-200"
                      >
                        {troop}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Compact Accordion: Army Composition */}
                {activeSettings.showArmy && (
                  <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
                    <button
                      type="button"
                      onClick={() => toggleAccordion('army')}
                      className="flex w-full items-center justify-between px-2.5 py-2 text-left text-[11px] font-semibold text-slate-200"
                    >
                      <span>Army Composition</span>
                      <span className="text-[10px] text-slate-400">
                        {openAccordion === 'army'
                          ? 'Hide'
                          : `${scenario.armyComposition.length} slots`}
                      </span>
                    </button>
                    {openAccordion === 'army' && (
                      <div className="flex flex-wrap gap-1 border-t border-slate-800/80 px-2.5 py-2">
                        {scenario.armyComposition.map((u) => (
                          <span
                            key={u.name}
                            className={`rounded-md border px-1.5 py-0.5 text-[10px] font-medium ${
                              ROLE_BADGE[u.role] ??
                              'border-slate-700 bg-slate-800 text-slate-200'
                            }`}
                          >
                            {u.count} {u.name}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Compact Accordion: Builders & Lab Timers */}
                {activeSettings.showTimers && (
                  <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
                    <button
                      type="button"
                      onClick={() => toggleAccordion('timers')}
                      className="flex w-full items-center justify-between px-2.5 py-2 text-left text-[11px] font-semibold text-slate-200"
                    >
                      <span>Builders & Lab</span>
                      <span className="text-[10px] text-emerald-300">
                        {scenario.timers.buildersBusy}
                      </span>
                    </button>
                    {openAccordion === 'timers' && (
                      <div className="space-y-1 border-t border-slate-800/80 px-2.5 py-2 text-[11px]">
                        <div className="flex justify-between text-cyan-300">
                          <span>Laboratory</span>
                          <span className="font-mono text-[10px]">
                            {scenario.timers.labTimer}
                          </span>
                        </div>
                        {scenario.timers.items.map((item) => (
                          <div key={item.id} className="flex justify-between text-slate-300">
                            <span className="truncate">
                              {item.name}{' '}
                              <span className="text-slate-500">· {item.detail}</span>
                            </span>
                            <span
                              className={`shrink-0 font-mono text-[10px] ${
                                item.active ? 'text-slate-300' : 'font-bold text-amber-300'
                              }`}
                            >
                              {item.remaining}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Compact Accordion: Clan War & Resource Management */}
                {activeSettings.showWarAndResources && (
                  <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
                    <button
                      type="button"
                      onClick={() => toggleAccordion('war')}
                      className="flex w-full items-center justify-between px-2.5 py-2 text-left text-[11px] font-semibold text-slate-200"
                    >
                      <span>Clan War & Resources</span>
                      <span className="text-[10px] text-amber-300">
                        {scenario.clanWar.timeLeft}
                      </span>
                    </button>
                    {openAccordion === 'war' && (
                      <div className="space-y-1 border-t border-slate-800/80 px-2.5 py-2 text-[11px] text-slate-300">
                        <div className="flex justify-between">
                          <span className="text-slate-400">War Status</span>
                          <span className="font-medium text-slate-100">
                            {scenario.clanWar.status}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Matchup</span>
                          <span>{scenario.clanWar.matchup}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">CC Intel</span>
                          <span className="text-rose-300">{scenario.clanWar.ccStatus}</span>
                        </div>
                        <p className="mt-1 rounded-md bg-slate-950/70 px-2 py-1 text-[10px] text-emerald-300">
                          Tip: {scenario.resources.managementTip}
                        </p>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-2">
                {/* Recommended Strategy Headline */}
                <div className="rounded-xl border border-cyan-500/35 bg-slate-900/80 p-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
                      Recommended Strategy
                    </span>
                    <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                      {scenario.winEstimate}
                    </span>
                  </div>
                  <div className="mt-0.5 text-xs font-bold text-white">
                    {scenario.recommendedStrategy}
                  </div>
                  <p className="mt-1 text-[11px] leading-snug text-slate-300">
                    {scenario.summary}
                  </p>
                </div>

                {/* Miniature Battlefield Radar */}
                <BattlefieldRadar
                  buildings={scenario.detectedBuildings}
                  targets={scenario.targetPriorities}
                />

                {/* Expandable Target Priorities */}
                <div className="space-y-1">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Target Priorities
                  </div>
                  {scenario.targetPriorities.map((target) => {
                    const isOpen = expandedTargetId === target.id;
                    return (
                      <div
                        key={target.id}
                        className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/75"
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedTargetId(isOpen ? null : target.id)
                          }
                          className="flex w-full items-center justify-between gap-2 px-2.5 py-2 text-left"
                        >
                          <div className="flex items-center gap-2 truncate">
                            <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-cyan-500/90 text-[10px] font-bold text-slate-950">
                              {target.order}
                            </span>
                            <span className="truncate text-[11px] font-semibold text-slate-100">
                              {target.title}
                            </span>
                          </div>
                          <span className="shrink-0 font-mono text-[10px] text-slate-400">
                            {target.x_pct}%,{target.y_pct}%
                          </span>
                        </button>
                        {isOpen && (
                          <div className="space-y-1 border-t border-slate-800/80 bg-slate-950/60 px-2.5 py-2 text-[11px]">
                            <div className="font-medium text-amber-200">
                              Deploy: {target.deployment}
                            </div>
                            <div className="text-slate-300">{target.reason}</div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                {/* Troop Deployment Suggestions */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-2.5">
                  <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Deployment Cues
                  </div>
                  <ul className="space-y-1 text-[11px] text-slate-300">
                    {scenario.deploymentNotes.map((note) => (
                      <li key={note} className="flex items-start gap-1.5">
                        <span className="mt-1 h-1 w-1 shrink-0 rounded-full bg-amber-400" />
                        <span>{note}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                {/* Step-by-Step Attack Plan */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-2.5">
                  <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Step-by-Step Plan (tap to check)
                  </div>
                  <div className="space-y-1.5">
                    {scenario.attackSteps.map((step) => {
                      const done = Boolean(checkedSteps[step.id]);
                      return (
                        <button
                          key={step.id}
                          type="button"
                          onClick={() => toggleStep(step.id)}
                          className={`flex w-full items-start gap-2 rounded-lg border px-2 py-1.5 text-left text-[11px] transition ${
                            done
                              ? 'border-emerald-500/30 bg-emerald-500/10 text-slate-400 line-through'
                              : 'border-slate-800 bg-slate-950/60 text-slate-200 hover:border-slate-700'
                          }`}
                        >
                          <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[9px] text-amber-300">
                            {step.phase}
                          </span>
                          <span className="flex-1 leading-snug">{step.instruction}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
