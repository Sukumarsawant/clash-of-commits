import { useEffect, useState } from 'react';
import {
  Check,
  RotateCcw,
  Scan,
  X,
} from 'lucide-react';
import {
  hasNativeWebViewBridge,
  requestOverlayCapture,
  stopNativeOverlay,
} from '../bridge/overlay';
import { getClashAssetUrl } from '../data/clashAssets';
import { MOCK_SCENARIOS } from '../data/mockScenarios';
import {
  loadHudSettings,
  saveHudSettings,
  type HudSettings,
} from '../state/hudStore';
import type { HudSection, ScanState, TacticalScenario } from '../types/hud';
import { StarPredictions } from './StarPredictions';
import { UnitColumnSection } from './UnitIconGrid';

interface TacticalHudProps {
  settings?: HudSettings;
  onUpdateSettings?: (next: HudSettings) => void;
  onCloseLocal?: () => void;
  initialScanState?: ScanState;
  initialSection?: HudSection;
  controlledScenarioId?: string;
  onScenarioChange?: (scenario: TacticalScenario) => void;
}

const ANALYZE_PHASES = [
  'Hiding overlay…',
  'Capturing frame…',
  'Reading defenses…',
  'Building plan…',
];

export function TacticalHud({
  settings: externalSettings,
  onUpdateSettings,
  onCloseLocal,
  initialScanState = 'idle',
  initialSection = 'overview',
  controlledScenarioId,
}: TacticalHudProps) {
  const [internalSettings, setInternalSettings] = useState<HudSettings>(() =>
    loadHudSettings(),
  );
  const activeSettings = externalSettings ?? internalSettings;

  const targetId = controlledScenarioId ?? activeSettings.selectedScenarioId;
  const initialIdx = Math.max(
    0,
    MOCK_SCENARIOS.findIndex((s) => s.id === targetId),
  );
  const [scenarioIdx, setScenarioIdx] = useState(initialIdx);
  const [scanState, setScanState] = useState<ScanState>(initialScanState);
  const [phaseIdx, setPhaseIdx] = useState(0);
  const [section, setSection] = useState<HudSection>(initialSection);
  const [checkedSteps, setCheckedSteps] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!controlledScenarioId) return;
    const idx = MOCK_SCENARIOS.findIndex((s) => s.id === controlledScenarioId);
    if (idx >= 0) setScenarioIdx(idx);
  }, [controlledScenarioId]);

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
    await requestOverlayCapture();
    window.setTimeout(() => {
      setCheckedSteps({});
      setScanState('ready');
    }, 850);
  };

  const handleSwitchScenario = (idx: number) => {
    const nextScenario = MOCK_SCENARIOS[idx];
    setScenarioIdx(idx);
    setCheckedSteps({});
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

  const handleClose = async () => {
    await stopNativeOverlay();
    onCloseLocal?.();
  };

  const toggleStep = (id: string) => {
    setCheckedSteps((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <div className="flex max-h-[calc(100dvh-5.5rem)] w-full max-w-[360px] flex-col overflow-hidden rounded-xl border border-white/15 bg-black/75 text-zinc-100 shadow-2xl backdrop-blur-md sm:max-h-[84vh]">
      {/* Minimal Header */}
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-white/10 px-2.5 py-2 sm:px-3">
        <div className="flex min-w-0 items-center gap-1.5 text-[11px] sm:gap-2 sm:text-xs">
          <span className="shrink-0 font-semibold text-white">War Room</span>
          {scenario.playerTag && (
            <span className="truncate font-mono text-[10px] text-zinc-400 sm:text-[10.5px]">
              {scenario.playerTag}
            </span>
          )}
          <span className="shrink-0 text-[10px] text-zinc-500 sm:text-[10.5px]">· TH{scenario.townHallEstimate}</span>
        </div>

        <div className="flex items-center gap-1">
          {!isNative && scanState === 'ready' && (
            <button
              type="button"
              onClick={handleCaptureAndAnalyze}
              title="Re-scout"
              className="flex h-6 w-6 items-center justify-center rounded text-zinc-400 transition hover:bg-white/10 hover:text-white"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={handleClose}
            aria-label="Close HUD"
            title="Close"
            className="flex h-6 w-6 items-center justify-center rounded text-zinc-400 transition hover:bg-white/10 hover:text-white"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* Only show scan button while idle (hidden once plan output is displayed) */}
      {scanState === 'idle' && (
        <div className="shrink-0 space-y-2 border-b border-white/10 px-3 py-2.5">
          <button
            type="button"
            onClick={handleCaptureAndAnalyze}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-white px-3 py-2 text-xs font-semibold text-black transition hover:bg-zinc-200"
          >
            <Scan className="h-3.5 w-3.5" />
            Scout This Base
          </button>
          {!controlledScenarioId && (
            <div className="flex items-center gap-1 overflow-x-auto">
              {MOCK_SCENARIOS.map((item, idx) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleSwitchScenario(idx)}
                  className={`shrink-0 rounded px-2 py-0.5 text-[10px] transition ${
                    idx === scenarioIdx
                      ? 'bg-white/15 font-medium text-white'
                      : 'text-zinc-400 hover:text-zinc-200'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Main Content */}
      <div className="hud-scroll flex-1 overflow-y-auto px-3 py-2.5">
        {scanState === 'idle' && (
          <div className="py-6 text-center text-xs text-zinc-400">
            Zoom out on the base and tap <span className="font-medium text-white">Scout This Base</span>.
          </div>
        )}

        {scanState === 'analyzing' && (
          <div className="py-8 text-center">
            <div className="mx-auto mb-2 h-6 w-6 animate-spin rounded-full border-2 border-white/20 border-t-white" />
            <p className="text-xs font-medium text-zinc-200">{ANALYZE_PHASES[phaseIdx]}</p>
          </div>
        )}

        {scanState === 'ready' && (
          <div className="space-y-3">
            {/* Clean Underline / Neutral Tab Switcher */}
            <div className="grid grid-cols-2 rounded-lg border border-white/10 bg-black/50 p-0.5">
              <button
                type="button"
                onClick={() => setSection('overview')}
                className={`rounded-md py-1 text-[11px] font-medium transition ${
                  section === 'overview'
                    ? 'bg-white/15 text-white'
                    : 'text-zinc-400 hover:text-zinc-200'
                }`}
              >
                Army &amp; Stars
              </button>
              <button
                type="button"
                onClick={() => setSection('strategy')}
                className={`rounded-md py-1 text-[11px] font-medium transition ${
                  section === 'strategy'
                    ? 'bg-white/15 text-white'
                    : 'text-zinc-400 hover:text-zinc-200'
                }`}
              >
                Plan ({scenario.attackSteps.length})
              </button>
            </div>

            {section === 'overview' ? (
              <div className="space-y-3">
                {/* Plan Title + Entry + Yellow Lucide Stars */}
                <div className="space-y-2">
                  <div className="flex items-baseline justify-between gap-2">
                    <div className="text-sm font-semibold text-white">
                      {scenario.recommendedStrategy}
                    </div>
                    {scenario.entrySide && (
                      <span className="shrink-0 text-[10.5px] text-zinc-400">
                        enter {scenario.entrySide}
                      </span>
                    )}
                  </div>

                  <StarPredictions chances={scenario.starChances} />
                </div>

                {/* Compact Image-Full + xN Unit Horizontal Rows */}
                {activeSettings.showArmy && (
                  <div className="space-y-2 border-t border-white/10 pt-2">
                    <UnitColumnSection
                      title="Troops"
                      units={scenario.recommendedUnits.troops}
                    />
                    <UnitColumnSection
                      title="Spells"
                      units={scenario.recommendedUnits.spells}
                    />
                    <UnitColumnSection
                      title="Heroes & Siege"
                      units={[
                        ...scenario.recommendedUnits.heroes,
                        ...scenario.recommendedUnits.siege,
                      ]}
                    />
                  </div>
                )}

                {/* Full Timed Steps */}
                <div className="space-y-1 border-t border-white/10 pt-2.5">
                  <div className="flex items-center justify-between text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                    <span>Opening Steps</span>
                    <button
                      type="button"
                      onClick={() => setSection('strategy')}
                      className="text-[10px] normal-case text-zinc-300 hover:text-white"
                    >
                      Full plan →
                    </button>
                  </div>
                  <div className="space-y-1">
                    {scenario.attackSteps.slice(0, 4).map((step) => (
                      <div
                        key={step.id}
                        className="flex items-start gap-2 rounded-md bg-black/45 px-2 py-1 text-[10.5px] leading-snug"
                      >
                        <span className="shrink-0 font-mono text-[10px] text-zinc-400">
                          {step.phase}
                        </span>
                        <span className="text-zinc-200">
                          {step.unit && (
                            <span className="font-medium text-white">
                              {step.count && step.count > 1 ? `${step.count}× ` : ''}
                              {step.unit} ·{' '}
                            </span>
                          )}
                          {step.instruction}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Bottom Dynamic Model Predictions & Intel */}
                <div className="space-y-1 border-t border-white/10 pt-2.5">
                  <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                    Model Predictions &amp; Intel
                  </div>
                  <div className="space-y-1 rounded-md border border-white/10 bg-black/45 p-2 text-[10px] leading-snug text-zinc-300">
                    {scenario.summary && <div>{scenario.summary}</div>}
                    {scenario.clanWar?.status && (
                      <div>
                        War: {scenario.clanWar.status} · {scenario.clanWar.matchup} · {scenario.clanWar.ccStatus}
                      </div>
                    )}
                    {scenario.deploymentNotes.map((note) => (
                      <div key={note}>• {note}</div>
                    ))}
                    {scenario.resources?.managementTip && (
                      <div className="text-zinc-400">Tip: {scenario.resources.managementTip}</div>
                    )}
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex items-baseline justify-between gap-2">
                  <div className="text-xs font-semibold text-white">
                    {scenario.recommendedStrategy}
                  </div>
                  <span className="text-[10px] text-zinc-400">
                    {scenario.entrySide ?? 'best side'}
                  </span>
                </div>

                <StarPredictions chances={scenario.starChances} />

                <div className="space-y-1 border-t border-white/10 pt-2">
                  {scenario.attackSteps.map((step) => {
                    const done = Boolean(checkedSteps[step.id]);
                    return (
                      <button
                        key={step.id}
                        type="button"
                        onClick={() => toggleStep(step.id)}
                        className={`flex w-full items-center gap-2 rounded-md border border-white/10 px-2 py-1.5 text-left text-[10.5px] transition ${
                          done
                            ? 'bg-black/30 text-zinc-500 line-through'
                            : 'bg-black/50 text-zinc-200 hover:bg-white/5'
                        }`}
                      >
                        <span
                          className={`flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded border ${
                            done
                              ? 'border-zinc-500 bg-zinc-700 text-white'
                              : 'border-white/20'
                          }`}
                        >
                          {done && <Check className="h-2.5 w-2.5" />}
                        </span>
                        <span className="shrink-0 font-mono text-[10px] text-zinc-400">
                          {step.phase}
                        </span>
                        {step.unit && step.kind && (
                          <img
                            src={getClashAssetUrl(step.unit, step.kind)}
                            alt={step.unit}
                            className="h-5 w-5 shrink-0 rounded bg-black/50 object-contain"
                          />
                        )}
                        <span className="min-w-0 flex-1 leading-snug">
                          {step.unit && (
                            <span className="font-medium text-white">
                              {step.count && step.count > 1 ? `${step.count}× ` : ''}
                              {step.unit} ·{' '}
                            </span>
                          )}
                          <span className="text-zinc-300">{step.instruction}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="pt-0.5 text-center text-[9px] text-zinc-500">
              Icons via{' '}
              <a
                href="https://assets.clashk.ing"
                target="_blank"
                rel="noreferrer"
                className="underline hover:text-zinc-300"
              >
                ClashKing Assets
              </a>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
