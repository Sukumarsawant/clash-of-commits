import { MOCK_SCENARIOS } from '../data/mockScenarios.ts';
import type { HudSection, ScanState, TacticalScenario } from '../types/hud.ts';

export type HudPosition = 'center' | 'top-right' | 'bottom-right' | 'top-left';
export type LaunchMode = 'compact' | 'expanded';
export type ControlTab = 'management' | 'device' | 'config' | 'diagnostics';

export interface HudSettings {
  assistantEnabled: boolean;
  hudPosition: HudPosition;
  launchBehavior: LaunchMode;
  showArmy: boolean;
  showTimers: boolean;
  showWarAndResources: boolean;
  selectedScenarioId: string;
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface OverlayRuntimeState {
  running: boolean;
  overlayPermission: boolean | null;
  screenCaptureGranted: boolean | null;
  previewOpen: boolean;
  hudExpanded: boolean;
  scanState: ScanState;
  activeSection: HudSection;
  scenarioId: string;
  errorMessage: string | null;
}

export interface DiagnosticResult {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
}

export const SETTINGS_STORAGE_KEY = 'coc_ai_hud_settings_v1';
export const APP_VERSION = '0.1.0';

export const DEFAULT_HUD_SETTINGS: HudSettings = {
  assistantEnabled: true,
  hudPosition: 'center',
  launchBehavior: 'compact',
  showArmy: true,
  showTimers: true,
  showWarAndResources: true,
  selectedScenarioId: MOCK_SCENARIOS[0].id,
};

function getBrowserStorage(): StorageLike | null {
  try {
    if (typeof globalThis !== 'undefined' && 'localStorage' in globalThis && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    return null;
  }
  return null;
}

export function loadHudSettings(storage: StorageLike | null = getBrowserStorage()): HudSettings {
  if (!storage) return { ...DEFAULT_HUD_SETTINGS };
  try {
    const raw = storage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_HUD_SETTINGS };
    const parsed = JSON.parse(raw) as Partial<HudSettings>;
    const validPos: HudPosition[] = ['center', 'top-right', 'bottom-right', 'top-left'];
    const validLaunch: LaunchMode[] = ['compact', 'expanded'];
    const validScenario = MOCK_SCENARIOS.some((s) => s.id === parsed.selectedScenarioId)
      ? (parsed.selectedScenarioId as string)
      : DEFAULT_HUD_SETTINGS.selectedScenarioId;

    return {
      assistantEnabled:
        typeof parsed.assistantEnabled === 'boolean'
          ? parsed.assistantEnabled
          : DEFAULT_HUD_SETTINGS.assistantEnabled,
      hudPosition: validPos.includes(parsed.hudPosition as HudPosition)
        ? (parsed.hudPosition as HudPosition)
        : DEFAULT_HUD_SETTINGS.hudPosition,
      launchBehavior: validLaunch.includes(parsed.launchBehavior as LaunchMode)
        ? (parsed.launchBehavior as LaunchMode)
        : DEFAULT_HUD_SETTINGS.launchBehavior,
      showArmy:
        typeof parsed.showArmy === 'boolean' ? parsed.showArmy : DEFAULT_HUD_SETTINGS.showArmy,
      showTimers:
        typeof parsed.showTimers === 'boolean'
          ? parsed.showTimers
          : DEFAULT_HUD_SETTINGS.showTimers,
      showWarAndResources:
        typeof parsed.showWarAndResources === 'boolean'
          ? parsed.showWarAndResources
          : DEFAULT_HUD_SETTINGS.showWarAndResources,
      selectedScenarioId: validScenario,
    };
  } catch {
    return { ...DEFAULT_HUD_SETTINGS };
  }
}

export function saveHudSettings(
  settings: HudSettings,
  storage: StorageLike | null = getBrowserStorage(),
): boolean {
  if (!storage) return false;
  try {
    storage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
    return true;
  } catch {
    return false;
  }
}

export function createInitialRuntimeState(settings: HudSettings): OverlayRuntimeState {
  return {
    running: false,
    overlayPermission: null,
    screenCaptureGranted: null,
    previewOpen: false,
    hudExpanded: settings.launchBehavior === 'expanded',
    scanState: 'idle',
    activeSection: 'overview',
    scenarioId: settings.selectedScenarioId,
    errorMessage: null,
  };
}

export function getScenarioById(id: string): TacticalScenario {
  return MOCK_SCENARIOS.find((s) => s.id === id) ?? MOCK_SCENARIOS[0];
}

export function transitionScanState(
  current: OverlayRuntimeState,
  nextScan: ScanState,
  errorMessage: string | null = null,
): OverlayRuntimeState {
  return {
    ...current,
    scanState: nextScan,
    errorMessage,
  };
}

export function toggleBubbleExpansion(
  current: OverlayRuntimeState,
  expanded?: boolean,
): OverlayRuntimeState {
  const next = typeof expanded === 'boolean' ? expanded : !current.hudExpanded;
  return { ...current, hudExpanded: next };
}

export function switchHudSection(
  current: OverlayRuntimeState,
  section: HudSection,
): OverlayRuntimeState {
  return { ...current, activeSection: section };
}

export function runFrontendDiagnostics(
  settings: HudSettings,
  storage: StorageLike | null = getBrowserStorage(),
): DiagnosticResult[] {
  const results: DiagnosticResult[] = [];

  // 1. Overlay UI state & scenario readiness
  const scenario = getScenarioById(settings.selectedScenarioId);
  results.push({
    id: 'diag-overlay-ui',
    label: 'Overlay UI & Mock Dataset',
    passed: Boolean(scenario && scenario.detectedBuildings.length > 0 && scenario.targetPriorities.length > 0),
    detail: `Loaded '${scenario.label}' (${scenario.detectedBuildings.length} buildings, ${scenario.targetPriorities.length} targets).`,
  });

  // 2. Floating bubble expand/collapse transition
  let state = createInitialRuntimeState({ ...settings, launchBehavior: 'compact' });
  const collapsedInit = state.hudExpanded === false;
  state = toggleBubbleExpansion(state, true);
  const expandedAfterTap = state.hudExpanded === true;
  state = toggleBubbleExpansion(state, false);
  const collapsedAfterMinimize = state.hudExpanded === false;
  results.push({
    id: 'diag-bubble',
    label: 'Floating Bubble Toggle',
    passed: collapsedInit && expandedAfterTap && collapsedAfterMinimize,
    detail: 'Compact pill -> Expanded HUD -> Minimized pill verified.',
  });

  // 3. HUD expansion & section visibility
  const atLeastOneSectionEnabled =
    settings.showArmy || settings.showTimers || settings.showWarAndResources;
  results.push({
    id: 'diag-hud-expansion',
    label: 'HUD Expansion & Sections',
    passed: expandedAfterTap && atLeastOneSectionEnabled,
    detail: `Position '${settings.hudPosition}', launch '${settings.launchBehavior}'.`,
  });

  // 4. Mock analysis pipeline
  state = transitionScanState(state, 'analyzing');
  const enteredAnalyzing = state.scanState === 'analyzing';
  state = transitionScanState(state, 'ready');
  const enteredReady = state.scanState === 'ready';
  results.push({
    id: 'diag-analysis',
    label: 'Mock AI Analysis Flow',
    passed: enteredAnalyzing && enteredReady,
    detail: `idle -> analyzing -> ready for TH${scenario.townHallEstimate} (${scenario.recommendedStrategy}).`,
  });

  // 5. Navigation between Overview & Strategy
  state = switchHudSection(state, 'strategy');
  const toStrategy = state.activeSection === 'strategy';
  state = switchHudSection(state, 'overview');
  const toOverview = state.activeSection === 'overview';
  results.push({
    id: 'diag-navigation',
    label: 'HUD Section Navigation',
    passed: toStrategy && toOverview,
    detail: 'Overview <-> Strategy tab transitions verified.',
  });

  // 6. Local state persistence
  let persistenceOk = false;
  let persistenceDetail = 'Storage unavailable in current environment.';
  if (storage) {
    const testKey = `${SETTINGS_STORAGE_KEY}_diag`;
    try {
      const payload = JSON.stringify({ ...settings, hudPosition: 'top-right' });
      storage.setItem(testKey, payload);
      const readBack = storage.getItem(testKey);
      storage.removeItem(testKey);
      persistenceOk = readBack === payload;
      persistenceDetail = persistenceOk
        ? 'localStorage write/read/cleanup verified.'
        : 'Read-back mismatch in localStorage.';
    } catch {
      persistenceOk = false;
      persistenceDetail = 'localStorage threw a write error.';
    }
  }
  results.push({
    id: 'diag-persistence',
    label: 'Local State Persistence',
    passed: persistenceOk,
    detail: persistenceDetail,
  });

  return results;
}
