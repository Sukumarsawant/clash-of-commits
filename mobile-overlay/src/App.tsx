import { useState } from 'react';
import { isHudQueryMode } from './bridge/overlay';
import { ControlPanel } from './components/ControlPanel';
import { DemoPage } from './components/DemoPage';
import { OverlayPill } from './components/OverlayPill';
import { TacticalHud } from './components/TacticalHud';
import {
  loadHudSettings,
  saveHudSettings,
  type HudSettings,
} from './state/hudStore';

function isDemoQueryMode(): boolean {
  if (typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('mode') === 'demo';
}

export function App() {
  const hudMode = isHudQueryMode();
  const [demoView, setDemoView] = useState(() => isDemoQueryMode());
  const [settings, setSettings] = useState<HudSettings>(() => loadHudSettings());
  const [hudExpanded, setHudExpanded] = useState(
    () => settings.launchBehavior === 'expanded',
  );

  const handleUpdateSettings = (next: HudSettings) => {
    setSettings(next);
    saveHudSettings(next);
  };

  // Native Android OverlayService floating WebView (?mode=hud)
  if (hudMode) {
    return (
      <main className="relative flex h-full w-full items-start justify-center bg-transparent p-2 pb-16 sm:items-center sm:justify-end sm:pb-2">
        <div
          className={`flex w-full justify-center transition-all duration-200 sm:w-auto sm:justify-end ${
            hudExpanded
              ? 'translate-x-0 opacity-100'
              : 'pointer-events-none translate-x-6 opacity-0'
          }`}
        >
          <TacticalHud
            settings={settings}
            onUpdateSettings={handleUpdateSettings}
            onCloseLocal={() => setHudExpanded(false)}
          />
        </div>
        <OverlayPill
          active={hudExpanded}
          onClick={() => setHudExpanded((v) => !v)}
          className="!fixed bottom-3 left-3 z-50"
        />
      </main>
    );
  }

  if (demoView) {
    return (
      <DemoPage
        settings={settings}
        onUpdateSettings={handleUpdateSettings}
        onBackToControlPanel={() => setDemoView(false)}
      />
    );
  }

  // App drawer launch -> Separate full-screen Control Panel dashboard
  return (
    <ControlPanel
      settings={settings}
      onChangeSettings={handleUpdateSettings}
      onOpenDemo={() => setDemoView(true)}
    />
  );
}

export default App;
