import { useState } from 'react';
import { isHudQueryMode } from './bridge/overlay';
import { ControlPanel } from './components/ControlPanel';
import { TacticalHud } from './components/TacticalHud';
import {
  loadHudSettings,
  saveHudSettings,
  type HudSettings,
} from './state/hudStore';

export function App() {
  const hudMode = isHudQueryMode();
  const [settings, setSettings] = useState<HudSettings>(() => loadHudSettings());
  const [hudExpanded, setHudExpanded] = useState(
    () => settings.launchBehavior === 'expanded' || hudMode,
  );

  const handleUpdateSettings = (next: HudSettings) => {
    setSettings(next);
    saveHudSettings(next);
  };

  // Native Android OverlayService floating WebView (?mode=hud)
  if (hudMode) {
    return (
      <main className="flex h-full w-full items-center justify-center bg-transparent p-1.5">
        {hudExpanded ? (
          <TacticalHud
            settings={settings}
            onUpdateSettings={handleUpdateSettings}
            onMinimizeLocal={() => setHudExpanded(false)}
            onCloseLocal={() => setHudExpanded(false)}
          />
        ) : (
          <button
            type="button"
            onClick={() => setHudExpanded(true)}
            className="flex h-12 w-12 items-center justify-center rounded-full border-2 border-amber-300 bg-amber-500 text-xs font-black text-slate-950 shadow-xl shadow-black/60 active:scale-95"
          >
            AI
          </button>
        )}
      </main>
    );
  }

  // App drawer launch -> Separate full-screen Control Panel dashboard
  return (
    <ControlPanel
      settings={settings}
      onChangeSettings={handleUpdateSettings}
    />
  );
}

export default App;
