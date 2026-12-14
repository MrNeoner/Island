import asyncio
import ctypes
from ctypes import wintypes
import json
import math
import os
import sys
import threading
import time
import winsound
from collections import deque
from datetime import datetime, timezone

import numpy as np
import psutil
from pycaw.pycaw import AudioUtilities

from PyQt6.QtCore import (
    QEasingCurve,
    QMimeData,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDrag,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu, QSystemTrayIcon, QWidget

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SMTCManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)
from winrt.windows.media import MediaPlaybackAutoRepeatMode
from winrt.windows.storage.streams import DataReader

from spotify_bridge import SpotifyBridge, CustomTrayPopup, IslandSettingsWindow


IS_FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
EXE_DIR = os.path.dirname(sys.executable) if IS_FROZEN else os.path.dirname(os.path.abspath(__file__))


def _resolve_data_dir() -> str:
    try:
        probe = os.path.join(EXE_DIR, ".li_wtest")
        with open(probe, "w") as f:
            f.write("1")
        os.remove(probe)
        return EXE_DIR
    except Exception:
        d = os.path.join(os.environ.get("APPDATA", EXE_DIR), "Island")
        os.makedirs(d, exist_ok=True)
        return d


APP_DIR = BUNDLE_DIR
DATA_DIR = _resolve_data_dir()
FONTS_DIR = os.path.join(BUNDLE_DIR, "fonts")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")

FONT_ORDER = ["Unbounded", "Onest", "Montserrat", "JetBrains Mono", "Inter"]
FONT_SCALE = {
    "Unbounded": 0.90,
    "Onest": 1.00,
    "Montserrat": 0.96,
    "JetBrains Mono": 0.92,
    "Inter": 1.00,
}
FONT_FILE_PREFIX = {
    "Unbounded": "Unbounded-",
    "Onest": "Onest-",
    "Montserrat": "Montserrat-",
    "JetBrains Mono": "JetBrainsMono-",
    "Inter": "Inter-",
}

def _trim_memory():
    try:
        h = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.EmptyWorkingSet(h)
    except Exception:
        pass


def crop_square_cover(img: QImage, size: int, is_spotify: bool = False) -> QPixmap:
    w, h = img.width(), img.height()
    if w < 4 or h < 4:
        return QPixmap.fromImage(img)

    if is_spotify and w >= 120 and h >= 120:
        cut_x = int(w * 0.115)
        cut_top = int(h * 0.01)
        cut_bot = int(h * 0.815)
        cw = w - cut_x * 2
        ch = cut_bot - cut_top
        if cw > 40 and ch > 40:
            img = img.copy(cut_x, cut_top, cw, ch)
            w, h = img.width(), img.height()

    def _is_dark_or_clear_row(y: int) -> bool:
        step = max(1, w // 12)
        for x in range(0, w, step):
            c = img.pixelColor(x, y)
            if c.alpha() > 20 and (c.red() > 18 or c.green() > 18 or c.blue() > 18):
                return False
        return True

    def _is_dark_or_clear_col(x: int) -> bool:
        step = max(1, h // 12)
        for y in range(0, h, step):
            c = img.pixelColor(x, y)
            if c.alpha() > 20 and (c.red() > 18 or c.green() > 18 or c.blue() > 18):
                return False
        return True

    max_ty = int(h * 0.22)
    max_tx = int(w * 0.22)
    top, bot, left, right = 0, h - 1, 0, w - 1
    while top < max_ty and _is_dark_or_clear_row(top):
        top += 1
    while bot > h - 1 - max_ty and _is_dark_or_clear_row(bot):
        bot -= 1
    while left < max_tx and _is_dark_or_clear_col(left):
        left += 1
    while right > w - 1 - max_tx and _is_dark_or_clear_col(right):
        right -= 1
    if right - left > 16 and bot - top > 16 and (top > 0 or bot < h - 1 or left > 0 or right < w - 1):
        img = img.copy(left, top, right - left + 1, bot - top + 1)
        w, h = img.width(), img.height()
    side = min(w, h)
    cx = (w - side) // 2
    cy = (h - side) // 2
    sq = img.copy(cx, cy, side, side)
    return QPixmap.fromImage(sq.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))


THEMES = {
    "sakura": {
        "name": "Сакура",
        "dark": False,
        "accent": "#D85A8A",
        "card_bg": "#FFFFFF",
        "border_hex": "#EED2DC",
        "muted_hex": "#8A6B76",
        "bg_top": (255, 248, 251),
        "bg_bot": (249, 232, 239),
        "text": (45, 27, 34),
        "muted": (138, 107, 118),
        "surface": (216, 90, 138, 18),
        "surface_hov": (216, 90, 138, 34),
        "surface_act": (216, 90, 138, 48),
        "border": (216, 90, 138, 42),
        "rim_top": (255, 255, 255, 235),
        "rim_bot": (216, 90, 138, 40),
        "bar_bg": (216, 90, 138, 32),
        "bar_fg": (216, 90, 138, 245),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#FFF9FB",
        "menu_fg": "#2D1B22",
    },
    "ceramic": {
        "name": "Керамика",
        "dark": False,
        "accent": "#2563EB",
        "card_bg": "#FFFFFF",
        "border_hex": "#E2E8F0",
        "muted_hex": "#64748B",
        "bg_top": (248, 250, 252),
        "bg_bot": (235, 240, 247),
        "text": (15, 23, 42),
        "muted": (100, 116, 139),
        "surface": (15, 23, 42, 13),
        "surface_hov": (15, 23, 42, 25),
        "surface_act": (37, 99, 235, 34),
        "border": (15, 23, 42, 26),
        "rim_top": (255, 255, 255, 245),
        "rim_bot": (15, 23, 42, 30),
        "bar_bg": (15, 23, 42, 24),
        "bar_fg": (37, 99, 235, 245),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#F8FAFC",
        "menu_fg": "#0F172A",
    },
    "cream": {
        "name": "Тёплый крем",
        "dark": False,
        "accent": "#C25E24",
        "card_bg": "#FFFDFA",
        "border_hex": "#E3D9C6",
        "muted_hex": "#82705D",
        "bg_top": (251, 248, 241),
        "bg_bot": (240, 232, 219),
        "text": (43, 33, 24),
        "muted": (130, 112, 93),
        "surface": (60, 42, 24, 15),
        "surface_hov": (60, 42, 24, 28),
        "surface_act": (194, 94, 36, 38),
        "border": (60, 42, 24, 30),
        "rim_top": (255, 253, 248, 235),
        "rim_bot": (60, 42, 24, 32),
        "bar_bg": (60, 42, 24, 28),
        "bar_fg": (194, 94, 36, 245),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#FBF8F1",
        "menu_fg": "#2B2118",
    },
    "matcha": {
        "name": "Матча",
        "dark": False,
        "accent": "#4A8455",
        "card_bg": "#FFFFFF",
        "border_hex": "#CFDFC8",
        "muted_hex": "#627865",
        "bg_top": (244, 248, 242),
        "bg_bot": (229, 239, 225),
        "text": (29, 43, 31),
        "muted": (98, 120, 101),
        "surface": (74, 132, 85, 16),
        "surface_hov": (74, 132, 85, 32),
        "surface_act": (74, 132, 85, 46),
        "border": (74, 132, 85, 38),
        "rim_top": (255, 255, 255, 235),
        "rim_bot": (74, 132, 85, 36),
        "bar_bg": (74, 132, 85, 28),
        "bar_fg": (74, 132, 85, 245),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#F4F8F2",
        "menu_fg": "#1D2B1F",
    },
    "espresso": {
        "name": "Эспрессо",
        "dark": True,
        "accent": "#E08B56",
        "card_bg": "#251F1B",
        "border_hex": "#362D27",
        "muted_hex": "#A39488",
        "bg_top": (26, 21, 18),
        "bg_bot": (15, 12, 10),
        "text": (245, 239, 234),
        "muted": (163, 148, 136),
        "surface": (255, 245, 235, 18),
        "surface_hov": (255, 245, 235, 34),
        "surface_act": (224, 139, 86, 54),
        "border": (255, 245, 235, 34),
        "rim_top": (255, 245, 235, 72),
        "rim_bot": (255, 245, 235, 20),
        "bar_bg": (255, 245, 235, 32),
        "bar_fg": (224, 139, 86, 245),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#14110F",
        "menu_fg": "#F5EFEA",
    },
    "oled": {
        "name": "OLED Чёрный",
        "dark": True,
        "accent": "#E2E8F0",
        "card_bg": "#15171E",
        "border_hex": "#262A36",
        "muted_hex": "#8D95A5",
        "bg_top": (14, 15, 20),
        "bg_bot": (6, 7, 10),
        "text": (248, 250, 255),
        "muted": (150, 158, 174),
        "surface": (255, 255, 255, 20),
        "surface_hov": (255, 255, 255, 38),
        "surface_act": (255, 255, 255, 52),
        "border": (255, 255, 255, 38),
        "rim_top": (255, 255, 255, 85),
        "rim_bot": (255, 255, 255, 22),
        "bar_bg": (255, 255, 255, 34),
        "bar_fg": (245, 248, 255, 245),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#0B0C10",
        "menu_fg": "#F5F7FF",
    },
}
THEME_ORDER = ["sakura", "ceramic", "cream", "matcha", "espresso", "oled"]

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
_LOADED_FAMILIES: dict[str, str] = {}

STRINGS = {
    "ru": {
        "tab_music": "Музыка",
        "tab_shelf": "Полка",
        "tab_clip": "Буфер",
        "tab_timer": "Таймер",
        "tab_cpu": "CPU",
        "tip_lang": "Язык",
        "tip_pin_on": "Открепить",
        "tip_pin_off": "Закрепить",
        "tip_theme": "Тема",
        "tip_font": "Шрифт",
        "tip_close": "Свернуть",
        "hdr_theme": "ТЕМА",
        "hdr_font": "ШРИФТ",
        "th_obsidian": "OLED Чёрный",
        "th_velvet": "В тон обложки",
        "th_ceramic": "Светлая керамика",
        "th_cream": "Тёплый крем",
        "th_cyber": "Графит / Неон",
        "shelf_drop": "Отпусти, чтобы положить на полку",
        "shelf_empty": "Перетащи сюда файлы, фото или текст",
        "shelf_sub": "Потом просто вытяни их в Telegram, браузер или папку",
        "clear": "Очистить",
        "clip_empty": "Буфер пуст — скопируй любой текст или ссылку",
        "clip_hint": "Клик по элементу — сразу вставит его (Ctrl+V)",
        "start": "Старт",
        "pause": "Пауза",
        "reset": "Сброс",
        "m_unit": "м",
        "minus_1m": "−1м",
        "plus_1m": "+1м",
        "timer_ph": "мм:сс или мин",
        "gb": "ГБ",
        "toast_title": "Островок скрыт",
        "toast_sub": "Держи курсор у верхнего края 1 сек, чтобы открыть",
        "toast_btn": "Не показывать",
    },
    "en": {
        "tab_music": "Music",
        "tab_shelf": "Shelf",
        "tab_clip": "Clip",
        "tab_timer": "Timer",
        "tab_cpu": "CPU",
        "tip_lang": "Language",
        "tip_pin_on": "Unpin",
        "tip_pin_off": "Pin",
        "tip_theme": "Theme",
        "tip_font": "Font",
        "tip_close": "Collapse",
        "hdr_theme": "THEME",
        "hdr_font": "FONT",
        "th_obsidian": "OLED Black",
        "th_velvet": "Album Tint",
        "th_ceramic": "Ceramic Light",
        "th_cream": "Warm Cream",
        "th_cyber": "Graphite Neon",
        "shelf_drop": "Drop to add to shelf",
        "shelf_empty": "Drop files, images, or text here",
        "shelf_sub": "Drag them out anytime into Telegram, browser, or a folder",
        "clear": "Clear",
        "clip_empty": "Clipboard is empty — copy any text or link",
        "clip_hint": "Click any item to paste immediately (Ctrl+V)",
        "start": "Start",
        "pause": "Pause",
        "reset": "Reset",
        "m_unit": "m",
        "minus_1m": "−1m",
        "plus_1m": "+1m",
        "timer_ph": "mm:ss or min",
        "gb": "GB",
        "toast_title": "Island hidden",
        "toast_sub": "Hold cursor at the top edge for 1s to reveal",
        "toast_btn": "Don't show",
    },
}


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"


def acquire_single_instance_mutex():
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\LiquidIslandSingleInstanceV1")
    if not handle:
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(handle)
        return None
    return handle


def discover_fonts() -> list[str]:
    if not os.path.isdir(FONTS_DIR):
        return ["Segoe UI"]
    files = os.listdir(FONTS_DIR)
    found = []
    for fam in FONT_ORDER:
        prefix = FONT_FILE_PREFIX.get(fam, fam + "-")
        if any(f.startswith(prefix) and f.lower().endswith(".ttf") for f in files):
            found.append(fam)
    return found or ["Segoe UI"]


def activate_font_family(fam: str) -> str:
    if fam in _LOADED_FAMILIES:
        return _LOADED_FAMILIES[fam]
    if not os.path.isdir(FONTS_DIR):
        return "Segoe UI"
    prefix = FONT_FILE_PREFIX.get(fam, fam + "-")
    resolved = fam
    for fname in sorted(os.listdir(FONTS_DIR)):
        if fname.startswith(prefix) and fname.lower().endswith(".ttf"):
            fid = QFontDatabase.addApplicationFont(os.path.join(FONTS_DIR, fname))
            if fid != -1:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    resolved = fams[0]
    _LOADED_FAMILIES[fam] = resolved
    return resolved


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg: dict):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def clean_app_name(app_id: str) -> str:
    if not app_id:
        return "Media"
    low = app_id.lower()
    mapping = [
        ("spotify", "Spotify"),
        ("yandexmusic", "Yandex Music"),
        ("yandex.music", "Yandex Music"),
        ("soundcloud", "SoundCloud"),
        ("vk", "VK Music"),
        ("aimp", "AIMP"),
        ("discord", "Discord"),
        ("chrome", "Chrome"),
        ("msedge", "Edge"),
        ("edge", "Edge"),
        ("firefox", "Firefox"),
        ("opera", "Opera"),
        ("yandex", "Yandex"),
        ("telegram", "Telegram"),
        ("vlc", "VLC"),
        ("foobar", "Foobar"),
        ("apple", "Apple Music"),
        ("brave", "Brave"),
    ]
    for needle, label in mapping:
        if needle in low:
            return label
    parts = [p for p in app_id.replace("\\", ".").replace("!", ".").split(".") if p]
    parts = [p for p in parts if p.lower() not in ("exe", "app", "com", "org", "net")]
    return parts[-1][:12] if parts else "Media"


def make_soft_blur(img: QImage, target_w: int, target_h: int) -> QPixmap:
    tiny = img.scaled(18, 18, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    mid = tiny.scaled(64, 64, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    final = mid.scaled(target_w, target_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return QPixmap.fromImage(final.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def is_other_app_fullscreen(own_hwnd: int) -> bool:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd or hwnd == own_hwnd:
            return False
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return False

        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        cls = cls_buf.value
        if cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow", "#32768"):
            return False

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False

        hmon = user32.MonitorFromWindow(hwnd, 2)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return False

        if not (mi.dwFlags & 1):
            return False

        m = mi.rcMonitor
        mw = m.right - m.left
        mh = m.bottom - m.top
        ww = rect.right - rect.left
        wh = rect.bottom - rect.top
        return ww >= mw - 2 and wh >= mh - 2 and rect.left <= m.left + 2 and rect.top <= m.top + 2
    except Exception:
        return False


def send_ctrl_v():
    try:
        user32 = ctypes.windll.user32
        VK_CONTROL = 0x11
        VK_V = 0x56
        KEYEVENTF_KEYUP = 0x0002
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 0, 0)
        user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass


class AudioSpectrumWorker:
    def __init__(self):
        self.bands = [0.0, 0.0, 0.0, 0.0]
        self.has_signal = False
        self._running = True
        self._active = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_active(self, active: bool):
        self._active = active

    def stop(self):
        self._running = False

    def _run(self):
        import soundcard as sc

        sr = 48000
        block = 1024
        window = np.hanning(block).astype(np.float32)
        freqs = np.fft.rfftfreq(block, 1.0 / sr)
        ranges = [(40, 160), (160, 550), (550, 2200), (2200, 10000)]
        masks = [(freqs >= lo) & (freqs < hi) for lo, hi in ranges]
        weights = [1.0, 1.1, 1.4, 2.6]
        smooth = [0.0, 0.0, 0.0, 0.0]
        running_peak = 0.02

        while self._running:
            if not self._active:
                self.has_signal = False
                for i in range(4):
                    smooth[i] *= 0.7
                    self.bands[i] = smooth[i]
                time.sleep(0.18)
                continue

            try:
                spk = sc.default_speaker()
                mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
                if not mic:
                    time.sleep(1.5)
                    continue

                with mic.recorder(samplerate=sr, channels=2, blocksize=block) as rec:
                    while self._running and self._active:
                        data = rec.record(numframes=block)
                        if data is None or len(data) == 0:
                            continue
                        mono = data.mean(axis=1) if data.ndim > 1 else data
                        if len(mono) != block:
                            continue

                        peak = float(np.max(np.abs(mono)))
                        self.has_signal = peak > 0.0008
                        if not self.has_signal:
                            for i in range(4):
                                smooth[i] *= 0.78
                                self.bands[i] = smooth[i]
                            continue

                        spec = np.abs(np.fft.rfft(mono * window)) / math.sqrt(block)
                        raw = [float(np.mean(spec[masks[i]])) * weights[i] for i in range(4)]
                        mx = max(raw)
                        running_peak = max(0.012, running_peak * 0.985, mx)
                        for i in range(4):
                            lvl = clamp((raw[i] / running_peak) ** 0.75, 0.0, 1.0)
                            if lvl > smooth[i]:
                                smooth[i] = lerp(smooth[i], lvl, 0.55)
                            else:
                                smooth[i] = lerp(smooth[i], lvl, 0.24)
                            self.bands[i] = smooth[i]
            except Exception:
                self.has_signal = False
                time.sleep(1.2)


class VolumeController:
    def __init__(self):
        self._vol = None
        self._init_endpoint()

    def _init_endpoint(self):
        try:
            dev = AudioUtilities.GetSpeakers()
            if hasattr(dev, "EndpointVolume"):
                self._vol = dev.EndpointVolume
        except Exception:
            self._vol = None

    def get_volume(self) -> int:
        if not self._vol:
            self._init_endpoint()
        if not self._vol:
            return 50
        try:
            return int(round(self._vol.GetMasterVolumeLevelScalar() * 100))
        except Exception:
            return 50

    def adjust(self, delta_percent: int) -> int:
        if not self._vol:
            self._init_endpoint()
        if not self._vol:
            return 50
        try:
            cur = self._vol.GetMasterVolumeLevelScalar()
            nxt = clamp(cur + delta_percent / 100.0, 0.0, 1.0)
            self._vol.SetMasterVolumeLevelScalar(nxt, None)
            if nxt > 0.0 and self._vol.GetMute():
                self._vol.SetMute(0, None)
            return int(round(nxt * 100))
        except Exception:
            self._init_endpoint()
            return self.get_volume()


class WinRTMediaWorker(QObject):
    state_updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._running = True
        self._paused = False
        self._loop = None
        self._cmd_queue = None
        self._last_thumb_key = ""
        self._cached_thumb = b""
        self._no_session_streak = 0
        self._thread = threading.Thread(target=self._run_thread, daemon=True)
        self._thread.start()

    def set_paused(self, paused: bool):
        self._paused = paused
        if not paused:
            self.send_command("wake")

    def send_command(self, cmd: str, arg=None):
        if self._loop and self._cmd_queue:
            self._loop.call_soon_threadsafe(self._cmd_queue.put_nowait, (cmd, arg))

    def stop(self):
        self._running = False
        if self._loop and self._cmd_queue:
            self._loop.call_soon_threadsafe(self._cmd_queue.put_nowait, ("quit", None))

    def _run_thread(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._cmd_queue = asyncio.Queue()
        try:
            self._loop.run_until_complete(self._main())
        except Exception:
            pass
        finally:
            self._loop.close()

    async def _read_thumbnail(self, thumb_ref) -> bytes:
        if not thumb_ref:
            return b""
        try:
            stream = await thumb_ref.open_read_async()
            size = stream.size
            if not size or size > 3_000_000:
                return b""
            reader = DataReader(stream.get_input_stream_at(0))
            await reader.load_async(size)
            buf = bytearray(size)
            reader.read_bytes(buf)
            reader.close()
            stream.close()
            return bytes(buf)
        except Exception:
            return b""

    def _pick_session(self, mgr):
        try:
            sessions = mgr.get_sessions()
            if sessions:
                for s in sessions:
                    try:
                        pb = s.get_playback_info()
                        if pb and pb.playback_status == PlaybackStatus.PLAYING:
                            return s
                    except Exception:
                        continue
        except Exception:
            pass
        return mgr.get_current_session()

    async def _poll_once(self, mgr):
        session = self._pick_session(mgr)
        if not session:
            self._no_session_streak += 1
            if self._no_session_streak >= 3:
                self._last_thumb_key = ""
                self._cached_thumb = b""
                return {"hasSession": False}
            return None
        self._no_session_streak = 0

        try:
            props = await session.try_get_media_properties_async()
            pb = session.get_playback_info()
            tl = session.get_timeline_properties()

            title = (props.title or "").strip() if props else ""
            artist = (props.artist or "").strip() if props else ""
            app_name = clean_app_name(session.source_app_user_model_id or "")

            status = "Paused"
            if pb:
                if pb.playback_status == PlaybackStatus.PLAYING:
                    status = "Playing"
                elif pb.playback_status == PlaybackStatus.PAUSED:
                    status = "Paused"
                else:
                    status = "Stopped"

            pos = 0.0
            dur = 0
            if tl:
                raw_pos = max(0.0, float(tl.position.total_seconds()))
                dur = max(0, int(tl.end_time.total_seconds()))
                pos = raw_pos
                if status == "Playing" and dur > 0:
                    try:
                        lu = tl.last_updated_time
                        if lu is not None:
                            now_utc = datetime.now(timezone.utc)
                            elapsed = (now_utc - lu).total_seconds()
                            if 0.0 <= elapsed < dur + 5.0:
                                pos = min(float(dur), raw_pos + elapsed)
                    except Exception:
                        pass

            thumb_key = f"{title}|{artist}|{app_name}"
            if thumb_key != self._last_thumb_key:
                self._last_thumb_key = thumb_key
                self._thumb_retries = 3
                self._cached_thumb = await self._read_thumbnail(props.thumbnail if props else None)
            elif getattr(self, "_thumb_retries", 0) > 0:
                self._thumb_retries -= 1
                fresh = await self._read_thumbnail(props.thumbnail if props else None)
                if fresh and fresh != self._cached_thumb:
                    self._cached_thumb = fresh
                    self._thumb_retries = 0

            shuffle_active = False
            repeat_mode = "off"
            if pb:
                try:
                    shuffle_active = bool(pb.is_shuffle_active)
                except Exception:
                    pass
                try:
                    rm = pb.auto_repeat_mode
                    if rm == MediaPlaybackAutoRepeatMode.LIST:
                        repeat_mode = "list"
                    elif rm == MediaPlaybackAutoRepeatMode.TRACK:
                        repeat_mode = "track"
                except Exception:
                    pass

            return {
                "hasSession": bool(title or artist),
                "title": title,
                "artist": artist,
                "status": status,
                "app": app_name,
                "position": pos,
                "duration": dur,
                "shuffle": shuffle_active,
                "repeat": repeat_mode,
                "thumbnailBytes": self._cached_thumb,
            }
        except Exception:
            return None

    async def _handle_cmd(self, mgr, cmd: str, arg):
        session = self._pick_session(mgr)
        if not session:
            return
        try:
            if cmd == "toggle":
                await session.try_toggle_play_pause_async()
            elif cmd == "next":
                await session.try_skip_next_async()
            elif cmd == "prev":
                await session.try_skip_previous_async()
            elif cmd == "shuffle":
                await session.try_change_shuffle_active_async(bool(arg))
            elif cmd == "repeat":
                m = MediaPlaybackAutoRepeatMode.NONE
                if arg == "list":
                    m = MediaPlaybackAutoRepeatMode.LIST
                elif arg == "track":
                    m = MediaPlaybackAutoRepeatMode.TRACK
                await session.try_change_auto_repeat_mode_async(m)
            elif cmd == "seek" and arg is not None:
                ticks = int(max(0.0, float(arg)) * 10_000_000)
                await session.try_change_playback_position_async(ticks)
        except Exception:
            pass

    async def _main(self):
        mgr = await SMTCManager.request_async()
        while self._running:
            if self._paused:
                try:
                    cmd, _ = await asyncio.wait_for(self._cmd_queue.get(), timeout=2.0)
                    if cmd == "quit":
                        break
                except asyncio.TimeoutError:
                    pass
                continue

            state = await self._poll_once(mgr)
            if state is not None:
                self.state_updated.emit(state)

            try:
                cmd, arg = await asyncio.wait_for(self._cmd_queue.get(), timeout=0.55)
                if cmd == "quit":
                    break
                if cmd != "wake":
                    await self._handle_cmd(mgr, cmd, arg)
                    await asyncio.sleep(0.12)
            except asyncio.TimeoutError:
                pass


class LiquidIsland(QWidget):
    WIN_W = 516
    WIN_H = 264
    TOP_MARGIN = 8

    COMPACT_W = 248.0
    COMPACT_H = 40.0
    COMPACT_R = 20.0

    EXPANDED_W = 470.0
    EXPANDED_H = 204.0
    EXPANDED_R = 30.0

    def __init__(self, available_fonts: list[str], initial_font: str, cfg: dict):
        super().__init__()
        self.available_fonts = available_fonts
        self.font_family = initial_font
        self.saved_theme = cfg.get("theme", "ceramic")
        self.theme_key = self.saved_theme if self.saved_theme in THEMES else "ceramic"
        self.pinned = bool(cfg.get("pinned", True))
        self.lang = cfg.get("lang", "ru")
        if self.lang not in STRINGS:
            self.lang = "ru"
        self.hide_hint_dismissed = bool(cfg.get("hide_hint_dismissed", False))
        self.unpinned_hidden = False
        self._unpin_anim_hiding = False
        self._reveal_t = 1.0
        self._edge_hold_start = None
        self._popup_ref = None
        self._hint_toast = None
        self.auto_hide_fs = False

        self.setWindowTitle("Island")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.resize(self.WIN_W, self.WIN_H)
        self._recenter()

        self.expanded = False
        self.expand_t = 0.0
        self.expand_vel = 0.0

        self.fullscreen_hidden = False
        self.hide_offset = 0.0

        self.hover_t = 0.0
        self.is_hovered = False
        self.mouse_pos = QPointF(self.WIN_W / 2, 24)
        self.pressed_btn = None
        self.hovered_btn = None

        self.mode = "music"
        self._tab_order = ("music", "shelf", "clip", "timer", "system")
        self._tab_t = 1.0
        self._tab_dir = 1
        self._tab_pill_x = -1.0
        self._tab_pill_w = 0.0

        self.shelf_items: list[dict] = []
        self.is_drag_over = False
        self._drag_start_pos = None
        self._drag_shelf_idx = -1
        self.shelf_card_rects: list[QRectF] = []
        self.shelf_del_rects: list[QRectF] = []
        self.btn_shelf_clear = QRectF()
        self.btn_shelf_drop = QRectF()
        self._drop_flash_until = 0.0

        self.clip_items: deque[str] = deque(maxlen=8)
        self.clip_item_rects: list[QRectF] = []
        self._ignore_next_clip = False
        self._prev_fg_hwnd = 0
        self._init_clipboard()

        self.vol_ctrl = VolumeController()
        self.vol_level = self.vol_ctrl.get_volume()
        self.vol_hud_until = 0.0
        self.vol_hud_alpha = 0.0

        self.is_scrubbing = False
        self.scrub_ratio = 0.0
        self.bar_hover = False
        self.bar_hit_rect = QRectF()

        self.timer_total = 25 * 60
        self.timer_remaining = 25 * 60.0
        self.timer_running = False
        self.timer_last_tick = time.monotonic()
        self.timer_finished_flash = 0.0

        self.cpu_pct = 0.0
        self.ram_pct = 0.0
        self.ram_used_gb = 0.0
        self.ram_total_gb = 0.0
        self.cpu_history = deque([0.0] * 32, maxlen=32)

        self.tab_rects = {}
        self.btn_pin_rect = QRectF()
        self.btn_lang_rect = QRectF()
        self.btn_theme_rect = QRectF()
        self.btn_font_rect = QRectF()
        self.btn_close_rect = QRectF()
        self.btn_prev_rect = QRectF()
        self.btn_play_rect = QRectF()
        self.btn_next_rect = QRectF()
        self.btn_shuffle_rect = QRectF()
        self.btn_repeat_rect = QRectF()
        self.btn_like_rect = QRectF()
        self.media_liked = False
        self._last_sp_sync_key = ""
        self.spotify = SpotifyBridge(load_config, save_config)
        self.spotify.state_synced.connect(self._on_spotify_synced)
        self.tray_popup = CustomTrayPopup(self)
        self.settings_win = None
        self.timer_preset_rects = {}
        self.btn_timer_toggle = QRectF()
        self.btn_timer_reset = QRectF()

        self.media = {
            "hasSession": False,
            "title": "",
            "artist": "",
            "status": "Paused",
            "app": "",
            "position": 0,
            "duration": 0,
            "thumbnailBytes": b"",
        }
        self._last_thumb_bytes = b""
        self.cover_pixmap = None
        self.cover_compact_pm = None
        self.cover_expanded_pm = None
        self.cover_blur_pixmap = None
        self.accent_color = QColor(230, 238, 255)
        self._last_poll_time = time.monotonic()
        self._t0 = time.monotonic()
        self._frame_buffer = QImage(self.WIN_W, self.WIN_H, QImage.Format.Format_ARGB32_Premultiplied)

        self.worker = WinRTMediaWorker()
        self.worker.state_updated.connect(self._on_media_state)

        self.audio_worker = AudioSpectrumWorker()

        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass
        self._last_frame_time = time.monotonic()
        self._cur_interval_ms = 8
        self.anim_timer = QTimer(self)
        self.anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.anim_timer.timeout.connect(self._tick)
        self.anim_timer.start(8)

        psutil.cpu_percent(interval=None)
        self.sys_timer = QTimer(self)
        self.sys_timer.timeout.connect(self._periodic_1hz)
        self.sys_timer.start(850)

        self.edge_timer = QTimer(self)
        self.edge_timer.timeout.connect(self._check_top_edge_hold)

        self._setup_tray()

        if not self.pinned:
            QTimer.singleShot(50, lambda: self._hide_unpinned(instant=True))

    def _init_clipboard(self):
        cb = QApplication.clipboard()
        cb.dataChanged.connect(self._on_clipboard_changed)
        txt = (cb.text() or "").strip()
        if txt:
            self.clip_items.appendleft(txt)

    def _on_clipboard_changed(self):
        if self._ignore_next_clip:
            self._ignore_next_clip = False
            return
        txt = (QApplication.clipboard().text() or "").strip()
        if not txt:
            return
        if txt in self.clip_items:
            self.clip_items.remove(txt)
        self.clip_items.appendleft(txt)
        if self.expanded and self.mode == "clip":
            self.update()

    def _wake_fast(self):
        if self._cur_interval_ms != 8:
            self._cur_interval_ms = 8
            self._last_frame_time = time.monotonic()
            self.anim_timer.setInterval(8)

    def _font(self, pt: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
        scale = FONT_SCALE.get(self.font_family, 1.0)
        f = QFont(self.font_family)
        f.setPointSizeF(max(6.0, pt * scale))
        f.setWeight(weight)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        return f

    def _th(self) -> dict:
        return THEMES[self.theme_key]

    def _c(self, key: str, alpha_override: int = None) -> QColor:
        v = self._th()[key]
        if len(v) == 3:
            return QColor(v[0], v[1], v[2], 255 if alpha_override is None else alpha_override)
        return QColor(v[0], v[1], v[2], v[3] if alpha_override is None else alpha_override)

    def toggle_pinned(self):
        self.pinned = not self.pinned
        cfg = load_config()
        cfg["pinned"] = self.pinned
        save_config(cfg)
        self._rebuild_tray_menu()
        if not self.pinned:
            self._hide_unpinned()
        else:
            self.edge_timer.stop()
            self._edge_hold_start = None
            if not self.isVisible():
                self._reveal_from_edge(expand=False)
            self.update()

    def _hide_unpinned(self, instant: bool = False):
        self.expanded = False
        self.is_hovered = False
        if not instant and not self.hide_hint_dismissed:
            self._show_hide_hint()
        if instant or not self.isVisible():
            self._finish_hide_unpinned()
            return
        self._unpin_anim_hiding = True
        self._wake_fast()

    def _tr(self, key: str) -> str:
        return STRINGS[self.lang][key]

    def toggle_lang(self):
        self.lang = "en" if self.lang == "ru" else "ru"
        cfg = load_config()
        cfg["lang"] = self.lang
        save_config(cfg)
        self._tab_pill_x = -1.0
        self._rebuild_tray_menu()
        self._wake_fast()
        self.update()

    def _show_hide_hint(self):
        if self._hint_toast is not None:
            try:
                self._hint_toast.close()
            except Exception:
                pass
        accent = self.accent_color if self.accent_color.isValid() else QColor("#D65A8A")
        toast = HideHintToast(
            self._th(),
            self.font_family,
            accent,
            self._dismiss_hide_hint_forever,
            self._tr("toast_title"),
            self._tr("toast_sub"),
            self._tr("toast_btn"),
        )
        self._hint_toast = toast
        toast.show_top_center()

    def _dismiss_hide_hint_forever(self):
        self.hide_hint_dismissed = True
        cfg = load_config()
        cfg["hide_hint_dismissed"] = True
        save_config(cfg)

    def _finish_hide_unpinned(self):
        self._unpin_anim_hiding = False
        self.unpinned_hidden = True
        self.expanded = False
        self.expand_t = 0.0
        self.expand_vel = 0.0
        self._reveal_t = 0.0
        self.hide_offset = -68.0
        self.is_hovered = False
        self.setWindowOpacity(0.0)
        self.hide()
        self.anim_timer.stop()
        self.sys_timer.stop()
        self.audio_worker.set_active(False)
        self.worker.set_paused(True)
        self._edge_hold_start = None
        self.edge_timer.start(100)
        QTimer.singleShot(250, _trim_memory)

    def _reveal_from_edge(self, expand: bool = True):
        self.edge_timer.stop()
        self._edge_hold_start = None
        self._unpin_anim_hiding = False
        self.unpinned_hidden = False
        self.expand_t = 0.0
        self.expand_vel = 0.0
        self.expanded = False
        self._reveal_t = 0.0
        self.hide_offset = -68.0
        self.setWindowOpacity(0.0)
        self.worker.set_paused(False)
        self.audio_worker.set_active(self.media.get("status") == "Playing")
        self.sys_timer.start(850)
        self._last_frame_time = time.monotonic()
        self.anim_timer.start(16)
        self.show()
        self.raise_()
        if expand:
            def _smooth_expand():
                if not self._unpin_anim_hiding and not self.unpinned_hidden and self.isVisible():
                    self.expanded = True
                    self.activateWindow()
                    self._wake_fast()
            QTimer.singleShot(115, _smooth_expand)
        self._wake_fast()

    def _check_top_edge_hold(self):
        if not self.unpinned_hidden:
            self.edge_timer.stop()
            return
        pt = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return
        screen = QApplication.primaryScreen()
        top_y = screen.geometry().y() if screen else 0
        if pt.y <= top_y + 2:
            now = time.monotonic()
            if self._edge_hold_start is None:
                self._edge_hold_start = now
            elif now - self._edge_hold_start >= 1.0:
                self._reveal_from_edge(expand=True)
        else:
            self._edge_hold_start = None

    def set_theme(self, key: str):
        if key in THEMES:
            self.theme_key = key
            cfg = load_config()
            cfg["theme"] = key
            save_config(cfg)
            self._rebuild_tray_menu()
            self._wake_fast()
            self.update()

    def set_font_family(self, fam: str):
        if fam in self.available_fonts:
            self.font_family = activate_font_family(fam)
            cfg = load_config()
            cfg["font"] = fam
            save_config(cfg)
            self._rebuild_tray_menu()
            self._wake_fast()
            self.update()

    def toggle_auto_hide_fs(self):
        self.auto_hide_fs = not self.auto_hide_fs
        if not self.auto_hide_fs:
            self.fullscreen_hidden = False
            self._wake_fast()
        cfg = load_config()
        cfg["auto_hide_fullscreen"] = self.auto_hide_fs
        save_config(cfg)
        self._rebuild_tray_menu()

    def _recenter(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.geometry()
            x = geo.x() + (geo.width() - self.WIN_W) // 2
            y = geo.y() + self.TOP_MARGIN
            self.move(x, y)

    def _setup_tray(self):
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(22, 24, 30, 235))
        p.setPen(QPen(QColor(255, 255, 255, 190), 3))
        p.drawRoundedRect(6, 18, 52, 28, 14, 14)
        p.end()

        self.tray = QSystemTrayIcon(QIcon(pm), self)
        self.tray.setToolTip("Island")
        self.tray.activated.connect(self._on_tray_activated)
        self._rebuild_tray_menu()
        self.tray.show()

    def _rebuild_tray_menu(self):
        return

    def open_settings(self):
        if self.settings_win is None:
            self.settings_win = IslandSettingsWindow(self, THEMES, THEME_ORDER, self.spotify)
        self.settings_win.animate_open()

    def _on_spotify_synced(self, data: dict):
        if "liked" in data:
            self.media_liked = bool(data["liked"])
        if data.get("shuffle") is not None:
            self.media["shuffle"] = bool(data["shuffle"])
        if data.get("repeat") in ("off", "list", "track"):
            self.media["repeat"] = data["repeat"]
        self.update()

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Context:
            self.tray_popup.open_at_cursor()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            if not self.isVisible():
                self._toggle_visibility()
            else:
                self.toggle_expanded()

    def _toggle_visibility(self):
        if self.isVisible():
            self.expanded = False
            self.expand_t = 0.0
            self.hide()
            self.anim_timer.stop()
            self.sys_timer.stop()
            self.audio_worker.set_active(False)
            self.worker.set_paused(True)
        else:
            self.worker.set_paused(False)
            self.audio_worker.set_active(self.media.get("status") == "Playing")
            self.sys_timer.start(850)
            self._last_frame_time = time.monotonic()
            self.anim_timer.start(16)
            self.show()
            self.raise_()
        self._rebuild_tray_menu()

    def quit_app(self):
        self.audio_worker.stop()
        self.worker.stop()
        self.tray.hide()
        QApplication.quit()

    def toggle_expanded(self):
        self.expanded = not self.expanded
        self._wake_fast()
        if self.expanded:
            self.activateWindow()
            self.raise_()

    def _periodic_1hz(self):
        if self.expanded and self.mode == "system":
            self._sample_system()
        self._poll_drop_inbox()

    def _poll_drop_inbox(self):
        inbox = os.path.join(os.path.expanduser("~"), ".drop_app", "island_inbox.json")
        if not os.path.exists(inbox):
            return
        try:
            with open(inbox, "r", encoding="utf-8") as f:
                items = json.load(f)
            os.remove(inbox)
            if not isinstance(items, list) or not items:
                return
            changed = False
            for entry in items:
                kind = entry.get("kind", "file")
                val = str(entry.get("value", "")).strip()
                if not val:
                    continue
                if kind == "file" and os.path.isfile(val):
                    if any(it["kind"] == "file" and it["value"] == val for it in self.shelf_items):
                        continue
                    name = os.path.basename(val)
                    thumb = None
                    if os.path.splitext(val)[1].lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
                        pm = QPixmap(val)
                        if not pm.isNull():
                            thumb = pm.scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                    self.shelf_items.insert(0, {"kind": "file", "label": name, "value": val, "thumb": thumb})
                    changed = True
                elif kind == "text":
                    if any(it["kind"] == "text" and it["value"] == val for it in self.shelf_items):
                        continue
                    self.shelf_items.insert(0, {"kind": "text", "label": val[:28], "value": val, "thumb": None})
                    changed = True
            if changed:
                self.shelf_items = self.shelf_items[:6]
                self.mode = "shelf"
                if not self.expanded:
                    self.expanded = True
                    self._wake_fast()
                self.update()
        except Exception:
            pass

    def _send_shelf_to_drop(self):
        if not self.shelf_items:
            return
        try:
            out_dir = os.path.join(os.path.expanduser("~"), ".drop_app")
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, "from_island.json")
            payload = [{"kind": it["kind"], "value": it["value"]} for it in self.shelf_items]
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            self._drop_flash_until = time.monotonic() + 1.5
            self.update()
        except Exception:
            pass

    def _sample_system(self):
        try:
            self.cpu_pct = psutil.cpu_percent(interval=None)
            vm = psutil.virtual_memory()
            self.ram_pct = vm.percent
            self.ram_used_gb = vm.used / (1024 ** 3)
            self.ram_total_gb = vm.total / (1024 ** 3)
            self.cpu_history.append(self.cpu_pct)
            self.update()
        except Exception:
            pass

    def _on_media_state(self, data: dict):
        prev = self.media
        now_m = time.monotonic()
        same_track = (
            prev.get("hasSession")
            and data.get("hasSession")
            and prev.get("title") == data.get("title")
            and prev.get("artist") == data.get("artist")
        )
        playing = data.get("status") == "Playing"
        dur = int(data.get("duration") or 0)
        incoming_pos = float(data.get("position") or 0.0)

        if same_track and playing and prev.get("status") == "Playing" and dur > 0 and not self.is_scrubbing:
            est_pos = min(float(dur), float(prev.get("position") or 0.0) + (now_m - self._last_poll_time))
            if abs(incoming_pos - est_pos) < 2.8:
                data = dict(data)
                data["position"] = est_pos

        self.media = data
        self._last_poll_time = now_m

        sp_key = f"{data.get('title','')}|{data.get('artist','')}"
        if self.spotify.is_connected() and data.get("hasSession") and sp_key != self._last_sp_sync_key:
            self._last_sp_sync_key = sp_key
            self.spotify.sync_async()

        self.audio_worker.set_active(playing and self.isVisible())
        self.update()

        raw = data.get("thumbnailBytes") or b""
        if raw != self._last_thumb_bytes:
            self._last_thumb_bytes = raw
            if raw:
                img = QImage.fromData(raw)
                if not img.isNull():
                    img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                    is_sp = (data.get("app") or "").lower() == "spotify"
                    self.cover_pixmap = QPixmap.fromImage(img)
                    self.cover_compact_pm = crop_square_cover(img, 48, is_spotify=is_sp)
                    self.cover_expanded_pm = crop_square_cover(img, 112, is_spotify=is_sp)
                    self.cover_blur_pixmap = make_soft_blur(img, int(self.EXPANDED_W), int(self.EXPANDED_H))
                    self._extract_accent(img)
                    return
            self.cover_pixmap = None
            self.cover_compact_pm = None
            self.cover_expanded_pm = None
            self.cover_blur_pixmap = None
            self.accent_color = QColor(230, 238, 255)

    def _extract_accent(self, img: QImage):
        small = img.scaled(16, 16, Qt.AspectRatioMode.IgnoreAspectRatio)
        best_c = QColor(230, 238, 255)
        best_score = -1.0
        for y in range(16):
            for x in range(16):
                c = small.pixelColor(x, y)
                sat = c.hsvSaturationF()
                val = c.valueF()
                score = sat * 1.5 + (1.0 - abs(val - 0.65)) * 0.5
                if score > best_score and val > 0.3:
                    best_score = score
                    best_c = c
        h, s, v, _ = best_c.getHsvF()
        self.accent_color = QColor.fromHsvF(max(0.0, h), clamp(s, 0.35, 0.85), clamp(v, 0.78, 0.98))

    def _pill_rect(self) -> QRectF:
        t = self.expand_t
        hover_boost = self.hover_t * (1.0 - clamp(t, 0.0, 1.0))
        w = lerp(self.COMPACT_W, self.EXPANDED_W, t) + hover_boost * 8.0
        h = lerp(self.COMPACT_H, self.EXPANDED_H, t) + hover_boost * 1.5
        x = (self.WIN_W - w) * 0.5
        y = 10.0 + self.hide_offset
        return QRectF(x, y, w, h)

    def _tick(self):
        now_m = time.monotonic()
        dt = clamp(now_m - self._last_frame_time, 0.004, 0.033)
        self._last_frame_time = now_m

        target = 1.0 if self.expanded else 0.0
        stiffness = 320.0 if self.expanded else 380.0
        damping = 26.0 if self.expanded else 30.0
        force = (target - self.expand_t) * stiffness
        self.expand_vel = (self.expand_vel + force * dt) * max(0.0, 1.0 - damping * dt)
        self.expand_t += self.expand_vel * dt
        spring_active = True
        if abs(target - self.expand_t) < 0.0012 and abs(self.expand_vel) < 0.0018:
            self.expand_t = target
            self.expand_vel = 0.0
            spring_active = False

        reveal_target = 0.0 if (self._unpin_anim_hiding or self.fullscreen_hidden) else 1.0
        r_rate = 12.0 if reveal_target > self._reveal_t else 15.0
        self._reveal_t += (reveal_target - self._reveal_t) * (1.0 - math.exp(-r_rate * dt))
        if abs(reveal_target - self._reveal_t) < 0.006:
            self._reveal_t = reveal_target
        reveal_anim = self._reveal_t != reveal_target
        eased = 1.0 - (1.0 - clamp(self._reveal_t, 0.0, 1.0)) ** 3
        self.hide_offset = -68.0 * (1.0 - eased)
        self.setWindowOpacity(clamp(self._reveal_t, 0.0, 1.0))
        if self._unpin_anim_hiding and self._reveal_t <= 0.01:
            self._finish_hide_unpinned()
            return
        hide_anim = reveal_anim

        hover_target = 1.0 if self.is_hovered else 0.0
        self.hover_t += (hover_target - self.hover_t) * (1.0 - math.exp(-16.0 * dt))
        if abs(hover_target - self.hover_t) < 0.004:
            self.hover_t = hover_target
        hover_anim = self.hover_t != hover_target

        vol_target = 1.0 if now_m < self.vol_hud_until else 0.0
        self.vol_hud_alpha += (vol_target - self.vol_hud_alpha) * (1.0 - math.exp(-18.0 * dt))
        if abs(vol_target - self.vol_hud_alpha) < 0.005:
            self.vol_hud_alpha = vol_target
        vol_anim = (self.vol_hud_alpha != vol_target) or (now_m < self.vol_hud_until)

        if self.timer_running:
            elapsed = now_m - self.timer_last_tick
            self.timer_last_tick = now_m
            self.timer_remaining = max(0.0, self.timer_remaining - elapsed)
            if self.timer_remaining <= 0.0:
                self.timer_running = False
                self.timer_finished_flash = now_m + 3.0
                try:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    pass
        else:
            self.timer_last_tick = now_m

        tab_anim = False
        if self._tab_t < 1.0:
            self._tab_t = min(1.0, self._tab_t + dt * 5.6)
            tab_anim = True
        act_tr = self.tab_rects.get(self.mode)
        if act_tr is not None:
            if self._tab_pill_x < 0:
                self._tab_pill_x = act_tr.left()
                self._tab_pill_w = act_tr.width()
            else:
                dx = act_tr.left() - self._tab_pill_x
                dw = act_tr.width() - self._tab_pill_w
                if abs(dx) > 0.35 or abs(dw) > 0.35:
                    self._tab_pill_x += dx * 0.28
                    self._tab_pill_w += dw * 0.28
                    tab_anim = True
                else:
                    self._tab_pill_x = act_tr.left()
                    self._tab_pill_w = act_tr.width()

        playing = self.media.get("status") == "Playing"
        needs_anim = spring_active or hide_anim or hover_anim or vol_anim or tab_anim or self.is_scrubbing or self.is_drag_over
        if needs_anim:
            desired_ms = 16
        elif playing and (not self.expanded or self.mode == "music"):
            desired_ms = 50
        elif self.timer_running:
            desired_ms = 250
        else:
            desired_ms = 1000

        if desired_ms != self._cur_interval_ms:
            self._cur_interval_ms = desired_ms
            self.anim_timer.setInterval(desired_ms)

        if needs_anim or (playing and (not self.expanded or self.mode == "music")) or self.timer_running or (not self.media.get("hasSession") and not self.expanded):
            self.update()

    def dragEnterEvent(self, event):
        md = event.mimeData()
        if md.hasUrls() or md.hasText():
            event.acceptProposedAction()
            self.is_drag_over = True
            self.fullscreen_hidden = False
            self.mode = "shelf"
            self.expanded = True
            self._wake_fast()

    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.is_drag_over = False
        self._wake_fast()

    def dropEvent(self, event):
        self.is_drag_over = False
        md = event.mimeData()
        added = False

        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    if not os.path.exists(path):
                        continue
                    if any(it["kind"] == "file" and it["value"] == path for it in self.shelf_items):
                        continue
                    name = os.path.basename(path) or path
                    ext = os.path.splitext(name)[1].lower()
                    thumb = None
                    if ext in IMAGE_EXTS:
                        img = QImage(path)
                        if not img.isNull():
                            thumb = QPixmap.fromImage(
                                img.scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                            )
                    self.shelf_items.insert(0, {"kind": "file", "label": name, "value": path, "thumb": thumb})
                    added = True
        elif md.hasText():
            txt = (md.text() or "").strip()
            if txt and not any(it["kind"] == "text" and it["value"] == txt for it in self.shelf_items):
                self.shelf_items.insert(0, {"kind": "text", "label": txt[:28], "value": txt, "thumb": None})
                added = True

        self.shelf_items = self.shelf_items[:6]
        if added:
            event.acceptProposedAction()
        self._wake_fast()

    def _start_shelf_drag(self, idx: int):
        if idx < 0 or idx >= len(self.shelf_items):
            return
        item = self.shelf_items[idx]
        drag = QDrag(self)
        mime = QMimeData()
        if item["kind"] == "file":
            mime.setUrls([QUrl.fromLocalFile(item["value"])])
            mime.setText(item["value"])
        else:
            mime.setText(item["value"])
        drag.setMimeData(mime)

        pm = QPixmap(150, 34)
        pm.fill(Qt.GlobalColor.transparent)
        dp = QPainter(pm)
        dp.setRenderHint(QPainter.RenderHint.Antialiasing)
        dp.setBrush(QColor(20, 22, 28, 225))
        dp.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
        dp.drawRoundedRect(1, 1, 148, 32, 12, 12)
        dp.setFont(self._font(7.5, QFont.Weight.Medium))
        dp.setPen(QColor(255, 255, 255, 240))
        elided = QFontMetrics(dp.font()).elidedText(item["label"], Qt.TextElideMode.ElideRight, 132)
        dp.drawText(QRectF(9, 0, 132, 34), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        dp.end()
        drag.setPixmap(pm)
        drag.setHotSpot(pm.rect().center())
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)

    def _paste_clipboard_item(self, text: str):
        self._ignore_next_clip = True
        QApplication.clipboard().setText(text)
        if text in self.clip_items:
            self.clip_items.remove(text)
        self.clip_items.appendleft(text)

        self.expanded = False
        self._wake_fast()

        prev_hwnd = self._prev_fg_hwnd
        def _do_paste():
            if prev_hwnd:
                try:
                    ctypes.windll.user32.SetForegroundWindow(prev_hwnd)
                except Exception:
                    pass
            QTimer.singleShot(80, send_ctrl_v)

        QTimer.singleShot(70, _do_paste)

    def _open_theme_menu(self, global_pos):
        items = []
        for tk in THEME_ORDER:
            th_i = THEMES[tk]
            items.append({
                "key": tk,
                "label": self._tr(f"th_{tk}"),
                "selected": tk == self.theme_key,
                "swatch": QColor(*th_i["bg_top"]),
                "swatch_ring": QColor(*th_i["text"][:3]),
                "font_family": self.font_family,
            })
        self._show_modern_popup(self._tr("hdr_theme"), items, global_pos, self.set_theme)

    def _open_font_menu(self, global_pos):
        items = []
        for fam in self.available_fonts:
            resolved = activate_font_family(fam)
            items.append({
                "key": fam,
                "label": fam,
                "selected": fam == self.font_family,
                "swatch": None,
                "font_family": resolved,
            })
        self._show_modern_popup(self._tr("hdr_font"), items, global_pos, self.set_font_family)

    def _show_modern_popup(self, header: str, items: list[dict], global_pos, callback):
        th = self._th()
        accent = self.accent_color if self.accent_color.isValid() else QColor("#D65A8A")
        pop = IslandPopup(header, items, th, self.font_family, accent, callback, self)
        self._popup_ref = pop
        pop.popup_at(global_pos)

    def _menu_stylesheet(self) -> str:
        th = self._th()
        return f"""
            QMenu {{
                background-color: {th['menu_bg']};
                color: {th['menu_fg']};
                border: 1px solid rgba(128, 128, 128, 60);
                border-radius: 12px;
                padding: 6px;
                font-family: '{self.font_family}', 'Segoe UI';
                font-size: 11px;
            }}
            QMenu::item {{
                padding: 7px 16px;
                border-radius: 7px;
            }}
            QMenu::item:selected {{
                background-color: rgba(128, 128, 128, 45);
            }}
            QMenu::separator {{
                height: 1px;
                background: rgba(128, 128, 128, 35);
                margin: 4px 8px;
            }}
        """

    def wheelEvent(self, event):
        pos = event.position()
        if not self._pill_rect().contains(pos):
            return
        delta = 4 if event.angleDelta().y() > 0 else -4
        self.vol_level = self.vol_ctrl.adjust(delta)
        self.vol_hud_until = time.monotonic() + 1.5
        self._wake_fast()
        event.accept()

    def mouseMoveEvent(self, event):
        pos = event.position()
        self.mouse_pos = pos
        pill = self._pill_rect()
        was_hovered = self.is_hovered
        self.is_hovered = pill.contains(pos)
        if self.is_hovered != was_hovered:
            self._wake_fast()

        if self._drag_shelf_idx >= 0 and self._drag_start_pos is not None:
            dist = (pos - self._drag_start_pos).manhattanLength()
            if dist > 7:
                idx = self._drag_shelf_idx
                self._drag_shelf_idx = -1
                self._drag_start_pos = None
                self._start_shelf_drag(idx)
                return

        if self.is_scrubbing and self.bar_hit_rect.width() > 0:
            self.scrub_ratio = clamp((pos.x() - self.bar_hit_rect.left()) / self.bar_hit_rect.width(), 0.0, 1.0)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.update()
            return

        prev_hov = self.hovered_btn
        prev_bar = self.bar_hover
        self.hovered_btn = None
        self.bar_hover = False

        if self.expanded and self.expand_t > 0.7:
            if self.btn_pin_rect.contains(pos):
                self.hovered_btn = "pin"
            elif self.btn_close_rect.contains(pos):
                self.hovered_btn = "close"
            else:
                for key, r in self.tab_rects.items():
                    if r.contains(pos):
                        self.hovered_btn = f"tab:{key}"
                        break

            if not self.hovered_btn:
                if self.mode == "music":
                    if self.bar_hit_rect.contains(pos) and int(self.media.get("duration") or 0) > 0:
                        self.bar_hover = True
                    elif self.btn_like_rect.contains(pos):
                        self.hovered_btn = "like"
                    elif self.btn_shuffle_rect.contains(pos):
                        self.hovered_btn = "shuffle"
                    elif self.btn_prev_rect.contains(pos):
                        self.hovered_btn = "prev"
                    elif self.btn_play_rect.contains(pos):
                        self.hovered_btn = "play"
                    elif self.btn_next_rect.contains(pos):
                        self.hovered_btn = "next"
                    elif self.btn_repeat_rect.contains(pos):
                        self.hovered_btn = "repeat"
                elif self.mode == "shelf":
                    if self.btn_shelf_clear.contains(pos) and self.shelf_items:
                        self.hovered_btn = "shelf_clear"
                    elif self.btn_shelf_drop.contains(pos) and self.shelf_items:
                        self.hovered_btn = "shelf_drop"
                    else:
                        for i, dr in enumerate(self.shelf_del_rects):
                            if dr.contains(pos):
                                self.hovered_btn = f"shelf_del:{i}"
                                break
                        if not self.hovered_btn:
                            for i, cr in enumerate(self.shelf_card_rects):
                                if cr.contains(pos):
                                    self.hovered_btn = f"shelf:{i}"
                                    break
                elif self.mode == "clip":
                    for i, cr in enumerate(self.clip_item_rects):
                        if cr.contains(pos):
                            self.hovered_btn = f"clip:{i}"
                            break
                elif self.mode == "timer":
                    for mins, r in self.timer_preset_rects.items():
                        if r.contains(pos):
                            self.hovered_btn = f"preset:{mins}"
                            break
                    if self.btn_timer_toggle.contains(pos):
                        self.hovered_btn = "timer_toggle"
                    elif self.btn_timer_reset.contains(pos):
                        self.hovered_btn = "timer_reset"

        self.setCursor(Qt.CursorShape.PointingHandCursor if self.is_hovered else Qt.CursorShape.ArrowCursor)
        if self.hovered_btn != prev_hov or self.bar_hover != prev_bar:
            self.update()

    def leaveEvent(self, event):
        self.is_hovered = False
        self.hovered_btn = None
        self.bar_hover = False
        self._wake_fast()
        self.update()

    def mousePressEvent(self, event):
        pos = event.position()
        pill = self._pill_rect()

        if event.button() == Qt.MouseButton.RightButton and pill.contains(pos):
            self.tray_popup.open_at_cursor()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        if not pill.contains(pos):
            if self.expanded:
                self.expanded = False
                self._wake_fast()
            return

        if not self.expanded:
            fg = ctypes.windll.user32.GetForegroundWindow()
            if fg and fg != int(self.winId()):
                self._prev_fg_hwnd = fg
            self.expanded = True
            self._wake_fast()
            self.activateWindow()
            return

        if self.btn_close_rect.contains(pos):
            if not self.pinned:
                self._hide_unpinned()
            else:
                self.expanded = False
                self._wake_fast()
            return
        if self.btn_pin_rect.contains(pos):
            self.toggle_pinned()
            return

        for key, r in self.tab_rects.items():
            if r.contains(pos):
                if key != self.mode:
                    old_i = self._tab_order.index(self.mode) if self.mode in self._tab_order else 0
                    new_i = self._tab_order.index(key) if key in self._tab_order else 0
                    self._tab_dir = 1 if new_i >= old_i else -1
                    self._tab_t = 0.0
                    self.mode = key
                    if key == "system":
                        self._sample_system()
                    self._wake_fast()
                self.update()
                return

        if self.mode == "music":
            dur = int(self.media.get("duration") or 0)
            if self.bar_hit_rect.contains(pos) and dur > 0:
                self.is_scrubbing = True
                self.scrub_ratio = clamp((pos.x() - self.bar_hit_rect.left()) / self.bar_hit_rect.width(), 0.0, 1.0)
                return
            if self.btn_like_rect.contains(pos):
                if self.spotify.is_connected():
                    self.media_liked = not self.media_liked
                    self.spotify.toggle_like_async()
                    self.update()
                else:
                    self.open_settings()
                return
            if self.btn_shuffle_rect.contains(pos):
                nxt = not bool(self.media.get("shuffle"))
                self.media["shuffle"] = nxt
                self.worker.send_command("shuffle", nxt)
                if self.spotify.is_connected():
                    self.spotify.set_shuffle_async(nxt)
                self.update()
                return
            if self.btn_repeat_rect.contains(pos):
                cur_r = self.media.get("repeat", "off")
                nxt_r = "list" if cur_r == "off" else ("track" if cur_r == "list" else "off")
                self.media["repeat"] = nxt_r
                self.worker.send_command("repeat", nxt_r)
                if self.spotify.is_connected():
                    self.spotify.set_repeat_async(nxt_r)
                self.update()
                return
            if self.btn_prev_rect.contains(pos):
                self.pressed_btn = "prev"
                self.worker.send_command("prev")
            elif self.btn_play_rect.contains(pos):
                self.pressed_btn = "play"
                cur = self.media.get("status")
                self.media["status"] = "Paused" if cur == "Playing" else "Playing"
                self.worker.send_command("toggle")
            elif self.btn_next_rect.contains(pos):
                self.pressed_btn = "next"
                self.worker.send_command("next")
        elif self.mode == "shelf":
            if self.btn_shelf_clear.contains(pos) and self.shelf_items:
                self.shelf_items.clear()
                return
            if self.btn_shelf_drop.contains(pos) and self.shelf_items:
                self._send_shelf_to_drop()
                return
            for i, dr in enumerate(self.shelf_del_rects):
                if dr.contains(pos) and i < len(self.shelf_items):
                    self.shelf_items.pop(i)
                    return
            for i, cr in enumerate(self.shelf_card_rects):
                if cr.contains(pos) and i < len(self.shelf_items):
                    self._drag_shelf_idx = i
                    self._drag_start_pos = pos
                    return
        elif self.mode == "clip":
            for i, cr in enumerate(self.clip_item_rects):
                if cr.contains(pos) and i < len(self.clip_items):
                    self._paste_clipboard_item(self.clip_items[i])
                    return
        elif self.mode == "timer":
            if getattr(self, "btn_timer_minus", QRectF()).contains(pos):
                new_sec = max(15, int(self.timer_remaining) - 60)
                self.timer_remaining = float(new_sec)
                self.timer_total = max(self.timer_total, new_sec) if self.timer_running else new_sec
                self.update()
                return
            if getattr(self, "btn_timer_plus", QRectF()).contains(pos):
                new_sec = min(35999, int(self.timer_remaining) + 60)
                self.timer_remaining = float(new_sec)
                self.timer_total = max(self.timer_total, new_sec) if self.timer_running else new_sec
                self.update()
                return
            if getattr(self, "timer_display_rect", QRectF()).contains(pos):
                self._open_custom_timer_input()
                return
            for mins, r in self.timer_preset_rects.items():
                if r.contains(pos):
                    self.timer_total = mins * 60
                    self.timer_remaining = float(mins * 60)
                    self.timer_running = False
                    return
            if self.btn_timer_toggle.contains(pos):
                if self.timer_remaining <= 0:
                    self.timer_remaining = float(self.timer_total)
                self.timer_running = not self.timer_running
                self.timer_last_tick = time.monotonic()
            elif self.btn_timer_reset.contains(pos):
                self.timer_running = False
                self.timer_remaining = float(self.timer_total)

    def mouseReleaseEvent(self, event):
        if self.is_scrubbing:
            self.is_scrubbing = False
            dur = int(self.media.get("duration") or 0)
            if dur > 0:
                target_sec = self.scrub_ratio * dur
                self.media["position"] = int(target_sec)
                self._last_poll_time = time.monotonic()
                self.worker.send_command("seek", target_sec)
        self._drag_shelf_idx = -1
        self._drag_start_pos = None
        self.pressed_btn = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.expanded:
            if not self.pinned:
                self._hide_unpinned()
            else:
                self.expanded = False
                self._wake_fast()

    def changeEvent(self, event):
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow():
            if self.expanded and not QApplication.activePopupWidget() and not self.is_drag_over:
                if not self.pinned:
                    self._hide_unpinned()
                else:
                    self.expanded = False
                    self._wake_fast()
        super().changeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        now = time.monotonic() - self._t0
        t_vis = clamp(self.expand_t, 0.0, 1.0)

        rect = self._pill_rect()
        radius = lerp(self.COMPACT_R, self.EXPANDED_R, t_vis)

        pill_path = QPainterPath()
        pill_path.addRoundedRect(rect, radius, radius)

        th = self._th()
        p.save()
        p.setClipPath(pill_path)

        base_grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
        base_grad.setColorAt(0.0, self._c("bg_top", 255))
        base_grad.setColorAt(1.0, self._c("bg_bot", 255))
        p.fillPath(pill_path, base_grad)

        top_edge = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.top() + 5.0)
        top_edge.setColorAt(0.0, QColor(255, 255, 255, 32))
        top_edge.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 5.0), top_edge)

        compact_alpha = clamp(1.0 - t_vis * 2.2, 0.0, 1.0)
        expanded_alpha = clamp((t_vis - 0.35) / 0.65, 0.0, 1.0)

        if compact_alpha > 0.01:
            p.save()
            p.setOpacity(compact_alpha)
            if self.vol_hud_alpha > 0.05:
                p.save()
                p.setOpacity(compact_alpha * (1.0 - self.vol_hud_alpha))
                self._paint_compact(p, rect, now)
                p.restore()
                p.save()
                p.setOpacity(compact_alpha * self.vol_hud_alpha)
                self._paint_compact_volume(p, rect)
                p.restore()
            else:
                self._paint_compact(p, rect, now)
            p.restore()

        if expanded_alpha > 0.01:
            p.save()
            p.setOpacity(expanded_alpha)
            self._paint_expanded(p, rect, now)
            if self.vol_hud_alpha > 0.02:
                self._paint_expanded_volume_pill(p, rect)
            p.restore()

        p.restore()

        p.setPen(QPen(QColor(0, 0, 0, 105), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(-0.3, -0.3, 0.3, 0.3), radius + 0.3, radius + 0.3)

        rim_grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
        rim_grad.setColorAt(0.0, self._c("rim_top"))
        rim_grad.setColorAt(1.0, self._c("rim_bot"))
        p.setPen(QPen(QBrush(rim_grad), 1.4 if self.is_drag_over else 1.15))
        p.drawRoundedRect(rect.adjusted(0.6, 0.6, -0.6, -0.6), radius - 0.6, radius - 0.6)

        p.end()

    def _draw_cover(self, p: QPainter, rect: QRectF, radius: float):
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.save()
        p.setClipPath(path)
        pm = self.cover_compact_pm if rect.width() <= 32 else self.cover_expanded_pm
        has_pm = bool(pm and not pm.isNull())
        if has_pm:
            sz = min(pm.width(), pm.height())
            sx = (pm.width() - sz) * 0.5
            sy = (pm.height() - sz) * 0.5
            p.drawPixmap(rect, pm, QRectF(sx, sy, sz, sz))
        else:
            th = THEMES[self.theme_key]
            acc = QColor(th["accent"])
            if th["dark"]:
                g = QLinearGradient(rect.topLeft(), rect.bottomRight())
                g.setColorAt(0.0, QColor(th["card_bg"]))
                g.setColorAt(1.0, QColor(*th["bg_bot"]))
                p.fillRect(rect, g)
                rg = QRadialGradient(
                    QPointF(rect.left() + rect.width() * 0.25, rect.top() + rect.height() * 0.2),
                    rect.width() * 0.85,
                )
                rg.setColorAt(0.0, QColor(acc.red(), acc.green(), acc.blue(), 46))
                rg.setColorAt(1.0, QColor(acc.red(), acc.green(), acc.blue(), 0))
                p.fillRect(rect, rg)
            else:
                p.fillRect(rect, QColor(th["card_bg"]))
                g = QLinearGradient(rect.topLeft(), rect.bottomRight())
                g.setColorAt(0.0, QColor(acc.red(), acc.green(), acc.blue(), 42))
                g.setColorAt(1.0, QColor(acc.red(), acc.green(), acc.blue(), 16))
                p.fillRect(rect, g)
                rg = QRadialGradient(
                    QPointF(rect.left() + rect.width() * 0.22, rect.top() + rect.height() * 0.18),
                    rect.width() * 0.78,
                )
                rg.setColorAt(0.0, QColor(255, 255, 255, 115))
                rg.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.fillRect(rect, rg)

            cx = rect.center().x()
            cy = rect.center().y()
            sc = rect.width() * 0.56 / 24.0
            ox = cx - 11.75 * sc
            oy = cy - 12.35 * sc

            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)

            ng = QLinearGradient(
                QPointF(ox + 6.0 * sc, oy + 4.0 * sc),
                QPointF(ox + 19.0 * sc, oy + 20.5 * sc),
            )
            ng.setColorAt(0.0, QColor(acc.red(), acc.green(), acc.blue(), 240))
            ng.setColorAt(1.0, QColor(acc.red(), acc.green(), acc.blue(), 175))
            p.setBrush(ng)

            stem = QPainterPath()
            stem.moveTo(ox + 7.7 * sc, oy + 17.8 * sc)
            stem.lineTo(ox + 7.7 * sc, oy + 7.5 * sc)
            stem.quadTo(ox + 7.7 * sc, oy + 6.35 * sc, ox + 8.85 * sc, oy + 6.15 * sc)
            stem.lineTo(ox + 18.6 * sc, oy + 4.52 * sc)
            stem.quadTo(ox + 19.7 * sc, oy + 4.34 * sc, ox + 19.7 * sc, oy + 5.45 * sc)
            stem.lineTo(ox + 19.7 * sc, oy + 15.8 * sc)
            stem.lineTo(ox + 17.7 * sc, oy + 15.8 * sc)
            stem.lineTo(ox + 17.7 * sc, oy + 8.05 * sc)
            stem.lineTo(ox + 9.7 * sc, oy + 9.38 * sc)
            stem.lineTo(ox + 9.7 * sc, oy + 17.8 * sc)
            stem.closeSubpath()
            p.drawPath(stem)

            for hx, hy in ((6.75, 18.0), (16.75, 16.0)):
                p.save()
                p.translate(ox + hx * sc, oy + hy * sc)
                p.rotate(-18.0)
                p.drawEllipse(QPointF(0.0, 0.0), 3.05 * sc, 2.3 * sc)
                p.restore()

            p.restore()
        p.restore()

        border_col = QColor(255, 255, 255, 65) if has_pm else self._c("border")
        p.setPen(QPen(border_col, 0.9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, radius, radius)

    def _draw_equalizer(self, p: QPainter, x: float, cy: float, playing: bool, now: float):
        bar_w = 2.5
        gap = 2.5
        max_h = 14.0
        bands = self.audio_worker.bands
        live = self.audio_worker.has_signal

        for i in range(4):
            if playing and live:
                h = 3.2 + bands[i] * (max_h - 3.2)
            elif playing:
                phase = now * (5.5 + i * 1.1) + i * 1.3
                h = 3.2 + (0.5 + 0.5 * math.sin(phase)) * 5.0
            else:
                h = 3.0
            bx = x + i * (bar_w + gap)
            by = cy - h * 0.5
            c = QColor(self.accent_color) if (i % 2 == 0 and self.theme_key == "oled") else self._c("bar_fg")
            c.setAlpha(240 if playing else 95)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(bx, by, bar_w, h), 1.25, 1.25)

    def _draw_speaker_icon(self, p: QPainter, x: float, cy: float, vol: int):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("text", 235))
        body = QPainterPath()
        body.moveTo(x, cy - 2.5)
        body.lineTo(x + 3.2, cy - 2.5)
        body.lineTo(x + 6.8, cy - 5.5)
        body.lineTo(x + 6.8, cy + 5.5)
        body.lineTo(x + 3.2, cy + 2.5)
        body.lineTo(x, cy + 2.5)
        body.closeSubpath()
        p.drawPath(body)

        if vol > 0:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(self._c("text", 210), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(x + 6.0, cy - 3.5, 4.5, 7.0), -45 * 16, 90 * 16)
            if vol > 45:
                p.drawArc(QRectF(x + 7.5, cy - 5.5, 6.5, 11.0), -45 * 16, 90 * 16)
        else:
            p.setPen(QPen(QColor(235, 75, 75, 235), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x + 8.5, cy - 3.0), QPointF(x + 13.0, cy + 3.0))
            p.drawLine(QPointF(x + 13.0, cy - 3.0), QPointF(x + 8.5, cy + 3.0))

    def _paint_compact_volume(self, p: QPainter, rect: QRectF):
        cy = rect.center().y()
        self._draw_speaker_icon(p, rect.left() + 14, cy, self.vol_level)

        bar_x = rect.left() + 34
        bar_w = rect.width() - 82
        bar_rect = QRectF(bar_x, cy - 2.5, bar_w, 5.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(bar_rect, 2.5, 2.5)

        if self.vol_level > 0:
            fw = max(5.0, bar_w * (self.vol_level / 100.0))
            p.setBrush(self._c("bar_fg"))
            p.drawRoundedRect(QRectF(bar_x, cy - 2.5, fw, 5.0), 2.5, 2.5)

        p.setFont(self._font(8.0, QFont.Weight.Medium))
        p.setPen(self._c("text", 235))
        p.drawText(QRectF(rect.right() - 44, rect.top(), 34, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{self.vol_level}%")

    def _paint_expanded_volume_pill(self, p: QPainter, rect: QRectF):
        p.save()
        p.setOpacity(self.vol_hud_alpha)
        pw, ph = 186.0, 28.0
        pr = QRectF(rect.center().x() - pw * 0.5, rect.bottom() - ph - 12.0, pw, ph)
        p.setBrush(self._c("bg_top", 245))
        p.setPen(QPen(self._c("border"), 1.0))
        p.drawRoundedRect(pr, 14.0, 14.0)

        cy = pr.center().y()
        self._draw_speaker_icon(p, pr.left() + 11, cy, self.vol_level)

        bar_x = pr.left() + 30
        bar_w = pw - 74
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(QRectF(bar_x, cy - 2.2, bar_w, 4.4), 2.2, 2.2)
        if self.vol_level > 0:
            p.setBrush(self._c("bar_fg"))
            p.drawRoundedRect(QRectF(bar_x, cy - 2.2, max(4.4, bar_w * self.vol_level / 100.0), 4.4), 2.2, 2.2)

        p.setFont(self._font(7.5, QFont.Weight.Medium))
        p.setPen(self._c("text", 235))
        p.drawText(QRectF(pr.right() - 40, pr.top(), 30, ph), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{self.vol_level}%")
        p.restore()

    def _paint_compact(self, p: QPainter, rect: QRectF, now: float):
        has_media = bool(self.media.get("hasSession"))
        playing = self.media.get("status") == "Playing"

        cov_size = 24.0
        cov_rect = QRectF(rect.left() + 8, rect.center().y() - cov_size * 0.5, cov_size, cov_size)
        self._draw_cover(p, cov_rect, 8.0)

        right_edge = rect.right() - 32.0
        if self.timer_running:
            t_str = fmt_time(int(math.ceil(self.timer_remaining)))
            f_t = self._font(7.5, QFont.Weight.DemiBold)
            p.setFont(f_t)
            tw = QFontMetrics(f_t).horizontalAdvance(t_str) + 12
            tr = QRectF(rect.right() - tw - 8, rect.center().y() - 9.5, tw, 19)
            p.setPen(QPen(self._c("border"), 0.8))
            p.setBrush(self._c("surface"))
            p.drawRoundedRect(tr, 9.5, 9.5)
            p.setPen(self._c("text", 240))
            p.drawText(tr, Qt.AlignmentFlag.AlignCenter, t_str)
            right_edge = tr.left() - 6
        else:
            self._draw_equalizer(p, right_edge, rect.center().y(), playing, now)

        text_rect = QRectF(cov_rect.right() + 9, rect.top(), max(20.0, right_edge - cov_rect.right() - 14), rect.height())
        font = self._font(8.5, QFont.Weight.Medium)
        p.setFont(font)
        fm = QFontMetrics(font)

        if has_media and self.media.get("title"):
            label = self.media["title"]
            p.setPen(self._c("text", 245))
        else:
            label = datetime.now().strftime("%H:%M")
            p.setPen(self._c("muted", 220))

        elided = fm.elidedText(label, Qt.TextElideMode.ElideRight, int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

    def _paint_expanded(self, p: QPainter, rect: QRectF, now: float):
        pad = 15.0
        header_y = rect.top() + 12.0

        shelf_lbl = f"{self._tr('tab_shelf')} ({len(self.shelf_items)})" if self.shelf_items else self._tr("tab_shelf")
        tabs = [
            ("music", self._tr("tab_music")),
            ("shelf", shelf_lbl),
            ("clip", self._tr("tab_clip")),
            ("timer", self._tr("tab_timer")),
            ("system", self._tr("tab_cpu")),
        ]
        tx = rect.left() + pad
        tab_font = self._font(6.9, QFont.Weight.Medium)
        p.setFont(tab_font)
        fm_tab = QFontMetrics(tab_font)
        self.tab_rects = {}

        tab_items = []
        for key, label in tabs:
            tw = fm_tab.horizontalAdvance(label) + 12
            tr = QRectF(tx, header_y, tw, 22)
            self.tab_rects[key] = tr
            tab_items.append((key, label, tr))
            tx += tw + 3

        act_tr = self.tab_rects.get(self.mode)
        if act_tr is not None:
            px = act_tr.left() if self._tab_pill_x < 0 else self._tab_pill_x
            pw = act_tr.width() if self._tab_pill_w <= 0 else self._tab_pill_w
            p.setBrush(self._c("surface_act"))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(QRectF(px, header_y, pw, 22), 11.0, 11.0)

        for key, label, tr in tab_items:
            active = self.mode == key
            hov = self.hovered_btn == f"tab:{key}"
            if not active and hov:
                p.setBrush(self._c("surface_hov"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(tr, 11.0, 11.0)
            p.setPen(self._c("text") if active else self._c("muted"))
            p.drawText(tr, Qt.AlignmentFlag.AlignCenter, label)

        btn_s = 22.0
        self.btn_close_rect = QRectF(rect.right() - pad - btn_s, header_y, btn_s, btn_s)
        self.btn_pin_rect = QRectF(self.btn_close_rect.left() - 6 - btn_s, header_y, btn_s, btn_s)
        self.btn_lang_rect = QRectF()
        self.btn_theme_rect = QRectF()
        self.btn_font_rect = QRectF()

        hov_pin = self.hovered_btn == "pin"
        p.setPen(QPen(self._c("border"), 0.9))
        p.setBrush(self._c("surface_hov") if hov_pin else (self._c("surface_act") if self.pinned else self._c("surface")))
        p.drawEllipse(self.btn_pin_rect)
        pcx, pcy = self.btn_pin_rect.center().x(), self.btn_pin_rect.center().y()
        pin_col = self._c("text", 230 if self.pinned else 135)
        p.setPen(QPen(pin_col, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(pin_col if self.pinned else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(pcx - 3.2, pcy - 4.4, 6.4, 4.2), 1.4, 1.4)
        p.drawLine(QPointF(pcx - 4.0, pcy + 0.2), QPointF(pcx + 4.0, pcy + 0.2))
        p.drawLine(QPointF(pcx, pcy + 0.4), QPointF(pcx, pcy + 4.8))

        hov_c = self.hovered_btn == "close"
        p.setPen(QPen(self._c("border"), 0.9))
        p.setBrush(self._c("surface_hov") if hov_c else self._c("surface"))
        p.drawEllipse(self.btn_close_rect)
        cx, cy = self.btn_close_rect.center().x(), self.btn_close_rect.center().y()
        p.setPen(QPen(self._c("text", 220), 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - 3.3, cy + 1.4), QPointF(cx, cy - 1.9))
        p.drawLine(QPointF(cx, cy - 1.9), QPointF(cx + 3.3, cy + 1.4))

        body_rect = QRectF(rect.left() + pad, header_y + 30.0, rect.width() - pad * 2, rect.bottom() - (header_y + 30.0) - 12.0)

        p.save()
        if self._tab_t < 1.0:
            eased = 1.0 - (1.0 - self._tab_t) ** 3
            p.setOpacity(p.opacity() * clamp(eased, 0.0, 1.0))
            p.translate((1.0 - eased) * 14.0 * self._tab_dir, 0.0)

        if self.mode == "music":
            self._paint_mode_music(p, body_rect, now)
        elif self.mode == "shelf":
            self._paint_mode_shelf(p, body_rect)
        elif self.mode == "clip":
            self._paint_mode_clip(p, body_rect)
        elif self.mode == "timer":
            self._paint_mode_timer(p, body_rect)
        elif self.mode == "system":
            self._paint_mode_system(p, body_rect)
        p.restore()

        tip_map = {
            "lang": (self._tr("tip_lang"), self.btn_lang_rect),
            "pin": (self._tr("tip_pin_on") if self.pinned else self._tr("tip_pin_off"), self.btn_pin_rect),
            "theme": (self._tr("tip_theme"), self.btn_theme_rect),
            "font": (self._tr("tip_font"), self.btn_font_rect),
            "close": (self._tr("tip_close"), self.btn_close_rect),
        }
        if self.hovered_btn in tip_map:
            tip_text, btn_r = tip_map[self.hovered_btn]
            tf = self._font(6.4, QFont.Weight.Medium)
            p.setFont(tf)
            fm_t = QFontMetrics(tf)
            tw = fm_t.horizontalAdvance(tip_text) + 14.0
            th_h = 19.0
            tx_tip = clamp(btn_r.center().x() - tw * 0.5, rect.left() + 8.0, rect.right() - tw - 8.0)
            ty_tip = btn_r.bottom() + 4.0
            tip_r = QRectF(tx_tip, ty_tip, tw, th_h)
            th_d = self._th()
            p.setPen(QPen(self._c("border"), 0.9))
            p.setBrush(QColor(th_d["menu_bg"]))
            p.drawRoundedRect(tip_r, 8.0, 8.0)
            p.setPen(QColor(th_d["menu_fg"]))
            p.drawText(tip_r, Qt.AlignmentFlag.AlignCenter, tip_text)

    def _paint_mode_music(self, p: QPainter, area: QRectF, now: float):
        has_media = bool(self.media.get("hasSession"))
        playing = self.media.get("status") == "Playing"

        cov_size = 62.0
        cov_rect = QRectF(area.left(), area.top() + 2, cov_size, cov_size)
        self._draw_cover(p, cov_rect, 15.0)

        text_x = cov_rect.right() + 14.0
        self.btn_like_rect = QRectF(area.right() - 30.0, area.top() + 3.0, 30.0, 30.0)
        text_w = self.btn_like_rect.left() - text_x - 8.0

        title_font = self._font(10.5, QFont.Weight.DemiBold)
        p.setFont(title_font)
        fm_t = QFontMetrics(title_font)
        title = self.media.get("title") if has_media else "Нет трека"
        p.setPen(self._c("text"))
        p.drawText(
            QRectF(text_x, area.top() + 3, text_w, 22),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            fm_t.elidedText(title or "Музыка", Qt.TextElideMode.ElideRight, int(text_w)),
        )

        artist_font = self._font(8.0, QFont.Weight.Normal)
        p.setFont(artist_font)
        fm_a = QFontMetrics(artist_font)
        artist = self.media.get("artist") if has_media else "Включи трек в Spotify или браузере"
        p.setPen(self._c("muted"))
        p.drawText(
            QRectF(text_x, area.top() + 25, text_w, 18),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            fm_a.elidedText(artist or "", Qt.TextElideMode.ElideRight, int(text_w)),
        )

        app_name = self.media.get("app") or "Media"
        badge_font = self._font(6.6, QFont.Weight.Medium)
        p.setFont(badge_font)
        bw = QFontMetrics(badge_font).horizontalAdvance(app_name) + 14
        badge_rect = QRectF(text_x, area.top() + 46, bw, 17)
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface"))
        p.drawRoundedRect(badge_rect, 8.5, 8.5)
        p.setPen(self._c("text", 215))
        p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, app_name)

        self._draw_equalizer(p, badge_rect.right() + 10, badge_rect.center().y(), playing, now)

        dur = int(self.media.get("duration") or 0)
        pos_f = float(self.media.get("position") or 0.0)
        if playing and dur > 0 and not self.is_scrubbing:
            pos_f = min(float(dur), pos_f + (time.monotonic() - self._last_poll_time))

        if self.is_scrubbing and dur > 0:
            progress = self.scrub_ratio
            display_pos = int(self.scrub_ratio * dur)
        else:
            progress = clamp(pos_f / dur, 0.0, 1.0) if dur > 0 else 0.0
            display_pos = int(pos_f)

        bar_y = area.top() + 78.0
        bar_h = 6.0 if (self.bar_hover or self.is_scrubbing) else 4.0
        bar_rect = QRectF(area.left(), bar_y - (bar_h - 4.0) * 0.5, area.width(), bar_h)
        self.bar_hit_rect = QRectF(area.left(), bar_y - 8.0, area.width(), 20.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(bar_rect, bar_h * 0.5, bar_h * 0.5)

        if progress > 0.003:
            fill_w = max(bar_h, bar_rect.width() * progress)
            p.setBrush(self._c("bar_fg"))
            p.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), fill_w, bar_h), bar_h * 0.5, bar_h * 0.5)
            if self.bar_hover or self.is_scrubbing:
                p.setBrush(self._c("bar_fg", 255))
                p.drawEllipse(QPointF(bar_rect.left() + fill_w, bar_rect.center().y()), 5.5, 5.5)

        time_font = self._font(6.8, QFont.Weight.Normal)
        p.setFont(time_font)
        p.setPen(self._c("muted"))
        p.drawText(QRectF(area.left(), bar_y + 8, 64, 14), Qt.AlignmentFlag.AlignLeft, fmt_time(display_pos))
        p.drawText(QRectF(area.right() - 64, bar_y + 8, 64, 14), Qt.AlignmentFlag.AlignRight, fmt_time(dur))

        ctrl_cy = area.bottom() - 20.0
        cx = area.center().x()
        self.btn_play_rect = QRectF(cx - 21, ctrl_cy - 21, 42, 42)
        self.btn_prev_rect = QRectF(cx - 72, ctrl_cy - 17, 34, 34)
        self.btn_next_rect = QRectF(cx + 38, ctrl_cy - 17, 34, 34)
        self.btn_shuffle_rect = QRectF(cx - 120, ctrl_cy - 15, 30, 30)
        self.btn_repeat_rect = QRectF(cx + 90, ctrl_cy - 15, 30, 30)

        self._draw_glass_button(p, self.btn_prev_rect, "prev", False)
        self._draw_glass_button(p, self.btn_play_rect, "pause" if playing else "play", True)
        self._draw_glass_button(p, self.btn_next_rect, "next", False)

        accent_c = QColor(self._th().get("accent", "#D85A8A"))

        shuf_on = bool(self.media.get("shuffle"))
        hov_sh = self.hovered_btn == "shuffle"
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface_act") if shuf_on else (self._c("surface_hov") if hov_sh else self._c("surface")))
        p.drawEllipse(self.btn_shuffle_rect)
        scx, scy = self.btn_shuffle_rect.center().x(), self.btn_shuffle_rect.center().y()
        sh_col = accent_c if shuf_on else self._c("text", 210)
        p.setPen(QPen(sh_col, 1.95, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        sp1 = QPainterPath()
        sp1.moveTo(scx - 6.2, scy - 3.8)
        sp1.lineTo(scx - 2.4, scy - 3.8)
        sp1.lineTo(scx + 2.4, scy + 3.8)
        sp1.lineTo(scx + 5.6, scy + 3.8)
        p.drawPath(sp1)
        sp2 = QPainterPath()
        sp2.moveTo(scx - 6.2, scy + 3.8)
        sp2.lineTo(scx - 2.4, scy + 3.8)
        sp2.lineTo(scx + 2.4, scy - 3.8)
        sp2.lineTo(scx + 5.6, scy - 3.8)
        p.drawPath(sp2)
        p.drawLine(QPointF(scx + 3.8, scy - 6.0), QPointF(scx + 6.4, scy - 3.8))
        p.drawLine(QPointF(scx + 3.8, scy - 1.6), QPointF(scx + 6.4, scy - 3.8))
        p.drawLine(QPointF(scx + 3.8, scy + 1.6), QPointF(scx + 6.4, scy + 3.8))
        p.drawLine(QPointF(scx + 3.8, scy + 6.0), QPointF(scx + 6.4, scy + 3.8))

        rep_mode = self.media.get("repeat", "off")
        rep_on = rep_mode in ("list", "track")
        hov_rp = self.hovered_btn == "repeat"
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface_act") if rep_on else (self._c("surface_hov") if hov_rp else self._c("surface")))
        p.drawEllipse(self.btn_repeat_rect)
        rcx, rcy = self.btn_repeat_rect.center().x(), self.btn_repeat_rect.center().y()
        rp_col = accent_c if rep_on else self._c("text", 210)
        p.setPen(QPen(rp_col, 1.95, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        rp1 = QPainterPath()
        rp1.moveTo(rcx - 6.0, rcy - 0.8)
        rp1.lineTo(rcx - 6.0, rcy - 2.4)
        rp1.quadTo(rcx - 6.0, rcy - 4.4, rcx - 3.4, rcy - 4.4)
        rp1.lineTo(rcx + 4.8, rcy - 4.4)
        p.drawPath(rp1)
        p.drawLine(QPointF(rcx + 2.8, rcy - 6.5), QPointF(rcx + 5.5, rcy - 4.4))
        p.drawLine(QPointF(rcx + 2.8, rcy - 2.3), QPointF(rcx + 5.5, rcy - 4.4))
        rp2 = QPainterPath()
        rp2.moveTo(rcx + 6.0, rcy + 0.8)
        rp2.lineTo(rcx + 6.0, rcy + 2.4)
        rp2.quadTo(rcx + 6.0, rcy + 4.4, rcx + 3.4, rcy + 4.4)
        rp2.lineTo(rcx - 4.8, rcy + 4.4)
        p.drawPath(rp2)
        p.drawLine(QPointF(rcx - 2.8, rcy + 2.3), QPointF(rcx - 5.5, rcy + 4.4))
        p.drawLine(QPointF(rcx - 2.8, rcy + 6.5), QPointF(rcx - 5.5, rcy + 4.4))
        if rep_mode == "track":
            p.setPen(rp_col)
            p.setFont(self._font(6.2, QFont.Weight.Bold))
            p.drawText(QRectF(rcx - 4.5, rcy - 4.5, 9, 9), Qt.AlignmentFlag.AlignCenter, "1")

        hov_lk = self.hovered_btn == "like"
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface_hov") if hov_lk else self._c("surface"))
        p.drawEllipse(self.btn_like_rect)
        lcx, lcy = self.btn_like_rect.center().x(), self.btn_like_rect.center().y()
        hp = QPainterPath()
        hp.moveTo(lcx, lcy + 5.6)
        hp.cubicTo(lcx - 1.3, lcy + 4.3, lcx - 6.8, lcy + 1.1, lcx - 6.8, lcy - 2.0)
        hp.cubicTo(lcx - 6.8, lcy - 4.9, lcx - 4.4, lcy - 6.1, lcx - 2.2, lcy - 5.4)
        hp.cubicTo(lcx - 0.9, lcy - 5.0, lcx - 0.2, lcy - 3.8, lcx, lcy - 3.0)
        hp.cubicTo(lcx + 0.2, lcy - 3.8, lcx + 0.9, lcy - 5.0, lcx + 2.2, lcy - 5.4)
        hp.cubicTo(lcx + 4.4, lcy - 6.1, lcx + 6.8, lcy - 4.9, lcx + 6.8, lcy - 2.0)
        hp.cubicTo(lcx + 6.8, lcy + 1.1, lcx + 1.3, lcy + 4.3, lcx, lcy + 5.6)
        if self.media_liked:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#F43F5E") if self.theme_key == "oled" else accent_c)
        else:
            p.setPen(QPen(self._c("text", 210), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(hp)

    def _paint_mode_shelf(self, p: QPainter, area: QRectF):
        self.shelf_card_rects = []
        self.shelf_del_rects = []
        self.btn_shelf_clear = QRectF()

        if not self.shelf_items or self.is_drag_over:
            dz = area.adjusted(2, 4, -2, -4)
            pen = QPen(self._c("border"), 1.3, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(self._c("surface_hov") if self.is_drag_over else self._c("surface"))
            p.drawRoundedRect(dz, 16.0, 16.0)

            p.setFont(self._font(9.2, QFont.Weight.DemiBold))
            p.setPen(self._c("text"))
            title = self._tr("shelf_drop") if self.is_drag_over else self._tr("shelf_empty")
            p.drawText(QRectF(dz.left(), dz.center().y() - 18, dz.width(), 22), Qt.AlignmentFlag.AlignCenter, title)

            p.setFont(self._font(7.2, QFont.Weight.Normal))
            p.setPen(self._c("muted"))
            p.drawText(
                QRectF(dz.left(), dz.center().y() + 4, dz.width(), 18),
                Qt.AlignmentFlag.AlignCenter,
                self._tr("shelf_sub"),
            )
            return

        cols = 2
        gap_x, gap_y = 8.0, 7.0
        cw = (area.width() - gap_x) / cols
        ch = 38.0
        font = self._font(7.4, QFont.Weight.Medium)
        p.setFont(font)
        fm = QFontMetrics(font)

        for idx, item in enumerate(self.shelf_items[:6]):
            r_idx = idx // cols
            c_idx = idx % cols
            x = area.left() + c_idx * (cw + gap_x)
            y = area.top() + 2 + r_idx * (ch + gap_y)
            cr = QRectF(x, y, cw, ch)
            self.shelf_card_rects.append(cr)

            hov = self.hovered_btn in (f"shelf:{idx}", f"shelf_del:{idx}")
            p.setBrush(self._c("surface_hov") if hov else self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(cr, 11.0, 11.0)

            ir = QRectF(cr.left() + 6, cr.top() + 5, 28, 28)
            if item["thumb"] and not item["thumb"].isNull():
                ip = QPainterPath()
                ip.addRoundedRect(ir, 7.0, 7.0)
                p.save()
                p.setClipPath(ip)
                p.drawPixmap(ir, item["thumb"], QRectF(item["thumb"].rect()))
                p.restore()
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(self._c("surface_act"))
                p.drawRoundedRect(ir, 7.0, 7.0)
                p.setPen(self._c("text", 215))
                p.setFont(self._font(6.8, QFont.Weight.DemiBold))
                ext = os.path.splitext(item["label"])[1].replace(".", "").upper()[:4] if item["kind"] == "file" else "TXT"
                p.drawText(ir, Qt.AlignmentFlag.AlignCenter, ext or "FILE")
                p.setFont(font)

            dr = QRectF(cr.right() - 20, cr.center().y() - 8, 16, 16)
            self.shelf_del_rects.append(dr)
            hov_del = self.hovered_btn == f"shelf_del:{idx}"
            if hov:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 95, 95, 150) if hov_del else self._c("surface_act"))
                p.drawEllipse(dr)
                p.setPen(QPen(self._c("text", 230), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                dcx, dcy = dr.center().x(), dr.center().y()
                p.drawLine(QPointF(dcx - 2.6, dcy - 2.6), QPointF(dcx + 2.6, dcy + 2.6))
                p.drawLine(QPointF(dcx + 2.6, dcy - 2.6), QPointF(dcx - 2.6, dcy + 2.6))

            p.setPen(self._c("text", 235))
            tx_w = dr.left() - ir.right() - 10
            elided = fm.elidedText(item["label"], Qt.TextElideMode.ElideRight, int(max(20, tx_w)))
            p.drawText(QRectF(ir.right() + 7, cr.top(), tx_w, cr.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        p.setFont(self._font(6.6, QFont.Weight.Normal))
        p.setPen(self._c("muted"))
        p.drawText(QRectF(area.left(), area.bottom() - 16, area.width() - 156, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Тяни карточку наружу")

        self.btn_shelf_drop = QRectF(area.right() - 152, area.bottom() - 19, 74, 20)
        hov_dr = self.hovered_btn == "shelf_drop"
        flashing = time.monotonic() < self._drop_flash_until
        p.setBrush(self._c("surface_act") if (hov_dr or flashing) else self._c("surface"))
        p.setPen(QPen(self._c("border"), 0.8))
        p.drawRoundedRect(self.btn_shelf_drop, 10.0, 10.0)
        p.setFont(self._font(6.8, QFont.Weight.Medium))
        p.setPen(self._c("text", 230))
        p.drawText(self.btn_shelf_drop, Qt.AlignmentFlag.AlignCenter, "Готово" if flashing else "-> Drop")

        self.btn_shelf_clear = QRectF(area.right() - 72, area.bottom() - 19, 72, 20)
        hov_cl = self.hovered_btn == "shelf_clear"
        p.setBrush(self._c("surface_hov") if hov_cl else self._c("surface"))
        p.setPen(QPen(self._c("border"), 0.8))
        p.drawRoundedRect(self.btn_shelf_clear, 10.0, 10.0)
        p.setFont(self._font(6.8, QFont.Weight.Medium))
        p.setPen(self._c("text", 220))
        p.drawText(self.btn_shelf_clear, Qt.AlignmentFlag.AlignCenter, self._tr("clear"))

    def _paint_mode_clip(self, p: QPainter, area: QRectF):
        self.clip_item_rects = []
        if not self.clip_items:
            p.setFont(self._font(8.8, QFont.Weight.Medium))
            p.setPen(self._c("muted"))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, self._tr("clip_empty"))
            return

        cols = 2
        gap_x, gap_y = 8.0, 6.0
        cw = (area.width() - gap_x) / cols
        ch = 29.0
        font = self._font(7.2, QFont.Weight.Normal)
        p.setFont(font)
        fm = QFontMetrics(font)

        for idx, text in enumerate(list(self.clip_items)[:8]):
            r_idx = idx // cols
            c_idx = idx % cols
            x = area.left() + c_idx * (cw + gap_x)
            y = area.top() + 2 + r_idx * (ch + gap_y)
            cr = QRectF(x, y, cw, ch)
            self.clip_item_rects.append(cr)

            hov = self.hovered_btn == f"clip:{idx}"
            p.setBrush(self._c("surface_hov") if hov else self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.85))
            p.drawRoundedRect(cr, 9.5, 9.5)

            clean_line = " ".join(text.split())
            is_url = clean_line.startswith(("http://", "https://", "www."))
            badge_x = cr.left() + 8
            if is_url:
                p.setPen(QColor(60, 130, 230, 235) if self.theme_key in ("ceramic", "cream") else QColor(135, 205, 255, 230))
                p.setFont(self._font(6.2, QFont.Weight.DemiBold))
                p.drawText(QRectF(badge_x, cr.top(), 24, ch), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "URL")
                badge_x += 26
                p.setFont(font)

            p.setPen(self._c("text") if hov else self._c("text", 215))
            tw = cr.right() - badge_x - 8
            elided = fm.elidedText(clean_line, Qt.TextElideMode.ElideRight, int(max(20, tw)))
            p.drawText(QRectF(badge_x, cr.top(), tw, ch), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        p.setFont(self._font(6.5, QFont.Weight.Normal))
        p.setPen(self._c("muted"))
        p.drawText(QRectF(area.left(), area.bottom() - 14, area.width(), 14), Qt.AlignmentFlag.AlignCenter, self._tr("clip_hint"))

    def _open_custom_timer_input(self):
        if getattr(self, "_timer_edit", None) is not None:
            self._timer_edit.deleteLater()
            self._timer_edit = None
        th = self._th()
        r = getattr(self, "timer_display_rect", QRectF(140, 60, 140, 40))
        ed = QLineEdit(self)
        ed.setGeometry(int(r.left() + 8), int(r.top() + 6), int(r.width() - 16), int(r.height() - 12))
        ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ed.setPlaceholderText(self._tr("timer_ph"))
        cur_m = int(self.timer_remaining) // 60
        cur_s = int(self.timer_remaining) % 60
        ed.setText(f"{cur_m}:{cur_s:02d}")
        ed.selectAll()
        ed.setStyleSheet(
            f"QLineEdit {{ background: {th['menu_bg']}; color: {th['menu_fg']}; "
            f"border: 1.5px solid {self.accent_color.name()}; border-radius: 10px; "
            f"font-family: '{self.font_family}', 'Segoe UI'; font-size: 16px; font-weight: 600; }}"
        )

        def _commit():
            txt = ed.text().strip().lower()
            sec = None
            if ":" in txt:
                parts = txt.split(":")
                try:
                    if len(parts) == 2:
                        sec = int(parts[0] or 0) * 60 + int(parts[1] or 0)
                    elif len(parts) == 3:
                        sec = int(parts[0] or 0) * 3600 + int(parts[1] or 0) * 60 + int(parts[2] or 0)
                except ValueError:
                    sec = None
            elif txt.endswith(("s", "с")):
                try:
                    sec = int(float(txt[:-1]))
                except ValueError:
                    sec = None
            elif txt:
                try:
                    sec = int(float(txt.replace(",", ".")) * 60)
                except ValueError:
                    sec = None
            if sec is not None and sec > 0:
                sec = min(35999, sec)
                self.timer_total = sec
                self.timer_remaining = float(sec)
                self.timer_running = False
            ed.deleteLater()
            self._timer_edit = None
            self.update()

        ed.returnPressed.connect(_commit)
        ed.editingFinished.connect(lambda: (ed.deleteLater(), setattr(self, "_timer_edit", None)) if self._timer_edit is ed else None)
        self._timer_edit = ed
        ed.show()
        ed.setFocus()

    def _paint_mode_timer(self, p: QPainter, area: QRectF):
        t_str = fmt_time(int(math.ceil(self.timer_remaining)))
        cx = area.center().x()
        self.timer_display_rect = QRectF(cx - 76, area.top() + 2, 152, 46)
        self.btn_timer_minus = QRectF(cx - 126, area.top() + 12, 40, 26)
        self.btn_timer_plus = QRectF(cx + 86, area.top() + 12, 40, 26)

        p.setFont(self._font(7.4, QFont.Weight.DemiBold))
        for rect, lbl in ((self.btn_timer_minus, self._tr("minus_1m")), (self.btn_timer_plus, self._tr("plus_1m"))):
            p.setBrush(self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(rect, 13.0, 13.0)
            p.setPen(self._c("text", 215))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, lbl)

        p.setFont(self._font(25.0, QFont.Weight.DemiBold))
        flashing = time.monotonic() < self.timer_finished_flash
        p.setPen(QColor(45, 210, 120, 245) if flashing else self._c("text"))
        p.drawText(self.timer_display_rect, Qt.AlignmentFlag.AlignCenter, t_str)

        ratio = clamp(self.timer_remaining / max(1, self.timer_total), 0.0, 1.0)
        bar_rect = QRectF(area.left() + 20, area.top() + 54, area.width() - 40, 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(bar_rect, 2.0, 2.0)
        if ratio > 0:
            p.setBrush(self._c("bar_fg"))
            p.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), max(4.0, bar_rect.width() * ratio), 4.0), 2.0, 2.0)

        presets = [5, 15, 25, 45]
        pw, ph, gap = 64.0, 25.0, 8.0
        total_w = len(presets) * pw + (len(presets) - 1) * gap
        px = area.center().x() - total_w * 0.5
        py = area.top() + 70.0
        self.timer_preset_rects = {}
        p.setFont(self._font(7.6, QFont.Weight.Medium))

        for mins in presets:
            pr = QRectF(px, py, pw, ph)
            self.timer_preset_rects[mins] = pr
            selected = self.timer_total == mins * 60
            hov = self.hovered_btn == f"preset:{mins}"
            p.setBrush(self._c("surface_act") if selected else (self._c("surface_hov") if hov else self._c("surface")))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(pr, 12.5, 12.5)
            p.setPen(self._c("text") if selected else self._c("muted"))
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter, f"{mins}{self._tr('m_unit')}")
            px += pw + gap

        by = area.bottom() - 34.0
        self.btn_timer_toggle = QRectF(area.center().x() - 112, by, 132, 32)
        self.btn_timer_reset = QRectF(area.center().x() + 28, by, 84, 32)

        hov_t = self.hovered_btn == "timer_toggle"
        p.setBrush(self._c("surface_hov") if hov_t else self._c("surface_act"))
        p.setPen(QPen(self._c("border"), 1.0))
        p.drawRoundedRect(self.btn_timer_toggle, 16.0, 16.0)
        p.setFont(self._font(8.2, QFont.Weight.DemiBold))
        p.setPen(self._c("text"))
        p.drawText(self.btn_timer_toggle, Qt.AlignmentFlag.AlignCenter, self._tr("pause") if self.timer_running else self._tr("start"))

        hov_r = self.hovered_btn == "timer_reset"
        p.setBrush(self._c("surface_hov") if hov_r else self._c("surface"))
        p.setPen(QPen(self._c("border"), 0.9))
        p.drawRoundedRect(self.btn_timer_reset, 16.0, 16.0)
        p.setFont(self._font(7.8, QFont.Weight.Medium))
        p.setPen(self._c("text", 215))
        p.drawText(self.btn_timer_reset, Qt.AlignmentFlag.AlignCenter, self._tr("reset"))

    def _paint_mode_system(self, p: QPainter, area: QRectF):
        p.setFont(self._font(8.4, QFont.Weight.DemiBold))
        p.setPen(self._c("text"))
        p.drawText(QRectF(area.left(), area.top() + 2, 80, 18), Qt.AlignmentFlag.AlignLeft, "CPU")
        p.drawText(QRectF(area.right() - 80, area.top() + 2, 80, 18), Qt.AlignmentFlag.AlignRight, f"{self.cpu_pct:.0f}%")

        cpu_bar = QRectF(area.left(), area.top() + 23, area.width(), 5.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(cpu_bar, 2.5, 2.5)
        p.setBrush(self._c("bar_fg"))
        p.drawRoundedRect(QRectF(cpu_bar.left(), cpu_bar.top(), max(5.0, cpu_bar.width() * clamp(self.cpu_pct / 100.0, 0.0, 1.0)), 5.0), 2.5, 2.5)

        ram_y = area.top() + 38.0
        p.setFont(self._font(8.4, QFont.Weight.DemiBold))
        p.setPen(self._c("text"))
        p.drawText(QRectF(area.left(), ram_y, 80, 18), Qt.AlignmentFlag.AlignLeft, "RAM")
        p.setFont(self._font(7.4, QFont.Weight.Normal))
        p.setPen(self._c("muted"))
        p.drawText(
            QRectF(area.left() + 60, ram_y, area.width() - 60, 18),
            Qt.AlignmentFlag.AlignRight,
            f"{self.ram_used_gb:.1f} / {self.ram_total_gb:.0f} {self._tr('gb')}  ({self.ram_pct:.0f}%)",
        )

        ram_bar = QRectF(area.left(), ram_y + 21, area.width(), 5.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(ram_bar, 2.5, 2.5)
        p.setBrush(self._c("bar_fg", 215))
        p.drawRoundedRect(QRectF(ram_bar.left(), ram_bar.top(), max(5.0, ram_bar.width() * clamp(self.ram_pct / 100.0, 0.0, 1.0)), 5.0), 2.5, 2.5)

        g_rect = QRectF(area.left(), ram_y + 34, area.width(), area.bottom() - (ram_y + 34) - 2)
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface"))
        p.drawRoundedRect(g_rect, 10.0, 10.0)

        vals = list(self.cpu_history)
        if len(vals) >= 2:
            line = QPainterPath()
            fill = QPainterPath()
            step_x = (g_rect.width() - 12) / (len(vals) - 1)
            for idx, v in enumerate(vals):
                x = g_rect.left() + 6 + idx * step_x
                y = g_rect.bottom() - 5 - clamp(v / 100.0, 0.0, 1.0) * (g_rect.height() - 10)
                if idx == 0:
                    line.moveTo(x, y)
                    fill.moveTo(x, g_rect.bottom() - 4)
                    fill.lineTo(x, y)
                else:
                    line.lineTo(x, y)
                    fill.lineTo(x, y)
            fill.lineTo(g_rect.right() - 6, g_rect.bottom() - 4)
            fill.closeSubpath()

            bfg = self._c("bar_fg")
            fg = QLinearGradient(0, g_rect.top(), 0, g_rect.bottom())
            fg.setColorAt(0.0, QColor(bfg.red(), bfg.green(), bfg.blue(), 65))
            fg.setColorAt(1.0, QColor(bfg.red(), bfg.green(), bfg.blue(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fg)
            p.drawPath(fill)

            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(self._c("bar_fg", 220), 1.4))
            p.drawPath(line)

    def _draw_glass_button(self, p: QPainter, rect: QRectF, kind: str, primary: bool):
        key = "play" if kind in ("play", "pause") else kind
        hovered = self.hovered_btn == key
        pressed = self.pressed_btn == key
        r = rect.adjusted(1.5, 1.5, -1.5, -1.5) if pressed else rect

        if primary:
            p.setBrush(self._c("surface_hov") if hovered else self._c("surface_act"))
            p.setPen(QPen(self._c("border"), 1.1))
        else:
            p.setBrush(self._c("surface_hov") if hovered else self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.9))

        p.drawEllipse(r)

        cx, cy = r.center().x(), r.center().y()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("text", 245))

        if kind == "play":
            tri = QPainterPath()
            tri.moveTo(cx - 4.2, cy - 6.5)
            tri.lineTo(cx + 7.2, cy)
            tri.lineTo(cx - 4.2, cy + 6.5)
            tri.closeSubpath()
            p.drawPath(tri)
        elif kind == "pause":
            p.drawRoundedRect(QRectF(cx - 5.2, cy - 6.2, 3.6, 12.4), 1.4, 1.4)
            p.drawRoundedRect(QRectF(cx + 1.6, cy - 6.2, 3.6, 12.4), 1.4, 1.4)
        elif kind == "next":
            tri = QPainterPath()
            tri.moveTo(cx - 5.2, cy - 5.2)
            tri.lineTo(cx + 2.8, cy)
            tri.lineTo(cx - 5.2, cy + 5.2)
            tri.closeSubpath()
            p.drawPath(tri)
            p.drawRoundedRect(QRectF(cx + 3.3, cy - 5.2, 2.3, 10.4), 1.0, 1.0)
        elif kind == "prev":
            tri = QPainterPath()
            tri.moveTo(cx + 5.2, cy - 5.2)
            tri.lineTo(cx - 2.8, cy)
            tri.lineTo(cx + 5.2, cy + 5.2)
            tri.closeSubpath()
            p.drawPath(tri)
            p.drawRoundedRect(QRectF(cx - 5.6, cy - 5.2, 2.3, 10.4), 1.0, 1.0)


class IslandPopup(QWidget):

    ROW_H = 34
    PAD_X = 8
    HEADER_H = 26

    def __init__(self, header: str, items: list[dict], theme: dict, ui_font: str, accent: QColor, on_select, parent=None):
        super().__init__(parent)
        self._header = header
        self._items = items
        self._th = theme
        self._ui_font = ui_font
        self._accent = accent
        self._on_select = on_select
        self._hov = -1
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        w = 216
        h = self.HEADER_H + len(items) * self.ROW_H + 12
        self.setFixedSize(w, h)

    def popup_at(self, global_pos):
        screen = QApplication.primaryScreen()
        x, y = int(global_pos.x()) - 14, int(global_pos.y()) + 6
        if screen:
            sg = screen.availableGeometry()
            x = max(sg.left() + 8, min(x, sg.right() - self.width() - 8))
            y = max(sg.top() + 8, min(y, sg.bottom() - self.height() - 8))
        end_pos = QPoint(x, y)
        start_pos = QPoint(x, y - 8)
        self.move(start_pos)
        self.setWindowOpacity(0.0)
        self.show()
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(150)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(160)
        self._slide.setStartValue(start_pos)
        self._slide.setEndValue(end_pos)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.start()

    def _row_at(self, y: float) -> int:
        idx = int((y - self.HEADER_H - 4) // self.ROW_H)
        return idx if 0 <= idx < len(self._items) else -1

    def mouseMoveEvent(self, event):
        idx = self._row_at(event.position().y())
        if idx != self._hov:
            self._hov = idx
            self.setCursor(Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        self._hov = -1
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._row_at(event.position().y())
            if 0 <= idx < len(self._items):
                key = self._items[idx]["key"]
                self.close()
                self._on_select(key)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        bg = QColor(self._th["menu_bg"])
        fg = QColor(self._th["menu_fg"])
        is_dark = bg.lightness() < 128
        border = QColor(255, 255, 255, 36) if is_dark else QColor(0, 0, 0, 26)
        hov_col = QColor(255, 255, 255, 22) if is_dark else QColor(0, 0, 0, 12)
        sel_col = QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 34 if is_dark else 24)

        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, 14.0, 14.0)

        fh = QFont(self._ui_font, 7)
        fh.setWeight(QFont.Weight.DemiBold)
        fh.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
        fh.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(fh)
        muted = QColor(fg.red(), fg.green(), fg.blue(), 115)
        p.setPen(muted)
        p.drawText(QRectF(14, 6, self.width() - 28, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._header)

        for i, item in enumerate(self._items):
            ry = self.HEADER_H + 4 + i * self.ROW_H
            rr = QRectF(self.PAD_X, ry, self.width() - self.PAD_X * 2, self.ROW_H - 2)
            if item["selected"]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(sel_col)
                p.drawRoundedRect(rr, 9.0, 9.0)
            elif i == self._hov:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(hov_col)
                p.drawRoundedRect(rr, 9.0, 9.0)

            tx = rr.left() + 10.0
            if item.get("swatch") is not None:
                sc = item["swatch"]
                ring = item.get("swatch_ring", border)
                p.setPen(QPen(QColor(ring.red(), ring.green(), ring.blue(), 90), 1.2))
                p.setBrush(sc)
                p.drawEllipse(QPointF(tx + 7.0, rr.center().y()), 6.5, 6.5)
                tx += 22.0

            fam = item.get("font_family") or self._ui_font
            scale = FONT_SCALE.get(fam, 1.0)
            fi = QFont(fam)
            fi.setPointSizeF(9.5 * scale)
            fi.setWeight(QFont.Weight.DemiBold if item["selected"] else QFont.Weight.Normal)
            fi.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            fi.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            p.setFont(fi)
            p.setPen(fg)
            p.drawText(QRectF(tx, rr.top(), rr.right() - tx - 28.0, rr.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, item["label"])

            if item["selected"]:
                cx = rr.right() - 16.0
                cy = rr.center().y()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(self._accent)
                p.drawEllipse(QPointF(cx, cy), 7.5, 7.5)
                ck_pen = QPen(QColor("#FFFFFF"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                p.setPen(ck_pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                path = QPainterPath()
                path.moveTo(cx - 3.1, cy + 0.1)
                path.lineTo(cx - 0.8, cy + 2.5)
                path.lineTo(cx + 3.4, cy - 2.3)
                p.drawPath(path)

        p.end()


class HideHintToast(QWidget):

    def __init__(self, theme: dict, font_family: str, accent: QColor, on_dont_show, title_txt: str = "Островок скрыт", sub_txt: str = "Держи курсор у верхнего края 1 сек, чтобы открыть", btn_txt: str = "Не показывать"):
        super().__init__(None)
        self._th = theme
        self._font = font_family
        self._accent = accent
        self._on_dont_show = on_dont_show
        self._title_txt = title_txt
        self._sub_txt = sub_txt
        self._btn_txt = btn_txt
        self._hov_btn = False
        self._btn_rect = QRectF()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setFixedSize(366, 68)
        self._fade_out_timer = QTimer(self)
        self._fade_out_timer.setSingleShot(True)
        self._fade_out_timer.setInterval(10000)
        self._fade_out_timer.timeout.connect(self._fade_out)
        self._target_pos = QPoint(0, 14)

    def show_top_center(self):
        screen = QApplication.primaryScreen()
        x, y = 400, 14
        if screen:
            sg = screen.geometry()
            x = sg.x() + (sg.width() - self.width()) // 2
            y = sg.y() + 14
        self._target_pos = QPoint(x, y)
        start_pos = QPoint(x, y - 22)
        self.move(start_pos)
        self.setWindowOpacity(0.0)
        self.show()

        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(260)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(280)
        self._slide.setStartValue(start_pos)
        self._slide.setEndValue(self._target_pos)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.start()

        self._fade_out_timer.start(10000)

    def _fade_out(self):
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(240)
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._anim.finished.connect(self.close)
        self._anim.start()

        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(240)
        self._slide.setStartValue(self.pos())
        self._slide.setEndValue(QPoint(self._target_pos.x(), self._target_pos.y() - 18))
        self._slide.setEasingCurve(QEasingCurve.Type.InCubic)
        self._slide.start()

    def enterEvent(self, event):
        self._fade_out_timer.stop()

    def leaveEvent(self, event):
        self._hov_btn = False
        self.update()
        self._fade_out_timer.start(4000)

    def mouseMoveEvent(self, event):
        hov = self._btn_rect.contains(event.position())
        if hov != self._hov_btn:
            self._hov_btn = hov
            self.setCursor(Qt.CursorShape.PointingHandCursor if hov else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._btn_rect.contains(event.position()):
            self._fade_out_timer.stop()
            self._on_dont_show()
            self._fade_out()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        bg = QColor(self._th["menu_bg"])
        fg = QColor(self._th["menu_fg"])
        is_dark = bg.lightness() < 128
        border = QColor(255, 255, 255, 38) if is_dark else QColor(0, 0, 0, 26)
        muted = QColor(fg.red(), fg.green(), fg.blue(), 155)

        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, 16.0, 16.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._accent)
        p.drawEllipse(QPointF(18.0, 22.0), 4.0, 4.0)

        ft = QFont(self._font, 8)
        ft.setWeight(QFont.Weight.DemiBold)
        ft.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(ft)
        p.setPen(fg)
        p.drawText(QRectF(28, 10, 185, 22), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._title_txt)

        fs = QFont(self._font, 7)
        fs.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(fs)
        p.setPen(muted)
        p.drawText(QRectF(16, 35, self.width() - 32, 22), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._sub_txt)

        self._btn_rect = QRectF(self.width() - 134, 10, 122, 24)
        btn_bg = QColor(255, 255, 255, 34 if self._hov_btn else 18) if is_dark else QColor(0, 0, 0, 22 if self._hov_btn else 11)
        p.setPen(QPen(border, 0.9))
        p.setBrush(btn_bg)
        p.drawRoundedRect(self._btn_rect, 12.0, 12.0)
        fb = QFont(self._font, 6)
        fb.setWeight(QFont.Weight.Medium)
        fb.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(fb)
        p.setPen(fg)
        p.drawText(self._btn_rect, Qt.AlignmentFlag.AlignCenter, self._btn_txt)

        p.end()


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "windows:fontengine=freetype")
    mutex = acquire_single_instance_mutex()
    if not mutex:
        sys.exit(0)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    available_fonts = discover_fonts()
    cfg = load_config()
    saved_font = cfg.get("font")
    chosen = saved_font if saved_font in available_fonts else available_fonts[0]
    active_font = activate_font_family(chosen)

    island = LiquidIsland(available_fonts, active_font, cfg)
    island.show()
    try:
        sys.exit(app.exec())
    finally:
        ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
