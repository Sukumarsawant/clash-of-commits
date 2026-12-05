import { useEffect, useState } from 'react';
import {
  getDeviceStatus,
  getOverlayStatus,
  openOverlayPermissionSettings,
  resetNativeOverlayPosition,
  startNativeOverlay,
  stopNativeOverlay,
  syncNativeOverlayConfig,
  type NativeDeviceStatus,
  type NativeOverlayStatus,
} from '../bridge/overlay';
import {
  APP_VERSION,
  DEFAULT_HUD_SETTINGS,
  runFrontendDiagnostics,
  type ControlTab,
  type DiagnosticResult,
  type HudPosition,
  type HudSettings,
} from '../state/hudStore';
import { OverlayPill } from './OverlayPill';
import { TacticalHud } from './TacticalHud';

interface ControlPanelProps {
  settings: HudSettings;
  onChangeSettings: (next: HudSettings) => void;
  onOpenDemo?: () => void;
}

const POSITION_OPTIONS: { value: HudPosition; label: string }[] = [
  { value: 'center', label: 'Center' },
  { value: 'top-right', label: 'Top Right' },
  { value: 'bottom-right', label: 'Bottom Right' },
  { value: 'top-left', label: 'Top Left' },
];

export function ControlPanel({ settings, onChangeSettings, onOpenDemo }: ControlPanelProps) {
  const [activeTab, setActiveTab] = useState<ControlTab>('management');
  const [overlayStatus, setOverlayStatus] = useState<NativeOverlayStatus>({
    running: false,
    overlayPermissionGranted: null,
    screenCaptureGranted: null,
    isAndroidNative: false,
  });
  const [deviceStatus, setDeviceStatus] = useState<NativeDeviceStatus>(() => ({
    androidVersion: 'Detecting…',
    sdkInt: null,
    widthPx: typeof window !== 'undefined' ? window.screen.width : 0,
    heightPx: typeof window !== 'undefined' ? window.screen.height : 0,
    orientation:
      typeof window !== 'undefined' && window.innerWidth >= window.innerHeight
        ? 'landscape'
        : 'portrait',
    canDrawOverlays: null,
    isAndroidNative: false,
  }));
  const [statusNote, setStatusNote] = useState<string>(
    'Control Panel ready. Grant permissions and tap Start Floating Overlay.',
  );
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewExpanded, setPreviewExpanded] = useState(
    settings.launchBehavior === 'expanded',
  );
  const [diagnostics, setDiagnostics] = useState<DiagnosticResult[]>([]);

  const refreshSystemStatus = async () => {
    const [ov, dev] = await Promise.all([getOverlayStatus(), getDeviceStatus()]);
    setOverlayStatus(ov);
    setDeviceStatus(dev);
  };

  useEffect(() => {
    refreshSystemStatus();
    const onResize = () => {
      getDeviceStatus().then(setDeviceStatus);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const updateSettings = async (patch: Partial<HudSettings>) => {
    const next = { ...settings, ...patch };
    onChangeSettings(next);
    await syncNativeOverlayConfig({
      hudPosition: next.hudPosition,
      startExpanded: next.launchBehavior === 'expanded',
      assistantEnabled: next.assistantEnabled,
    });
  };

  const handleStartOverlay = async () => {
    if (!settings.assistantEnabled) {
      setStatusNote('Floating assistant is disabled in HUD Configuration.');
      return;
    }
    const res = await startNativeOverlay({
      hudPosition: settings.hudPosition,
      startExpanded: settings.launchBehavior === 'expanded',
    });
    await refreshSystemStatus();
    if (res.ok) {
      setStatusNote('Floating AI bubble is running! Open Clash of Clans to use it.');
    } else {
      setPreviewOpen(true);
      setPreviewExpanded(settings.launchBehavior === 'expanded');
      setStatusNote(
        `Native Android overlay unavailable here (${res.reason}). Opened local HUD preview instead.`,
      );
    }
  };

  const handleStopOverlay = async () => {
    await stopNativeOverlay();
    setPreviewOpen(false);
    await refreshSystemStatus();
    setStatusNote('Floating overlay stopped.');
  };

  const handleResetPosition = async () => {
    await updateSettings({ hudPosition: 'center' });
    await resetNativeOverlayPosition();
    setStatusNote('Overlay bubble and HUD position reset to default.');
  };

  const handleRunDiagnostics = () => {
    setDiagnostics(runFrontendDiagnostics(settings));
  };

  const runningLabel = overlayStatus.running
    ? 'Running'
    : previewOpen
      ? 'Preview Active'
      : 'Stopped';

  const runningBadgeClass = overlayStatus.running
    ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
    : previewOpen
      ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-300'
      : 'border-slate-700 bg-slate-900 text-slate-300';

  return (
    <main className="min-h-screen bg-slate-950 px-4 py-5 text-slate-100">
      <div className="mx-auto max-w-2xl space-y-4">
        {/* A. Header */}
        <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-500/35 bg-slate-900/90 p-4 shadow-xl">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-amber-400/50 bg-amber-500/20 text-sm font-black text-amber-300">
              AI
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold text-white">
                  CoC AI Control Panel
                </h1>
                <span className="rounded-md border border-slate-700 bg-slate-950 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                  v{APP_VERSION}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Overlay Manager · BlueStacks & Android Assistant Setup
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {onOpenDemo && (
              <button
                type="button"
                onClick={onOpenDemo}
                className="rounded-full border border-amber-400/50 bg-amber-500/20 px-3 py-1 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/30"
              >
                View Output Demo
              </button>
            )}
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${runningBadgeClass}`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  overlayStatus.running
                    ? 'bg-emerald-400'
                    : previewOpen
                      ? 'bg-cyan-400'
                      : 'bg-slate-500'
                }`}
              />
              {runningLabel}
            </span>
          </div>
        </header>

        {/* Dashboard Section Tabs */}
        <nav
          aria-label="Control panel sections"
          className="grid grid-cols-4 gap-1.5 rounded-xl border border-slate-800 bg-slate-900/80 p-1"
        >
          {(
            [
              ['management', 'Overlay'],
              ['device', 'Device'],
              ['config', 'HUD Config'],
              ['diagnostics', 'Diagnostics'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`rounded-lg py-2 text-xs font-semibold transition ${
                activeTab === id
                  ? 'bg-amber-500/20 text-amber-200 border border-amber-400/40'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {label}
            </button>
          ))}
        </nav>

        {/* B. Overlay Management */}
        {activeTab === 'management' && (
          <section className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-100">
                Overlay Management
              </h2>
              <button
                type="button"
                onClick={refreshSystemStatus}
                className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] font-medium text-slate-300 hover:border-slate-500"
              >
                Refresh Status
              </button>
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="text-[11px] text-slate-400">
                  Overlay Permission (SYSTEM_ALERT_WINDOW)
                </div>
                <div className="mt-1 flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-200">
                    {overlayStatus.overlayPermissionGranted === true
                      ? 'Granted'
                      : overlayStatus.overlayPermissionGranted === false
                        ? 'Not Granted'
                        : 'Browser (N/A)'}
                  </span>
                  <button
                    type="button"
                    onClick={openOverlayPermissionSettings}
                    className="rounded-md border border-amber-400/50 bg-amber-500/15 px-2 py-1 text-[11px] font-semibold text-amber-200 hover:bg-amber-500/25"
                  >
                    Open Settings
                  </button>
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="text-[11px] text-slate-400">
                  Screen Capture (MediaProjection)
                </div>
                <div className="mt-1 flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-200">
                    {overlayStatus.screenCaptureGranted === true
                      ? 'Active Session'
                      : overlayStatus.screenCaptureGranted === false
                        ? 'Prompt on Start'
                        : 'Browser (Mock)'}
                  </span>
                  <span className="text-[10px] font-mono text-slate-400">
                    {overlayStatus.running ? 'LIVE' : 'IDLE'}
                  </span>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                onClick={handleStartOverlay}
                disabled={!settings.assistantEnabled}
                className="rounded-xl bg-amber-500 px-3 py-2.5 text-xs font-bold text-slate-950 shadow-md shadow-amber-500/20 transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Start Floating Overlay
              </button>
              <button
                type="button"
                onClick={handleStopOverlay}
                className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2.5 text-xs font-bold text-rose-200 transition hover:bg-rose-500/20"
              >
                Stop Overlay
              </button>
            </div>

            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2">
              <span className="text-[11px] text-slate-300">{statusNote}</span>
              <button
                type="button"
                onClick={() => {
                  setPreviewOpen((v) => !v);
                  setPreviewExpanded(settings.launchBehavior === 'expanded');
                }}
                className="ml-2 shrink-0 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-1 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/25"
              >
                {previewOpen ? 'Hide Preview' : 'Preview HUD'}
              </button>
            </div>
          </section>
        )}

        {/* C. BlueStacks / Device Status */}
        {activeTab === 'device' && (
          <section className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-100">
                BlueStacks / Device Status
              </h2>
              <button
                type="button"
                onClick={refreshSystemStatus}
                className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:border-slate-500"
              >
                Re-check
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="text-[10px] uppercase text-slate-400">
                  Android Version
                </div>
                <div className="mt-1 font-semibold text-slate-100">
                  {deviceStatus.androidVersion}
                  {deviceStatus.sdkInt ? ` (API ${deviceStatus.sdkInt})` : ''}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="text-[10px] uppercase text-slate-400">
                  Screen Resolution
                </div>
                <div className="mt-1 font-mono font-semibold text-slate-100">
                  {deviceStatus.widthPx} × {deviceStatus.heightPx}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="text-[10px] uppercase text-slate-400">
                  Display Orientation
                </div>
                <div className="mt-1 font-semibold capitalize text-slate-100">
                  {deviceStatus.orientation}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="text-[10px] uppercase text-slate-400">
                  Overlay Capability
                </div>
                <div className="mt-1 font-semibold text-slate-100">
                  {deviceStatus.isAndroidNative
                    ? deviceStatus.canDrawOverlays
                      ? 'Available & Granted'
                      : 'Available (Needs Grant)'
                    : 'Web Runtime (APK Required)'}
                </div>
              </div>
            </div>
          </section>
        )}

        {/* D. HUD Configuration */}
        {activeTab === 'config' && (
          <section className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-100">
                HUD Configuration
              </h2>
              <button
                type="button"
                onClick={() => updateSettings(DEFAULT_HUD_SETTINGS)}
                className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:border-slate-500"
              >
                Reset Defaults
              </button>
            </div>

            {/* Enable / Disable Floating Assistant */}
            <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-slate-950/75 px-3 py-2.5">
              <div>
                <div className="text-xs font-semibold text-slate-200">
                  Enable Floating Assistant
                </div>
                <div className="text-[11px] text-slate-400">
                  Allow launching the floating AI bubble over Clash of Clans
                </div>
              </div>
              <input
                type="checkbox"
                checked={settings.assistantEnabled}
                onChange={(e) => updateSettings({ assistantEnabled: e.target.checked })}
                className="h-4 w-4 accent-amber-500"
              />
            </label>

            {/* Default HUD Position */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-200">
                  Default HUD Position
                </span>
                <button
                  type="button"
                  onClick={handleResetPosition}
                  className="text-[11px] font-medium text-amber-300 hover:underline"
                >
                  Reset Overlay Position
                </button>
              </div>
              <div className="grid grid-cols-4 gap-1.5">
                {POSITION_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => updateSettings({ hudPosition: opt.value })}
                    className={`rounded-lg border py-1.5 text-[11px] font-medium transition ${
                      settings.hudPosition === opt.value
                        ? 'border-amber-400/60 bg-amber-500/20 text-amber-200'
                        : 'border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Compact vs Expanded Launch */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
              <div className="mb-2 text-xs font-semibold text-slate-200">
                Launch Behavior
              </div>
              <div className="grid grid-cols-2 gap-2">
                {(
                  [
                    ['compact', 'Compact Bubble First'],
                    ['expanded', 'Open Expanded HUD'],
                  ] as const
                ).map(([mode, label]) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => updateSettings({ launchBehavior: mode })}
                    className={`rounded-lg border py-1.5 text-[11px] font-medium transition ${
                      settings.launchBehavior === mode
                        ? 'border-cyan-400/60 bg-cyan-500/15 text-cyan-200'
                        : 'border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {/* Optional HUD Sections */}
            <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/75 p-3">
              <div className="text-xs font-semibold text-slate-200">
                Optional HUD Sections
              </div>
              {(
                [
                  ['showArmy', 'Army Composition'],
                  ['showTimers', 'Builders & Lab Timers'],
                  ['showWarAndResources', 'Clan War & Resource Tips'],
                ] as const
              ).map(([key, label]) => (
                <label
                  key={key}
                  className="flex cursor-pointer items-center justify-between py-1 text-xs text-slate-300"
                >
                  <span>{label}</span>
                  <input
                    type="checkbox"
                    checked={settings[key]}
                    onChange={(e) => updateSettings({ [key]: e.target.checked })}
                    className="h-4 w-4 accent-amber-500"
                  />
                </label>
              ))}
            </div>
          </section>
        )}

        {/* E. Testing Tools / Diagnostics */}
        {activeTab === 'diagnostics' && (
          <section className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-sm font-bold text-slate-100">
                  Frontend Diagnostics
                </h2>
                <p className="text-[11px] text-slate-400">
                  Verify UI transitions, mock analysis, and local persistence
                </p>
              </div>
              <button
                type="button"
                onClick={handleRunDiagnostics}
                className="rounded-xl bg-cyan-500 px-3 py-1.5 text-xs font-bold text-slate-950 hover:bg-cyan-400"
              >
                Run All Tests
              </button>
            </div>

            {diagnostics.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-700 bg-slate-950/60 px-4 py-6 text-center text-xs text-slate-400">
                Tap <span className="font-semibold text-cyan-300">Run All Tests</span> to verify overlay UI, bubble interactions, mock analysis, and persistence.
              </div>
            ) : (
              <ul className="space-y-2">
                {diagnostics.map((d) => (
                  <li
                    key={d.id}
                    className={`flex items-start justify-between gap-2 rounded-xl border px-3 py-2 text-xs ${
                      d.passed
                        ? 'border-emerald-500/35 bg-emerald-500/10'
                        : 'border-rose-500/40 bg-rose-500/10'
                    }`}
                  >
                    <div>
                      <div className="font-semibold text-slate-100">{d.label}</div>
                      <div className="text-[11px] text-slate-300">{d.detail}</div>
                    </div>
                    <span
                      className={`shrink-0 rounded-md px-2 py-0.5 text-[10px] font-bold uppercase ${
                        d.passed
                          ? 'bg-emerald-500/20 text-emerald-300'
                          : 'bg-rose-500/20 text-rose-300'
                      }`}
                    >
                      {d.passed ? 'PASS' : 'FAIL'}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {/* Simulated Gameplay Preview Stage (strictly for local testing, separate from Control Panel) */}
        {previewOpen && (
          <section className="relative overflow-hidden rounded-2xl border border-white/10 bg-[linear-gradient(135deg,#182118_0%,#111510_55%,#0b0d0b_100%)] p-3 shadow-2xl">
            <div className="mb-2 flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
              <span>Floating HUD Preview (Simulated CoC Layer)</span>
              <span>{previewExpanded ? 'Sidebar Active' : 'Pill Standby'}</span>
            </div>
            <div className="relative flex min-h-[340px] items-start justify-center pb-14 sm:items-center sm:justify-end sm:pb-0">
              <div
                className={`flex w-full justify-center transition-all duration-200 sm:w-auto sm:justify-end ${
                  previewExpanded
                    ? 'translate-x-0 opacity-100'
                    : 'pointer-events-none translate-x-6 opacity-0'
                }`}
              >
                <TacticalHud
                  settings={settings}
                  onUpdateSettings={updateSettings}
                  onCloseLocal={() => setPreviewOpen(false)}
                />
              </div>
              <OverlayPill
                active={previewExpanded}
                onClick={() => setPreviewExpanded((v) => !v)}
                className="!absolute bottom-2 left-2 z-20"
              />
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
