import { useState } from 'react';
import { MOCK_SCENARIOS } from '../data/mockScenarios';
import type { HudSettings } from '../state/hudStore';
import type { HudSection, TacticalScenario } from '../types/hud';
import { OverlayPill } from './OverlayPill';
import { TacticalHud } from './TacticalHud';

interface DemoPageProps {
  settings: HudSettings;
  onUpdateSettings: (next: HudSettings) => void;
  onBackToControlPanel?: () => void;
}

export function DemoPage({
  settings,
  onUpdateSettings,
  onBackToControlPanel,
}: DemoPageProps) {
  const [selectedId, setSelectedId] = useState<string>(MOCK_SCENARIOS[0].id);
  const [hudExpanded, setHudExpanded] = useState(true);
  const [hudSection, setHudSection] = useState<HudSection>('overview');

  const scenario: TacticalScenario =
    MOCK_SCENARIOS.find((s) => s.id === selectedId) ?? MOCK_SCENARIOS[0];

  return (
    <main className="min-h-screen bg-neutral-950 px-2.5 py-3 text-zinc-100 sm:px-4 sm:py-4">
      <div className="mx-auto max-w-5xl space-y-2.5 sm:space-y-3">
        {/* Clean Top Controls Bar */}
        <header className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-black/70 px-3 py-2 sm:px-3.5 sm:py-2.5">
          <div className="flex flex-wrap items-center gap-1 sm:gap-1.5">
            <span className="mr-1 text-xs font-semibold text-white">Overlay Demo</span>
            {MOCK_SCENARIOS.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setSelectedId(s.id)}
                className={`rounded-md px-2 py-1 text-[10.5px] font-medium transition sm:px-2.5 sm:text-[11px] ${
                  s.id === scenario.id
                    ? 'bg-white/15 text-white'
                    : 'text-zinc-400 hover:bg-white/5 hover:text-zinc-200'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setHudSection(hudSection === 'overview' ? 'strategy' : 'overview')}
              className="rounded-md border border-white/15 bg-black/60 px-2 py-1 text-[10.5px] font-medium text-zinc-200 hover:bg-white/10 sm:px-2.5 sm:text-[11px]"
            >
              {hudSection === 'overview' ? 'Show Plan Steps' : 'Show Army & Stars'}
            </button>
            {onBackToControlPanel && (
              <button
                type="button"
                onClick={onBackToControlPanel}
                className="rounded-md border border-white/15 bg-black/60 px-2 py-1 text-[10.5px] font-medium text-zinc-300 hover:bg-white/10 sm:px-2.5 sm:text-[11px]"
              >
                Settings
              </button>
            )}
          </div>
        </header>

        {/* Simulated Game Frame: always-visible bottom-left pill + responsive sidebar */}
        <section className="relative flex min-h-[540px] items-start justify-end overflow-hidden rounded-xl border border-white/10 bg-[linear-gradient(135deg,#182118_0%,#111510_55%,#0b0d0b_100%)] p-2.5 pb-16 sm:min-h-[640px] sm:items-center sm:p-4">
          <div className="pointer-events-none absolute left-4 top-3 hidden text-xs text-zinc-400 sm:block">
            <div className="font-medium text-zinc-200">
              TH{scenario.townHallEstimate} · {scenario.baseArchetype}
            </div>
            <div className="text-[11px] text-zinc-500">
              Tap the bottom-left pill to toggle sidebar
            </div>
          </div>

          {/* Animated Sidebar */}
          <div
            className={`relative z-10 flex w-full justify-center transition-all duration-200 sm:justify-end ${
              hudExpanded
                ? 'translate-x-0 opacity-100'
                : 'pointer-events-none translate-x-6 opacity-0'
            }`}
          >
            <TacticalHud
              key={`${scenario.id}-${hudSection}`}
              settings={{ ...settings, selectedScenarioId: scenario.id }}
              onUpdateSettings={onUpdateSettings}
              initialScanState="ready"
              initialSection={hudSection}
              controlledScenarioId={scenario.id}
              onCloseLocal={() => setHudExpanded(false)}
            />
          </div>

          {/* Always-visible Bottom-Left Pill */}
          <OverlayPill
            active={hudExpanded}
            onClick={() => setHudExpanded((v) => !v)}
            className="!absolute bottom-3 left-3 z-20 sm:bottom-4 sm:left-4"
          />
        </section>
      </div>
    </main>
  );
}
