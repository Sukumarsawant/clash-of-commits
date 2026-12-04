import { registerPlugin } from '@capacitor/core';
import type { HudPosition } from '../state/hudStore';

export interface OverlayStartOptions {
  hudPosition?: HudPosition;
  startExpanded?: boolean;
}

export interface OverlayConfigOptions extends OverlayStartOptions {
  assistantEnabled?: boolean;
}

export interface NativeOverlayStatus {
  running: boolean;
  overlayPermissionGranted: boolean | null;
  screenCaptureGranted: boolean | null;
  isAndroidNative: boolean;
}

export interface NativeDeviceStatus {
  androidVersion: string;
  sdkInt: number | null;
  widthPx: number;
  heightPx: number;
  orientation: 'landscape' | 'portrait';
  canDrawOverlays: boolean | null;
  isAndroidNative: boolean;
}

export interface OverlayPluginContract {
  hasOverlayPermission(): Promise<{ granted: boolean }>;
  requestOverlayPermission(): Promise<void>;
  startOverlay(options?: OverlayStartOptions): Promise<void>;
  stopOverlay(): Promise<void>;
  getOverlayStatus(): Promise<{
    running: boolean;
    overlayPermissionGranted: boolean;
    screenCaptureGranted: boolean;
  }>;
  getDeviceStatus(): Promise<{
    androidVersion: string;
    sdkInt: number;
    widthPx: number;
    heightPx: number;
    orientation: 'landscape' | 'portrait';
    canDrawOverlays: boolean;
  }>;
  updateConfig(options: OverlayConfigOptions): Promise<void>;
  resetPosition(): Promise<void>;
}

const OverlayPlugin = registerPlugin<OverlayPluginContract>('Overlay');

declare global {
  interface AndroidOverlayBridge {
    captureScreen?: () => void;
    minimizeHud?: () => void;
    stopService?: () => void;
  }

  interface Window {
    AndroidOverlay?: AndroidOverlayBridge;
    __onScreenCaptured?: (base64: string, width: number, height: number) => void;
  }
}

export function isHudQueryMode(): boolean {
  if (typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('mode') === 'hud';
}

export function hasNativeWebViewBridge(): boolean {
  return typeof window !== 'undefined' && Boolean(window.AndroidOverlay);
}

export async function checkOverlayPermission(): Promise<boolean | null> {
  try {
    const res = await OverlayPlugin.hasOverlayPermission();
    return Boolean(res?.granted);
  } catch {
    return null;
  }
}

export async function openOverlayPermissionSettings(): Promise<void> {
  try {
    await OverlayPlugin.requestOverlayPermission();
  } catch {
    // No-op outside Android APK
  }
}

export async function getOverlayStatus(): Promise<NativeOverlayStatus> {
  try {
    const res = await OverlayPlugin.getOverlayStatus();
    return {
      running: Boolean(res.running),
      overlayPermissionGranted: Boolean(res.overlayPermissionGranted),
      screenCaptureGranted: Boolean(res.screenCaptureGranted),
      isAndroidNative: true,
    };
  } catch {
    return {
      running: false,
      overlayPermissionGranted: null,
      screenCaptureGranted: null,
      isAndroidNative: false,
    };
  }
}

export async function getDeviceStatus(): Promise<NativeDeviceStatus> {
  const fallbackW = typeof window !== 'undefined' ? window.screen.width : 0;
  const fallbackH = typeof window !== 'undefined' ? window.screen.height : 0;
  const fallbackOrientation: 'landscape' | 'portrait' =
    typeof window !== 'undefined' && window.innerWidth >= window.innerHeight
      ? 'landscape'
      : 'portrait';

  try {
    const res = await OverlayPlugin.getDeviceStatus();
    return {
      androidVersion: res.androidVersion || 'Android',
      sdkInt: res.sdkInt ?? null,
      widthPx: res.widthPx || fallbackW,
      heightPx: res.heightPx || fallbackH,
      orientation: res.orientation === 'landscape' ? 'landscape' : 'portrait',
      canDrawOverlays: Boolean(res.canDrawOverlays),
      isAndroidNative: true,
    };
  } catch {
    return {
      androidVersion: 'Web Browser (Android N/A)',
      sdkInt: null,
      widthPx: fallbackW,
      heightPx: fallbackH,
      orientation: fallbackOrientation,
      canDrawOverlays: null,
      isAndroidNative: false,
    };
  }
}

export async function startNativeOverlay(
  options?: OverlayStartOptions,
): Promise<{ ok: boolean; reason?: string }> {
  try {
    await OverlayPlugin.startOverlay(options);
    return { ok: true };
  } catch (err) {
    const message =
      err instanceof Error ? err.message : 'Native Android plugin unavailable in browser';
    return { ok: false, reason: message };
  }
}

export async function stopNativeOverlay(): Promise<void> {
  try {
    if (window.AndroidOverlay?.stopService) {
      window.AndroidOverlay.stopService();
      return;
    }
    await OverlayPlugin.stopOverlay();
  } catch {
    // No-op outside Android APK
  }
}

export async function syncNativeOverlayConfig(
  options: OverlayConfigOptions,
): Promise<void> {
  try {
    await OverlayPlugin.updateConfig(options);
  } catch {
    // No-op outside Android APK
  }
}

export async function resetNativeOverlayPosition(): Promise<void> {
  try {
    await OverlayPlugin.resetPosition();
  } catch {
    // No-op outside Android APK
  }
}

export function minimizeNativeHud(): boolean {
  if (window.AndroidOverlay?.minimizeHud) {
    window.AndroidOverlay.minimizeHud();
    return true;
  }
  return false;
}

export interface CaptureFrameResult {
  source: 'android-mediaprojection' | 'local-mock';
  width: number;
  height: number;
  hasImage: boolean;
}

/**
 * Triggers Android MediaProjection capture if running inside OverlayService's WebView,
 * otherwise resolves immediately with a local simulated frame for frontend-only testing.
 */
export function requestOverlayCapture(timeoutMs = 1800): Promise<CaptureFrameResult> {
  if (!window.AndroidOverlay?.captureScreen) {
    return Promise.resolve({
      source: 'local-mock',
      width: 1280,
      height: 720,
      hasImage: false,
    });
  }

  return new Promise((resolve) => {
    let settled = false;
    const timer = window.setTimeout(() => {
      if (settled) return;
      settled = true;
      window.__onScreenCaptured = undefined;
      resolve({ source: 'local-mock', width: 1280, height: 720, hasImage: false });
    }, timeoutMs);

    window.__onScreenCaptured = (base64: string, width: number, height: number) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      window.__onScreenCaptured = undefined;
      resolve({
        source: 'android-mediaprojection',
        width: width || 1280,
        height: height || 720,
        hasImage: Boolean(base64 && base64.length > 0),
      });
    };

    window.AndroidOverlay?.captureScreen?.();
  });
}
