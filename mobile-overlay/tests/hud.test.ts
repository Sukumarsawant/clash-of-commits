import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { MOCK_SCENARIOS } from '../src/data/mockScenarios.ts';
import { cleanClashName, getClashAssetUrl, splitNoisyUnits } from '../src/data/clashAssets.ts';
import {
  DEFAULT_HUD_SETTINGS,
  SETTINGS_STORAGE_KEY,
  createInitialRuntimeState,
  getScenarioById,
  loadHudSettings,
  runFrontendDiagnostics,
  saveHudSettings,
  switchHudSection,
  toggleBubbleExpansion,
  transitionScanState,
  type StorageLike,
} from '../src/state/hudStore.ts';

function createMemoryStorage(): StorageLike {
  const map = new Map<string, string>();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value);
    },
    removeItem: (key) => {
      map.delete(key);
    },
  };
}

test('mock scenarios provide complete valid Clash of Clans tactical data', () => {
  assert.ok(MOCK_SCENARIOS.length >= 3);
  for (const s of MOCK_SCENARIOS) {
    assert.ok(s.id.length > 0);
    assert.ok(s.townHallEstimate >= 1);
    assert.ok(s.availableTroops.length > 0);
    assert.ok(s.armyComposition.length > 0);
    assert.ok(s.detectedBuildings.length > 0);
    assert.ok(s.targetPriorities.length > 0);
    assert.ok(s.attackSteps.length > 0);
    assert.ok(s.starChances.oneStar >= s.starChances.twoStar);
    assert.ok(s.starChances.twoStar >= s.starChances.threeStar);
    assert.ok(s.recommendedUnits.troops.length > 0);
    for (const step of s.attackSteps) {
      assert.equal(step.instruction.includes('on right beside'), false);
    }
    for (const b of s.detectedBuildings) {
      assert.ok(b.x_pct >= 0 && b.x_pct <= 100);
      assert.ok(b.y_pct >= 0 && b.y_pct <= 100);
    }
    for (const t of s.targetPriorities) {
      assert.ok(t.x_pct >= 0 && t.x_pct <= 100);
      assert.ok(t.y_pct >= 0 && t.y_pct <= 100);
    }
  }
});

test('getScenarioById falls back safely when id is unknown', () => {
  const fallback = getScenarioById('does-not-exist');
  assert.equal(fallback.id, MOCK_SCENARIOS[0].id);
  const specific = getScenarioById('raid-th12-island');
  assert.equal(specific.townHallEstimate, 12);
});

test('initial runtime state respects compact vs expanded launch behavior', () => {
  const compact = createInitialRuntimeState({ ...DEFAULT_HUD_SETTINGS, launchBehavior: 'compact' });
  assert.equal(compact.hudExpanded, false);
  assert.equal(compact.scanState, 'idle');
  assert.equal(compact.activeSection, 'overview');

  const expanded = createInitialRuntimeState({ ...DEFAULT_HUD_SETTINGS, launchBehavior: 'expanded' });
  assert.equal(expanded.hudExpanded, true);
});

test('floating bubble expansion/collapse and section navigation transitions work', () => {
  let state = createInitialRuntimeState(DEFAULT_HUD_SETTINGS);
  assert.equal(state.hudExpanded, false);

  state = toggleBubbleExpansion(state);
  assert.equal(state.hudExpanded, true);

  state = switchHudSection(state, 'strategy');
  assert.equal(state.activeSection, 'strategy');

  state = switchHudSection(state, 'overview');
  assert.equal(state.activeSection, 'overview');

  state = toggleBubbleExpansion(state, false);
  assert.equal(state.hudExpanded, false);
});

test('mock analysis state machine handles loading, ready, reset, and error states', () => {
  let state = createInitialRuntimeState(DEFAULT_HUD_SETTINGS);
  state = transitionScanState(state, 'analyzing');
  assert.equal(state.scanState, 'analyzing');
  assert.equal(state.errorMessage, null);

  state = transitionScanState(state, 'ready');
  assert.equal(state.scanState, 'ready');

  state = transitionScanState(state, 'idle', 'Screen capture denied');
  assert.equal(state.scanState, 'idle');
  assert.equal(state.errorMessage, 'Screen capture denied');
});

test('settings persistence saves, loads, and recovers from corrupted data', () => {
  const storage = createMemoryStorage();
  const custom = {
    ...DEFAULT_HUD_SETTINGS,
    hudPosition: 'top-right' as const,
    launchBehavior: 'expanded' as const,
    showTimers: false,
    selectedScenarioId: 'village-th12-home',
  };

  assert.equal(saveHudSettings(custom, storage), true);
  const loaded = loadHudSettings(storage);
  assert.deepEqual(loaded, custom);

  storage.setItem(SETTINGS_STORAGE_KEY, '{not-valid-json');
  assert.deepEqual(loadHudSettings(storage), DEFAULT_HUD_SETTINGS);

  storage.setItem(
    SETTINGS_STORAGE_KEY,
    JSON.stringify({ hudPosition: 'invalid-pos', selectedScenarioId: 'bad-id' }),
  );
  const sanitized = loadHudSettings(storage);
  assert.equal(sanitized.hudPosition, DEFAULT_HUD_SETTINGS.hudPosition);
  assert.equal(sanitized.selectedScenarioId, DEFAULT_HUD_SETTINGS.selectedScenarioId);
});

test('frontend diagnostics report all checks passing with storage and flag missing storage', () => {
  const storage = createMemoryStorage();
  const passRun = runFrontendDiagnostics(DEFAULT_HUD_SETTINGS, storage);
  assert.equal(passRun.length, 6);
  assert.ok(passRun.every((r) => r.passed));

  const noStorageRun = runFrontendDiagnostics(DEFAULT_HUD_SETTINGS, null);
  const persistenceCheck = noStorageRun.find((r) => r.id === 'diag-persistence');
  assert.ok(persistenceCheck && persistenceCheck.passed === false);
});

test('frontend source files contain zero backend HTTP, Gemini, or WebSocket calls', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src');
  const walk = (dir: string): string[] =>
    fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
      const full = path.join(dir, entry.name);
      return entry.isDirectory() ? walk(full) : [full];
    });
  const files = walk(srcRoot).filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'));
  assert.ok(files.length >= 6);
  for (const file of files) {
    const content = fs.readFileSync(file, 'utf8');
    assert.equal(/\bfetch\s*\(/.test(content), false, `Unexpected fetch() in ${file}`);
    assert.equal(/\bWebSocket\b/.test(content), false, `Unexpected WebSocket in ${file}`);
  }
});

test('Android overlay manifest and Kotlin bridge preserve required permissions and JS methods', () => {
  const nativeRoot = path.resolve(import.meta.dirname, '..', 'android-overlay-src');
  const manifest = fs.readFileSync(path.join(nativeRoot, 'AndroidManifest.xml'), 'utf8');
  assert.match(manifest, /android\.permission\.SYSTEM_ALERT_WINDOW/);
  assert.match(manifest, /android\.permission\.FOREGROUND_SERVICE_MEDIA_PROJECTION/);
  assert.match(manifest, /android\.permission\.POST_NOTIFICATIONS/);
  assert.match(manifest, /android:foregroundServiceType="mediaProjection"/);

  const serviceKt = fs.readFileSync(path.join(nativeRoot, 'OverlayService.kt'), 'utf8');
  assert.match(serviceKt, /fun captureScreen\(\)/);
  assert.match(serviceKt, /fun minimizeHud\(\)/);
  assert.match(serviceKt, /fun stopService\(\)/);
  assert.match(serviceKt, /coerceIn\(0,\s*maxX\)/);
  assert.match(serviceKt, /index\.html\?mode=hud/);

  const pluginKt = fs.readFileSync(path.join(nativeRoot, 'OverlayPlugin.kt'), 'utf8');
  assert.match(pluginKt, /fun getOverlayStatus/);
  assert.match(pluginKt, /fun getDeviceStatus/);
  assert.match(pluginKt, /fun resetPosition/);
});

test('ClashKing asset URL helper normalizes troops, spells, heroes, and siege machines', () => {
  assert.equal(cleanClashName('P.E.K.K.A'), 'pekka');
  assert.equal(
    getClashAssetUrl('Hog Rider', 'troop'),
    'https://assets.clashk.ing/troops/hog_rider/icon.webp',
  );
  assert.equal(
    getClashAssetUrl('Freeze Spell', 'spell'),
    'https://assets.clashk.ing/spells/freeze_spell.webp',
  );
  assert.equal(
    getClashAssetUrl('Archer Queen', 'hero'),
    'https://assets.clashk.ing/heroes/archer_queen/icon.webp',
  );
  assert.equal(
    getClashAssetUrl('Siege Barracks', 'siege'),
    'https://assets.clashk.ing/troops/siege_barracks/icon.webp',
  );
  assert.equal(
    getClashAssetUrl('38× hog_rider (lvl 13)', 'troop'),
    'https://assets.clashk.ing/troops/hog_rider/icon.webp',
  );
  const split = splitNoisyUnits('38x Hog Riders, 9x Wizard', 'troop');
  assert.equal(split.length, 2);
  assert.equal(split[0].count, 'x38');
  assert.equal(split[0].imageUrl, 'https://assets.clashk.ing/troops/hog_rider/icon.webp');
  assert.equal(split[1].count, 'x9');
  assert.equal(split[1].imageUrl, 'https://assets.clashk.ing/troops/wizard/icon.webp');
});
