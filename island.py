import asyncio
import ctypes
from ctypes import wintypes
import json
import math
import os
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import winreg
import winsound
from collections import deque
from datetime import datetime, timezone

import numpy as np
import psutil
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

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

from spotify_bridge import SpotifyBridge, CustomTrayPopup, IslandSettingsWindow, DiscordRPCBridge, WelcomeGuideWindow


IS_FROZEN = getattr(sys, "frozen", False)
APP_VERSION = "1.3.0"
GITHUB_REPO = "MrNeoner/Island"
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
JP_FONT_ORDER = ["auto", "mplus", "zenkaku", "yugothic", "bizud", "dela"]
JP_FONT_FILES = {
    "mplus": "MPLUS1p-ExtraBold.ttf",
    "dela": "DelaGothicOne.ttf",
    "zenkaku": "ZenKaku-Bold.ttf",
}
JP_SYSTEM_FONTS = {
    "yugothic": "Yu Gothic UI",
    "bizud": "BIZ UDGothic",
}
JP_FONT_PAIRING = {
    "Unbounded": "mplus",
    "Montserrat": "zenkaku",
    "Onest": "yugothic",
    "Inter": "yugothic",
    "JetBrains Mono": "bizud",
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
        "glow1": (255, 130, 178, 72),
        "glow2": (255, 196, 218, 62),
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
        "glow1": (96, 165, 250, 62),
        "glow2": (191, 219, 254, 58),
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
        "glow1": (245, 158, 66, 62),
        "glow2": (253, 214, 164, 56),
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
        "glow1": (110, 212, 148, 64),
        "glow2": (187, 240, 202, 54),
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
        "glow1": (234, 140, 85, 58),
        "glow2": (146, 64, 14, 48),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#14110F",
        "menu_fg": "#F5EFEA",
    },
    "oled": {
        "name": "OLED Чёрный",
        "dark": True,
        "accent": "#E2E8F0",
        "card_bg": "#0D0E12",
        "border_hex": "#1E2028",
        "muted_hex": "#8A909E",
        "bg_top": (4, 4, 6),
        "bg_bot": (0, 0, 0),
        "text": (248, 250, 255),
        "muted": (146, 152, 166),
        "surface": (255, 255, 255, 16),
        "surface_hov": (255, 255, 255, 32),
        "surface_act": (255, 255, 255, 44),
        "border": (255, 255, 255, 28),
        "rim_top": (255, 255, 255, 46),
        "rim_bot": (255, 255, 255, 12),
        "bar_bg": (255, 255, 255, 28),
        "bar_fg": (245, 248, 255, 240),
        "glow1": (255, 255, 255, 9),
        "glow2": (255, 255, 255, 0),
        "use_album_tint": False,
        "album_alpha": 0.0,
        "menu_bg": "#050507",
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
        "timer_sub_t": "Таймер",
        "timer_sub_sw": "Секундомер",
        "lap": "Круг",
        "sw_hint": "Нажми «Круг» во время отсчёта для отсечки",
        "timer_done": "Таймер завершён",
        "no_lyrics": "Текст для этого трека не найден",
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
        "timer_sub_t": "Timer",
        "timer_sub_sw": "Stopwatch",
        "lap": "Lap",
        "sw_hint": "Click Lap while running to record splits",
        "timer_done": "Timer finished",
        "no_lyrics": "No synced lyrics for this track",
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


_LOADED_JP_FONTS: dict[str, str] = {}


def load_jp_font(jp_key: str, main_fam: str = "") -> str:
    if jp_key == "auto":
        jp_key = JP_FONT_PAIRING.get(main_fam, "yugothic")
    if not jp_key or jp_key == "system":
        return ""
    if jp_key in JP_SYSTEM_FONTS:
        return JP_SYSTEM_FONTS[jp_key]
    if jp_key in _LOADED_JP_FONTS:
        return _LOADED_JP_FONTS[jp_key]
    fname = JP_FONT_FILES.get(jp_key)
    if not fname:
        return ""
    jp_path = os.path.join(FONTS_DIR, fname)
    resolved = ""
    if os.path.isfile(jp_path):
        fid = QFontDatabase.addApplicationFont(jp_path)
        if fid != -1:
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                resolved = fams[0]
    _LOADED_JP_FONTS[jp_key] = resolved
    return resolved


def apply_jp_substitution(main_fam: str, jp_fam: str):
    QFont.removeSubstitutions(main_fam)
    if jp_fam and main_fam != jp_fam:
        QFont.insertSubstitutions(main_fam, [jp_fam])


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


IS_WIN11 = sys.getwindowsversion().build >= 22000


def disable_win11_dwm_border(hwnd: int):
    if not hwnd:
        return
    try:
        dwm = ctypes.windll.dwmapi
        nc_policy = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 2, ctypes.byref(nc_policy), ctypes.sizeof(nc_policy))
        if IS_WIN11:
            corner = ctypes.c_int(1)
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner))
            border_none = ctypes.c_uint(0xFFFFFFFE)
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 34, ctypes.byref(border_none), ctypes.sizeof(border_none))
    except Exception:
        pass


def send_ctrl_v():
    try:
        user32 = ctypes.windll.user32
        VK_CONTROL = 0x11
        VK_V = 0x56
        KEYEVENTF_KEYUP = 0x0002
        sc_ctrl = user32.MapVirtualKeyW(VK_CONTROL, 0)
        sc_v = user32.MapVirtualKeyW(VK_V, 0)
        user32.keybd_event(VK_CONTROL, sc_ctrl, 0, 0)
        time.sleep(0.015)
        user32.keybd_event(VK_V, sc_v, 0, 0)
        time.sleep(0.015)
        user32.keybd_event(VK_V, sc_v, KEYEVENTF_KEYUP, 0)
        time.sleep(0.01)
        user32.keybd_event(VK_CONTROL, sc_ctrl, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass


def focus_hwnd(hwnd: int):
    if not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        if not user32.IsWindow(hwnd):
            return
        cur_fg = user32.GetForegroundWindow()
        cur_tid = k32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(cur_fg, None) if cur_fg else 0
        tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
        attached_fg = False
        attached_tgt = False
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if tgt_tid and tgt_tid != cur_tid and tgt_tid != fg_tid:
            attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached_tgt:
                user32.AttachThreadInput(cur_tid, tgt_tid, False)
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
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
        import warnings
        warnings.filterwarnings("ignore")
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
            album = (getattr(props, "album_title", "") or "").strip() if props else ""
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
                self._thumb_retries = 12
                self._thumb_empty_retries = 25
                self._cached_thumb = await self._read_thumbnail(props.thumbnail if props else None)
            elif not self._cached_thumb and getattr(self, "_thumb_empty_retries", 0) > 0:
                self._thumb_empty_retries -= 1
                fresh = await self._read_thumbnail(props.thumbnail if props else None)
                if fresh and len(fresh) > 100:
                    self._cached_thumb = fresh
                    self._thumb_retries = 4
            elif getattr(self, "_thumb_retries", 0) > 0:
                self._thumb_retries -= 1
                fresh = await self._read_thumbnail(props.thumbnail if props else None)
                if fresh and len(fresh) > 100 and fresh != self._cached_thumb:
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
                "album": album,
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


class LyricsFetcher(QObject):
    lyrics_ready = pyqtSignal(str, list)

    def __init__(self):
        super().__init__()
        self._cache: dict[str, list[tuple[float, str]]] = {}
        self._in_flight: set[str] = set()
        self._lock = threading.Lock()
        self._lrc_re = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
        self._off_re = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)

    def _clean_title(self, title: str) -> str:
        t = re.sub(r"\s*[\(\[](?:feat\.?|ft\.?|with|remaster(?:ed)?|live|radio edit|deluxe|explicit|bonus).*?[\)\]]", "", title, flags=re.IGNORECASE)
        t = re.sub(r"\s*-\s*(?:remaster(?:ed)?|live|single|radio edit|acoustic|deluxe).*$", "", t, flags=re.IGNORECASE)
        return t.strip() or title.strip()

    def _clean_artist(self, artist: str) -> str:
        parts = re.split(r"[,;&/]| feat\.? | ft\.? ", artist, maxsplit=1, flags=re.IGNORECASE)
        return parts[0].strip() or artist.strip()

    def _parse_lrc(self, synced: str) -> list[tuple[float, str]]:
        rows: list[tuple[float, str]] = []
        off_s = 0.0
        for raw in synced.splitlines():
            om = self._off_re.search(raw)
            if om:
                try:
                    off_s = int(om.group(1)) / 1000.0
                except Exception:
                    pass
                continue
            matches = list(self._lrc_re.finditer(raw))
            if not matches:
                continue
            text = self._lrc_re.sub("", raw).strip()
            for m in matches:
                ts = max(0.0, int(m.group(1)) * 60.0 + float(m.group(2)) + off_s)
                rows.append((ts, text))
        rows.sort(key=lambda x: x[0])
        return rows

    def _http_json(self, url: str):
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Island/1.0.0 (https://github.com/MrNeoner/Island)"},
        )
        with urllib.request.urlopen(req, timeout=5.5) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def _fetch_sync(self, track_key: str, title: str, artist: str, duration: int, album: str = ""):
        lines: list[tuple[float, str]] = []
        try:
            q_title = self._clean_title(title)
            q_artist = self._clean_artist(artist)
            data = None
            attempts = []
            if album:
                p_alb = {"track_name": title, "artist_name": artist, "album_name": album}
                if duration > 0:
                    p_alb["duration"] = str(int(duration))
                attempts.append(p_alb)
            p_base = {"track_name": title, "artist_name": artist}
            if duration > 0:
                p_base["duration"] = str(int(duration))
            attempts.append(p_base)
            if q_title != title or q_artist != artist:
                p_cln = {"track_name": q_title, "artist_name": q_artist}
                if duration > 0:
                    p_cln["duration"] = str(int(duration))
                attempts.append(p_cln)

            for params in attempts:
                try:
                    cand = self._http_json("https://lrclib.net/api/get?" + urllib.parse.urlencode(params))
                    if cand and isinstance(cand, dict) and cand.get("syncedLyrics"):
                        data = cand
                        break
                except Exception:
                    pass

            if data and isinstance(data, dict) and data.get("syncedLyrics"):
                lines = self._parse_lrc(data["syncedLyrics"])

            if not lines:
                sq = urllib.parse.urlencode({"q": f"{q_artist} {q_title}".strip()})
                try:
                    arr = self._http_json(f"https://lrclib.net/api/search?{sq}")
                except Exception:
                    arr = None
                if isinstance(arr, list):
                    best = None
                    best_score = 9999.0
                    qa_low = q_artist.lower()
                    for item in arr:
                        if not isinstance(item, dict) or not item.get("syncedLyrics"):
                            continue
                        idur = float(item.get("duration") or 0)
                        diff = abs(idur - duration) if (duration > 0 and idur > 0) else 0.0
                        if duration > 0 and idur > 0 and diff > 4.5:
                            continue
                        ia = (item.get("artistName") or "").lower()
                        art_pen = 0.0 if (not qa_low or qa_low in ia or ia in qa_low) else 3.0
                        score = diff + art_pen
                        if score < best_score:
                            best_score = score
                            best = item
                    if best and best.get("syncedLyrics"):
                        lines = self._parse_lrc(best["syncedLyrics"])
        except Exception:
            lines = []

        with self._lock:
            self._cache[track_key] = lines
            self._in_flight.discard(track_key)
        self.lyrics_ready.emit(track_key, lines)

    def fetch(self, track_key: str, title: str, artist: str, duration: int, album: str = ""):
        if not title:
            return
        with self._lock:
            if track_key in self._cache:
                cached = self._cache[track_key]
                self.lyrics_ready.emit(track_key, cached)
                return
            if track_key in self._in_flight:
                return
            self._in_flight.add(track_key)
        threading.Thread(
            target=self._fetch_sync,
            args=(track_key, title, artist, duration, album),
            daemon=True,
        ).start()


_CHIME_CACHE: dict[bool, bytes] = {}


def _build_chime_wav(soft: bool = False) -> bytes:
    cached = _CHIME_CACHE.get(soft)
    if cached is not None:
        return cached
    sr = 22050
    dur = 1.35 if not soft else 1.15
    n_samples = int(sr * dur)
    notes = (
        [(523.25, 0.00, 0.55), (659.25, 0.14, 0.50), (783.99, 0.28, 0.45), (1046.50, 0.42, 0.42)]
        if not soft else
        [(440.00, 0.00, 0.48), (554.37, 0.16, 0.44), (659.25, 0.32, 0.42)]
    )
    buf = bytearray()
    for i in range(n_samples):
        t = i / sr
        val = 0.0
        for freq, start, amp in notes:
            if t >= start:
                dt = t - start
                atk = min(1.0, dt / 0.012)
                env = atk * math.exp(-dt * 4.4)
                val += amp * env * (0.72 * math.sin(2.0 * math.pi * freq * dt) + 0.22 * math.sin(2.0 * math.pi * freq * 2.0 * dt) + 0.06 * math.sin(2.0 * math.pi * freq * 3.0 * dt))
        s = max(-1.0, min(1.0, val * 0.55))
        buf += struct.pack("<h", int(s * 32767))
    data_sz = len(buf)
    hdr = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + data_sz, b"WAVE", b"fmt ", 16, 1, 1, sr, sr * 2, 2, 16, b"data", data_sz)
    wav = hdr + bytes(buf)
    _CHIME_CACHE[soft] = wav
    return wav


def play_island_chime(soft: bool = False):
    try:
        wav = _build_chime_wav(soft)
        def _play():
            try:
                winsound.PlaySound(wav, winsound.SND_MEMORY)
            except Exception:
                pass
        threading.Thread(target=_play, daemon=True).start()
    except Exception:
        pass


class MicController:
    def __init__(self):
        self._vol = None
        self._init()

    def _init(self):
        try:
            mic = AudioUtilities.GetMicrophone()
            if mic is not None:
                iface = mic.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                self._vol = iface.QueryInterface(IAudioEndpointVolume)
        except Exception:
            self._vol = None

    def is_muted(self) -> bool:
        if self._vol is None:
            self._init()
        if self._vol is None:
            return False
        try:
            return bool(self._vol.GetMute())
        except Exception:
            self._vol = None
            return False

    def toggle_mute(self) -> bool:
        if self._vol is None:
            self._init()
        if self._vol is None:
            return False
        try:
            nxt = not bool(self._vol.GetMute())
            self._vol.SetMute(int(nxt), None)
            return nxt
        except Exception:
            self._vol = None
            return False


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _fast_running_exes() -> set[str]:
    names: set[str] = set()
    k32 = ctypes.windll.kernel32
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snap == -1 or snap == ctypes.c_void_p(-1).value:
        return names
    try:
        pe = _PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if k32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                if pe.szExeFile:
                    names.add(pe.szExeFile.lower())
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        k32.CloseHandle(snap)
    return names


def check_privacy_devices() -> tuple[bool, bool]:
    running_exes = None
    def _cap_active(cap: str) -> bool:
        nonlocal running_exes
        base = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{cap}"
        for sub in ("", r"\NonPackaged"):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + sub) as k:
                    i = 0
                    while True:
                        try:
                            name = winreg.EnumKey(k, i)
                            i += 1
                        except OSError:
                            break
                        if name == "NonPackaged":
                            continue
                        try:
                            with winreg.OpenKey(k, name) as sk:
                                st, _ = winreg.QueryValueEx(sk, "LastUsedTimeStart")
                                sp, _ = winreg.QueryValueEx(sk, "LastUsedTimeStop")
                                if int(st) > 0 and int(sp) == 0:
                                    if sub == r"\NonPackaged":
                                        exe = os.path.basename(name.replace("#", "\\")).lower()
                                        if running_exes is None:
                                            running_exes = _fast_running_exes()
                                        if exe in running_exes:
                                            return True
                                    else:
                                        return True
                        except OSError:
                            pass
            except OSError:
                pass
        return False
    return _cap_active("microphone"), _cap_active("webcam")


_JP_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")
_CYR_CHAR_RE = re.compile(r"[\u0400-\u04ff]")


class LyricsTranslator(QObject):
    translated_ready = pyqtSignal(str, str, dict)

    def __init__(self):
        super().__init__()
        self._cache: dict[tuple[str, str], dict[str, str]] = {}
        self._in_flight: set[tuple[str, str]] = set()
        self._lock = threading.Lock()

    def _tr_chunk(self, lines: list[str], mode: str) -> list[str]:
        if not lines:
            return []
        if mode == "romaji":
            joined = " ||| ".join(lines)
            url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode({
                "client": "gtx", "sl": "ja", "tl": "en", "dt": "rm", "q": joined,
            })
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=7.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            rm_text = ""
            if isinstance(data, list) and data and isinstance(data[0], list):
                for seg in data[0]:
                    if isinstance(seg, list) and len(seg) >= 4 and seg[3]:
                        rm_text += str(seg[3])
            if not rm_text:
                return []
            parts = [s.strip() for s in re.split(r"\s*\|\s*\|\s*\|\s*", rm_text)]
            if len(parts) == len(lines):
                return parts
            out = []
            for single in lines:
                try:
                    u1 = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode({
                        "client": "gtx", "sl": "ja", "tl": "en", "dt": "rm", "q": single,
                    })
                    r1 = urllib.request.Request(u1, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(r1, timeout=5.0) as resp1:
                        d1 = json.loads(resp1.read().decode("utf-8", errors="ignore"))
                    s_rm = ""
                    if isinstance(d1, list) and d1 and isinstance(d1[0], list):
                        for seg in d1[0]:
                            if isinstance(seg, list) and len(seg) >= 4 and seg[3]:
                                s_rm += str(seg[3])
                    out.append(s_rm.strip())
                except Exception:
                    out.append("")
            return out
        joined = "\n".join(lines)
        url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode({
            "client": "gtx", "sl": "auto", "tl": "ru", "dt": "t", "q": joined,
        })
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=7.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        tr_text = ""
        if isinstance(data, list) and data and isinstance(data[0], list):
            for seg in data[0]:
                if isinstance(seg, list) and seg and seg[0]:
                    tr_text += str(seg[0])
        return tr_text.splitlines() if tr_text else []

    def translate_async(self, track_key: str, mode: str, lines: list[tuple[float, str]]):
        if mode not in ("ru", "romaji") or not track_key or not lines:
            return
        ck = (track_key, mode)
        with self._lock:
            if ck in self._cache:
                self.translated_ready.emit(track_key, mode, self._cache[ck])
                return
            if ck in self._in_flight:
                return
            self._in_flight.add(ck)

        uniq: list[str] = []
        seen: set[str] = set()
        for _, txt in lines:
            t = (txt or "").strip()
            if not t or t in seen:
                continue
            if mode == "romaji" and not _JP_CHAR_RE.search(t):
                continue
            if mode == "ru" and _CYR_CHAR_RE.search(t) and not _JP_CHAR_RE.search(t):
                continue
            seen.add(t)
            uniq.append(t)

        def worker():
            mapping: dict[str, str] = {}
            try:
                batch: list[str] = []
                b_len = 0
                for line in uniq:
                    if batch and b_len + len(line) > 1200:
                        res = self._tr_chunk(batch, mode)
                        for src, dst in zip(batch, res):
                            d = dst.strip()
                            if d and d.lower() != src.lower():
                                mapping[src] = d
                        batch = []
                        b_len = 0
                    batch.append(line)
                    b_len += len(line) + 1
                if batch:
                    res = self._tr_chunk(batch, mode)
                    for src, dst in zip(batch, res):
                        d = dst.strip()
                        if d and d.lower() != src.lower():
                            mapping[src] = d
            except Exception:
                pass
            with self._lock:
                self._cache[ck] = mapping
                self._in_flight.discard(ck)
            self.translated_ready.emit(track_key, mode, mapping)

        threading.Thread(target=worker, daemon=True).start()


class WeatherFetcher(QObject):
    weather_ready = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._busy = False
        self._lat = None
        self._lon = None
        self._city_resolved = ""
        self._last_city_query = ""

    def _get_json(self, url: str, timeout: float = 6.0):
        req = urllib.request.Request(url, headers={"User-Agent": "Island/1.3.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def fetch_async(self, custom_city: str = ""):
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._run, args=(custom_city.strip(),), daemon=True).start()

    def _run(self, custom_city: str):
        try:
            if custom_city != self._last_city_query:
                self._lat = None
                self._lon = None
                self._last_city_query = custom_city
            if self._lat is None or self._lon is None:
                if custom_city:
                    g_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": custom_city, "count": "1", "format": "json"})
                    gd = self._get_json(g_url)
                    res = (gd or {}).get("results") or []
                    if res:
                        self._lat = float(res[0]["latitude"])
                        self._lon = float(res[0]["longitude"])
                        self._city_resolved = str(res[0].get("name") or custom_city)
                if self._lat is None or self._lon is None:
                    for geo_url in ("http://ip-api.com/json/?fields=status,lat,lon,city", "https://ipapi.co/json/"):
                        try:
                            gd = self._get_json(geo_url, timeout=5.0)
                            if isinstance(gd, dict):
                                lat = gd.get("lat") if "lat" in gd else gd.get("latitude")
                                lon = gd.get("lon") if "lon" in gd else gd.get("longitude")
                                if lat is not None and lon is not None:
                                    self._lat = float(lat)
                                    self._lon = float(lon)
                                    self._city_resolved = str(gd.get("city") or "")
                                    break
                        except Exception:
                            pass
            if self._lat is None or self._lon is None:
                return
            w_url = (
                "https://api.open-meteo.com/v1/forecast?"
                + urllib.parse.urlencode({
                    "latitude": f"{self._lat:.4f}",
                    "longitude": f"{self._lon:.4f}",
                    "current": "temperature_2m,weather_code,is_day",
                })
            )
            wd = self._get_json(w_url)
            cur = (wd or {}).get("current") or {}
            if "temperature_2m" in cur:
                self.weather_ready.emit({
                    "temp": int(round(float(cur["temperature_2m"]))),
                    "code": int(cur.get("weather_code", 0)),
                    "is_day": bool(cur.get("is_day", 1)),
                    "city": self._city_resolved,
                })
        except Exception:
            pass
        finally:
            self._busy = False


class CoverFallbackFetcher(QObject):
    cover_ready = pyqtSignal(str, bytes)
    meta_ready = pyqtSignal(str, dict)

    def __init__(self):
        super().__init__()
        self._cache: dict[str, bytes] = {}
        self._meta_cache: dict[str, dict] = {}
        self._in_flight: set[str] = set()
        self._lock = threading.Lock()

    def _norm(self, s: str) -> str:
        return re.sub(r"[^a-zа-яё0-9]+", " ", (s or "").lower()).strip()

    def _matches(self, want_title: str, want_artist: str, got_title: str, got_artist: str) -> bool:
        wt = self._norm(want_title)
        wa = self._norm(want_artist)
        gt = self._norm(got_title)
        ga = self._norm(got_artist)
        if not wt or not gt:
            return False
        t_ok = (wt in gt) or (gt in wt)
        if not t_ok:
            return False
        if not wa:
            return True
        a_toks = [x for x in wa.split() if len(x) >= 2]
        if not a_toks:
            return True
        return any(tok in ga for tok in a_toks) or (ga in wa)

    def _http_bytes(self, url: str) -> bytes:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Island/1.0.0"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if resp.status != 200:
                return b""
            return resp.read()

    def _fetch_sync(self, track_key: str, title: str, artist: str, need_bytes: bool = True):
        raw = b""
        meta = {}
        try:
            q = f"{artist} {title}".strip()
            img_url = ""

            try:
                dz_url = "https://api.deezer.com/search?" + urllib.parse.urlencode({"q": q, "limit": "5"})
                dz = json.loads(self._http_bytes(dz_url).decode("utf-8", errors="ignore"))
                for item in dz.get("data", []):
                    if self._matches(title, artist, item.get("title", ""), item.get("artist", {}).get("name", "")):
                        alb = item.get("album") or {}
                        art = item.get("artist") or {}
                        img_url = alb.get("cover_medium") or alb.get("cover_big") or ""
                        aid = alb.get("id")
                        meta = {
                            "cover_url": img_url,
                            "album_name": (alb.get("title") or "").strip(),
                            "track_url": (item.get("link") or "").strip(),
                            "album_url": f"https://www.deezer.com/album/{aid}" if aid else "",
                            "artist_url": (art.get("link") or "").strip(),
                        }
                        if img_url or meta.get("track_url"):
                            break
            except Exception:
                pass

            if not img_url:
                try:
                    it_url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({"term": q, "entity": "song", "limit": "5"})
                    it = json.loads(self._http_bytes(it_url).decode("utf-8", errors="ignore"))
                    for item in it.get("results", []):
                        if self._matches(title, artist, item.get("trackName", ""), item.get("artistName", "")):
                            u = item.get("artworkUrl100") or ""
                            if u:
                                img_url = u.replace("100x100", "300x300")
                            meta = {
                                "cover_url": img_url,
                                "album_name": (item.get("collectionName") or "").strip(),
                                "track_url": (item.get("trackViewUrl") or "").strip(),
                                "album_url": (item.get("collectionViewUrl") or "").strip(),
                                "artist_url": (item.get("artistViewUrl") or "").strip(),
                            }
                            if img_url:
                                break
                except Exception:
                    pass

            if meta:
                with self._lock:
                    self._meta_cache[track_key] = meta
                self.meta_ready.emit(track_key, meta)
            if img_url and need_bytes:
                data = self._http_bytes(img_url)
                if data and len(data) > 100:
                    raw = data
        except Exception:
            raw = b""

        with self._lock:
            if need_bytes:
                self._cache[track_key] = raw
            if track_key not in self._meta_cache:
                self._meta_cache[track_key] = {}
            self._in_flight.discard(track_key)
        if need_bytes and raw:
            self.cover_ready.emit(track_key, raw)

    def fetch_url(self, track_key: str, img_url: str):
        if not img_url:
            return
        with self._lock:
            if track_key in self._cache and self._cache[track_key]:
                self.cover_ready.emit(track_key, self._cache[track_key])
                return
            u_key = f"u:{track_key}"
            if u_key in self._in_flight:
                return
            self._in_flight.add(u_key)

        def worker():
            raw = b""
            try:
                data = self._http_bytes(img_url)
                if data and len(data) > 100:
                    raw = data
            except Exception:
                raw = b""
            with self._lock:
                if raw:
                    self._cache[track_key] = raw
                self._in_flight.discard(u_key)
            if raw:
                self.cover_ready.emit(track_key, raw)

        threading.Thread(target=worker, daemon=True).start()

    def fetch(self, track_key: str, title: str, artist: str, need_bytes: bool = True):
        if not title:
            return
        with self._lock:
            if need_bytes and track_key in self._cache and self._cache[track_key]:
                self.cover_ready.emit(track_key, self._cache[track_key])
                m = self._meta_cache.get(track_key)
                if m:
                    self.meta_ready.emit(track_key, m)
                return
            if not need_bytes and track_key in self._meta_cache:
                m = self._meta_cache[track_key]
                if m:
                    self.meta_ready.emit(track_key, m)
                return
            if track_key in self._in_flight:
                return
            self._in_flight.add(track_key)
        threading.Thread(
            target=self._fetch_sync,
            args=(track_key, title, artist, True),
            daemon=True,
        ).start()


class UpdateChecker(QObject):
    result_ready = pyqtSignal(dict)
    download_progress = pyqtSignal(int)
    download_finished = pyqtSignal(bool, str)

    def __init__(self, current_version: str = APP_VERSION, repo: str = GITHUB_REPO):
        super().__init__()
        self.current_version = current_version
        self.repo = repo
        self._busy = False
        self._downloading = False

    def _ver_tuple(self, s: str) -> tuple:
        nums = re.findall(r"\d+", s or "")
        return tuple(int(x) for x in nums[:3]) if nums else (0, 0, 0)

    def check_async(self):
        if self._busy:
            return
        self._busy = True

        def worker():
            default_dl = f"https://github.com/{self.repo}/releases/latest/download/Island_Setup.exe"
            res = {"ok": False, "has_update": False, "latest": "", "url": f"https://github.com/{self.repo}/releases", "asset_url": default_dl}
            try:
                req = urllib.request.Request(
                    f"https://api.github.com/repos/{self.repo}/releases/latest",
                    headers={"User-Agent": f"Island/{self.current_version}", "Accept": "application/vnd.github+json"},
                )
                with urllib.request.urlopen(req, timeout=6.0) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                        tag = str(data.get("tag_name") or "").strip()
                        html_url = str(data.get("html_url") or res["url"]).strip()
                        asset_url = default_dl
                        for a in data.get("assets") or []:
                            if isinstance(a, dict) and str(a.get("name", "")).lower().endswith(".exe"):
                                dl = str(a.get("browser_download_url") or "").strip()
                                if dl:
                                    asset_url = dl
                                    break
                        has_upd = self._ver_tuple(tag) > self._ver_tuple(self.current_version)
                        res = {"ok": True, "has_update": has_upd, "latest": tag or f"v{self.current_version}", "url": html_url, "asset_url": asset_url}
            except Exception:
                pass
            self._busy = False
            self.result_ready.emit(res)

        threading.Thread(target=worker, daemon=True).start()

    def download_and_install_async(self, url: str):
        if self._downloading or not url:
            return
        self._downloading = True

        def worker():
            setup_path = os.path.join(DATA_DIR, "Island_Setup_update.exe")
            try:
                req = urllib.request.Request(url, headers={"User-Agent": f"Island/{self.current_version}"})
                with urllib.request.urlopen(req, timeout=45.0) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    last_pct = -1
                    with open(setup_path, "wb") as f:
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            f.write(chunk)
                            done += len(chunk)
                            if total > 0:
                                pct = min(100, int(done * 100 / total))
                                if pct != last_pct:
                                    last_pct = pct
                                    self.download_progress.emit(pct)
                self.download_progress.emit(100)
                exe_target = sys.executable if IS_FROZEN else os.path.join(EXE_DIR, "Island.exe")
                bat_path = os.path.join(DATA_DIR, "island_apply_update.cmd")
                bat_body = (
                    "@echo off\r\n"
                    f"start \"\" /wait \"{setup_path}\" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS\r\n"
                    f"del /f /q \"{setup_path}\" >nul 2>&1\r\n"
                    f"if exist \"{exe_target}\" start \"\" \"{exe_target}\"\r\n"
                    "del /f /q \"%~f0\" >nul 2>&1\r\n"
                )
                with open(bat_path, "w", encoding="utf-8") as bf:
                    bf.write(bat_body)
                subprocess.Popen(
                    ["cmd.exe", "/c", bat_path],
                    creationflags=0x08000000 | 0x00000008,
                    close_fds=True,
                )
                self._downloading = False
                self.download_finished.emit(True, "")
            except Exception as exc:
                self._downloading = False
                self.download_finished.emit(False, str(exc))

        threading.Thread(target=worker, daemon=True).start()


class EdgePeekTab(QWidget):
    def __init__(self, island):
        super().__init__()
        self.island = island
        self._hovered = False
        self._hover_t = 0.0
        self._show_t = 0.0
        self._hiding = False
        self._last_t = time.monotonic()
        self.setWindowTitle("Island")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(96, 15)
        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.timeout.connect(self._anim_tick)

    def showEvent(self, event):
        super().showEvent(event)
        disable_win11_dwm_border(int(self.winId()))

    def _start_anim(self):
        self._last_t = time.monotonic()
        if not self._anim_timer.isActive():
            self._anim_timer.start(16)

    def show_top(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.geometry()
            self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y())
        self._hovered = False
        self._hover_t = 0.0
        self._hiding = False
        self._show_t = 0.0
        self.show()
        self.raise_()
        self._start_anim()
        self.update()

    def hide_smooth(self):
        if not self.isVisible():
            self._anim_timer.stop()
            return
        self._hiding = True
        self._hovered = False
        self._start_anim()

    def _anim_tick(self):
        now = time.monotonic()
        dt = clamp(now - self._last_t, 0.004, 0.033)
        self._last_t = now

        s_target = 0.0 if self._hiding else 1.0
        s_rate = 14.0 if self._hiding else 9.5
        self._show_t += (s_target - self._show_t) * (1.0 - math.exp(-s_rate * dt))
        if abs(s_target - self._show_t) < 0.005:
            self._show_t = s_target

        h_target = 1.0 if (self._hovered and not self._hiding) else 0.0
        self._hover_t += (h_target - self._hover_t) * (1.0 - math.exp(-10.5 * dt))
        if abs(h_target - self._hover_t) < 0.005:
            self._hover_t = h_target

        self.update()

        if self._hiding and self._show_t <= 0.01:
            self._hiding = False
            self._anim_timer.stop()
            self.hide()
            return

        if self._show_t == s_target and self._hover_t == h_target:
            self._anim_timer.stop()

    def enterEvent(self, event):
        self.island._remember_fg_window()
        self._hovered = True
        self._start_anim()

    def leaveEvent(self, event):
        self._hovered = False
        self._start_anim()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.hide_smooth()
            if self.island.unpinned_hidden:
                self.island._reveal_from_edge(expand=True)
            elif not self.island.isVisible():
                self.island._toggle_visibility()
        elif event.button() == Qt.MouseButton.RightButton:
            self.island.tray_popup.open_at_cursor()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = clamp(self._show_t, 0.0, 1.0)
        se = 1.0 - (1.0 - s) ** 3
        if se <= 0.01:
            p.end()
            return
        ht = clamp(self._hover_t, 0.0, 1.0)
        he = ht * ht * (3.0 - 2.0 * ht)

        w = lerp(64.0, 76.0, he)
        h = lerp(7.0, 9.5, he) * se
        x = (self.width() - w) * 0.5
        r = min(h, lerp(4.2, 5.2, he))
        path = QPainterPath()
        path.moveTo(x, 0.0)
        path.lineTo(x + w, 0.0)
        path.lineTo(x + w, max(0.0, h - r))
        path.quadTo(x + w, h, x + w - r, h)
        path.lineTo(x + r, h)
        path.quadTo(x, h, x, max(0.0, h - r))
        path.closeSubpath()

        fill_a = int(lerp(112.0, 162.0, he) * se)
        rim_a = int(lerp(142.0, 212.0, he) * se)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(150, 155, 165, fill_a))
        p.drawPath(path)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(245, 248, 255, rim_a), 1.0))
        p.drawPath(path)
        p.end()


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
        self.jp_font_key = cfg.get("jp_font", "auto")
        if self.jp_font_key not in JP_FONT_ORDER:
            self.jp_font_key = "auto"
        self.jp_font_family = load_jp_font(self.jp_font_key, self.font_family)
        apply_jp_substitution(self.font_family, self.jp_font_family)
        self.saved_theme = cfg.get("theme", "ceramic")
        self.theme_key = self.saved_theme if self.saved_theme in THEMES else "ceramic"
        self.pinned = bool(cfg.get("pinned", True))
        self.lyrics_enabled = bool(cfg.get("lyrics_enabled", False))
        self.lyrics_style = cfg.get("lyrics_style", "fill")
        if self.lyrics_style not in ("fill", "karaoke", "typewriter"):
            self.lyrics_style = "fill"
        self.lyrics_sub_mode = cfg.get("lyrics_sub_mode", "off")
        if self.lyrics_sub_mode not in ("off", "ru", "romaji"):
            self.lyrics_sub_mode = "off"
        self.privacy_indicator_enabled = bool(cfg.get("privacy_indicator_enabled", True))
        try:
            self.lyrics_offset = clamp(float(cfg.get("lyrics_offset", 0.0)), -3.0, 3.0)
        except Exception:
            self.lyrics_offset = 0.0
        self.ascii_bg = cfg.get("ascii_bg", "clouds")
        if self.ascii_bg not in ("clouds", "waves", "sakura", "stars", "off"):
            self.ascii_bg = "clouds"
        self.cover_theme_enabled = bool(cfg.get("cover_theme_enabled", False))
        self.auto_check_updates = bool(cfg.get("auto_check_updates", True))
        self.weather_enabled = bool(cfg.get("weather_enabled", True))
        self.weather_city = str(cfg.get("weather_city", "") or "").strip()
        self.weather_data = None
        self._cover_palette = None
        self._ascii_font = QFont(activate_font_family("JetBrains Mono"))
        self._ascii_font.setPointSizeF(6.5)
        self._ascii_font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self._ascii_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        self._ascii_glyph_key = None
        self._ascii_cloud_tiles: list[QPixmap] = []
        self._ascii_wave_tiles: list[QPixmap] = []
        self._ascii_layer_pm = QPixmap(int(self.EXPANDED_W), int(self.EXPANDED_H))
        self._ascii_layer_pm.fill(Qt.GlobalColor.transparent)
        self._ascii_last_render = -1.0
        self._ascii_last_h = 0
        self.discord_app_id = str(cfg.get("discord_app_id", "")).strip()
        self.discord_rpc_enabled = bool(cfg.get("discord_rpc_enabled", False) and self.discord_app_id)
        self.lang = cfg.get("lang", "ru")
        if self.lang not in STRINGS:
            self.lang = "ru"
        self.hide_hint_dismissed = bool(cfg.get("hide_hint_dismissed", False))
        self.unpinned_hidden = False
        self._unpin_anim_hiding = False
        self._reveal_t = 1.0
        self._last_win_opacity = 1.0
        self._last_clock_str = ""
        self._edge_hold_start = None
        self._popup_ref = None
        self._hint_toast = None
        self.auto_hide_fs = False

        self.setWindowTitle("Island")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.resize(self.WIN_W, self.WIN_H)
        self._recenter()
        disable_win11_dwm_border(int(self.winId()))

        self.expanded = False
        self._expanded_at = 0.0
        self._was_mouse_down = False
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
        self.bar_hover_ratio = 0.0
        self.bar_hit_rect = QRectF()

        self.timer_total = 25 * 60
        self.timer_remaining = 25 * 60.0
        self.timer_running = False
        self.timer_last_tick = time.monotonic()
        self.timer_finished_flash = 0.0
        self.timer_submode = "timer"
        self.sw_elapsed = 0.0
        self.sw_running = False
        self.sw_last_tick = time.monotonic()
        self.sw_laps: list[float] = []
        self.btn_t_seg_timer = QRectF()
        self.btn_t_seg_sw = QRectF()
        self.btn_sw_lap = QRectF()
        self.timer_alert_until = 0.0
        self.timer_alert_text = ""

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
        self.btn_music_lyrics_rect = QRectF()
        self.btn_mic_compact_rect = QRectF()
        self.btn_mic_exp_rect = QRectF()
        self.music_lyrics_view = False
        self._music_lyr_t = 0.0
        self._lyric_scroll_y = 0.0
        self._exp_lyric_rects: list[tuple[QRectF, float]] = []
        self._lyric_subs: dict[str, str] = {}
        self.mic_ctrl = MicController()
        self.mic_active = False
        self.cam_active = False
        self.mic_muted = False
        self.media_liked = False
        self._last_sp_sync_key = ""
        self.spotify = SpotifyBridge(load_config, save_config)
        self.spotify.state_synced.connect(self._on_spotify_synced)
        self.lyrics_fetcher = LyricsFetcher()
        self.lyrics_fetcher.lyrics_ready.connect(self._on_lyrics_ready)
        self.lyrics_translator = LyricsTranslator()
        self.lyrics_translator.translated_ready.connect(self._on_lyrics_translated)
        self.weather_fetcher = WeatherFetcher()
        self.weather_fetcher.weather_ready.connect(self._on_weather_ready)
        self.weather_timer = QTimer(self)
        self.weather_timer.timeout.connect(self._refresh_weather)
        self.weather_timer.start(20 * 60 * 1000)
        if self.weather_enabled:
            QTimer.singleShot(2200, self._refresh_weather)
        self.cover_fetcher = CoverFallbackFetcher()
        self.cover_fetcher.cover_ready.connect(self._on_fallback_cover)
        self.cover_fetcher.meta_ready.connect(self._on_cover_meta_ready)
        self._cover_track_key = ""
        self._cover_fallback_req_key = ""
        self._rpc_meta: dict[str, str] = {}
        self.discord_rpc = DiscordRPCBridge(app_id=self.discord_app_id, enabled=self.discord_rpc_enabled)
        self.updater = UpdateChecker(APP_VERSION, GITHUB_REPO)
        self.last_update_info = None
        self.updater.result_ready.connect(self._on_update_checked)
        self.updater.download_progress.connect(self._on_update_progress)
        self.updater.download_finished.connect(self._on_update_finished)
        if self.auto_check_updates:
            QTimer.singleShot(8000, self.updater.check_async)
        self._lyric_track_key = ""
        self._lyric_lines: list[tuple[float, str]] = []
        self._lyric_track_started_at = 0.0
        self._lyric_dock_t = 0.0
        self._lyric_cur_idx = -1
        self._lyric_cur_text = ""
        self._lyric_prev_text = ""
        self._lyric_wrapped: list[str] = []
        self._lyric_line_t = 1.0
        self._lyric_type_t = 1.0
        self._lyric_type_dur = 0.7
        self._lyric_line_start_pos = 0.0
        self._lyric_vocal_s = 0.45
        self._lyric_pill_w = self.COMPACT_W
        self._lyric_pill_h = self.COMPACT_H
        self.tray_popup = CustomTrayPopup(self)
        self.peek_tab = EdgePeekTab(self)
        self.settings_win = None
        self.welcome_win = None
        if not cfg.get("onboarding_done", False):
            QTimer.singleShot(900, self.open_welcome_guide)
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

        self._last_frame_time = time.monotonic()
        self._cur_interval_ms = 16
        self.anim_timer = QTimer(self)
        self.anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.anim_timer.timeout.connect(self._tick)
        self.anim_timer.start(16)

        psutil.cpu_percent(interval=None)
        self.sys_timer = QTimer(self)
        self.sys_timer.timeout.connect(self._periodic_1hz)
        self.sys_timer.start(850)

        self.edge_timer = QTimer(self)
        self.edge_timer.timeout.connect(self._check_top_edge_hold)

        self._setup_tray()
        self._bound_screen = None
        self._bind_screen_signals()
        QTimer.singleShot(1200, self._recenter)
        QTimer.singleShot(3500, self._recenter)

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
        f = QFont()
        if self.jp_font_family:
            f.setFamilies([self.font_family, self.jp_font_family])
        else:
            f.setFamily(self.font_family)
        f.setPointSizeF(max(6.0, pt * scale))
        f.setWeight(weight)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        return f

    def _th(self) -> dict:
        base = THEMES[self.theme_key]
        if self.cover_theme_enabled and self._cover_palette and self.cover_pixmap is not None:
            merged = dict(base)
            merged.update(self._cover_palette)
            return merged
        return base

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
        self._expanded_at = 0.0
        self._was_mouse_down = False
        self.expand_t = 0.0
        self.expand_vel = 0.0
        self._reveal_t = 0.0
        self.hide_offset = -68.0
        self.is_hovered = False
        self._last_win_opacity = 0.0
        self.setWindowOpacity(0.0)
        self.hide()
        self.anim_timer.stop()
        self.sys_timer.stop()
        self.audio_worker.set_active(False)
        self.worker.set_paused(True)
        self._edge_hold_start = None
        self.edge_timer.start(100)
        if not self.peek_tab.isVisible():
            self.peek_tab.show_top()
        QTimer.singleShot(250, _trim_memory)

    def _reveal_from_edge(self, expand: bool = True):
        self.peek_tab.hide_smooth()
        self.edge_timer.stop()
        self._edge_hold_start = None
        self._unpin_anim_hiding = False
        self.unpinned_hidden = False
        self.expand_t = 0.0
        self.expand_vel = 0.0
        self.expanded = False
        self._reveal_t = 0.0
        self.hide_offset = -68.0
        self._last_win_opacity = 0.0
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
                    self._expanded_at = time.monotonic()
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
            if self.cover_theme_enabled and self.cover_pixmap is not None:
                self._build_cover_palette(self.accent_color)
            self._ascii_glyph_key = None
            cfg = load_config()
            cfg["theme"] = key
            save_config(cfg)
            self._rebuild_tray_menu()
            self._wake_fast()
            self.update()

    def set_font_family(self, fam: str):
        if fam in self.available_fonts:
            self.font_family = activate_font_family(fam)
            self.jp_font_family = load_jp_font(self.jp_font_key, self.font_family)
            apply_jp_substitution(self.font_family, self.jp_font_family)
            cfg = load_config()
            cfg["font"] = fam
            save_config(cfg)
            self._rebuild_tray_menu()
            self._wake_fast()
            self.update()

    def set_jp_font(self, jp_key: str):
        if jp_key in JP_FONT_ORDER:
            self.jp_font_key = jp_key
            self.jp_font_family = load_jp_font(jp_key, self.font_family)
            apply_jp_substitution(self.font_family, self.jp_font_family)
            cfg = load_config()
            cfg["jp_font"] = jp_key
            save_config(cfg)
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

    def _bind_screen_signals(self):
        app = QApplication.instance()
        if app is not None:
            try:
                app.primaryScreenChanged.connect(self._on_screen_changed)
                app.screenAdded.connect(self._on_screen_changed)
                app.screenRemoved.connect(self._on_screen_changed)
            except Exception:
                pass
        self._bind_primary_screen(QApplication.primaryScreen())

    def _bind_primary_screen(self, screen):
        if self._bound_screen is screen:
            return
        if self._bound_screen is not None:
            try:
                self._bound_screen.geometryChanged.disconnect(self._recenter)
                self._bound_screen.logicalDotsPerInchChanged.disconnect(self._recenter)
            except Exception:
                pass
        self._bound_screen = screen
        if screen is not None:
            try:
                screen.geometryChanged.connect(self._recenter)
                screen.logicalDotsPerInchChanged.connect(self._recenter)
            except Exception:
                pass

    def _on_screen_changed(self, *_args):
        self._bind_primary_screen(QApplication.primaryScreen())
        self._recenter()
        QTimer.singleShot(250, self._recenter)

    def _recenter(self, *_args):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.geometry()
            x = geo.x() + (geo.width() - self.WIN_W) // 2
            y = geo.y() + self.TOP_MARGIN
            if self.x() != x or self.y() != y:
                self.move(x, y)
            if hasattr(self, "peek_tab") and self.peek_tab.isVisible():
                px = geo.x() + (geo.width() - self.peek_tab.width()) // 2
                py = geo.y()
                if self.peek_tab.x() != px or self.peek_tab.y() != py:
                    self.peek_tab.move(px, py)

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

    def open_welcome_guide(self):
        if self.welcome_win is None:
            self.welcome_win = WelcomeGuideWindow(self, load_config, save_config)
        self.welcome_win.open_guide()

    def _on_spotify_synced(self, data: dict):
        if "liked" in data:
            self.media_liked = bool(data["liked"])
        if data.get("shuffle") is not None:
            self.media["shuffle"] = bool(data["shuffle"])
        if data.get("repeat") in ("off", "list", "track"):
            self.media["repeat"] = data["repeat"]
        for k in ("cover_url", "album_name", "track_url", "album_url", "artist_url"):
            if data.get(k):
                self._rpc_meta[k] = data[k]
        if self.cover_pixmap is None and data.get("cover_url") and self._cover_track_key:
            self.cover_fetcher.fetch_url(self._cover_track_key, data["cover_url"])
        self._push_discord_rpc()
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
            self.peek_tab.show_top()
        else:
            self.peek_tab.hide_smooth()
            self.worker.set_paused(False)
            self.audio_worker.set_active(self.media.get("status") == "Playing")
            self.sys_timer.start(850)
            self._last_frame_time = time.monotonic()
            self.anim_timer.start(16)
            self.show()
            self.raise_()
        self._rebuild_tray_menu()

    def quit_app(self):
        self.peek_tab.hide()
        self.discord_rpc.stop()
        self.audio_worker.stop()
        self.worker.stop()
        self.tray.hide()
        QApplication.quit()

    def toggle_expanded(self):
        self.expanded = not self.expanded
        self._wake_fast()
        if self.expanded:
            self._expanded_at = time.monotonic()
            self.activateWindow()
            self.raise_()

    def _remember_fg_window(self):
        try:
            fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
            if not fg:
                return
            own = {int(self.winId())}
            if hasattr(self, "peek_tab") and self.peek_tab:
                own.add(int(self.peek_tab.winId()))
            if hasattr(self, "tray_popup") and self.tray_popup:
                own.add(int(self.tray_popup.winId()))
            if self.settings_win is not None:
                own.add(int(self.settings_win.winId()))
            if fg not in own:
                self._prev_fg_hwnd = fg
        except Exception:
            pass

    def _periodic_1hz(self):
        self._recenter()
        self._remember_fg_window()
        if self.expanded and self.mode == "system":
            self._sample_system()
        if self.privacy_indicator_enabled:
            self._priv_tick = (getattr(self, "_priv_tick", 0) + 1) % 3
            if self._priv_tick == 1 and not getattr(self, "_priv_busy", False):
                self._priv_busy = True
                def _bg_priv():
                    try:
                        ma, ca = check_privacy_devices()
                        mm = self.mic_ctrl.is_muted() if ma else False
                        if ma != self.mic_active or ca != self.cam_active or mm != self.mic_muted:
                            self.mic_active = ma
                            self.cam_active = ca
                            self.mic_muted = mm
                            QTimer.singleShot(0, self.update)
                    except Exception:
                        pass
                    finally:
                        self._priv_busy = False
                threading.Thread(target=_bg_priv, daemon=True).start()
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

    def toggle_lyrics(self):
        self.lyrics_enabled = not self.lyrics_enabled
        cfg = load_config()
        cfg["lyrics_enabled"] = self.lyrics_enabled
        save_config(cfg)
        if self.lyrics_enabled and self.media.get("hasSession"):
            title = (self.media.get("title") or "").strip()
            artist = (self.media.get("artist") or "").strip()
            album = (self.media.get("album") or "").strip()
            dur = int(self.media.get("duration") or 0)
            key = f"{title}|{artist}"
            self._lyric_track_key = key
            self._lyric_track_started_at = time.monotonic() - 1.5
            if title:
                self.lyrics_fetcher.fetch(key, title, artist, dur, album)
        elif not self.lyrics_enabled:
            self._lyric_cur_idx = -1
            self._lyric_cur_text = ""
            self._lyric_prev_text = ""
            self._lyric_wrapped = []
        self._wake_fast()
        self.update()

    def set_lyrics_style(self, style: str):
        if style not in ("fill", "karaoke", "typewriter") or style == self.lyrics_style:
            return
        self.lyrics_style = style
        cfg = load_config()
        cfg["lyrics_style"] = style
        save_config(cfg)
        self._wake_fast()
        self.update()

    def set_lyrics_offset(self, offset_s: float):
        val = round(clamp(float(offset_s), -3.0, 3.0), 2)
        if abs(val - self.lyrics_offset) < 0.001:
            return
        self.lyrics_offset = val
        cfg = load_config()
        cfg["lyrics_offset"] = val
        save_config(cfg)
        self._wake_fast()
        self.update()

    def set_lyrics_sub_mode(self, mode: str):
        if mode not in ("off", "ru", "romaji") or mode == self.lyrics_sub_mode:
            return
        self.lyrics_sub_mode = mode
        self._lyric_subs = {}
        cfg = load_config()
        cfg["lyrics_sub_mode"] = mode
        save_config(cfg)
        if mode != "off" and self._lyric_track_key and self._lyric_lines:
            self.lyrics_translator.translate_async(self._lyric_track_key, mode, self._lyric_lines)
        self._wake_fast()
        self.update()

    def set_privacy_indicator(self, enabled: bool):
        self.privacy_indicator_enabled = bool(enabled)
        cfg = load_config()
        cfg["privacy_indicator_enabled"] = self.privacy_indicator_enabled
        save_config(cfg)
        if not self.privacy_indicator_enabled:
            self.mic_active = False
            self.cam_active = False
        self.update()

    def _on_lyrics_translated(self, track_key: str, mode: str, mapping: dict):
        if track_key != self._lyric_track_key or mode != self.lyrics_sub_mode:
            return
        self._lyric_subs = dict(mapping)
        self._wake_fast()
        self.update()

    def _toggle_mic_mute(self):
        self.mic_muted = self.mic_ctrl.toggle_mute()
        self._wake_fast()
        self.update()

    def _refresh_weather(self):
        if self.weather_enabled:
            self.weather_fetcher.fetch_async(self.weather_city)

    def _on_weather_ready(self, data: dict):
        self.weather_data = data
        self.update()

    def set_weather_enabled(self, enabled: bool):
        self.weather_enabled = bool(enabled)
        cfg = load_config()
        cfg["weather_enabled"] = self.weather_enabled
        save_config(cfg)
        if self.weather_enabled:
            self._refresh_weather()
        self.update()

    def set_weather_city(self, city: str):
        city_s = str(city or "").strip()
        self.weather_city = city_s
        cfg = load_config()
        cfg["weather_city"] = city_s
        save_config(cfg)
        if self.weather_enabled:
            self._refresh_weather()
        self.update()

    def set_ascii_bg(self, mode: str):
        if mode not in ("clouds", "waves", "sakura", "stars", "off") or mode == self.ascii_bg:
            return
        self.ascii_bg = mode
        self._ascii_last_render = -1.0
        cfg = load_config()
        cfg["ascii_bg"] = mode
        save_config(cfg)
        self._wake_fast()
        self.update()

    def toggle_cover_theme(self):
        self.cover_theme_enabled = not self.cover_theme_enabled
        cfg = load_config()
        cfg["cover_theme_enabled"] = self.cover_theme_enabled
        save_config(cfg)
        self._ascii_glyph_key = None
        if self.cover_theme_enabled and self.cover_pixmap is not None:
            self._build_cover_palette(self.accent_color)
        self._wake_fast()
        self.update()

    def toggle_auto_check_updates(self):
        self.auto_check_updates = not self.auto_check_updates
        cfg = load_config()
        cfg["auto_check_updates"] = self.auto_check_updates
        save_config(cfg)

    def check_updates_now(self):
        self.updater.check_async()

    def _on_update_checked(self, info: dict):
        self.last_update_info = info
        if self.settings_win and self.settings_win.isVisible():
            self.settings_win.on_update_result(info)

    def _on_update_progress(self, pct: int):
        if self.settings_win is not None:
            self.settings_win.on_update_progress(pct)

    def _on_update_finished(self, ok: bool, err: str):
        if self.settings_win is not None:
            self.settings_win.on_update_finished(ok, err)
        if ok:
            QTimer.singleShot(250, self.quit_app)

    def install_update_now(self, url: str):
        self.updater.download_and_install_async(url)

    def _build_cover_palette(self, col: QColor):
        base = THEMES[self.theme_key]
        h, s, v, _ = col.getHsvF()
        h = max(0.0, h)
        dark = bool(base.get("dark", False))
        if dark:
            acc = QColor.fromHsvF(h, clamp(s, 0.42, 0.85), clamp(v, 0.78, 0.96))
            bg_t = QColor.fromHsvF(h, clamp(s * 0.52, 0.16, 0.42), 0.13)
            bg_b = QColor.fromHsvF(h, clamp(s * 0.58, 0.18, 0.46), 0.06)
            g1 = (acc.red(), acc.green(), acc.blue(), 58)
            g2 = (bg_t.red(), bg_t.green(), bg_t.blue(), 68)
            surf = (acc.red(), acc.green(), acc.blue(), 28)
            surf_h = (acc.red(), acc.green(), acc.blue(), 46)
            surf_a = (acc.red(), acc.green(), acc.blue(), 66)
            brd = (acc.red(), acc.green(), acc.blue(), 58)
            bar_bg = (255, 255, 255, 34)
            bar_fg = (acc.red(), acc.green(), acc.blue(), 245)
        else:
            acc = QColor.fromHsvF(h, clamp(s, 0.45, 0.85), clamp(v, 0.55, 0.78))
            bg_t = QColor.fromHsvF(h, clamp(s * 0.22, 0.06, 0.16), 0.99)
            bg_b = QColor.fromHsvF(h, clamp(s * 0.34, 0.10, 0.24), 0.94)
            g1 = (acc.red(), acc.green(), acc.blue(), 64)
            g2 = (acc.red(), acc.green(), acc.blue(), 40)
            surf = (acc.red(), acc.green(), acc.blue(), 20)
            surf_h = (acc.red(), acc.green(), acc.blue(), 36)
            surf_a = (acc.red(), acc.green(), acc.blue(), 50)
            brd = (acc.red(), acc.green(), acc.blue(), 46)
            bar_bg = (acc.red(), acc.green(), acc.blue(), 32)
            bar_fg = (acc.red(), acc.green(), acc.blue(), 245)
        self._cover_palette = {
            "accent": acc.name(),
            "bg_top": (bg_t.red(), bg_t.green(), bg_t.blue()),
            "bg_bot": (bg_b.red(), bg_b.green(), bg_b.blue()),
            "glow1": g1,
            "glow2": g2,
            "surface": surf,
            "surface_hov": surf_h,
            "surface_act": surf_a,
            "border": brd,
            "bar_bg": bar_bg,
            "bar_fg": bar_fg,
        }
        self._ascii_glyph_key = None

    def set_discord_rpc(self, enabled: bool, app_id: str):
        aid = (app_id or "").strip()
        self.discord_app_id = aid
        self.discord_rpc_enabled = bool(enabled and aid)
        cfg = load_config()
        cfg["discord_app_id"] = self.discord_app_id
        cfg["discord_rpc_enabled"] = self.discord_rpc_enabled
        save_config(cfg)
        self.discord_rpc.configure(self.discord_app_id, self.discord_rpc_enabled)
        if self.discord_rpc_enabled and self.media.get("hasSession"):
            t_name = (self.media.get("title") or "").strip()
            a_name = (self.media.get("artist") or "").strip()
            if t_name and not self._rpc_meta.get("cover_url") and self._cover_track_key:
                self.cover_fetcher.fetch(self._cover_track_key, t_name, a_name, need_bytes=False)
            self._push_discord_rpc()

    def _on_cover_meta_ready(self, track_key: str, meta: dict):
        if track_key != self._cover_track_key or not meta:
            return
        for k in ("cover_url", "album_name", "track_url", "album_url", "artist_url"):
            if meta.get(k) and not self._rpc_meta.get(k):
                self._rpc_meta[k] = meta[k]
        if self.cover_pixmap is None and meta.get("cover_url"):
            self.cover_fetcher.fetch_url(track_key, meta["cover_url"])
        self._push_discord_rpc()

    def _push_discord_rpc(self):
        if not self.discord_rpc_enabled:
            return
        m = self.media
        album_name = self._rpc_meta.get("album_name") or (m.get("album") or "").strip()
        self.discord_rpc.update_presence(
            has_session=bool(m.get("hasSession")),
            title=(m.get("title") or "").strip(),
            artist=(m.get("artist") or "").strip(),
            app_name=(m.get("app") or "").strip(),
            playing=m.get("status") == "Playing",
            position=float(m.get("position") or 0.0),
            duration=int(m.get("duration") or 0),
            cover_url=self._rpc_meta.get("cover_url", ""),
            album_name=album_name,
            track_url=self._rpc_meta.get("track_url", ""),
            album_url=self._rpc_meta.get("album_url", ""),
            artist_url=self._rpc_meta.get("artist_url", ""),
        )

    def _on_lyrics_ready(self, track_key: str, lines: list):
        if track_key != self._lyric_track_key:
            return
        self._lyric_lines = list(lines)
        self._lyric_subs = {}
        self._lyric_cur_idx = -1
        if self.lyrics_sub_mode != "off" and self._lyric_lines:
            self.lyrics_translator.translate_async(track_key, self.lyrics_sub_mode, self._lyric_lines)
        self._wake_fast()
        self.update()

    def _on_fallback_cover(self, track_key: str, raw: bytes):
        if track_key != self._cover_track_key or not raw:
            return
        if self.cover_pixmap is not None:
            return
        img = QImage.fromData(raw)
        if img.isNull():
            return
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.cover_pixmap = QPixmap.fromImage(img)
        self.cover_compact_pm = crop_square_cover(img, 48, is_spotify=False)
        self.cover_expanded_pm = crop_square_cover(img, 112, is_spotify=False)
        self.cover_blur_pixmap = make_soft_blur(img, int(self.EXPANDED_W), int(self.EXPANDED_H))
        self._extract_accent(img)
        self.update()

    def _current_track_pos(self, now_m: float) -> float:
        pos = float(self.media.get("position") or 0.0)
        dur = float(self.media.get("duration") or 0.0)
        if self.media.get("status") == "Playing" and not self.is_scrubbing:
            pos += max(0.0, now_m - self._last_poll_time)
            if dur > 0:
                pos = min(dur, pos)
        return max(0.0, pos)

    def _wrap_lyric(self, text: str, fm: QFontMetrics, max_w: float) -> list[str]:
        if not text:
            return []
        if fm.horizontalAdvance(text) <= max_w:
            return [text]
        words = text.split()
        if len(words) <= 1:
            return [fm.elidedText(text, Qt.TextElideMode.ElideRight, int(max_w))]
        best_split = -1
        best_diff = 1e9
        for i in range(1, len(words)):
            l1 = " ".join(words[:i])
            w1 = fm.horizontalAdvance(l1)
            if w1 > max_w:
                break
            l2 = " ".join(words[i:])
            w2 = fm.horizontalAdvance(l2)
            if w2 <= max_w:
                diff = abs(w1 - w2)
                if diff < best_diff:
                    best_diff = diff
                    best_split = i
        if best_split > 0:
            return [" ".join(words[:best_split]), " ".join(words[best_split:])]
        line1 = words[0]
        idx = 1
        while idx < len(words):
            cand = line1 + " " + words[idx]
            if fm.horizontalAdvance(cand) <= max_w:
                line1 = cand
                idx += 1
            else:
                break
        rest = " ".join(words[idx:])
        if not rest:
            return [fm.elidedText(line1, Qt.TextElideMode.ElideRight, int(max_w))]
        return [line1, fm.elidedText(rest, Qt.TextElideMode.ElideRight, int(max_w))]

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
            diff = incoming_pos - est_pos
            if abs(diff) < 0.12:
                data = dict(data)
                data["position"] = est_pos
            elif abs(diff) < 1.2:
                data = dict(data)
                data["position"] = clamp(est_pos + diff * 0.35, 0.0, float(dur))

        self.media = data
        self._last_poll_time = now_m

        sp_key = f"{data.get('title','')}|{data.get('artist','')}"
        if self.spotify.is_connected() and data.get("hasSession") and sp_key != self._last_sp_sync_key:
            self._last_sp_sync_key = sp_key
            self.spotify.sync_async()

        if not data.get("hasSession"):
            if self._lyric_track_key:
                self._lyric_track_key = ""
                self._lyric_lines = []
                self._lyric_cur_idx = -1
                self._lyric_cur_text = ""
                self._lyric_prev_text = ""
                self._wake_fast()
        elif sp_key != self._lyric_track_key:
            self._lyric_track_key = sp_key
            self._lyric_lines = []
            self._lyric_track_started_at = now_m
            self._lyric_cur_idx = -1
            self._lyric_cur_text = ""
            self._lyric_prev_text = ""
            self._lyric_wrapped = []
            self._lyric_line_t = 1.0
            self._lyric_type_t = 1.0
            self._wake_fast()
            if (self.lyrics_enabled or self.music_lyrics_view) and (data.get("title") or "").strip():
                self.lyrics_fetcher.fetch(
                    sp_key,
                    (data.get("title") or "").strip(),
                    (data.get("artist") or "").strip(),
                    int(data.get("duration") or 0),
                    (data.get("album") or "").strip(),
                )

        self.audio_worker.set_active(playing and self.isVisible())
        self.update()

        raw = data.get("thumbnailBytes") or b""
        track_key = sp_key if data.get("hasSession") else ""
        track_changed = track_key != self._cover_track_key
        if track_changed:
            self._cover_track_key = track_key
            self._cover_fallback_req_key = ""
            self._rpc_meta = {}
            if self.discord_rpc_enabled and data.get("hasSession"):
                t_name = (data.get("title") or "").strip()
                a_name = (data.get("artist") or "").strip()
                if t_name:
                    self.cover_fetcher.fetch(track_key, t_name, a_name, need_bytes=False)
            if not raw:
                self._last_thumb_bytes = b""
                self.cover_pixmap = None
                self.cover_compact_pm = None
                self.cover_expanded_pm = None
                self.cover_blur_pixmap = None
                self.accent_color = QColor(230, 238, 255)

        self._push_discord_rpc()

        if raw and raw != self._last_thumb_bytes:
            self._last_thumb_bytes = raw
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
        elif not raw and not data.get("hasSession"):
            self._last_thumb_bytes = b""
            self.cover_pixmap = None
            self.cover_compact_pm = None
            self.cover_expanded_pm = None
            self.cover_blur_pixmap = None
            self.accent_color = QColor(230, 238, 255)
        elif not raw and data.get("hasSession") and self.cover_pixmap is None and self._cover_fallback_req_key != track_key:
            t_name = (data.get("title") or "").strip()
            a_name = (data.get("artist") or "").strip()
            if t_name:
                self._cover_fallback_req_key = track_key
                QTimer.singleShot(
                    700,
                    lambda k=track_key, t=t_name, a=a_name: (
                        self.cover_fetcher.fetch(k, t, a)
                        if (k == self._cover_track_key and self.cover_pixmap is None)
                        else None
                    ),
                )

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
        self._build_cover_palette(self.accent_color)

    def _pill_rect(self) -> QRectF:
        t = self.expand_t
        hover_boost = self.hover_t * (1.0 - clamp(t, 0.0, 1.0))
        w = lerp(self._lyric_pill_w, self.EXPANDED_W, t) + hover_boost * 8.0
        h = lerp(self._lyric_pill_h, self.EXPANDED_H, t) + hover_boost * 1.5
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
        op_val = clamp(self._reveal_t, 0.0, 1.0)
        if abs(op_val - self._last_win_opacity) > 0.002:
            self._last_win_opacity = op_val
            self.setWindowOpacity(op_val)
        if self._unpin_anim_hiding and self._reveal_t <= 0.28 and not self.peek_tab.isVisible():
            self.peek_tab.show_top()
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
                self.timer_finished_flash = now_m + 3.5
                self.timer_alert_text = self._tr("timer_done")
                self.timer_alert_until = now_m + 8.0
                play_island_chime(soft=False)
                if self.unpinned_hidden:
                    self._reveal_from_edge(expand=False)
                self._wake_fast()
        else:
            self.timer_last_tick = now_m

        if self.sw_running:
            self.sw_elapsed += max(0.0, now_m - self.sw_last_tick)
        self.sw_last_tick = now_m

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

        if self.expanded and not self.is_drag_over and not self.is_scrubbing and (now_m - self._expanded_at) > 0.25:
            u32 = ctypes.windll.user32
            down = bool((u32.GetAsyncKeyState(0x01) & 0x8000) or (u32.GetAsyncKeyState(0x02) & 0x8000))
            if down and not self._was_mouse_down:
                pt = wintypes.POINT()
                if u32.GetCursorPos(ctypes.byref(pt)):
                    pill_g = self._pill_rect().translated(float(self.x()), float(self.y()))
                    in_tray = self.tray_popup.isVisible() and self.tray_popup.geometry().contains(pt.x, pt.y)
                    if not pill_g.contains(float(pt.x), float(pt.y)) and not in_tray:
                        if not self.pinned:
                            self._hide_unpinned()
                        else:
                            self.expanded = False
                            self._wake_fast()
            self._was_mouse_down = down
        else:
            self._was_mouse_down = False

        playing = self.media.get("status") == "Playing"
        lyrics_anim = False
        has_media = bool(self.media.get("hasSession"))
        alert_active = now_m < self.timer_alert_until
        lyrics_ready = self.lyrics_enabled and has_media and bool(self._lyric_lines) and not self.timer_running and not alert_active
        lyrics_track_active = (lyrics_ready or (self.expanded and self.mode == "music" and self.music_lyrics_view and has_media and bool(self._lyric_lines)))
        if lyrics_track_active:
            pos_s = self._current_track_pos(now_m) + self.lyrics_offset
            new_idx = -1
            for idx, (ts, txt) in enumerate(self._lyric_lines):
                if ts <= pos_s:
                    new_idx = idx
                else:
                    break
            if new_idx != self._lyric_cur_idx:
                self._lyric_cur_idx = new_idx
                nxt_txt = self._lyric_lines[new_idx][1] if new_idx >= 0 else ""
                if nxt_txt or self._lyric_cur_text:
                    self._lyric_prev_text = self._lyric_cur_text
                    self._lyric_cur_text = nxt_txt
                    l_fm = QFontMetrics(self._font(8.3, QFont.Weight.DemiBold))
                    self._lyric_wrapped = self._wrap_lyric(nxt_txt, l_fm, 344.0)
                    self._lyric_line_t = 0.0
                    line_ts = self._lyric_lines[new_idx][0] if new_idx >= 0 else pos_s
                    self._lyric_line_start_pos = line_ts
                    is_jp_line = bool(_JP_CHAR_RE.search(nxt_txt))
                    if is_jp_line:
                        nat_dur = clamp(len(nxt_txt) * 0.30 + 1.15, 2.6, 8.5)
                    else:
                        nat_dur = clamp(len(nxt_txt) * 0.105 + 0.85, 2.2, 6.4)
                    if new_idx >= 0 and new_idx + 1 < len(self._lyric_lines):
                        gap = max(0.55, self._lyric_lines[new_idx + 1][0] - line_ts)
                        if is_jp_line:
                            self._lyric_type_dur = clamp(min(gap * 0.96, nat_dur), 0.85, 8.5)
                        else:
                            self._lyric_type_dur = clamp(min(gap * 0.97, nat_dur), 0.75, 6.8)
                    else:
                        self._lyric_type_dur = nat_dur
                    self._lyric_type_t = clamp((pos_s - line_ts) / max(0.5, self._lyric_type_dur), 0.0, 1.0)
                    lyrics_anim = True

        scroll_target = float(max(0, self._lyric_cur_idx))
        if abs(scroll_target - self._lyric_scroll_y) > 0.004:
            self._lyric_scroll_y += (scroll_target - self._lyric_scroll_y) * (1.0 - math.exp(-7.5 * dt))
            if self.expanded and self.mode == "music" and (self.music_lyrics_view or self._music_lyr_t > 0.01):
                lyrics_anim = True
        else:
            self._lyric_scroll_y = scroll_target

        ml_target = 1.0 if self.music_lyrics_view else 0.0
        if abs(ml_target - self._music_lyr_t) > 0.004:
            self._music_lyr_t += (ml_target - self._music_lyr_t) * (1.0 - math.exp(-11.0 * dt))
            lyrics_anim = True
        else:
            self._music_lyr_t = ml_target

        intro_done = (now_m - self._lyric_track_started_at) >= 1.8
        dock_target = 1.0 if (lyrics_ready and intro_done) else 0.0
        self._lyric_dock_t += (dock_target - self._lyric_dock_t) * (1.0 - math.exp(-10.5 * dt))
        if abs(dock_target - self._lyric_dock_t) < 0.004:
            self._lyric_dock_t = dock_target
        else:
            lyrics_anim = True

        if self._lyric_line_t < 1.0:
            self._lyric_line_t = min(1.0, self._lyric_line_t + dt * 3.8)
            lyrics_anim = True

        typing_active = False
        if self._lyric_type_t < 1.0 and playing and lyrics_ready and bool(self._lyric_cur_text):
            if self.audio_worker.has_signal:
                b = self.audio_worker.bands
                vocal = clamp(0.25 * b[1] + 0.55 * b[2] + 0.20 * b[3], 0.0, 1.0)
                self._lyric_vocal_s += (vocal - self._lyric_vocal_s) * (1.0 - math.exp(-10.0 * dt))
                mult = 0.95 + 0.10 * (self._lyric_vocal_s ** 0.85)
            else:
                mult = 1.0
            dur_s = max(0.5, self._lyric_type_dur)
            time_frac = clamp((self._current_track_pos(now_m) + self.lyrics_offset - self._lyric_line_start_pos) / dur_s, 0.0, 1.0)
            err = time_frac - self._lyric_type_t
            speed = (1.0 / dur_s) * mult + err * 4.5
            self._lyric_type_t = clamp(self._lyric_type_t + dt * max(0.0, speed), 0.0, 1.0)
            typing_active = True

        sub_has = bool(self.lyrics_sub_mode != "off" and self._lyric_subs.get(self._lyric_cur_text.strip(), ""))
        two_lines = (len(self._lyric_wrapped) >= 2) or sub_has
        if alert_active:
            w_target = 296.0
            h_target = self.COMPACT_H
        else:
            w_target = 424.0 if dock_target > 0.5 else (304.0 if (lyrics_ready and not intro_done) else self.COMPACT_W)
            h_target = (59.0 if two_lines else 46.0) if dock_target > 0.5 else self.COMPACT_H
        self._lyric_pill_w += (w_target - self._lyric_pill_w) * (1.0 - math.exp(-11.0 * dt))
        self._lyric_pill_h += (h_target - self._lyric_pill_h) * (1.0 - math.exp(-11.0 * dt))
        if abs(w_target - self._lyric_pill_w) < 0.3:
            self._lyric_pill_w = w_target
        else:
            lyrics_anim = True
        if abs(h_target - self._lyric_pill_h) < 0.15:
            self._lyric_pill_h = h_target
        else:
            lyrics_anim = True

        needs_anim = spring_active or hide_anim or hover_anim or vol_anim or tab_anim or lyrics_anim or alert_active or self.is_scrubbing or self.is_drag_over
        ascii_active = self.ascii_bg != "off" and self.isVisible()
        if needs_anim:
            desired_ms = 16
        elif typing_active and not self.expanded:
            desired_ms = 28
        elif playing and (not self.expanded or self.mode == "music"):
            desired_ms = 50
        elif ascii_active:
            desired_ms = 90
        elif self.expanded:
            desired_ms = 60
        elif self.sw_running and self.expanded and self.mode == "timer":
            desired_ms = 50
        elif self.timer_running or self.sw_running:
            desired_ms = 250
        else:
            desired_ms = 1000

        if desired_ms != self._cur_interval_ms:
            self._cur_interval_ms = desired_ms
            self.anim_timer.setInterval(desired_ms)

        clock_changed = False
        if not self.media.get("hasSession") and not self.expanded:
            cur_clk = datetime.now().strftime("%H:%M")
            if cur_clk != self._last_clock_str:
                self._last_clock_str = cur_clk
                clock_changed = True

        if needs_anim or typing_active or ascii_active or (playing and (not self.expanded or self.mode == "music")) or self.timer_running or clock_changed:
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

        if not self.pinned:
            self._hide_unpinned()
        else:
            self.expanded = False
            self._wake_fast()

        prev_hwnd = self._prev_fg_hwnd
        def _do_paste():
            focus_hwnd(prev_hwnd)
            QTimer.singleShot(95, send_ctrl_v)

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
            if self.btn_mic_exp_rect.contains(pos):
                self.hovered_btn = "mic"
            elif self.btn_pin_rect.contains(pos):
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
                        if self.bar_hit_rect.width() > 0:
                            self.bar_hover_ratio = clamp((pos.x() - self.bar_hit_rect.left()) / self.bar_hit_rect.width(), 0.0, 1.0)
                        self.update()
                    elif self.btn_music_lyrics_rect.contains(pos):
                        self.hovered_btn = "music_lyrics"
                    elif self.btn_like_rect.contains(pos):
                        self.hovered_btn = "like"
                    elif not self.music_lyrics_view and self.btn_shuffle_rect.contains(pos):
                        self.hovered_btn = "shuffle"
                    elif self.btn_prev_rect.contains(pos):
                        self.hovered_btn = "prev"
                    elif self.btn_play_rect.contains(pos):
                        self.hovered_btn = "play"
                    elif self.btn_next_rect.contains(pos):
                        self.hovered_btn = "next"
                    elif not self.music_lyrics_view and self.btn_repeat_rect.contains(pos):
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
                    if self.btn_t_seg_timer.contains(pos):
                        self.hovered_btn = "t_seg_timer"
                    elif self.btn_t_seg_sw.contains(pos):
                        self.hovered_btn = "t_seg_sw"
                    elif self.timer_submode == "timer":
                        for mins, r in self.timer_preset_rects.items():
                            if r.contains(pos):
                                self.hovered_btn = f"preset:{mins}"
                                break
                    elif self.btn_sw_lap.contains(pos):
                        self.hovered_btn = "sw_lap"
                    if self.btn_timer_toggle.contains(pos):
                        self.hovered_btn = "timer_toggle"
                    elif self.btn_timer_reset.contains(pos):
                        self.hovered_btn = "timer_reset"

        self.setCursor(Qt.CursorShape.PointingHandCursor if self.is_hovered else Qt.CursorShape.ArrowCursor)
        if self.hovered_btn != prev_hov or self.bar_hover != prev_bar:
            self.update()

    def showEvent(self, event):
        super().showEvent(event)
        disable_win11_dwm_border(int(self.winId()))

    def enterEvent(self, event):
        self._remember_fg_window()
        super().enterEvent(event)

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
            if self.privacy_indicator_enabled and self.mic_active and self.btn_mic_compact_rect.contains(pos):
                self._toggle_mic_mute()
                return
            if time.monotonic() < self.timer_alert_until:
                self.timer_alert_until = 0.0
                self._wake_fast()
                self.update()
                return
            fg = ctypes.windll.user32.GetForegroundWindow()
            if fg and fg != int(self.winId()):
                self._prev_fg_hwnd = fg
            self.expanded = True
            self._expanded_at = time.monotonic()
            self._wake_fast()
            self.activateWindow()
            return

        if self.btn_mic_exp_rect.contains(pos) and self.mic_active:
            self._toggle_mic_mute()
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
            if self.btn_music_lyrics_rect.contains(pos):
                self.music_lyrics_view = not self.music_lyrics_view
                if self.music_lyrics_view and self.media.get("hasSession") and not self._lyric_lines:
                    title = (self.media.get("title") or "").strip()
                    artist = (self.media.get("artist") or "").strip()
                    album = (self.media.get("album") or "").strip()
                    if title:
                        key = f"{title}|{artist}"
                        self._lyric_track_key = key
                        self.lyrics_fetcher.fetch(key, title, artist, dur, album)
                self._wake_fast()
                self.update()
                return
            if self.music_lyrics_view:
                for lrect, lts in self._exp_lyric_rects:
                    if lrect.contains(pos) and dur > 0:
                        self.media["position"] = lts
                        self._last_poll_time = time.monotonic()
                        self.worker.send_command("seek", lts)
                        self._wake_fast()
                        self.update()
                        return
            if self.btn_like_rect.contains(pos):
                if self.spotify.is_connected():
                    self.media_liked = not self.media_liked
                    self.spotify.toggle_like_async()
                    self.update()
                else:
                    self.open_settings()
                return
            if not self.music_lyrics_view and self.btn_shuffle_rect.contains(pos):
                nxt = not bool(self.media.get("shuffle"))
                self.media["shuffle"] = nxt
                self.worker.send_command("shuffle", nxt)
                if self.spotify.is_connected():
                    self.spotify.set_shuffle_async(nxt)
                self.update()
                return
            if not self.music_lyrics_view and self.btn_repeat_rect.contains(pos):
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
            if self.btn_t_seg_timer.contains(pos):
                self.timer_submode = "timer"
                self.update()
                return
            if self.btn_t_seg_sw.contains(pos):
                self.timer_submode = "stopwatch"
                self.update()
                return
            if self.timer_submode == "stopwatch":
                if self.btn_timer_toggle.contains(pos):
                    self.sw_running = not self.sw_running
                    self.sw_last_tick = time.monotonic()
                    self._wake_fast()
                    self.update()
                elif self.btn_sw_lap.contains(pos) and self.sw_elapsed > 0.05:
                    self.sw_laps.insert(0, self.sw_elapsed)
                    if len(self.sw_laps) > 8:
                        self.sw_laps.pop()
                    self.update()
                elif self.btn_timer_reset.contains(pos):
                    self.sw_running = False
                    self.sw_elapsed = 0.0
                    self.sw_laps.clear()
                    self.update()
                return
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
                    self.update()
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
        radius = lerp(min(23.0, self._lyric_pill_h * 0.5), self.EXPANDED_R, t_vis)

        pill_path = QPainterPath()
        pill_path.addRoundedRect(rect, radius, radius)

        th = self._th()
        p.save()
        p.setClipPath(pill_path)

        base_grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
        base_grad.setColorAt(0.0, self._c("bg_top", 255))
        base_grad.setColorAt(1.0, self._c("bg_bot", 255))
        p.fillPath(pill_path, base_grad)

        g1 = QRadialGradient(
            QPointF(rect.left() + rect.width() * 0.16, rect.top() + rect.height() * 0.14),
            rect.width() * 0.56,
        )
        g1.setColorAt(0.0, self._c("glow1"))
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillPath(pill_path, g1)

        g2 = QRadialGradient(
            QPointF(rect.right() - rect.width() * 0.14, rect.bottom() - rect.height() * 0.10),
            rect.width() * 0.52,
        )
        g2.setColorAt(0.0, self._c("glow2"))
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillPath(pill_path, g2)

        if self.ascii_bg != "off":
            self._paint_ascii_bg(p, rect, now)

        sheen_h = max(8.0, rect.height() * 0.28)
        top_edge = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.top() + sheen_h)
        sheen_a = 12 if self.theme_key == "oled" else (34 if th.get("dark") else 105)
        top_edge.setColorAt(0.0, QColor(255, 255, 255, sheen_a))
        top_edge.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), sheen_h), top_edge)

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

    def _ensure_ascii_glyphs(self):
        key = (self.theme_key, self.ascii_bg)
        if key == self._ascii_glyph_key:
            return
        self._ascii_glyph_key = key
        self._ascii_last_render = -1.0
        th = self._th()
        acc = QColor(th["accent"])
        is_dark = bool(th.get("dark", False))

        ramp_c = ".:-=+x%tS"
        self._ascii_cloud_tiles = []
        tw, th_c = 10, 10
        for idx, ch in enumerate(ramp_c):
            v = (idx + 1) / len(ramp_c)
            pm = QPixmap(tw, th_c)
            pm.fill(Qt.GlobalColor.transparent)
            gp = QPainter(pm)
            gp.setFont(self._ascii_font)
            if v > 0.36:
                cell_a = int((v - 0.34) * (46 if is_dark else 90))
                cell_c = QColor(acc.red(), acc.green(), acc.blue(), cell_a) if is_dark else QColor(255, 255, 255, cell_a)
                gp.fillRect(QRectF(0.0, 0.0, tw - 1.0, th_c - 1.0), cell_c)
            txt_a = int(20 + v * (48 if is_dark else 58))
            t_col = QColor(232, 240, 255, txt_a) if is_dark else QColor(acc.red(), acc.green(), acc.blue(), txt_a)
            gp.setPen(t_col)
            gp.drawText(QRectF(0.0, 0.0, tw, th_c), Qt.AlignmentFlag.AlignCenter, ch)
            gp.end()
            self._ascii_cloud_tiles.append(pm)

        ramp_w = ".·:+*x%"
        self._ascii_wave_tiles = []
        ww, wh = 12, 11
        for idx, ch in enumerate(ramp_w):
            v = (idx + 1) / len(ramp_w)
            pm = QPixmap(ww, wh)
            pm.fill(Qt.GlobalColor.transparent)
            gp = QPainter(pm)
            gp.setFont(self._ascii_font)
            a = int(14 + v * (38 if is_dark else 42))
            col = QColor(235, 242, 255, a) if (is_dark and v < 0.72) else QColor(acc.red(), acc.green(), acc.blue(), a)
            gp.setPen(col)
            gp.drawText(QRectF(0.0, 0.0, ww, wh), Qt.AlignmentFlag.AlignCenter, ch)
            gp.end()
            self._ascii_wave_tiles.append(pm)

    def _paint_ascii_bg(self, p: QPainter, rect: QRectF, now: float):
        if self.ascii_bg in ("clouds", "waves"):
            self._ensure_ascii_glyphs()
            need_h = 68 if rect.height() < 70.0 else int(self.EXPANDED_H)
            if (now - self._ascii_last_render >= 0.088) or (self._ascii_last_render < 0.0) or (need_h > self._ascii_last_h):
                self._ascii_last_render = now
                self._ascii_last_h = need_h
                self._ascii_layer_pm.fill(Qt.GlobalColor.transparent)
                lp = QPainter(self._ascii_layer_pm)
                w = float(self.EXPANDED_W)
                h = float(need_h)
                if self.ascii_bg == "clouds":
                    tiles = self._ascii_cloud_tiles
                    n_t = len(tiles)
                    step_x = 10
                    step_y = 10
                    compact = need_h <= 70
                    blobs = (
                        (0.14, 0.24, 0.16, 0.42, 0.018),
                        (0.24, 0.18, 0.13, 0.34, 0.018),
                        (0.32, 0.26, 0.14, 0.36, 0.018),
                        (0.68, 0.22, 0.17, 0.40, 0.012),
                        (0.79, 0.18, 0.13, 0.34, 0.012),
                        (0.87, 0.28, 0.14, 0.36, 0.012),
                        (0.46, 0.72, 0.18, 0.26, 0.015),
                        (0.57, 0.68, 0.15, 0.24, 0.015),
                    )
                    pre = [(((bx + now * spd) % 1.26 - 0.13), by, 1.0 / rx_b, 1.0 / ry_b) for bx, by, rx_b, ry_b, spd in (blobs[:6] if compact else blobs)]
                    cols = int(w // step_x)
                    rows = int(h // step_y)
                    inv_cols = 1.0 / max(1, cols)
                    inv_rows = 1.0 / max(1, rows)
                    for ry in range(rows):
                        ny = (ry + 0.5) * inv_rows
                        if compact and ny > 0.72:
                            continue
                        gy = ry * step_y
                        for rx in range(cols):
                            nx = (rx + 0.5) * inv_cols
                            val = 0.0
                            for cx_b, by, irx, iry in pre:
                                dx = (nx - cx_b) * irx
                                dy = (ny - by) * iry
                                d2 = dx * dx + dy * dy
                                if d2 < 1.0:
                                    t1 = 1.0 - d2
                                    val += t1 * t1
                            if val < 0.22:
                                continue
                            idx = int(val * 0.82 * n_t)
                            if idx >= n_t:
                                idx = n_t - 1
                            lp.drawPixmap(rx * step_x, gy, tiles[idx])
                else:
                    tiles = self._ascii_wave_tiles
                    n_t = len(tiles)
                    step_x = 12
                    step_y = 11
                    cx = w * 0.5
                    cy = h * 0.55
                    cols = int(w // step_x)
                    rows = int(h // step_y)
                    ph = now * 1.9
                    for ry in range(rows):
                        gy = ry * step_y
                        dy = gy - cy
                        for rx in range(cols):
                            gx = rx * step_x
                            v = (math.sin(math.hypot(gx - cx, dy) * 0.055 - ph) + 1.0) * 0.5
                            if v < 0.38:
                                continue
                            idx = int((v - 0.38) / 0.62 * n_t)
                            if idx >= n_t:
                                idx = n_t - 1
                            lp.drawPixmap(gx, gy, tiles[idx])
                lp.end()

            src_x = int((self.EXPANDED_W - rect.width()) * 0.5)
            p.drawPixmap(
                rect,
                self._ascii_layer_pm,
                QRectF(max(0, src_x), 0.0, rect.width(), rect.height()),
            )
            return

        p.save()
        p.setFont(self._ascii_font)
        th = self._th()
        acc = QColor(th["accent"])
        is_dark = bool(th.get("dark", False))
        w = rect.width()
        h = rect.height()
        x0 = rect.left()
        y0 = rect.top()

        if self.ascii_bg == "sakura":
            glyphs = ("·", "+", "*", "°", "~")
            count = 14 if h < 70.0 else 28
            for i in range(count):
                spd_x = 11.0 + (i % 5) * 3.8
                spd_y = 5.5 + (i % 4) * 2.4
                px = x0 + ((i * 53.7 + now * spd_x + math.sin(now * 1.3 + i) * 10.0) % (w + 18.0)) - 9.0
                py = y0 + ((i * 29.3 + now * spd_y) % (h + 10.0))
                a = 44 if i % 3 == 0 else 28
                p.setPen(QColor(acc.red(), acc.green(), acc.blue(), a))
                p.drawText(QPointF(px, py), glyphs[i % len(glyphs)])

        elif self.ascii_bg == "stars":
            glyphs = ("·", ".", "+", "*")
            count = 16 if h < 70.0 else 34
            for i in range(count):
                px = x0 + ((i * 73.1 + 17.0) % max(10.0, w - 12.0)) + 6.0
                py = y0 + ((i * 41.7 + 9.0) % max(10.0, h - 8.0)) + 6.0
                tw = 0.5 + 0.5 * math.sin(now * (1.7 + (i % 4) * 0.65) + i * 1.7)
                a = int((18 + tw * 56) * (1.0 if is_dark else 0.85))
                col = QColor(240, 246, 255, a) if (is_dark and i % 4 != 0) else QColor(acc.red(), acc.green(), acc.blue(), a)
                p.setPen(col)
                p.drawText(QPointF(px, py), glyphs[min(3, int(tw * 4))])
        p.restore()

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

    def _draw_fitted_sub(self, p: QPainter, rect: QRectF, text: str, start_pt: float, min_pt: float, col: QColor, prog: float = 0.0):
        pt = start_pt
        sf = self._font(pt, QFont.Weight.Normal)
        sfm = QFontMetrics(sf)
        tw = sfm.horizontalAdvance(text)
        max_w = max(20.0, rect.width() - 4.0)
        while tw > max_w and pt > min_pt:
            pt = max(min_pt, pt - 0.35)
            sf = self._font(pt, QFont.Weight.Normal)
            sfm = QFontMetrics(sf)
            tw = sfm.horizontalAdvance(text)
        p.save()
        p.setClipRect(rect)
        p.setFont(sf)
        p.setPen(col)
        if tw <= max_w:
            p.drawText(rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, text)
        else:
            overflow = tw - max_w + 4.0
            shift = clamp(prog, 0.0, 1.0) * overflow
            p.drawText(
                QRectF(rect.left() + 2.0 - shift, rect.top(), tw + 8.0, rect.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
        p.restore()

    def _draw_privacy_glyph(self, p: QPainter, cx: float, cy: float, mic_active: bool, cam_active: bool, mic_muted: bool):
        p.save()
        if cam_active and not mic_active:
            col = QColor("#34D399")
            p.setPen(QPen(col, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cx - 5.0, cy - 3.2, 6.8, 6.4), 1.6, 1.6)
            tri = QPainterPath()
            tri.moveTo(cx + 2.0, cy - 1.2)
            tri.lineTo(cx + 5.2, cy - 3.0)
            tri.lineTo(cx + 5.2, cy + 3.0)
            tri.lineTo(cx + 2.0, cy + 1.2)
            tri.closeSubpath()
            p.drawPath(tri)
        else:
            col = QColor("#F87171") if mic_muted else self._c("text", 215)
            p.setPen(QPen(col, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cx - 2.1, cy - 5.0, 4.2, 6.2), 2.1, 2.1)
            arc_r = QRectF(cx - 4.0, cy - 2.4, 8.0, 6.4)
            p.drawArc(arc_r, 180 * 16, 180 * 16)
            p.drawLine(QPointF(cx, cy + 4.0), QPointF(cx, cy + 5.6))
            p.drawLine(QPointF(cx - 2.2, cy + 5.6), QPointF(cx + 2.2, cy + 5.6))
            if mic_muted:
                p.setPen(QPen(QColor("#F87171"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(cx - 4.6, cy + 4.6), QPointF(cx + 4.6, cy - 4.6))
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#FB923C"))
                p.drawEllipse(QPointF(cx + 4.2, cy - 4.2), 1.8, 1.8)
            if cam_active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#34D399"))
                p.drawEllipse(QPointF(cx + 4.2, cy + 4.0), 1.6, 1.6)
        p.restore()

    def _draw_bar_time_tooltip(self, p: QPainter, bar_rect: QRectF, ratio: float, dur: int):
        if dur <= 0:
            return
        sec = int(round(clamp(ratio, 0.0, 1.0) * dur))
        txt = fmt_time(sec)
        f = self._font(6.8, QFont.Weight.DemiBold)
        p.save()
        p.setFont(f)
        tw = QFontMetrics(f).horizontalAdvance(txt) + 12.0
        th = 17.0
        hx = bar_rect.left() + bar_rect.width() * clamp(ratio, 0.0, 1.0)
        tx = clamp(hx - tw * 0.5, bar_rect.left(), bar_rect.right() - tw)
        ty = bar_rect.top() - th - 5.0
        tr = QRectF(tx, ty, tw, th)
        p.setBrush(self._c("bg_top", 245))
        p.setPen(QPen(self._c("border"), 0.9))
        p.drawRoundedRect(tr, 8.5, 8.5)
        p.setPen(self._c("text", 245))
        p.drawText(tr, Qt.AlignmentFlag.AlignCenter, txt)
        p.restore()

    def _draw_weather_icon(self, p: QPainter, cx: float, cy: float, code: int, is_day: bool):
        p.save()
        accent_c = QColor(self._th().get("accent", "#60A5FA"))
        fg_c = self._c("text", 225)
        if code == 0:
            if is_day:
                sun_c = QColor("#F59E0B") if not self._th().get("dark") else QColor("#FBBF24")
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(sun_c)
                p.drawEllipse(QPointF(cx, cy), 3.4, 3.4)
                p.setPen(QPen(sun_c, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for k in range(8):
                    ang = k * math.pi * 0.25
                    p.drawLine(QPointF(cx + math.cos(ang) * 5.0, cy + math.sin(ang) * 5.0), QPointF(cx + math.cos(ang) * 6.5, cy + math.sin(ang) * 6.5))
            else:
                moon = QPainterPath()
                moon.addEllipse(QPointF(cx, cy), 5.0, 5.0)
                cut = QPainterPath()
                cut.addEllipse(QPointF(cx + 2.4, cy - 1.6), 4.2, 4.2)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(accent_c)
                p.drawPath(moon.subtracted(cut))
        else:
            if code in (1, 2) and is_day:
                sun_c = QColor("#F59E0B") if not self._th().get("dark") else QColor("#FBBF24")
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(sun_c)
                p.drawEllipse(QPointF(cx - 2.6, cy - 2.6), 2.8, 2.8)
            cloud = QPainterPath()
            cloud.addRoundedRect(QRectF(cx - 5.8, cy - 1.2, 11.6, 5.2), 2.6, 2.6)
            cloud.addEllipse(QPointF(cx - 1.8, cy - 1.4), 3.3, 3.1)
            cloud.addEllipse(QPointF(cx + 2.0, cy - 0.6), 2.6, 2.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fg_c)
            p.drawPath(cloud)
            if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
                p.setPen(QPen(accent_c, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for dx in (-3.0, 0.2, 3.4):
                    p.drawLine(QPointF(cx + dx, cy + 4.9), QPointF(cx + dx - 1.0, cy + 7.2))
            elif code in (71, 73, 75, 77, 85, 86):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fg_c)
                for dx in (-3.0, 0.0, 3.0):
                    p.drawEllipse(QPointF(cx + dx, cy + 6.2), 1.15, 1.15)
            elif code in (95, 96, 99):
                bolt = QPainterPath()
                bolt.moveTo(cx + 0.6, cy + 3.2)
                bolt.lineTo(cx - 1.8, cy + 5.8)
                bolt.lineTo(cx + 0.4, cy + 5.8)
                bolt.lineTo(cx - 0.8, cy + 8.2)
                p.setPen(QPen(QColor("#FBBF24"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(bolt)
            elif code in (45, 48):
                p.setPen(QPen(self._c("muted", 210), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(cx - 4.5, cy + 5.6), QPointF(cx + 4.5, cy + 5.6))
        p.restore()

    def _paint_compact(self, p: QPainter, rect: QRectF, now: float):
        if now < self.timer_alert_until and self.timer_alert_text:
            pulse = 0.5 + 0.5 * math.sin(now * 6.5)
            accent_c = QColor(self._th().get("accent", "#60A5FA"))
            glow_pen = QColor(accent_c.red(), accent_c.green(), accent_c.blue(), int(110 + 110 * pulse))
            p.save()
            p.setPen(QPen(glow_pen, 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(1.0, 1.0, -1.0, -1.0), rect.height() * 0.5, rect.height() * 0.5)
            bx = rect.left() + 19.0
            by = rect.center().y()
            bell = QPainterPath()
            bell.moveTo(bx - 4.8, by + 3.0)
            bell.lineTo(bx + 4.8, by + 3.0)
            bell.quadTo(bx + 3.6, by + 1.2, bx + 3.4, by - 1.5)
            bell.quadTo(bx + 3.2, by - 5.2, bx, by - 5.2)
            bell.quadTo(bx - 3.2, by - 5.2, bx - 3.4, by - 1.5)
            bell.quadTo(bx - 3.6, by + 1.2, bx - 4.8, by + 3.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent_c)
            p.drawPath(bell)
            p.drawEllipse(QPointF(bx, by + 4.8), 1.4, 1.4)
            f_al = self._font(8.3, QFont.Weight.DemiBold)
            p.setFont(f_al)
            p.setPen(self._c("text", 250))
            tr = QRectF(rect.left() + 34.0, rect.top(), rect.width() - 48.0, rect.height())
            el = QFontMetrics(f_al).elidedText(self.timer_alert_text, Qt.TextElideMode.ElideRight, int(tr.width()))
            p.drawText(tr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, el)
            p.restore()
            return

        self.btn_mic_compact_rect = QRectF()
        has_media = bool(self.media.get("hasSession"))
        playing = self.media.get("status") == "Playing"
        idle_weather = (not has_media or not self.media.get("title")) and not self.timer_running and self.weather_enabled and isinstance(self.weather_data, dict)

        cov_size = 24.0
        cov_rect = QRectF(rect.left() + 8, rect.center().y() - cov_size * 0.5, cov_size, cov_size)
        self._draw_cover(p, cov_rect, 8.0)

        right_edge = rect.right() - 32.0
        if self.privacy_indicator_enabled and (self.mic_active or self.cam_active):
            dcx = rect.right() - 14.0
            dcy = rect.center().y()
            self.btn_mic_compact_rect = QRectF(dcx - 9.5, dcy - 9.5, 19.0, 19.0)
            self._draw_privacy_glyph(p, dcx, dcy, self.mic_active, self.cam_active, self.mic_muted)
            right_edge = dcx - 32.0
        if self.timer_running or self.sw_running:
            t_str = fmt_time(int(math.ceil(self.timer_remaining))) if self.timer_running else fmt_time(int(self.sw_elapsed))
            f_t = self._font(7.5, QFont.Weight.DemiBold)
            p.setFont(f_t)
            tw = QFontMetrics(f_t).horizontalAdvance(t_str) + 12
            tr_right = (self.btn_mic_compact_rect.left() - 2) if not self.btn_mic_compact_rect.isNull() else (rect.right() - 8)
            tr = QRectF(tr_right - tw, rect.center().y() - 9.5, tw, 19)
            p.setPen(QPen(self._c("border"), 0.8))
            p.setBrush(self._c("surface"))
            p.drawRoundedRect(tr, 9.5, 9.5)
            p.setPen(self._c("text", 240))
            p.drawText(tr, Qt.AlignmentFlag.AlignCenter, t_str)
            right_edge = tr.left() - 6
        elif idle_weather:
            temp = int(self.weather_data.get("temp", 0))
            wcode = int(self.weather_data.get("code", 0))
            is_day = bool(self.weather_data.get("is_day", True))
            t_txt = f"{temp:+d}°" if temp > 0 else f"{temp}°"
            f_w = self._font(8.2, QFont.Weight.DemiBold)
            p.setFont(f_w)
            tw = QFontMetrics(f_w).horizontalAdvance(t_txt)
            w_right = (self.btn_mic_compact_rect.left() - 4.0) if not self.btn_mic_compact_rect.isNull() else (rect.right() - 12.0)
            tx = w_right - tw
            p.setPen(self._c("text", 235))
            p.drawText(QRectF(tx, rect.top(), tw + 2.0, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, t_txt)
            icx = tx - 11.5
            self._draw_weather_icon(p, icx, rect.center().y(), wcode, is_day)
            right_edge = icx - 10.0
        else:
            self._draw_equalizer(p, right_edge, rect.center().y(), playing, now)

        text_rect = QRectF(cov_rect.right() + 9, rect.top(), max(20.0, right_edge - cov_rect.right() - 14), rect.height())

        if self.lyrics_enabled and has_media and self.media.get("title") and not self.timer_running:
            d = clamp(self._lyric_dock_t, 0.0, 1.0)
            de = d * d * (3.0 - 2.0 * d)
            title = self.media["title"]
            title_pt = lerp(8.5, 6.7, de)
            t_font = self._font(title_pt, QFont.Weight.Medium)
            p.setFont(t_font)
            t_fm = QFontMetrics(t_font)
            t_elided = t_fm.elidedText(title, Qt.TextElideMode.ElideRight, int(text_rect.width()))
            c_from = self._c("text", 245)
            c_to = self._c("muted", 215)
            t_col = QColor(
                int(lerp(c_from.red(), c_to.red(), de)),
                int(lerp(c_from.green(), c_to.green(), de)),
                int(lerp(c_from.blue(), c_to.blue(), de)),
                int(lerp(c_from.alpha(), c_to.alpha(), de)),
            )
            title_h = 14.0
            y_center = rect.top() + (rect.height() - title_h) * 0.5
            y_top = rect.top() + 3.0
            ty = lerp(y_center, y_top, de)
            p.setPen(t_col)
            p.drawText(
                QRectF(text_rect.left(), ty, text_rect.width(), title_h),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                t_elided,
            )

            if de > 0.02:
                l_rect = QRectF(text_rect.left(), rect.top() + 16.5, text_rect.width(), max(16.0, rect.height() - 21.5))
                p.save()
                p.setClipRect(l_rect)
                l_font = self._font(8.3, QFont.Weight.DemiBold)
                p.setFont(l_font)
                l_fm = QFontMetrics(l_font)
                lt = clamp(self._lyric_line_t, 0.0, 1.0)
                le = 1.0 - (1.0 - lt) ** 3

                if lt < 1.0 and self._lyric_prev_text:
                    prev_elided = l_fm.elidedText(self._lyric_prev_text, Qt.TextElideMode.ElideRight, int(l_rect.width()))
                    p.save()
                    p.setOpacity(de * (1.0 - le))
                    p.setPen(self._c("text", 240))
                    p.drawText(
                        l_rect.translated(0.0, -9.0 * le),
                        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                        prev_elided,
                    )
                    p.restore()

                if self._lyric_cur_text:
                    sub_txt = self._lyric_subs.get(self._lyric_cur_text.strip(), "") if self.lyrics_sub_mode != "off" else ""
                    if sub_txt:
                        sub_h = 13.5
                        sub_rect = QRectF(l_rect.left(), l_rect.bottom() - sub_h, l_rect.width(), sub_h)
                        l_rect = QRectF(l_rect.left(), l_rect.top(), l_rect.width(), max(16.0, l_rect.height() - sub_h))
                        lines_vis = [l_fm.elidedText(self._lyric_cur_text, Qt.TextElideMode.ElideRight, int(l_rect.width()))]
                        p.save()
                        p.setOpacity(de * le)
                        self._draw_fitted_sub(p, sub_rect, sub_txt, 6.8, 5.2, self._c("muted", 215), self._lyric_type_t)
                        p.restore()
                    else:
                        lines_vis = self._wrap_lyric(self._lyric_cur_text, l_fm, l_rect.width())
                    line_count = len(lines_vis)
                    row_h = l_rect.height() / max(1, line_count)

                    if self.lyrics_style == "typewriter":
                        total_chars = sum(len(s) for s in lines_vis)
                        exact = clamp(self._lyric_type_t, 0.0, 1.0) * total_chars
                        consumed = 0
                        for li, line_str in enumerate(lines_vis):
                            rem = exact - consumed
                            consumed += len(line_str)
                            if rem <= 0.02:
                                break
                            total_w = l_fm.horizontalAdvance(line_str)
                            start_x = l_rect.center().x() - total_w * 0.5
                            base_y = l_rect.top() + li * row_h
                            if rem >= len(line_str):
                                p.save()
                                p.setOpacity(de)
                                p.setPen(self._c("text", 250))
                                p.drawText(
                                    QRectF(start_x, base_y, total_w + 4.0, row_h),
                                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                    line_str,
                                )
                                p.restore()
                            else:
                                n_full = int(rem)
                                frac = rem - n_full
                                if n_full > 0:
                                    p.save()
                                    p.setOpacity(de)
                                    p.setPen(self._c("text", 250))
                                    p.drawText(
                                        QRectF(start_x, base_y, total_w + 4.0, row_h),
                                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                        line_str[:n_full],
                                    )
                                    p.restore()
                                if n_full < len(line_str) and frac > 0.02:
                                    ch = line_str[n_full]
                                    ch_x = start_x + l_fm.horizontalAdvance(line_str[:n_full])
                                    ch_w = l_fm.horizontalAdvance(ch) + 4.0
                                    p.save()
                                    p.setOpacity(de * frac)
                                    p.setPen(self._c("text", 250))
                                    p.drawText(
                                        QRectF(ch_x, base_y + 2.0 * (1.0 - frac), ch_w, row_h),
                                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                        ch,
                                    )
                                    p.restore()
                    elif self.lyrics_style == "karaoke":
                        fill_t = clamp(self._lyric_type_t, 0.0, 1.0)
                        y_offset = 6.0 * (1.0 - le)
                        c_full = self._c("text", 252)
                        c_dim = self._c("text", 82)
                        widths = [max(1.0, float(l_fm.horizontalAdvance(s))) for s in lines_vis]
                        total_w_all = sum(widths)
                        prog_px = fill_t * total_w_all
                        acc_px = 0.0
                        feather_x = 18.0
                        for li, line_str in enumerate(lines_vis):
                            lw = widths[li]
                            local_px = prog_px - acc_px
                            acc_px += lw
                            start_x = l_rect.center().x() - lw * 0.5
                            r_line = QRectF(l_rect.left(), l_rect.top() + y_offset + li * row_h, l_rect.width(), row_h)
                            if local_px <= 0.0:
                                pen_k = QPen(c_dim)
                            elif local_px >= lw + feather_x * 0.5:
                                pen_k = QPen(c_full)
                            else:
                                edge_x = start_x + local_px
                                kg = QLinearGradient(edge_x - feather_x * 0.5, r_line.top(), edge_x + feather_x * 0.5, r_line.top())
                                kg.setColorAt(0.0, c_full)
                                kg.setColorAt(1.0, c_dim)
                                pen_k = QPen(QBrush(kg), 1.0)
                            p.save()
                            p.setOpacity(de * le)
                            p.setPen(pen_k)
                            p.drawText(
                                r_line,
                                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                                line_str,
                            )
                            p.restore()
                    else:
                        fill_t = clamp(self._lyric_type_t, 0.0, 1.0)
                        y_offset = 6.0 * (1.0 - le)
                        c_full = self._c("text", 252)
                        c_dim = self._c("text", 84)
                        top_y = l_rect.top() + y_offset
                        bot_y = l_rect.bottom() + y_offset
                        feather_px = 9.0
                        edge_y = lerp(top_y - feather_px * 0.45, bot_y + feather_px * 0.45, fill_t)
                        fg_grad = QLinearGradient(
                            l_rect.left(),
                            edge_y - feather_px * 0.5,
                            l_rect.left(),
                            edge_y + feather_px * 0.5,
                        )
                        fg_grad.setColorAt(0.0, c_full)
                        fg_grad.setColorAt(1.0, c_dim)

                        p.save()
                        p.setOpacity(de * le)
                        p.setPen(QPen(QBrush(fg_grad), 1.0))
                        for li, line_str in enumerate(lines_vis):
                            r_line = QRectF(l_rect.left(), top_y + li * row_h, l_rect.width(), row_h)
                            p.drawText(
                                r_line,
                                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                                line_str,
                            )
                        p.restore()
                else:
                    cx_d = l_rect.center().x()
                    cy_d = l_rect.center().y()
                    p.save()
                    p.setPen(Qt.PenStyle.NoPen)
                    for di in range(3):
                        wave = 0.5 + 0.5 * math.sin(now * 3.8 - di * 0.9) if playing else 0.35
                        rad = 2.0 + wave * 1.0
                        alpha = int((85 + wave * 135) * de)
                        p.setBrush(self._c("muted", alpha))
                        p.drawEllipse(QPointF(cx_d + (di - 1) * 10.0, cy_d), rad, rad)
                    p.restore()
                p.restore()
            return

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
        self.btn_mic_exp_rect = QRectF()
        if self.privacy_indicator_enabled and (self.mic_active or self.cam_active):
            self.btn_mic_exp_rect = QRectF(self.btn_pin_rect.left() - 6 - btn_s, header_y, btn_s, btn_s)
            hov_m = self.hovered_btn == "mic"
            p.setPen(QPen(self._c("border"), 0.9))
            p.setBrush(self._c("surface_hov") if hov_m else self._c("surface"))
            p.drawEllipse(self.btn_mic_exp_rect)
            mcx, mcy = self.btn_mic_exp_rect.center().x(), self.btn_mic_exp_rect.center().y()
            self._draw_privacy_glyph(p, mcx, mcy, self.mic_active, self.cam_active, self.mic_muted)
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

    def _draw_music_lyrics_btn(self, p: QPainter, rect: QRectF, accent_c: QColor):
        hov = self.hovered_btn == "music_lyrics"
        active = self.music_lyrics_view
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface_act") if active else (self._c("surface_hov") if hov else self._c("surface")))
        p.drawEllipse(rect)
        cx, cy = rect.center().x(), rect.center().y()
        col = accent_c if active else self._c("text", 210 if self._lyric_lines else 135)
        p.setPen(QPen(col, 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - 5.4, cy - 4.0), QPointF(cx + 5.4, cy - 4.0))
        p.drawLine(QPointF(cx - 5.4, cy), QPointF(cx + 3.6, cy))
        p.drawLine(QPointF(cx - 5.4, cy + 4.0), QPointF(cx + 1.8, cy + 4.0))

    def _draw_music_like_btn(self, p: QPainter, rect: QRectF, accent_c: QColor):
        hov_lk = self.hovered_btn == "like"
        p.setPen(QPen(self._c("border"), 0.8))
        p.setBrush(self._c("surface_hov") if hov_lk else self._c("surface"))
        p.drawEllipse(rect)
        lcx, lcy = rect.center().x(), rect.center().y()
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

    def _paint_music_lyrics_panel(self, p: QPainter, area: QRectF, playing: bool, has_media: bool, accent_c: QColor):
        cov_rect = QRectF(area.left(), area.top() + 2, 28.0, 28.0)
        self._draw_cover(p, cov_rect, 8.0)
        self.btn_like_rect = QRectF(area.right() - 28.0, area.top() + 2.0, 28.0, 28.0)
        self.btn_music_lyrics_rect = QRectF(area.right() - 62.0, area.top() + 2.0, 28.0, 28.0)
        tx = cov_rect.right() + 10.0
        tw = self.btn_music_lyrics_rect.left() - tx - 8.0
        tf = self._font(8.8, QFont.Weight.DemiBold)
        p.setFont(tf)
        p.setPen(self._c("text"))
        ttl = self.media.get("title") if has_media else "Нет трека"
        p.drawText(QRectF(tx, area.top() + 1, tw, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, QFontMetrics(tf).elidedText(ttl or "", Qt.TextElideMode.ElideRight, int(tw)))
        af = self._font(7.0, QFont.Weight.Normal)
        p.setFont(af)
        p.setPen(self._c("muted"))
        art = self.media.get("artist") if has_media else ""
        p.drawText(QRectF(tx, area.top() + 16, tw, 14), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, QFontMetrics(af).elidedText(art or "", Qt.TextElideMode.ElideRight, int(tw)))
        self._draw_music_lyrics_btn(p, self.btn_music_lyrics_rect, accent_c)
        self._draw_music_like_btn(p, self.btn_like_rect, accent_c)

        vp = QRectF(area.left(), area.top() + 33.0, area.width(), area.height() - 65.0)
        p.save()
        p.setClipRect(vp)
        if self._lyric_lines:
            row_h = 27.0
            center_y = vp.top() + vp.height() * 0.44
            c_txt = self._c("text")
            c_mut = self._c("muted")
            base_i = int(math.floor(self._lyric_scroll_y))
            for idx in range(max(0, base_i - 2), min(len(self._lyric_lines), base_i + 4)):
                ts, ltxt = self._lyric_lines[idx]
                if not ltxt:
                    ltxt = "· · ·"
                dy = (idx - self._lyric_scroll_y) * row_h
                ry = center_y + dy - row_h * 0.5
                rr = QRectF(vp.left() + 4.0, ry, vp.width() - 8.0, row_h)
                if rr.bottom() < vp.top() - 6 or rr.top() > vp.bottom() + 6:
                    continue
                dist = abs(idx - self._lyric_scroll_y)
                focus = clamp(1.0 - dist, 0.0, 1.0)
                fe = focus * focus * (3.0 - 2.0 * focus)
                pt_sz = lerp(8.7, 11.4, fe)
                edge_fade = min(1.0, max(0.0, (rr.center().y() - vp.top()) / 18.0), max(0.0, (vp.bottom() - rr.center().y()) / 18.0))
                alpha = int(lerp(95.0, 252.0, fe) * edge_fade)
                if alpha <= 4:
                    continue
                col = QColor(
                    int(lerp(c_mut.red(), c_txt.red(), fe)),
                    int(lerp(c_mut.green(), c_txt.green(), fe)),
                    int(lerp(c_mut.blue(), c_txt.blue(), fe)),
                    alpha,
                )
                lf = self._font(pt_sz, QFont.Weight.DemiBold if fe > 0.45 else QFont.Weight.Medium)
                p.setFont(lf)
                p.setPen(col)
                el = QFontMetrics(lf).elidedText(ltxt, Qt.TextElideMode.ElideRight, int(rr.width()))
                sub_exp = self._lyric_subs.get(ltxt.strip(), "") if (self.lyrics_sub_mode != "off" and fe > 0.65) else ""
                if sub_exp:
                    p.drawText(QRectF(rr.left(), rr.top() - 4.0, rr.width(), 17.0), Qt.AlignmentFlag.AlignCenter, el)
                    self._draw_fitted_sub(p, QRectF(rr.left(), rr.top() + 13.0, rr.width(), 14.0), sub_exp, 7.2, 5.4, self._c("muted", int(alpha * 0.85)), self._lyric_type_t)
                else:
                    p.drawText(rr, Qt.AlignmentFlag.AlignCenter, el)
                if rr.top() >= vp.top() and rr.bottom() <= vp.bottom():
                    self._exp_lyric_rects.append((rr, ts))
        else:
            nf = self._font(9.0, QFont.Weight.Medium)
            p.setFont(nf)
            p.setPen(self._c("muted", 190))
            p.drawText(vp, Qt.AlignmentFlag.AlignCenter, self._tr("no_lyrics"))
        p.restore()

        dur = int(self.media.get("duration") or 0)
        pos_f = float(self.media.get("position") or 0.0)
        if playing and dur > 0 and not self.is_scrubbing:
            pos_f = min(float(dur), pos_f + (time.monotonic() - self._last_poll_time))
        progress = self.scrub_ratio if (self.is_scrubbing and dur > 0) else (clamp(pos_f / dur, 0.0, 1.0) if dur > 0 else 0.0)
        bar_y = area.bottom() - 27.0
        bar_h = 5.0 if (self.bar_hover or self.is_scrubbing) else 3.5
        bar_rect = QRectF(area.left(), bar_y, area.width(), bar_h)
        self.bar_hit_rect = QRectF(area.left(), bar_y - 6.0, area.width(), 16.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(bar_rect, bar_h * 0.5, bar_h * 0.5)
        if progress > 0.003:
            p.setBrush(self._c("bar_fg"))
            p.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), max(bar_h, bar_rect.width() * progress), bar_h), bar_h * 0.5, bar_h * 0.5)
        if (self.bar_hover or self.is_scrubbing) and dur > 0:
            self._draw_bar_time_tooltip(p, bar_rect, self.scrub_ratio if self.is_scrubbing else self.bar_hover_ratio, dur)

        ctrl_cy = area.bottom() - 10.0
        cx = area.center().x()
        self.btn_play_rect = QRectF(cx - 13, ctrl_cy - 13, 26, 26)
        self.btn_prev_rect = QRectF(cx - 50, ctrl_cy - 11, 22, 22)
        self.btn_next_rect = QRectF(cx + 28, ctrl_cy - 11, 22, 22)
        self.btn_shuffle_rect = QRectF()
        self.btn_repeat_rect = QRectF()
        self._draw_glass_button(p, self.btn_prev_rect, "prev", False)
        self._draw_glass_button(p, self.btn_play_rect, "pause" if playing else "play", True)
        self._draw_glass_button(p, self.btn_next_rect, "next", False)

    def _paint_mode_music(self, p: QPainter, area: QRectF, now: float):
        has_media = bool(self.media.get("hasSession"))
        playing = self.media.get("status") == "Playing"
        accent_c = QColor(self._th().get("accent", "#D85A8A"))
        self._exp_lyric_rects = []

        mt = clamp(self._music_lyr_t, 0.0, 1.0)
        me = mt * mt * (3.0 - 2.0 * mt)
        if me >= 0.995:
            self._paint_music_lyrics_panel(p, area, playing, has_media, accent_c)
            return

        if me > 0.005:
            p.save()
            p.setOpacity(1.0 - me)
            p.translate(0.0, -8.0 * me)

        cov_size = 62.0
        cov_rect = QRectF(area.left(), area.top() + 2, cov_size, cov_size)
        self._draw_cover(p, cov_rect, 15.0)

        text_x = cov_rect.right() + 14.0
        self.btn_like_rect = QRectF(area.right() - 30.0, area.top() + 3.0, 30.0, 30.0)
        self.btn_music_lyrics_rect = QRectF(area.right() - 66.0, area.top() + 3.0, 30.0, 30.0)
        text_w = self.btn_music_lyrics_rect.left() - text_x - 8.0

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
        if (self.bar_hover or self.is_scrubbing) and dur > 0:
            self._draw_bar_time_tooltip(p, bar_rect, self.scrub_ratio if self.is_scrubbing else self.bar_hover_ratio, dur)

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

        self._draw_music_lyrics_btn(p, self.btn_music_lyrics_rect, accent_c)
        self._draw_music_like_btn(p, self.btn_like_rect, accent_c)

        if me > 0.005:
            p.restore()
            p.save()
            p.setOpacity(me)
            p.translate(0.0, 8.0 * (1.0 - me))
            self._paint_music_lyrics_panel(p, area, playing, has_media, accent_c)
            p.restore()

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
        cx = area.center().x()
        seg_w = 186.0
        seg_h = 20.0
        seg_r = QRectF(cx - seg_w * 0.5, area.top() - 1.0, seg_w, seg_h)
        p.setBrush(self._c("surface"))
        p.setPen(QPen(self._c("border"), 0.8))
        p.drawRoundedRect(seg_r, 10.0, 10.0)
        self.btn_t_seg_timer = QRectF(seg_r.left() + 2.0, seg_r.top() + 2.0, seg_w * 0.5 - 2.0, seg_h - 4.0)
        self.btn_t_seg_sw = QRectF(seg_r.center().x(), seg_r.top() + 2.0, seg_w * 0.5 - 2.0, seg_h - 4.0)
        act_seg = self.btn_t_seg_timer if self.timer_submode == "timer" else self.btn_t_seg_sw
        p.setBrush(self._c("surface_act"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(act_seg, 8.0, 8.0)
        p.setFont(self._font(6.7, QFont.Weight.DemiBold))
        p.setPen(self._c("text") if self.timer_submode == "timer" else self._c("muted"))
        p.drawText(self.btn_t_seg_timer, Qt.AlignmentFlag.AlignCenter, self._tr("timer_sub_t"))
        p.setPen(self._c("text") if self.timer_submode == "stopwatch" else self._c("muted"))
        p.drawText(self.btn_t_seg_sw, Qt.AlignmentFlag.AlignCenter, self._tr("timer_sub_sw"))

        if self.timer_submode == "stopwatch":
            self.timer_preset_rects = {}
            self.btn_timer_minus = QRectF()
            self.btn_timer_plus = QRectF()
            self.timer_display_rect = QRectF()
            tot = max(0.0, self.sw_elapsed)
            mins_i = int(tot // 60)
            secs_i = int(tot % 60)
            tenths = int((tot * 10) % 10)
            sw_str = f"{mins_i:02d}:{secs_i:02d}.{tenths}"
            p.setFont(self._font(23.5, QFont.Weight.DemiBold))
            p.setPen(self._c("text"))
            p.drawText(QRectF(cx - 95, area.top() + 22, 190, 40), Qt.AlignmentFlag.AlignCenter, sw_str)

            lap_y = area.top() + 68.0
            if self.sw_laps:
                show_laps = self.sw_laps[:3]
                lw, lh, lg = 98.0, 23.0, 6.0
                tw_l = len(show_laps) * lw + (len(show_laps) - 1) * lg
                lx = cx - tw_l * 0.5
                p.setFont(self._font(6.9, QFont.Weight.Medium))
                for i, lv in enumerate(show_laps):
                    lnum = len(self.sw_laps) - i
                    lm, ls, lt = int(lv // 60), int(lv % 60), int((lv * 10) % 10)
                    lr = QRectF(lx, lap_y, lw, lh)
                    p.setBrush(self._c("surface"))
                    p.setPen(QPen(self._c("border"), 0.8))
                    p.drawRoundedRect(lr, 11.5, 11.5)
                    p.setPen(self._c("text", 215))
                    p.drawText(lr, Qt.AlignmentFlag.AlignCenter, f"#{lnum}  {lm:02d}:{ls:02d}.{lt}")
                    lx += lw + lg
            else:
                p.setFont(self._font(7.2, QFont.Weight.Normal))
                p.setPen(self._c("muted", 190))
                p.drawText(QRectF(area.left() + 12, lap_y, area.width() - 24, 23.0), Qt.AlignmentFlag.AlignCenter, self._tr("sw_hint"))

            by = area.bottom() - 32.0
            self.btn_timer_toggle = QRectF(cx - 126, by, 102, 30)
            self.btn_sw_lap = QRectF(cx - 16, by, 68, 30)
            self.btn_timer_reset = QRectF(cx + 60, by, 68, 30)

            hov_t = self.hovered_btn == "timer_toggle"
            p.setBrush(self._c("surface_hov") if hov_t else self._c("surface_act"))
            p.setPen(QPen(self._c("border"), 1.0))
            p.drawRoundedRect(self.btn_timer_toggle, 15.0, 15.0)
            p.setFont(self._font(7.9, QFont.Weight.DemiBold))
            p.setPen(self._c("text"))
            p.drawText(self.btn_timer_toggle, Qt.AlignmentFlag.AlignCenter, self._tr("pause") if self.sw_running else self._tr("start"))

            hov_l = self.hovered_btn == "sw_lap"
            p.setBrush(self._c("surface_hov") if hov_l else self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(self.btn_sw_lap, 15.0, 15.0)
            p.setFont(self._font(7.5, QFont.Weight.Medium))
            p.setPen(self._c("text", 220 if self.sw_elapsed > 0.05 else 110))
            p.drawText(self.btn_sw_lap, Qt.AlignmentFlag.AlignCenter, self._tr("lap"))

            hov_r = self.hovered_btn == "timer_reset"
            p.setBrush(self._c("surface_hov") if hov_r else self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(self.btn_timer_reset, 15.0, 15.0)
            p.setFont(self._font(7.5, QFont.Weight.Medium))
            p.setPen(self._c("text", 215))
            p.drawText(self.btn_timer_reset, Qt.AlignmentFlag.AlignCenter, self._tr("reset"))
            return

        self.btn_sw_lap = QRectF()
        t_str = fmt_time(int(math.ceil(self.timer_remaining)))
        self.timer_display_rect = QRectF(cx - 76, area.top() + 20, 152, 40)
        self.btn_timer_minus = QRectF(cx - 126, area.top() + 27, 40, 26)
        self.btn_timer_plus = QRectF(cx + 86, area.top() + 27, 40, 26)

        p.setFont(self._font(7.4, QFont.Weight.DemiBold))
        for rect, lbl in ((self.btn_timer_minus, self._tr("minus_1m")), (self.btn_timer_plus, self._tr("plus_1m"))):
            p.setBrush(self._c("surface"))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(rect, 13.0, 13.0)
            p.setPen(self._c("text", 215))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, lbl)

        p.setFont(self._font(23.5, QFont.Weight.DemiBold))
        flashing = time.monotonic() < self.timer_finished_flash
        p.setPen(QColor(45, 210, 120, 245) if flashing else self._c("text"))
        p.drawText(self.timer_display_rect, Qt.AlignmentFlag.AlignCenter, t_str)

        ratio = clamp(self.timer_remaining / max(1, self.timer_total), 0.0, 1.0)
        bar_rect = QRectF(area.left() + 20, area.top() + 62, area.width() - 40, 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._c("bar_bg"))
        p.drawRoundedRect(bar_rect, 2.0, 2.0)
        if ratio > 0:
            p.setBrush(self._c("bar_fg"))
            p.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), max(4.0, bar_rect.width() * ratio), 4.0), 2.0, 2.0)

        presets = [5, 15, 25, 45]
        pw, ph, gap = 64.0, 24.0, 8.0
        total_w = len(presets) * pw + (len(presets) - 1) * gap
        px = area.center().x() - total_w * 0.5
        py = area.top() + 74.0
        self.timer_preset_rects = {}
        p.setFont(self._font(7.4, QFont.Weight.Medium))

        for mins in presets:
            pr = QRectF(px, py, pw, ph)
            self.timer_preset_rects[mins] = pr
            selected = self.timer_total == mins * 60
            hov = self.hovered_btn == f"preset:{mins}"
            p.setBrush(self._c("surface_act") if selected else (self._c("surface_hov") if hov else self._c("surface")))
            p.setPen(QPen(self._c("border"), 0.9))
            p.drawRoundedRect(pr, 12.0, 12.0)
            p.setPen(self._c("text") if selected else self._c("muted"))
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter, f"{mins}{self._tr('m_unit')}")
            px += pw + gap

        by = area.bottom() - 32.0
        self.btn_timer_toggle = QRectF(area.center().x() - 112, by, 132, 30)
        self.btn_timer_reset = QRectF(area.center().x() + 28, by, 84, 30)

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

    def showEvent(self, event):
        super().showEvent(event)
        disable_win11_dwm_border(int(self.winId()))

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
            | Qt.WindowType.NoDropShadowWindowHint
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

    def showEvent(self, event):
        super().showEvent(event)
        disable_win11_dwm_border(int(self.winId()))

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
    ico_p = os.path.join(BUNDLE_DIR, "icon.ico")
    if not os.path.isfile(ico_p):
        ico_p = os.path.join(BUNDLE_DIR, "icon.png")
    if os.path.isfile(ico_p):
        app.setWindowIcon(QIcon(ico_p))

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
