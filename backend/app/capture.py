"""Read-only screenshot of the emulator (LDPlayer 9). We only READ the screen.

Two ways, tried in this order for source="auto":
  1. adb  : `adb exec-out screencap -p` -> exact emulator resolution. Needs LDPlayer
            Settings -> Other settings -> ADB debugging = "Open local connection".
  2. window: Win32 PrintWindow on LDPlayer's render window ("TheRender"). Works without
            ADB and even if other windows (our overlay) cover it.

No input is ever sent to the emulator or the game (no taps, no zoom gestures).
"""
from __future__ import annotations

import ctypes
import io
import os
import shutil
import subprocess
import sys
from pathlib import Path

from app import config

ADB_CANDIDATES = [
    r"D:\LDPlayer\LDPlayer9\adb.exe", r"C:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe", r"E:\LDPlayer\LDPlayer9\adb.exe",
    # BlueStacks 5 (enable Settings > Advanced > Android Debug Bridge; serial 127.0.0.1:5555)
    r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe", r"C:\Program Files\BlueStacks\HD-Adb.exe",
    r"D:\Program Files\BlueStacks_nxt\HD-Adb.exe",
]


class CaptureError(RuntimeError):
    pass


# ---------- adb ----------

def find_adb() -> str | None:
    if config.LDPLAYER_ADB and Path(config.LDPLAYER_ADB).is_file():
        return config.LDPLAYER_ADB
    for p in ADB_CANDIDATES:
        if Path(p).is_file():
            return p
    return shutil.which("adb")


def _run(args: list[str], timeout: float = 15) -> subprocess.CompletedProcess:
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)


def adb_devices(adb: str) -> list[str]:
    out = _run([adb, "devices"]).stdout.decode(errors="ignore").splitlines()
    return [ln.split()[0] for ln in out[1:] if ln.strip().endswith("device")]


def adb_screencap(serial: str | None = None, runner=_run) -> bytes:
    adb = find_adb()
    if not adb:
        raise CaptureError("adb.exe not found; set LDPLAYER_ADB in backend/.env")
    serial = serial or config.ADB_SERIAL
    devices = adb_devices(adb) if runner is _run else [serial]
    if serial not in devices:
        if ":" in serial:
            runner([adb, "connect", serial])
            devices = adb_devices(adb) if runner is _run else [serial]
        if serial not in devices:
            raise CaptureError(
                f"emulator {serial} not visible to adb (found {devices or 'none'}). BlueStacks: Settings > Advanced > "
                "Android Debug Bridge ON and ADB_SERIAL=127.0.0.1:5555. LDPlayer: "
                "Settings > Other settings > ADB debugging > Open local connection, then restart it.")
    res = runner([adb, "-s", serial, "exec-out", "screencap", "-p"], timeout=20)
    data = res.stdout
    if res.returncode != 0 or not data.startswith(b"\x89PNG"):
        raise CaptureError(f"adb screencap failed: {res.stderr.decode(errors='ignore')[:200]}")
    return data


# ---------- Win32 window grab ----------

def _find_render_window(title_hint: str) -> int | None:
    if sys.platform != "win32":
        return None
    import ctypes.wintypes as W

    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)
    found: list[int] = []

    def text(h: int) -> tuple[str, str]:
        t, c = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(h, t, 256)
        user32.GetClassNameW(h, c, 256)
        return t.value, c.value

    def on_child(h, _):
        t, c = text(h)
        if c == "RenderWindow" or t in ("TheRender", "HD-Player", "BlueStacks Android PluginAndroid"):
            found.append(h)
            return False
        return True

    def on_top(h, _):
        t, c = text(h)
        if user32.IsWindowVisible(h) and (c == "LDPlayerMainFrame" or t.startswith(title_hint) or t.startswith("BlueStacks")):
            user32.EnumChildWindows(h, proc(on_child), 0)
            if not found:
                found.append(h)  # no render child: grab the whole frame
            return False
        return True

    user32.EnumWindows(proc(on_top), 0)
    return found[0] if found else None


def _dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, not scaled ones
    except (AttributeError, OSError):
        pass


def _is_black(img) -> bool:
    from PIL import ImageStat
    return ImageStat.Stat(img.convert("L")).mean[0] < 4


def window_screencap(title_hint: str = "LDPlayer") -> bytes:
    """PrintWindow first; LDPlayer's GPU surface often prints black, so then we raise the
    LDPlayer window to the top for a moment, copy its client area from the screen, and put
    the window order back. Only window z-order changes; nothing is sent to the game."""
    if sys.platform != "win32":
        raise CaptureError("window capture is Windows-only; use adb")
    import time
    import ctypes.wintypes as W
    from PIL import Image, ImageGrab

    _dpi_aware()
    hwnd = _find_render_window(title_hint)
    if not hwnd:
        raise CaptureError("LDPlayer window not found. Is the emulator running?")
    user32 = ctypes.windll.user32
    frame = user32.GetAncestor(hwnd, 2)  # GA_ROOT
    if user32.IsIconic(frame):
        raise CaptureError("LDPlayer is minimised; restore the window and try again")
    r = W.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        raise CaptureError("LDPlayer render window has no size")

    img = _print_window(hwnd, w, h, Image)
    if img is None or _is_black(img):
        pt = W.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        HWND_TOPMOST, HWND_NOTOPMOST, FLAGS = -1, -2, 0x0001 | 0x0002 | 0x0010  # NOSIZE|NOMOVE|NOACTIVATE
        was_topmost = bool(user32.GetWindowLongW(frame, -20) & 0x00000008)  # WS_EX_TOPMOST
        user32.SetWindowPos(frame, HWND_TOPMOST, 0, 0, 0, 0, FLAGS)
        try:
            time.sleep(0.35)  # let the compositor draw it on top
            img = ImageGrab.grab(bbox=(pt.x, pt.y, pt.x + w, pt.y + h), all_screens=True)
        finally:
            if not was_topmost:
                user32.SetWindowPos(frame, HWND_NOTOPMOST, 0, 0, 0, 0, FLAGS)
        if _is_black(img):
            raise CaptureError("LDPlayer screen is black (is the game on screen?). Enabling ADB is more reliable.")
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def _print_window(hwnd: int, w: int, h: int, Image):
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hdc_win = user32.GetDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
    bmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
    gdi32.SelectObject(hdc_mem, bmp)
    try:
        ok = user32.PrintWindow(hwnd, hdc_mem, 2)  # PW_RENDERFULLCONTENT: works for GPU-rendered windows

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                        ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                        ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                        ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                        ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]

        bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(hdc_mem, bmp, 0, h, buf, ctypes.byref(bih), 0)
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hwnd, hdc_win)

    if not ok:
        return None
    return Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1).convert("RGB")


# ---------- entry point ----------

def capture(source: str | None = None) -> tuple[bytes, str]:
    """Returns (png_bytes, method_used)."""
    source = (source or config.CAPTURE_SOURCE or "auto").lower()
    errors = []
    if source in ("auto", "adb"):
        try:
            return adb_screencap(), "adb"
        except (CaptureError, OSError, subprocess.SubprocessError) as exc:
            errors.append(f"adb: {exc}")
            if source == "adb":
                raise CaptureError(errors[-1]) from exc
    if source in ("auto", "window"):
        try:
            return window_screencap(), "window"
        except (CaptureError, OSError) as exc:
            errors.append(f"window: {exc}")
    raise CaptureError(" | ".join(errors) or f"unknown capture source {source!r}")


def environment() -> dict:
    """What the capture layer can see right now (for /emulator/status and check_emulator.py)."""
    adb = find_adb()
    devices = []
    if adb:
        try:
            devices = adb_devices(adb)
        except (OSError, subprocess.SubprocessError):
            pass
    return {"adb_path": adb, "adb_devices": devices, "adb_serial": config.ADB_SERIAL,
            "window_found": bool(_find_render_window("LDPlayer")), "source": config.CAPTURE_SOURCE,
            "platform": sys.platform, "pid": os.getpid()}
