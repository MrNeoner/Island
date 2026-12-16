import os
import sys
import json
import math
import struct
import time
import uuid
import winreg
import base64
import hashlib
import secrets
import threading
import webbrowser
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from PyQt6.QtCore import Qt, QRectF, QPointF, QPoint, pyqtSignal, QObject, QTimer, QPropertyAnimation, QParallelAnimationGroup, QEasingCurve
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QBrush, QLinearGradient, QPainterPath, QGuiApplication, QCursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QFrame,
    QLineEdit, QScrollArea, QApplication, QStackedWidget, QGraphicsOpacityEffect
)

REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPES = "user-library-read user-library-modify user-read-playback-state user-modify-playback-state user-read-currently-playing"
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "Island"


def get_autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, AUTOSTART_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(enabled: bool):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as k:
            try:
                winreg.DeleteValue(k, "LiquidIsland")
            except FileNotFoundError:
                pass
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    cmd = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
                winreg.SetValueEx(k, AUTOSTART_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
    except Exception:
        pass


class DiscordRPCBridge:
    def __init__(self, app_id: str = "", enabled: bool = False):
        self.app_id = (app_id or "").strip()
        self.enabled = bool(enabled and self.app_id)
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._running = True
        self._pipe = None
        self._state = None
        self._last_sent_sig = None
        self._last_start_ts = 0.0
        self._last_connect_try = 0.0
        self._reconnect_needed = False
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def configure(self, app_id: str, enabled: bool):
        cid = (app_id or "").strip()
        with self._lock:
            changed_id = cid != self.app_id
            self.app_id = cid
            self.enabled = bool(enabled and cid)
            if changed_id:
                self._reconnect_needed = True
            if not self.enabled:
                self._state = {"clear": True}
            self._last_sent_sig = None
            self._last_connect_try = 0.0
        self._event.set()

    def update_presence(
        self,
        has_session: bool,
        title: str,
        artist: str,
        app_name: str,
        playing: bool,
        position: float,
        duration: int,
        cover_url: str = "",
        album_name: str = "",
        track_url: str = "",
        album_url: str = "",
        artist_url: str = "",
    ):
        with self._lock:
            if not self.enabled:
                return
            if not has_session or not title:
                st = {"clear": True}
            else:
                st = {
                    "clear": False,
                    "title": title.strip()[:128],
                    "artist": artist.strip()[:128],
                    "app": (app_name or "").strip()[:64],
                    "playing": bool(playing),
                    "position": max(0.0, float(position)),
                    "duration": max(0, int(duration)),
                    "cover_url": (cover_url or "").strip(),
                    "album_name": (album_name or "").strip()[:128],
                    "track_url": (track_url or "").strip(),
                    "album_url": (album_url or "").strip(),
                    "artist_url": (artist_url or "").strip(),
                    "ts": time.time(),
                }
            self._state = st
        self._event.set()

    def stop(self):
        self._running = False
        with self._lock:
            self._state = {"clear": True}
        self._event.set()

    def _close_pipe(self):
        p = self._pipe
        self._pipe = None
        if p is not None:
            try:
                p.close()
            except Exception:
                pass

    def _send_packet(self, opcode: int, payload: dict) -> bool:
        if self._pipe is None:
            return False
        try:
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            hdr = struct.pack("<II", opcode, len(raw))
            self._pipe.write(hdr + raw)
            self._pipe.flush()
            return True
        except Exception:
            self._close_pipe()
            return False

    def _read_packet(self):
        if self._pipe is None:
            return None
        try:
            hdr = self._pipe.read(8)
            if not hdr or len(hdr) < 8:
                self._close_pipe()
                return None
            op, length = struct.unpack("<II", hdr)
            if length <= 0 or length > 262144:
                self._close_pipe()
                return None
            body = self._pipe.read(length)
            return op, json.loads(body.decode("utf-8", errors="ignore"))
        except Exception:
            self._close_pipe()
            return None

    def _connect(self) -> bool:
        if self._pipe is not None:
            return True
        now = time.monotonic()
        if now - self._last_connect_try < 6.0:
            return False
        self._last_connect_try = now
        for i in range(10):
            path = f"\\\\.\\pipe\\discord-ipc-{i}"
            try:
                f = open(path, "r+b", buffering=0)
                self._pipe = f
                if self._send_packet(0, {"v": 1, "client_id": self.app_id}):
                    resp = self._read_packet()
                    if resp is not None:
                        return True
                self._close_pipe()
            except Exception:
                self._close_pipe()
        return False

    def _push_state(self, st: dict):
        if st.get("clear"):
            if self._pipe is not None:
                self._send_packet(1, {
                    "cmd": "SET_ACTIVITY",
                    "args": {"pid": os.getpid(), "activity": None},
                    "nonce": str(uuid.uuid4()),
                })
                self._read_packet()
            self._last_sent_sig = ("clear",)
            self._last_start_ts = 0.0
            if not self.enabled:
                self._close_pipe()
            return

        if not self._connect():
            return

        now = time.time()
        elapsed = max(0.0, now - st["ts"]) if st["playing"] else 0.0
        cur_pos = st["position"] + elapsed
        dur = st["duration"]
        if dur > 0:
            cur_pos = min(float(dur), cur_pos)
        start_ts = now - cur_pos

        sig = (
            st["title"],
            st["artist"],
            st["app"],
            st["playing"],
            st["cover_url"],
            st["album_name"],
            st["track_url"],
            st["album_url"],
            dur,
        )
        pos_jumped = st["playing"] and dur > 0 and abs(start_ts - self._last_start_ts) > 2.6
        if sig == self._last_sent_sig and not pos_jumped:
            return

        app_lbl = st["app"] or "Island"
        activity = {
            "type": 2,
            "name": app_lbl,
            "status_display_type": 0,
            "details": st["title"],
            "state": st["artist"] or app_lbl,
        }
        if st["track_url"]:
            activity["details_url"] = st["track_url"]
        if st["artist_url"]:
            activity["state_url"] = st["artist_url"]

        assets = {}
        if st["cover_url"]:
            assets["large_image"] = st["cover_url"]
        if st["album_name"]:
            assets["large_text"] = st["album_name"]
        if st["album_url"]:
            assets["large_url"] = st["album_url"]
        if assets:
            activity["assets"] = assets

        buttons = []
        if st["track_url"]:
            buttons.append({"label": f"Listen on {app_lbl}"[:32], "url": st["track_url"]})
        buttons.append({"label": "Island", "url": "https://github.com/MrNeoner/Island"})
        activity["buttons"] = buttons[:2]

        if st["playing"] and dur > 0:
            activity["timestamps"] = {
                "start": int(start_ts),
                "end": int(start_ts + dur),
            }

        ok = self._send_packet(1, {
            "cmd": "SET_ACTIVITY",
            "args": {"pid": os.getpid(), "activity": activity},
            "nonce": str(uuid.uuid4()),
        })
        if ok:
            self._read_packet()
            self._last_sent_sig = sig
            self._last_start_ts = start_ts

    def _loop(self):
        while self._running:
            self._event.wait(timeout=7.0)
            self._event.clear()
            with self._lock:
                st = dict(self._state) if self._state is not None else None
                en = self.enabled
                reconn = self._reconnect_needed
                self._reconnect_needed = False
            if reconn:
                self._close_pipe()
            if st is None:
                continue
            if not en and not st.get("clear"):
                continue
            self._push_state(st)
        self._close_pipe()


class SpotifyBridge(QObject):
    auth_changed = pyqtSignal(bool, str)
    state_synced = pyqtSignal(dict)

    def __init__(self, load_cfg_fn, save_cfg_fn):
        super().__init__()
        self._load_cfg = load_cfg_fn
        self._save_cfg = save_cfg_fn
        self._lock = threading.Lock()
        self._server = None
        cfg = self._load_cfg()
        self.client_id = str(cfg.get("spotify_client_id", "")).strip()
        self.access_token = str(cfg.get("spotify_access_token", "")).strip()
        self.refresh_token = str(cfg.get("spotify_refresh_token", "")).strip()
        self.expires_at = float(cfg.get("spotify_expires_at", 0.0) or 0.0)
        self.user_name = str(cfg.get("spotify_user", "")).strip()
        self.track_id = ""
        self.is_liked = False
        self.shuffle_state = None
        self.repeat_state = None

    def is_connected(self) -> bool:
        return bool(self.client_id and (self.access_token or self.refresh_token))

    def _persist(self):
        cfg = self._load_cfg()
        cfg["spotify_client_id"] = self.client_id
        cfg["spotify_access_token"] = self.access_token
        cfg["spotify_refresh_token"] = self.refresh_token
        cfg["spotify_expires_at"] = self.expires_at
        cfg["spotify_user"] = self.user_name
        self._save_cfg(cfg)

    def logout(self):
        with self._lock:
            self.access_token = ""
            self.refresh_token = ""
            self.expires_at = 0.0
            self.user_name = ""
            self.track_id = ""
            self.is_liked = False
            self._persist()
        self.auth_changed.emit(False, "")

    def start_login(self, client_id: str):
        cid = client_id.strip()
        if not cid:
            self.auth_changed.emit(False, "Client ID required")
            return
        self.client_id = cid
        self._persist()

        verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode("ascii").rstrip("=")
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        state_tok = secrets.token_urlsafe(16)

        params = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": cid,
            "scope": SCOPES,
            "redirect_uri": REDIRECT_URI,
            "state": state_tok,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        })
        auth_url = f"https://accounts.spotify.com/authorize?{params}"

        bridge = self

        class CallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_error(404)
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                code = (qs.get("code") or [""])[0]
                err = (qs.get("error") or [""])[0]
                if code and not err:
                    ok, msg = bridge._exchange_code(cid, code, verifier)
                    body = (
                        "<html><body style='font-family:sans-serif;background:#111;color:#fff;display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                        f"<div style='text-align:center'><h2>{'Spotify подключён' if ok else 'Ошибка входа'}</h2><p>{msg}</p><p style='opacity:.6'>Можно закрыть эту вкладку</p></div></body></html>"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    body = b"<html><body style='font-family:sans-serif;background:#111;color:#fff;padding:40px'>Auth cancelled.</body></html>"
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    bridge.auth_changed.emit(False, err or "cancelled")
                threading.Thread(target=bridge._close_cb_server, daemon=True).start()

        def run_srv():
            try:
                self._close_cb_server()
                srv = HTTPServer(("127.0.0.1", 8888), CallbackHandler)
                srv.timeout = 180
                self._server = srv
                webbrowser.open(auth_url)
                srv.handle_request()
            except Exception as e:
                self.auth_changed.emit(False, str(e))
            finally:
                self._close_cb_server()

        threading.Thread(target=run_srv, daemon=True).start()

    def _close_cb_server(self):
        srv = self._server
        self._server = None
        if srv:
            try:
                srv.server_close()
            except Exception:
                pass

    def _exchange_code(self, cid: str, code: str, verifier: str):
        data = urllib.parse.urlencode({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": cid,
            "code_verifier": verifier,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://accounts.spotify.com/api/token",
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                tok = json.loads(resp.read().decode("utf-8"))
            with self._lock:
                self.access_token = tok.get("access_token", "")
                if tok.get("refresh_token"):
                    self.refresh_token = tok["refresh_token"]
                self.expires_at = time.time() + float(tok.get("expires_in", 3600)) - 60.0
                self._persist()
            me = self._api("GET", "/me")
            name = (me or {}).get("display_name") or (me or {}).get("id") or "Spotify"
            with self._lock:
                self.user_name = name
                self._persist()
            self.auth_changed.emit(True, name)
            self.sync_async()
            return True, name
        except Exception as e:
            self.auth_changed.emit(False, str(e))
            return False, str(e)

    def _ensure_token(self) -> str:
        with self._lock:
            if self.access_token and time.time() < self.expires_at:
                return self.access_token
            if not self.refresh_token or not self.client_id:
                return ""
            cid = self.client_id
            rtok = self.refresh_token
        data = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": rtok,
            "client_id": cid,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://accounts.spotify.com/api/token",
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                tok = json.loads(resp.read().decode("utf-8"))
            with self._lock:
                self.access_token = tok.get("access_token", "")
                if tok.get("refresh_token"):
                    self.refresh_token = tok["refresh_token"]
                self.expires_at = time.time() + float(tok.get("expires_in", 3600)) - 60.0
                self._persist()
                return self.access_token
        except Exception:
            return ""

    def _api(self, method: str, endpoint: str, body: dict | None = None):
        tok = self._ensure_token()
        if not tok:
            return None
        url = f"https://api.spotify.com/v1{endpoint}"
        headers = {"Authorization": f"Bearer {tok}"}
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=raw, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                content = resp.read()
                if not content:
                    return {}
                return json.loads(content.decode("utf-8"))
        except Exception:
            return None

    def sync_async(self):
        if not self.is_connected():
            return

        def worker():
            pb = self._api("GET", "/me/player")
            if not isinstance(pb, dict):
                return
            item = pb.get("item") or {}
            tid = item.get("id") or ""
            shuf = pb.get("shuffle_state")
            rep_raw = pb.get("repeat_state") or "off"
            rep = "list" if rep_raw == "context" else ("track" if rep_raw == "track" else "off")
            alb = item.get("album") or {}
            imgs = alb.get("images") or []
            arts = item.get("artists") or []
            track_url = (item.get("external_urls") or {}).get("spotify", "")
            album_name = (alb.get("name") or "").strip()
            album_url = (alb.get("external_urls") or {}).get("spotify", "")
            artist_url = ((arts[0].get("external_urls") or {}).get("spotify", "")) if arts else ""
            cover_url = (imgs[0].get("url") or "") if imgs else ""
            liked = self.is_liked
            if tid:
                chk = self._api("GET", f"/me/tracks/contains?ids={urllib.parse.quote(tid)}")
                if isinstance(chk, list) and chk:
                    liked = bool(chk[0])
            self.track_id = tid
            self.is_liked = liked
            self.shuffle_state = shuf
            self.repeat_state = rep
            self.state_synced.emit({
                "track_id": tid,
                "liked": liked,
                "shuffle": shuf,
                "repeat": rep,
                "track_url": track_url,
                "album_name": album_name,
                "album_url": album_url,
                "artist_url": artist_url,
                "cover_url": cover_url,
            })

        threading.Thread(target=worker, daemon=True).start()

    def toggle_like_async(self):
        if not self.is_connected():
            return False

        def worker():
            tid = self.track_id
            if not tid:
                pb = self._api("GET", "/me/player")
                if isinstance(pb, dict):
                    tid = (pb.get("item") or {}).get("id") or ""
                    self.track_id = tid
            if not tid:
                return
            target_liked = not self.is_liked
            method = "PUT" if target_liked else "DELETE"
            res = self._api(method, f"/me/tracks?ids={urllib.parse.quote(tid)}")
            if res is not None:
                self.is_liked = target_liked
                self.state_synced.emit({
                    "track_id": tid,
                    "liked": target_liked,
                    "shuffle": self.shuffle_state,
                    "repeat": self.repeat_state,
                })

        threading.Thread(target=worker, daemon=True).start()
        return True

    def set_shuffle_async(self, state: bool):
        if not self.is_connected():
            return
        val = "true" if state else "false"
        threading.Thread(target=lambda: self._api("PUT", f"/me/player/shuffle?state={val}"), daemon=True).start()

    def set_repeat_async(self, mode: str):
        if not self.is_connected():
            return
        sp_mode = "context" if mode == "list" else ("track" if mode == "track" else "off")
        threading.Thread(target=lambda: self._api("PUT", f"/me/player/repeat?state={sp_mode}"), daemon=True).start()


def _disable_win11_dwm_border(hwnd: int):
    if not hwnd:
        return
    try:
        import ctypes as _ct
        from ctypes import wintypes as _wt
        import sys as _sys
        dwm = _ct.windll.dwmapi
        nc_policy = _ct.c_int(1)
        dwm.DwmSetWindowAttribute(_wt.HWND(hwnd), 2, _ct.byref(nc_policy), _ct.sizeof(nc_policy))
        if _sys.getwindowsversion().build >= 22000:
            corner = _ct.c_int(1)
            dwm.DwmSetWindowAttribute(_wt.HWND(hwnd), 33, _ct.byref(corner), _ct.sizeof(corner))
            border_none = _ct.c_uint(0xFFFFFFFE)
            dwm.DwmSetWindowAttribute(_wt.HWND(hwnd), 34, _ct.byref(border_none), _ct.sizeof(border_none))
    except Exception:
        pass


class CustomTrayPopup(QWidget):
    def __init__(self, island):
        super().__init__(None)
        self.island = island
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self._items = []
        self._rects = []
        self._hov = -1
        self._w = 224
        self._row_h = 34
        self._pad = 8

    def showEvent(self, event):
        super().showEvent(event)
        _disable_win11_dwm_border(int(self.winId()))

    def open_at_cursor(self):
        ru = self.island.lang == "ru"
        self._items = [
            ("toggle", "Развернуть / Свернуть" if ru else "Expand / Collapse", self.island.toggle_expanded),
            ("pin", ("Открепить" if self.island.pinned else "Закрепить") if ru else ("Unpin" if self.island.pinned else "Pin"), self.island.toggle_pinned),
            ("vis", ("Скрыть" if self.island.isVisible() else "Показать Island") if ru else ("Hide" if self.island.isVisible() else "Show Island"), self.island._toggle_visibility),
            ("settings", "Настройки" if ru else "Settings", self.island.open_settings),
            ("sep", "", None),
            ("quit", "Выключить Island" if ru else "Quit Island", self.island.quit_app),
        ]
        h = self._pad * 2
        for kind, _, _ in self._items:
            h += 9 if kind == "sep" else self._row_h
        self.setFixedSize(self._w, h)
        self._hov = -1

        pos = QCursor.pos()
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRectF(0, 0, 1920, 1040).toRect()
        x = min(max(geo.left() + 8, pos.x() - self._w // 2), geo.right() - self._w - 8)
        y = pos.y() - h - 10
        if y < geo.top() + 8:
            y = pos.y() + 10
        self.move(int(x), int(y))
        self.show()
        self.raise_()
        self.activateWindow()
        if hasattr(self, "ascii_banner"):
            self.ascii_banner.set_running(self._cur_page == "home")
        if hasattr(self, "lyrics_preview"):
            self.lyrics_preview.set_running(self._cur_page == "lyrics")
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        th = self.island._th()
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        p.setBrush(QColor(th["menu_bg"]))
        p.setPen(QPen(self.island._c("border"), 1.0))
        p.drawRoundedRect(r, 14.0, 14.0)

        self._rects = []
        y = float(self._pad)
        f = self.island._font(8.2, QFont.Weight.Medium)
        p.setFont(f)
        for idx, (kind, label, _) in enumerate(self._items):
            if kind == "sep":
                p.setPen(QPen(self.island._c("border"), 0.8))
                p.drawLine(QPointF(14, y + 4.5), QPointF(self.width() - 14, y + 4.5))
                self._rects.append(QRectF())
                y += 9.0
                continue
            row = QRectF(self._pad, y, self.width() - self._pad * 2, self._row_h)
            self._rects.append(row)
            if idx == self._hov:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(230, 60, 90, 45) if kind == "quit" else self.island._c("surface_hov"))
                p.drawRoundedRect(row, 9.0, 9.0)

            icx = row.left() + 18.0
            icy = row.center().y()
            fg = QColor(225, 55, 85) if kind == "quit" else QColor(th["menu_fg"])
            p.setPen(QPen(fg, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            if kind == "toggle":
                p.drawLine(QPointF(icx - 4, icy - 2), QPointF(icx, icy - 5.5))
                p.drawLine(QPointF(icx, icy - 5.5), QPointF(icx + 4, icy - 2))
                p.drawLine(QPointF(icx - 4, icy + 2), QPointF(icx, icy + 5.5))
                p.drawLine(QPointF(icx, icy + 5.5), QPointF(icx + 4, icy + 2))
            elif kind == "pin":
                p.drawRoundedRect(QRectF(icx - 3.2, icy - 4.4, 6.4, 4.0), 1.3, 1.3)
                p.drawLine(QPointF(icx - 4, icy + 0.2), QPointF(icx + 4, icy + 0.2))
                p.drawLine(QPointF(icx, icy + 0.4), QPointF(icx, icy + 4.8))
            elif kind == "vis":
                p.drawEllipse(QPointF(icx, icy), 2.1, 2.1)
                p.drawArc(QRectF(icx - 6, icy - 4, 12, 8), 0, 180 * 16)
                p.drawArc(QRectF(icx - 6, icy - 4, 12, 8), 180 * 16, 180 * 16)
            elif kind == "settings":
                p.drawLine(QPointF(icx - 5.5, icy - 3), QPointF(icx + 5.5, icy - 3))
                p.drawLine(QPointF(icx - 5.5, icy + 3), QPointF(icx + 5.5, icy + 3))
                p.setBrush(fg)
                p.drawEllipse(QPointF(icx - 1.8, icy - 3), 1.8, 1.8)
                p.drawEllipse(QPointF(icx + 2.2, icy + 3), 1.8, 1.8)
            elif kind == "quit":
                p.drawArc(QRectF(icx - 4.5, icy - 4.5, 9, 9), 130 * 16, 280 * 16)
                p.drawLine(QPointF(icx, icy - 5.5), QPointF(icx, icy - 0.5))

            p.setPen(fg)
            p.drawText(QRectF(row.left() + 36, row.top(), row.width() - 42, row.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            y += self._row_h

    def mouseMoveEvent(self, e):
        pos = e.position()
        nh = -1
        for i, r in enumerate(self._rects):
            if not r.isEmpty() and r.contains(pos):
                nh = i
                break
        if nh != self._hov:
            self._hov = nh
            self.setCursor(Qt.CursorShape.PointingHandCursor if nh >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            self.close()
            return
        pos = e.position()
        for i, r in enumerate(self._rects):
            if not r.isEmpty() and r.contains(pos):
                cb = self._items[i][2]
                self.close()
                if cb:
                    QTimer.singleShot(10, cb)
                return
        self.close()


class CloseIconButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fg = QColor("#111111")
        self._bg = QColor("#FFFFFF")
        self._border = QColor("#E2E8F0")
        self._hov = False

    def set_colors(self, fg: str, bg: str, border: str):
        self._fg = QColor(fg)
        self._bg = QColor(bg)
        self._border = QColor(border)
        self.update()

    def enterEvent(self, e):
        self._hov = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hov = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        if self._hov:
            p.setBrush(QColor("#E11D48"))
            p.setPen(Qt.PenStyle.NoPen)
            fg = QColor("#FFFFFF")
        else:
            p.setBrush(self._bg)
            p.setPen(QPen(self._border, 1.0))
            fg = self._fg
        p.drawRoundedRect(r, 9.0, 9.0)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        p.setPen(QPen(fg, 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - 4.8, cy - 4.8), QPointF(cx + 4.8, cy + 4.8))
        p.drawLine(QPointF(cx + 4.8, cy - 4.8), QPointF(cx - 4.8, cy + 4.8))


class BackIconButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(30, 30)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fg = QColor("#222222")
        self._bg = QColor("#FFFFFF")
        self._border = QColor("#E2E6EE")
        self._accent = QColor("#2563EB")
        self._hov = False

    def set_colors(self, fg: str, bg: str, border: str, accent: str):
        self._fg = QColor(fg)
        self._bg = QColor(bg)
        self._border = QColor(border)
        self._accent = QColor(accent)
        self.update()

    def enterEvent(self, e):
        self._hov = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hov = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        if self._hov:
            p.setBrush(self._accent)
            p.setPen(Qt.PenStyle.NoPen)
            lum = 0.299 * self._accent.red() + 0.587 * self._accent.green() + 0.114 * self._accent.blue()
            fg = QColor("#0A0A0D") if lum > 165 else QColor("#FFFFFF")
        else:
            p.setBrush(self._bg)
            p.setPen(QPen(self._border, 1.0))
            fg = self._fg
        p.drawRoundedRect(r, 9.0, 9.0)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        p.setPen(QPen(fg, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(cx + 4.5, cy), QPointF(cx - 4.5, cy))
        p.drawLine(QPointF(cx - 0.5, cy - 4.2), QPointF(cx - 4.8, cy))
        p.drawLine(QPointF(cx - 0.5, cy + 4.2), QPointF(cx - 4.8, cy))


class CategoryIconBadge(QWidget):
    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._accent = QColor("#2563EB")
        self.setFixedSize(44, 44)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_accent(self, accent: str):
        self._accent = QColor(accent)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 36)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0.0, 0.0, self.width(), self.height()), 12.0, 12.0)

        cx, cy = self.width() * 0.5, self.height() * 0.5
        c = self._accent
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)

        if self.kind == "appearance":
            sc = 1.0
            ox, oy = cx - 12.0 * sc, cy - 12.0 * sc
            pal = QPainterPath()
            pal.setFillRule(Qt.FillRule.OddEvenFill)
            pal.moveTo(ox + 12.0 * sc, oy + 3.0 * sc)
            pal.cubicTo(ox + 6.9 * sc, oy + 3.0 * sc, ox + 3.0 * sc, oy + 7.0 * sc, ox + 3.0 * sc, oy + 12.0 * sc)
            pal.cubicTo(ox + 3.0 * sc, oy + 17.0 * sc, ox + 7.0 * sc, oy + 21.0 * sc, ox + 12.0 * sc, oy + 21.0 * sc)
            pal.cubicTo(ox + 13.4 * sc, oy + 21.0 * sc, ox + 14.3 * sc, oy + 20.0 * sc, ox + 14.3 * sc, oy + 18.8 * sc)
            pal.cubicTo(ox + 14.3 * sc, oy + 18.2 * sc, ox + 14.1 * sc, oy + 17.7 * sc, ox + 13.8 * sc, oy + 17.3 * sc)
            pal.cubicTo(ox + 13.5 * sc, oy + 16.9 * sc, ox + 13.4 * sc, oy + 16.5 * sc, ox + 13.4 * sc, oy + 16.0 * sc)
            pal.cubicTo(ox + 13.4 * sc, oy + 15.0 * sc, ox + 14.2 * sc, oy + 14.2 * sc, ox + 15.2 * sc, oy + 14.2 * sc)
            pal.lineTo(ox + 17.2 * sc, oy + 14.2 * sc)
            pal.cubicTo(ox + 19.4 * sc, oy + 14.2 * sc, ox + 21.0 * sc, oy + 12.5 * sc, ox + 21.0 * sc, oy + 10.4 * sc)
            pal.cubicTo(ox + 21.0 * sc, oy + 6.2 * sc, ox + 17.0 * sc, oy + 3.0 * sc, ox + 12.0 * sc, oy + 3.0 * sc)
            pal.closeSubpath()
            for hx, hy in ((7.2, 11.4), (9.4, 7.6), (14.4, 7.4), (17.2, 10.4)):
                pal.addEllipse(QPointF(ox + hx * sc, oy + hy * sc), 1.45 * sc, 1.45 * sc)
            p.drawPath(pal)

        elif self.kind == "lyrics":
            sc = 0.96
            ox, oy = cx - 11.8 * sc, cy - 12.3 * sc
            stem = QPainterPath()
            stem.moveTo(ox + 7.7 * sc, oy + 17.8 * sc)
            stem.lineTo(ox + 7.7 * sc, oy + 7.5 * sc)
            stem.quadTo(ox + 7.7 * sc, oy + 6.35 * sc, ox + 8.85 * sc, oy + 6.15 * sc)
            stem.lineTo(ox + 18.6 * sc, oy + 4.52 * sc)
            stem.quadTo(ox + 19.7 * sc, oy + 4.34 * sc, ox + 19.7 * sc, oy + 5.45 * sc)
            stem.lineTo(ox + 19.7 * sc, oy + 15.8 * sc)
            stem.lineTo(ox + 17.5 * sc, oy + 15.8 * sc)
            stem.lineTo(ox + 17.5 * sc, oy + 8.1 * sc)
            stem.lineTo(ox + 9.9 * sc, oy + 9.4 * sc)
            stem.lineTo(ox + 9.9 * sc, oy + 17.8 * sc)
            stem.closeSubpath()
            p.drawPath(stem)
            for hx, hy in ((6.8, 18.0), (16.6, 16.0)):
                p.save()
                p.translate(ox + hx * sc, oy + hy * sc)
                p.rotate(-18.0)
                p.drawEllipse(QPointF(0.0, 0.0), 3.15 * sc, 2.35 * sc)
                p.restore()

        elif self.kind == "integrations":
            body = QPainterPath()
            body.addRoundedRect(QRectF(cx - 7.4, cy - 4.4, 12.2, 12.2), 2.8, 2.8)
            top_tab = QPainterPath()
            top_tab.addEllipse(QPointF(cx - 1.3, cy - 5.9), 2.85, 2.85)
            right_tab = QPainterPath()
            right_tab.addEllipse(QPointF(cx + 6.3, cy + 1.7), 2.85, 2.85)
            puz = body.united(top_tab).united(right_tab)
            cut = QPainterPath()
            cut.addEllipse(QPointF(cx - 7.2, cy + 1.7), 2.4, 2.4)
            p.drawPath(puz.subtracted(cut))

        else:
            gear = QPainterPath()
            gear.setFillRule(Qt.FillRule.OddEvenFill)
            outer_r = 9.0
            inner_r = 6.7
            teeth = 8
            pts = []
            for i in range(teeth * 4):
                ang = (i / (teeth * 4)) * math.tau
                phase = i % 4
                r_use = outer_r if phase in (1, 2) else inner_r
                pts.append(QPointF(cx + math.cos(ang) * r_use, cy + math.sin(ang) * r_use))
            gear.moveTo(pts[0])
            for pt in pts[1:]:
                gear.lineTo(pt)
            gear.closeSubpath()
            gear.addEllipse(QPointF(cx, cy), 3.1, 3.1)
            p.drawPath(gear)
        p.end()


class ThemeSwatchButton(QPushButton):
    def __init__(self, title: str, bg_rgb: tuple, acc_hex: str, parent=None):
        super().__init__(title, parent)
        self._sw_bg = QColor(*bg_rgb)
        self._sw_acc = QColor(acc_hex)
        self.setFixedHeight(36)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() * 0.5
        cx = 16.0
        p.setPen(QPen(QColor(255, 255, 255, 160), 1.2))
        p.setBrush(self._sw_bg)
        p.drawEllipse(QPointF(cx, cy), 6.2, 6.2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._sw_acc)
        p.drawEllipse(QPointF(cx + 2.2, cy), 3.3, 3.3)
        p.end()


class SettingsAsciiBanner(QFrame):
    def __init__(self, island, parent=None):
        super().__init__(parent)
        self.island = island
        self.setObjectName("card")
        self.setMinimumHeight(250)
        self.setMouseTracking(True)
        self._phase = 0.0
        self._secret_rect = QRectF()
        self._secret_hov = False
        self._mono = QFont(getattr(island, "_ascii_font", QFont("JetBrains Mono")))
        self._mono.setPointSizeF(8.0)
        self._mono.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self._mono.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        self._items = (
            ("echoes in the dark", 0.02, 0.09, 8.2, 0.0, False, 1),
            ("静寂 · silence", 0.34, 0.08, 6.4, 1.4, True, 1),
            (".:*~", 0.66, 0.10, 10.6, 2.3, False, 0),
            ("ночной горизонт", 0.86, 0.11, -7.2, 0.7, False, 1),
            ("夢 · reverie", 0.18, 0.17, 7.1, 5.1, True, 0),
            ("// 0x00", 0.50, 0.16, 11.4, 3.3, False, 0),
            ("beyond the glass", 0.76, 0.19, 8.8, 1.9, False, 1),
            ("between signals", 0.08, 0.25, 10.2, 0.9, False, 1),
            ("霧 · mist", 0.38, 0.24, -6.5, 4.4, True, 0),
            ("куда уходит звук", 0.62, 0.26, 7.6, 3.1, True, 2),
            ("· · · *", 0.92, 0.25, 12.0, 2.6, False, 0),
            ("phantom pulse", 0.24, 0.33, 9.4, 1.2, False, 0),
            ("между частот", 0.54, 0.34, -7.8, 5.5, False, 1),
            ("< ~ ~ >", 0.80, 0.35, 10.8, 0.4, True, 0),
            ("ghost frequency", 0.04, 0.42, 6.6, 2.0, False, 1),
            ("残響 · resonance", 0.32, 0.41, 8.0, 3.8, True, 1),
            ("月光 · moonlight", 0.68, 0.44, 8.9, 4.2, True, 2),
            ("эхо в пустоте", 0.90, 0.46, -6.9, 1.6, False, 1),
            ("/// echo", 0.14, 0.54, 11.6, 2.9, False, 0),
            ("hollow neon", 0.46, 0.55, -8.4, 0.3, False, 0),
            ("星屑 · stardust", 0.74, 0.56, 7.4, 4.9, True, 1),
            ("lost in static", 0.06, 0.64, 9.2, 1.1, False, 1),
            ("тихий эфир", 0.36, 0.66, 7.2, 3.6, True, 2),
            (":: drift ::", 0.64, 0.63, 11.2, 0.5, False, 0),
            ("шёпот волны", 0.88, 0.65, -7.5, 2.2, False, 1),
            ("深海 · abyss", 0.22, 0.73, 6.8, 5.7, True, 0),
            ("pale wavelength", 0.52, 0.75, 9.8, 1.7, False, 1),
            ("~^~^~", 0.78, 0.74, -10.2, 3.9, False, 0),
            ("velvet horizon", 0.03, 0.83, 7.8, 4.8, False, 1),
            ("影 · afterglow", 0.30, 0.85, 8.5, 2.7, True, 2),
            ("стеклянный свет", 0.58, 0.84, -7.0, 0.8, False, 1),
            ("за гранью шума", 0.82, 0.83, 6.9, 1.8, False, 1),
            ("虚空 · void", 0.16, 0.92, -6.2, 4.1, True, 0),
            ("<< sync >>", 0.44, 0.93, 10.5, 2.4, False, 0),
            ("silent orbit", 0.70, 0.92, 8.6, 5.3, False, 1),
            ("夜風 · night wind", 0.94, 0.91, -7.6, 1.3, True, 0),
        )
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_running(self, on: bool):
        if on:
            if not self._timer.isActive():
                self._timer.start(55)
        else:
            self._timer.stop()

    def _tick(self):
        self._phase += 0.055
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        clip = QPainterPath()
        clip.addRoundedRect(r, 13.0, 13.0)
        p.setClipPath(clip)

        w = r.width()
        h = r.height()
        if w < 40 or h < 40:
            p.end()
            return

        th = self.island._th()
        acc = QColor(th["accent"])
        fg = QColor(th["menu_fg"])
        muted = QColor(th.get("muted_hex", "#8A909E"))
        card_c = QColor(th.get("card_bg", "#15171E" if th.get("dark") else "#FFFFFF"))
        is_dark = bool(th.get("dark", False))
        jp_fam = getattr(self.island, "jp_font_family", "")
        layer_fonts = []
        for pt_sz in (6.8, 8.0, 9.1):
            lf = QFont(self._mono)
            lf.setPointSizeF(pt_sz)
            if jp_fam:
                lf.setFamilies([self._mono.family(), jp_fam])
            layer_fonts.append(lf)

        span_x = w + 260.0
        self._secret_rect = QRectF()
        for txt, fx, fy, spd, ph, use_acc, depth in self._items:
            x = ((fx * span_x + self._phase * spd) % span_x) - 130.0
            y = fy * (h - 22.0) + 13.0 + math.sin(self._phase * (0.9 + depth * 0.18) + ph) * (4.0 + depth * 1.4)
            edge_fade = min(1.0, max(0.0, (x + 100.0) / 100.0), max(0.0, (w + 70.0 - x) / 105.0))
            tw = 0.58 + 0.42 * math.sin(self._phase * 0.85 + ph)
            depth_scale = (0.72, 1.0, 1.18)[depth]
            is_secret = (txt == "星屑 · stardust")
            base_a = ((98 if use_acc else 74) if is_dark else (106 if use_acc else 78)) * depth_scale
            a = min(240, int((230 if (is_secret and self._secret_hov) else base_a) * edge_fade * (1.0 if (is_secret and self._secret_hov) else tw)))
            if a <= 3:
                continue
            p.setFont(layer_fonts[depth])
            if is_secret:
                fm_s = QFontMetrics(layer_fonts[depth])
                sw = float(fm_s.horizontalAdvance(txt))
                sh = float(fm_s.height())
                self._secret_rect = QRectF(x - 4.0, y - sh + 2.0, sw + 8.0, sh + 6.0)
            c = QColor(acc) if use_acc else QColor(muted)
            c.setAlpha(a)
            p.setPen(c)
            p.drawText(QPointF(x, y), txt)

        halo = QRectF(w * 0.22, h * 0.5 - 22.0, w * 0.56, 44.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(card_c.red(), card_c.green(), card_c.blue(), 195))
        p.drawRoundedRect(halo, 14.0, 14.0)

        logo_f = QFont(self._mono)
        logo_f.setPointSizeF(13.5)
        logo_f.setWeight(QFont.Weight.Bold)
        logo_f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 12.0)
        p.setFont(logo_f)
        p.setPen(QColor(fg.red(), fg.green(), fg.blue(), 235))
        p.drawText(QRectF(6.0, 0.0, w, h), Qt.AlignmentFlag.AlignCenter, "ISLAND")
        p.end()

    def mouseMoveEvent(self, e):
        hov = not self._secret_rect.isNull() and self._secret_rect.contains(e.position())
        if hov != self._secret_hov:
            self._secret_hov = hov
            self.setCursor(Qt.CursorShape.PointingHandCursor if hov else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self._secret_hov:
            self._secret_hov = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._secret_rect.isNull() and self._secret_rect.contains(e.position()):
            self.island.open_welcome_guide()
            return
        super().mousePressEvent(e)


class LyricsPreviewWidget(QFrame):
    def __init__(self, island, parent=None):
        super().__init__(parent)
        self.island = island
        self.setObjectName("card")
        self.setFixedHeight(86)
        self._t = 0.0
        self._line_idx = 0
        self._lines_ru = (
            "Город засыпает под мягкий бит",
            "Огни бегут по стеклу в темноте",
            "Музыка ведёт сквозь ночной эфир",
        )
        self._lines_en = (
            "Waiting in a car for a ride in the dark",
            "City lights drift softly across the glass",
            "Floating on a wave through the midnight air",
        )
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_running(self, on: bool):
        if on:
            if not self._timer.isActive():
                self._timer.start(28)
        else:
            self._timer.stop()

    def _tick(self):
        self._t += 0.012
        if self._t >= 1.25:
            self._t = 0.0
            self._line_idx = (self._line_idx + 1) % 3
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        th = self.island._th()
        acc = QColor(th["accent"])
        is_dark = bool(th.get("dark", False))
        ru = self.island.lang == "ru"
        style = getattr(self.island, "lyrics_style", "fill")

        pw = min(self.width() - 28.0, 396.0)
        ph = 48.0
        pr = QRectF((self.width() - pw) * 0.5, (self.height() - ph) * 0.5, pw, ph)
        path = QPainterPath()
        path.addRoundedRect(pr, 24.0, 24.0)

        p.save()
        p.setClipPath(path)
        bg = QLinearGradient(pr.left(), pr.top(), pr.left(), pr.bottom())
        bg.setColorAt(0.0, QColor(*th["bg_top"]))
        bg.setColorAt(1.0, QColor(*th["bg_bot"]))
        p.fillPath(path, bg)

        cov = QRectF(pr.left() + 9.0, pr.center().y() - 12.0, 24.0, 24.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(acc.red(), acc.green(), acc.blue(), 46))
        p.drawRoundedRect(cov, 8.0, 8.0)
        p.setBrush(acc)
        p.drawEllipse(QPointF(cov.center().x(), cov.center().y()), 4.0, 4.0)

        tr = QRectF(cov.right() + 10.0, pr.top() + 4.0, pr.width() - 62.0, 14.0)
        tf = QFont(self.island.font_family)
        tf.setPointSizeF(7.0)
        tf.setWeight(QFont.Weight.Medium)
        tf.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(tf)
        p.setPen(QColor(*th["muted"]))
        p.drawText(tr, Qt.AlignmentFlag.AlignCenter, "Midnight City")

        lr = QRectF(tr.left(), pr.top() + 18.0, tr.width(), 24.0)
        lf = QFont(self.island.font_family)
        lf.setPointSizeF(8.4)
        lf.setWeight(QFont.Weight.DemiBold)
        lf.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(lf)
        fm = p.fontMetrics()
        sample = (self._lines_ru if ru else self._lines_en)[self._line_idx]
        sample = fm.elidedText(sample, Qt.TextElideMode.ElideRight, int(lr.width()))

        prog = min(1.0, max(0.0, self._t))
        c_full = QColor(*th["text"], 250)
        c_dim = QColor(*th["text"], 84)

        if style == "typewriter":
            total_w = fm.horizontalAdvance(sample)
            sx = lr.center().x() - total_w * 0.5
            exact = prog * len(sample)
            n_full = int(exact)
            frac = exact - n_full
            if n_full > 0:
                p.setPen(c_full)
                p.drawText(QRectF(sx, lr.top(), total_w + 4.0, lr.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sample[:n_full])
            if n_full < len(sample) and frac > 0.02:
                ch = sample[n_full]
                cx = sx + fm.horizontalAdvance(sample[:n_full])
                p.save()
                p.setOpacity(frac)
                p.setPen(c_full)
                p.drawText(QRectF(cx, lr.top() + 2.0 * (1.0 - frac), fm.horizontalAdvance(ch) + 4.0, lr.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, ch)
                p.restore()
        elif style == "karaoke":
            lw = max(1.0, float(fm.horizontalAdvance(sample)))
            sx = lr.center().x() - lw * 0.5
            edge_x = sx + prog * lw
            kg = QLinearGradient(edge_x - 9.0, lr.top(), edge_x + 9.0, lr.top())
            kg.setColorAt(0.0, c_full)
            kg.setColorAt(1.0, c_dim)
            p.setPen(QPen(QBrush(kg), 1.0))
            p.drawText(lr, Qt.AlignmentFlag.AlignCenter, sample)
        else:
            edge_y = lr.top() - 4.0 + prog * (lr.height() + 8.0)
            fg = QLinearGradient(lr.left(), edge_y - 4.5, lr.left(), edge_y + 4.5)
            fg.setColorAt(0.0, c_full)
            fg.setColorAt(1.0, c_dim)
            p.setPen(QPen(QBrush(fg), 1.0))
            p.drawText(lr, Qt.AlignmentFlag.AlignCenter, sample)

        p.restore()
        p.setPen(QPen(QColor(*th["border"]), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(pr, 24.0, 24.0)
        p.end()


class BentoCategoryCard(QFrame):
    clicked = pyqtSignal()

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setObjectName("bentoCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(88)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        self.badge = CategoryIconBadge(kind, self)
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        tl = QVBoxLayout()
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(3)
        self.lbl_name = QLabel()
        self.lbl_name.setObjectName("bentoTitle")
        self.lbl_name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.lbl_sub = QLabel()
        self.lbl_sub.setObjectName("bentoSub")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        tl.addStretch()
        tl.addWidget(self.lbl_name)
        tl.addWidget(self.lbl_sub)
        tl.addStretch()
        lay.addLayout(tl, 1)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)


class IslandSettingsWindow(QWidget):
    def __init__(self, island, themes: dict, theme_order: list, spotify: SpotifyBridge):
        super().__init__(None)
        self.island = island
        self.themes = themes
        self.theme_order = theme_order
        self.spotify = spotify
        self._drag_pos = None
        self._anim_group = None
        self._page_anim = None
        self._closing = False
        self._cur_page = "home"

        self.setWindowTitle("Island")
        if not QApplication.windowIcon().isNull():
            self.setWindowIcon(QApplication.windowIcon())
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(580, 620)

        self.spotify.auth_changed.connect(self._on_spotify_auth)
        self._build_ui()
        self.refresh_ui()

    def showEvent(self, event):
        super().showEvent(event)
        _disable_win11_dwm_border(int(self.winId()))

    def animate_open(self):
        self._closing = False
        self.refresh_ui()
        screen = QApplication.primaryScreen()
        if screen and not self.isVisible():
            geo = screen.availableGeometry()
            tx = geo.x() + (geo.width() - self.width()) // 2
            ty = geo.y() + (geo.height() - self.height()) // 2
        else:
            tx, ty = self.x(), self.y()
        self.setWindowOpacity(0.0)
        self.move(tx, ty + 14)
        self.show()
        self.raise_()
        self.activateWindow()
        if hasattr(self, "ascii_banner"):
            self.ascii_banner.set_running(self._cur_page == "home")
        if hasattr(self, "lyrics_preview"):
            self.lyrics_preview.set_running(self._cur_page == "lyrics")

        grp = QParallelAnimationGroup(self)
        a_op = QPropertyAnimation(self, b"windowOpacity", self)
        a_op.setDuration(190)
        a_op.setStartValue(0.0)
        a_op.setEndValue(1.0)
        a_op.setEasingCurve(QEasingCurve.Type.OutCubic)
        a_pos = QPropertyAnimation(self, b"pos", self)
        a_pos.setDuration(210)
        a_pos.setStartValue(QPoint(tx, ty + 14))
        a_pos.setEndValue(QPoint(tx, ty))
        a_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        grp.addAnimation(a_op)
        grp.addAnimation(a_pos)
        self._anim_group = grp
        grp.start()

    def animate_close(self):
        if self._closing or not self.isVisible():
            return
        self._closing = True
        tx, ty = self.x(), self.y()
        grp = QParallelAnimationGroup(self)
        a_op = QPropertyAnimation(self, b"windowOpacity", self)
        a_op.setDuration(150)
        a_op.setStartValue(self.windowOpacity())
        a_op.setEndValue(0.0)
        a_op.setEasingCurve(QEasingCurve.Type.InCubic)
        a_pos = QPropertyAnimation(self, b"pos", self)
        a_pos.setDuration(150)
        a_pos.setStartValue(QPoint(tx, ty))
        a_pos.setEndValue(QPoint(tx, ty + 12))
        a_pos.setEasingCurve(QEasingCurve.Type.InCubic)
        grp.addAnimation(a_op)
        grp.addAnimation(a_pos)

        def _done():
            self._closing = False
            if hasattr(self, "ascii_banner"):
                self.ascii_banner.set_running(False)
            if hasattr(self, "lyrics_preview"):
                self.lyrics_preview.set_running(False)
            self.hide()
            self.move(tx, ty)
            self.setWindowOpacity(1.0)

        grp.finished.connect(_done)
        self._anim_group = grp
        grp.start()

    def _build_ui(self):
        ol = QVBoxLayout(self)
        ol.setContentsMargins(0, 0, 0, 0)
        self.shell = QFrame()
        self.shell.setObjectName("shell")
        ol.addWidget(self.shell)

        ml = QVBoxLayout(self.shell)
        ml.setContentsMargins(18, 15, 18, 16)
        ml.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.btn_back = BackIconButton()
        self.btn_back.clicked.connect(lambda: self._switch_page("home", forward=False))
        self.btn_back.setVisible(False)
        hdr.addWidget(self.btn_back)
        self.lbl_title = QLabel("Island")
        self.lbl_title.setObjectName("titleLbl")
        hdr.addWidget(self.lbl_title)
        hdr.addStretch()
        self.btn_close = CloseIconButton()
        self.btn_close.clicked.connect(self.animate_close)
        hdr.addWidget(self.btn_close)
        ml.addLayout(hdr)

        self.stack = QStackedWidget()
        self.stack.setObjectName("sc")
        ml.addWidget(self.stack, 1)

        def make_page():
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            sc.setObjectName("sc")
            w = QWidget()
            w.setObjectName("sc")
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 2, 2, 4)
            lay.setSpacing(10)
            sc.setWidget(w)
            return sc, lay

        def make_card(parent_lay):
            c = QFrame()
            c.setObjectName("card")
            cl = QVBoxLayout(c)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(9)
            parent_lay.addWidget(c)
            return cl

        p_home, l_home = make_page()
        self.lbl_home_sub = QLabel()
        self.lbl_home_sub.setObjectName("mutedLbl")
        l_home.addWidget(self.lbl_home_sub)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.bento_cards = {}
        bento_keys = ("appearance", "lyrics", "integrations", "general")
        for idx, bk in enumerate(bento_keys):
            card_w = BentoCategoryCard(bk)
            card_w.clicked.connect(lambda k=bk: self._switch_page(k, forward=True))
            self.bento_cards[bk] = card_w
            grid.addWidget(card_w, idx // 2, idx % 2)
        l_home.addLayout(grid)
        self.ascii_banner = SettingsAsciiBanner(self.island)
        l_home.addWidget(self.ascii_banner, 1)
        self.lbl_ver = QLabel(f"Island v{getattr(self.island.updater, 'current_version', '1.1.0')}")
        self.lbl_ver.setObjectName("verLbl")
        self.lbl_ver.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l_home.addWidget(self.lbl_ver)

        p_app, l_app = make_page()
        c_th = make_card(l_app)
        self.lbl_th = QLabel()
        self.lbl_th.setObjectName("secLbl")
        c_th.addWidget(self.lbl_th)
        self.theme_btns = {}
        for i in range(0, len(self.theme_order), 3):
            row = QHBoxLayout()
            row.setSpacing(8)
            for tk in self.theme_order[i:i + 3]:
                td = self.themes[tk]
                b = ThemeSwatchButton(td["name"], td["bg_top"], td["accent"])
                b.clicked.connect(lambda checked=False, k=tk: self._pick_theme(k))
                self.theme_btns[tk] = b
                row.addWidget(b, 1)
            c_th.addLayout(row)

        c_fn = make_card(l_app)
        self.lbl_fn = QLabel()
        self.lbl_fn.setObjectName("secLbl")
        c_fn.addWidget(self.lbl_fn)
        self.font_btns = {}
        fams = self.island.available_fonts
        for i in range(0, len(fams), 3):
            row = QHBoxLayout()
            row.setSpacing(8)
            chunk = fams[i:i + 3]
            for fam in chunk:
                b = QPushButton(fam)
                b.setFixedHeight(34)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda checked=False, f=fam: self._pick_font(f))
                self.font_btns[fam] = b
                row.addWidget(b, 1)
            c_fn.addLayout(row)

        c_jp = make_card(l_app)
        self.lbl_jp_fn = QLabel()
        self.lbl_jp_fn.setObjectName("secLbl")
        c_jp.addWidget(self.lbl_jp_fn)
        self.lbl_jp_pair = QLabel()
        self.lbl_jp_pair.setObjectName("mutedLbl")
        c_jp.addWidget(self.lbl_jp_pair)
        self.jp_font_btns = {}
        jp_items = [
            ("auto", "Авто"),
            ("mplus", "M PLUS 1p"),
            ("zenkaku", "Zen Kaku"),
            ("yugothic", "Yu Gothic UI"),
            ("bizud", "BIZ UDGothic"),
            ("dela", "Dela Gothic"),
        ]
        for i in range(0, len(jp_items), 3):
            row = QHBoxLayout()
            row.setSpacing(8)
            for jk, title in jp_items[i:i + 3]:
                b = QPushButton(title)
                b.setFixedHeight(34)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda checked=False, k=jk: self._pick_jp_font(k))
                self.jp_font_btns[jk] = b
                row.addWidget(b, 1)
            c_jp.addLayout(row)

        c_asc = make_card(l_app)
        self.lbl_ascii = QLabel()
        self.lbl_ascii.setObjectName("secLbl")
        c_asc.addWidget(self.lbl_ascii)
        self.ascii_btns = {}
        asc_keys = ("clouds", "waves", "sakura", "stars", "off")
        asc_row = QHBoxLayout()
        asc_row.setSpacing(6)
        for ak in asc_keys:
            b = QPushButton()
            b.setFixedHeight(34)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, m=ak: self._pick_ascii(m))
            self.ascii_btns[ak] = b
            asc_row.addWidget(b, 1)
        c_asc.addLayout(asc_row)

        c_exp = make_card(l_app)
        self.lbl_exp = QLabel()
        self.lbl_exp.setObjectName("secLbl")
        c_exp.addWidget(self.lbl_exp)
        self.lbl_exp_desc = QLabel()
        self.lbl_exp_desc.setObjectName("mutedLbl")
        self.lbl_exp_desc.setWordWrap(True)
        c_exp.addWidget(self.lbl_exp_desc)
        self.btn_cover_theme = QPushButton()
        self.btn_cover_theme.setFixedHeight(36)
        self.btn_cover_theme.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_cover_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cover_theme.clicked.connect(self._toggle_cover_theme)
        c_exp.addWidget(self.btn_cover_theme)
        l_app.addStretch()

        p_lyr, l_lyr = make_page()
        c_lt = make_card(l_lyr)
        self.lbl_lyr_sec = QLabel()
        self.lbl_lyr_sec.setObjectName("secLbl")
        c_lt.addWidget(self.lbl_lyr_sec)
        self.lbl_lyr_desc = QLabel()
        self.lbl_lyr_desc.setObjectName("mutedLbl")
        self.lbl_lyr_desc.setWordWrap(True)
        c_lt.addWidget(self.lbl_lyr_desc)
        self.btn_lyrics = QPushButton()
        self.btn_lyrics.setFixedHeight(36)
        self.btn_lyrics.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_lyrics.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_lyrics.clicked.connect(self._toggle_lyrics)
        c_lt.addWidget(self.btn_lyrics)

        c_ls = make_card(l_lyr)
        self.lbl_lyr_fx = QLabel()
        self.lbl_lyr_fx.setObjectName("secLbl")
        c_ls.addWidget(self.lbl_lyr_fx)
        fx_row = QHBoxLayout()
        fx_row.setSpacing(8)
        self.lyrics_style_btns = {}
        for sk in ("fill", "karaoke", "typewriter"):
            b = QPushButton()
            b.setFixedHeight(36)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, s=sk: self._pick_lyrics_style(s))
            self.lyrics_style_btns[sk] = b
            fx_row.addWidget(b, 1)
        c_ls.addLayout(fx_row)
        self.lbl_lyr_fx_hint = QLabel()
        self.lbl_lyr_fx_hint.setObjectName("mutedLbl")
        self.lbl_lyr_fx_hint.setWordWrap(True)
        c_ls.addWidget(self.lbl_lyr_fx_hint)

        self.lbl_lyr_prev = QLabel()
        self.lbl_lyr_prev.setObjectName("secLbl")
        l_lyr.addWidget(self.lbl_lyr_prev)
        self.lyrics_preview = LyricsPreviewWidget(self.island)
        l_lyr.addWidget(self.lyrics_preview)

        c_lo = make_card(l_lyr)
        self.lbl_lyr_off = QLabel()
        self.lbl_lyr_off.setObjectName("secLbl")
        c_lo.addWidget(self.lbl_lyr_off)
        off_row = QHBoxLayout()
        off_row.setSpacing(8)
        self.btn_lyr_off_m = QPushButton("-0.1s")
        self.btn_lyr_off_r = QPushButton("0.0s")
        self.btn_lyr_off_p = QPushButton("+0.1s")
        for b in (self.btn_lyr_off_m, self.btn_lyr_off_r, self.btn_lyr_off_p):
            b.setObjectName("ghostBtn")
            b.setFixedHeight(34)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            off_row.addWidget(b, 1)
        self.btn_lyr_off_m.clicked.connect(lambda: self._nudge_lyrics_offset(-0.1))
        self.btn_lyr_off_r.clicked.connect(lambda: self._set_lyrics_offset(0.0))
        self.btn_lyr_off_p.clicked.connect(lambda: self._nudge_lyrics_offset(0.1))
        c_lo.addLayout(off_row)
        self.lbl_lyr_off_hint = QLabel()
        self.lbl_lyr_off_hint.setObjectName("mutedLbl")
        self.lbl_lyr_off_hint.setWordWrap(True)
        c_lo.addWidget(self.lbl_lyr_off_hint)

        c_lsub = make_card(l_lyr)
        self.lbl_lyr_sub = QLabel()
        self.lbl_lyr_sub.setObjectName("secLbl")
        c_lsub.addWidget(self.lbl_lyr_sub)
        sub_row = QHBoxLayout()
        sub_row.setSpacing(8)
        self.lyrics_sub_btns = {}
        for mk in ("off", "ru", "romaji"):
            b = QPushButton()
            b.setFixedHeight(34)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, m=mk: self._pick_lyrics_sub(m))
            self.lyrics_sub_btns[mk] = b
            sub_row.addWidget(b, 1)
        c_lsub.addLayout(sub_row)
        self.lbl_lyr_sub_hint = QLabel()
        self.lbl_lyr_sub_hint.setObjectName("mutedLbl")
        self.lbl_lyr_sub_hint.setWordWrap(True)
        c_lsub.addWidget(self.lbl_lyr_sub_hint)
        l_lyr.addStretch()

        p_int, l_int = make_page()
        sl = make_card(l_int)
        self.lbl_sp = QLabel()
        self.lbl_sp.setObjectName("secLbl")
        sl.addWidget(self.lbl_sp)
        self.lbl_sp_status = QLabel()
        self.lbl_sp_status.setObjectName("mutedLbl")
        self.lbl_sp_status.setWordWrap(True)
        sl.addWidget(self.lbl_sp_status)
        self.lbl_sp_guide = QLabel()
        self.lbl_sp_guide.setObjectName("guideLbl")
        self.lbl_sp_guide.setWordWrap(True)
        sl.addWidget(self.lbl_sp_guide)

        cid_row = QHBoxLayout()
        cid_row.setSpacing(8)
        self.inp_cid = QLineEdit(self.spotify.client_id)
        self.inp_cid.setObjectName("inp")
        self.inp_cid.setFixedHeight(34)
        self.inp_cid.setPlaceholderText("Spotify Client ID...")
        cid_row.addWidget(self.inp_cid, 1)
        self.btn_sp_login = QPushButton()
        self.btn_sp_login.setObjectName("accentBtn")
        self.btn_sp_login.setFixedHeight(34)
        self.btn_sp_login.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_sp_login.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sp_login.clicked.connect(self._on_sp_click)
        cid_row.addWidget(self.btn_sp_login)
        sl.addLayout(cid_row)

        redir_row = QHBoxLayout()
        redir_row.setSpacing(8)
        self.lbl_redir = QLabel(f"URI: {REDIRECT_URI}")
        self.lbl_redir.setObjectName("mutedLbl")
        redir_row.addWidget(self.lbl_redir, 1)
        self.btn_sp_dash = QPushButton()
        self.btn_sp_dash.setObjectName("ghostBtn")
        self.btn_sp_dash.setFixedHeight(30)
        self.btn_sp_dash.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_sp_dash.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sp_dash.clicked.connect(lambda: webbrowser.open("https://developer.spotify.com/dashboard"))
        redir_row.addWidget(self.btn_sp_dash)
        self.btn_copy_redir = QPushButton()
        self.btn_copy_redir.setObjectName("ghostBtn")
        self.btn_copy_redir.setFixedHeight(30)
        self.btn_copy_redir.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_copy_redir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_redir.clicked.connect(self._copy_redir)
        redir_row.addWidget(self.btn_copy_redir)
        sl.addLayout(redir_row)

        dl = make_card(l_int)
        self.lbl_dc = QLabel()
        self.lbl_dc.setObjectName("secLbl")
        dl.addWidget(self.lbl_dc)
        self.lbl_dc_status = QLabel()
        self.lbl_dc_status.setObjectName("mutedLbl")
        self.lbl_dc_status.setWordWrap(True)
        dl.addWidget(self.lbl_dc_status)
        self.lbl_dc_guide = QLabel()
        self.lbl_dc_guide.setObjectName("guideLbl")
        self.lbl_dc_guide.setWordWrap(True)
        dl.addWidget(self.lbl_dc_guide)

        dc_row = QHBoxLayout()
        dc_row.setSpacing(8)
        self.inp_dc_id = QLineEdit(getattr(self.island, "discord_app_id", ""))
        self.inp_dc_id.setObjectName("inp")
        self.inp_dc_id.setFixedHeight(34)
        self.inp_dc_id.setPlaceholderText("Discord Application ID...")
        dc_row.addWidget(self.inp_dc_id, 1)
        self.btn_dc_toggle = QPushButton()
        self.btn_dc_toggle.setObjectName("accentBtn")
        self.btn_dc_toggle.setFixedHeight(34)
        self.btn_dc_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_dc_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dc_toggle.clicked.connect(self._toggle_discord)
        dc_row.addWidget(self.btn_dc_toggle)
        dl.addLayout(dc_row)

        dc_btm = QHBoxLayout()
        dc_btm.setSpacing(8)
        dc_btm.addStretch()
        self.btn_dc_portal = QPushButton()
        self.btn_dc_portal.setObjectName("ghostBtn")
        self.btn_dc_portal.setFixedHeight(30)
        self.btn_dc_portal.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_dc_portal.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dc_portal.clicked.connect(lambda: webbrowser.open("https://discord.com/developers/applications"))
        dc_btm.addWidget(self.btn_dc_portal)
        dl.addLayout(dc_btm)
        l_int.addStretch()

        p_gen, l_gen = make_page()
        c_lg = make_card(l_gen)
        self.lbl_lg = QLabel()
        self.lbl_lg.setObjectName("secLbl")
        c_lg.addWidget(self.lbl_lg)
        lrow = QHBoxLayout()
        lrow.setSpacing(8)
        self.lang_btns = {}
        for code, title in (("ru", "Русский"), ("en", "English")):
            b = QPushButton(title)
            b.setFixedHeight(36)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, c=code: self._pick_lang(c))
            self.lang_btns[code] = b
            lrow.addWidget(b, 1)
        c_lg.addLayout(lrow)

        c_sys = make_card(l_gen)
        self.lbl_sys = QLabel()
        self.lbl_sys.setObjectName("secLbl")
        c_sys.addWidget(self.lbl_sys)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.btn_autostart = QPushButton()
        self.btn_autostart.setFixedHeight(36)
        self.btn_autostart.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_autostart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_autostart.clicked.connect(self._toggle_autostart)
        srow.addWidget(self.btn_autostart, 1)
        self.btn_pin_opt = QPushButton()
        self.btn_pin_opt.setFixedHeight(36)
        self.btn_pin_opt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_pin_opt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pin_opt.clicked.connect(self._toggle_pin)
        srow.addWidget(self.btn_pin_opt, 1)
        c_sys.addLayout(srow)
        self.btn_priv_opt = QPushButton()
        self.btn_priv_opt.setFixedHeight(36)
        self.btn_priv_opt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_priv_opt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_priv_opt.clicked.connect(self._toggle_privacy)
        c_sys.addWidget(self.btn_priv_opt)
        self.btn_guide_open = QPushButton()
        self.btn_guide_open.setObjectName("ghostBtn")
        self.btn_guide_open.setFixedHeight(34)
        self.btn_guide_open.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_guide_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_guide_open.clicked.connect(self.island.open_welcome_guide)
        c_sys.addWidget(self.btn_guide_open)

        c_wx = make_card(l_gen)
        self.lbl_wx = QLabel()
        self.lbl_wx.setObjectName("secLbl")
        c_wx.addWidget(self.lbl_wx)
        self.btn_weather = QPushButton()
        self.btn_weather.setFixedHeight(36)
        self.btn_weather.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_weather.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_weather.clicked.connect(self._toggle_weather)
        c_wx.addWidget(self.btn_weather)
        wx_row = QHBoxLayout()
        wx_row.setSpacing(8)
        self.inp_wx_city = QLineEdit()
        self.inp_wx_city.setObjectName("inp")
        self.inp_wx_city.setFixedHeight(34)
        self.inp_wx_city.setText(getattr(self.island, "weather_city", ""))
        wx_row.addWidget(self.inp_wx_city, 1)
        self.btn_wx_save = QPushButton()
        self.btn_wx_save.setObjectName("ghostBtn")
        self.btn_wx_save.setFixedHeight(34)
        self.btn_wx_save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_wx_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wx_save.clicked.connect(self._save_weather_city)
        wx_row.addWidget(self.btn_wx_save)
        c_wx.addLayout(wx_row)

        c_upd = make_card(l_gen)
        self.lbl_upd = QLabel()
        self.lbl_upd.setObjectName("secLbl")
        c_upd.addWidget(self.lbl_upd)
        self.lbl_upd_status = QLabel()
        self.lbl_upd_status.setObjectName("mutedLbl")
        self.lbl_upd_status.setWordWrap(True)
        c_upd.addWidget(self.lbl_upd_status)
        urow = QHBoxLayout()
        urow.setSpacing(8)
        self.btn_upd_check = QPushButton()
        self.btn_upd_check.setObjectName("accentBtn")
        self.btn_upd_check.setFixedHeight(34)
        self.btn_upd_check.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_upd_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upd_check.clicked.connect(self._check_updates)
        urow.addWidget(self.btn_upd_check, 1)
        self.btn_upd_open = QPushButton()
        self.btn_upd_open.setObjectName("ghostBtn")
        self.btn_upd_open.setFixedHeight(34)
        self.btn_upd_open.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_upd_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upd_open.clicked.connect(self._open_release_page)
        urow.addWidget(self.btn_upd_open)
        c_upd.addLayout(urow)
        self.btn_upd_install = QPushButton()
        self.btn_upd_install.setObjectName("accentBtn")
        self.btn_upd_install.setFixedHeight(36)
        self.btn_upd_install.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_upd_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upd_install.clicked.connect(self._install_update)
        self.btn_upd_install.setVisible(False)
        c_upd.addWidget(self.btn_upd_install)
        self.btn_auto_upd = QPushButton()
        self.btn_auto_upd.setFixedHeight(34)
        self.btn_auto_upd.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_auto_upd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto_upd.clicked.connect(self._toggle_auto_upd)
        c_upd.addWidget(self.btn_auto_upd)
        self._release_url = "https://github.com/MrNeoner/Island/releases"
        self._asset_url = "https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe"
        l_gen.addStretch()

        self._page_order = ("home", "appearance", "lyrics", "integrations", "general")
        self.stack.addWidget(p_home)
        self.stack.addWidget(p_app)
        self.stack.addWidget(p_lyr)
        self.stack.addWidget(p_int)
        self.stack.addWidget(p_gen)

    def _switch_page(self, key: str, forward: bool = True):
        if key not in self._page_order or key == self._cur_page:
            return
        self._cur_page = key
        idx = self._page_order.index(key)
        self.stack.setCurrentIndex(idx)
        self.btn_back.setVisible(key != "home")
        if hasattr(self, "ascii_banner"):
            self.ascii_banner.set_running(key == "home" and self.isVisible())
        if hasattr(self, "lyrics_preview"):
            self.lyrics_preview.set_running(key == "lyrics" and self.isVisible())
        self.refresh_ui()

        w = self.stack.currentWidget()
        if w is None:
            return
        eff = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(eff)
        eff.setOpacity(0.0)
        end_pos = w.pos()
        dx = 22 if forward else -22
        start_pos = QPoint(end_pos.x() + dx, end_pos.y())
        w.move(start_pos)

        grp = QParallelAnimationGroup(self)
        a_op = QPropertyAnimation(eff, b"opacity", grp)
        a_op.setDuration(190)
        a_op.setStartValue(0.0)
        a_op.setEndValue(1.0)
        a_op.setEasingCurve(QEasingCurve.Type.OutCubic)
        a_pos = QPropertyAnimation(w, b"pos", grp)
        a_pos.setDuration(210)
        a_pos.setStartValue(start_pos)
        a_pos.setEndValue(end_pos)
        a_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        grp.addAnimation(a_op)
        grp.addAnimation(a_pos)

        def _cleanup():
            w.setGraphicsEffect(None)
            w.move(end_pos)

        grp.finished.connect(_cleanup)
        self._page_anim = grp
        grp.start()

    def _pick_ascii(self, mode: str):
        self.island.set_ascii_bg(mode)
        self.refresh_ui()

    def _toggle_cover_theme(self):
        self.island.toggle_cover_theme()
        self.refresh_ui()

    def _toggle_auto_upd(self):
        self.island.toggle_auto_check_updates()
        self.refresh_ui()

    def _check_updates(self):
        ru = self.island.lang == "ru"
        self.lbl_upd_status.setText("Проверяю обновления на GitHub..." if ru else "Checking GitHub releases...")
        self.island.check_updates_now()

    def _open_release_page(self):
        webbrowser.open(self._release_url)

    def _install_update(self):
        ru = self.island.lang == "ru"
        self.btn_upd_install.setEnabled(False)
        self.btn_upd_check.setEnabled(False)
        self.lbl_upd_status.setText("Скачиваю обновление..." if ru else "Downloading update...")
        self.island.install_update_now(self._asset_url)

    def on_update_progress(self, pct: int):
        ru = self.island.lang == "ru"
        self.btn_upd_install.setText(f"Загрузка {pct}%..." if ru else f"Downloading {pct}%...")
        self.lbl_upd_status.setText(f"Скачиваю установщик: {pct}%" if ru else f"Downloading installer: {pct}%")

    def on_update_finished(self, ok: bool, err: str):
        ru = self.island.lang == "ru"
        if ok:
            self.btn_upd_install.setText("Устанавливаю..." if ru else "Installing...")
            self.lbl_upd_status.setText("Устанавливаю обновление, Island сейчас перезапустится..." if ru else "Installing update, Island will restart...")
        else:
            self.btn_upd_install.setEnabled(True)
            self.btn_upd_check.setEnabled(True)
            self.btn_upd_install.setText("Установить обновление" if ru else "Install update")
            self.lbl_upd_status.setText("Ошибка загрузки — попробуй ещё раз" if ru else "Download failed — please try again")

    def on_update_result(self, info: dict):
        ru = self.island.lang == "ru"
        if info.get("url"):
            self._release_url = info["url"]
        if info.get("asset_url"):
            self._asset_url = info["asset_url"]
        if not info.get("ok"):
            self.btn_upd_install.setVisible(False)
            self.lbl_upd_status.setText("Не удалось проверить обновления" if ru else "Could not check for updates")
        elif info.get("has_update"):
            lat = info.get("latest", "")
            self.btn_upd_install.setVisible(True)
            self.btn_upd_install.setEnabled(True)
            self.btn_upd_install.setText(f"Установить {lat}" if ru else f"Install {lat}")
            self.lbl_upd_status.setText(f"Доступно обновление: {lat}" if ru else f"Update available: {lat}")
        else:
            self.btn_upd_install.setVisible(False)
            ver = getattr(self.island.updater, "current_version", "1.3.0")
            self.lbl_upd_status.setText(f"Установлена актуальная версия (v{ver})" if ru else f"You are up to date (v{ver})")

    def _toggle_pin(self):
        self.island.toggle_pinned()
        self.refresh_ui()

    def _toggle_weather(self):
        self.island.set_weather_enabled(not getattr(self.island, "weather_enabled", True))
        self.refresh_ui()

    def _save_weather_city(self):
        self.island.set_weather_city(self.inp_wx_city.text())
        self.refresh_ui()

    def _pick_theme(self, k: str):
        self.island.set_theme(k)
        self.refresh_ui()

    def _pick_font(self, f: str):
        self.island.set_font_family(f)
        self.refresh_ui()

    def _pick_jp_font(self, k: str):
        self.island.set_jp_font(k)
        self.refresh_ui()

    def _pick_lang(self, c: str):
        if self.island.lang != c:
            self.island.toggle_lang()
        self.refresh_ui()

    def _toggle_autostart(self):
        set_autostart(not get_autostart())
        self.refresh_ui()

    def _toggle_lyrics(self):
        self.island.toggle_lyrics()
        self.refresh_ui()

    def _pick_lyrics_style(self, style: str):
        self.island.set_lyrics_style(style)
        self.refresh_ui()

    def _nudge_lyrics_offset(self, delta: float):
        cur = float(getattr(self.island, "lyrics_offset", 0.0))
        self.island.set_lyrics_offset(cur + delta)
        self.refresh_ui()

    def _set_lyrics_offset(self, val: float):
        self.island.set_lyrics_offset(val)
        self.refresh_ui()

    def _pick_lyrics_sub(self, mode: str):
        self.island.set_lyrics_sub_mode(mode)
        self.refresh_ui()

    def _toggle_privacy(self):
        self.island.set_privacy_indicator(not getattr(self.island, "privacy_indicator_enabled", True))
        self.refresh_ui()

    def _toggle_discord(self):
        ru = self.island.lang == "ru"
        cur_on = bool(getattr(self.island, "discord_rpc_enabled", False))
        aid = self.inp_dc_id.text().strip()
        if cur_on:
            self.island.set_discord_rpc(False, aid)
            self.refresh_ui()
        else:
            if not aid or not aid.isdigit():
                self.lbl_dc_status.setText("Сначала вставь свой Application ID (только цифры)" if ru else "Paste your Application ID first (digits only)")
                self.inp_dc_id.setFocus()
                return
            self.island.set_discord_rpc(True, aid)
            self.refresh_ui()

    def _on_sp_click(self):
        if self.spotify.is_connected():
            self.spotify.logout()
        else:
            cid = self.inp_cid.text().strip()
            if cid:
                self.lbl_sp_status.setText("Открываю браузер для входа..." if self.island.lang == "ru" else "Opening browser...")
                self.spotify.start_login(cid)

    def _on_spotify_auth(self, ok: bool, info: str):
        self.refresh_ui()

    def _copy_redir(self):
        QGuiApplication.clipboard().setText(REDIRECT_URI)
        self.btn_copy_redir.setText("Готово" if self.island.lang == "ru" else "Copied")
        QTimer.singleShot(1200, self.refresh_ui)

    def refresh_ui(self):
        th = self.island._th()
        ru = self.island.lang == "ru"
        fam = self.island.font_family
        dark = bool(th.get("dark", False))
        bg = th["menu_bg"]
        fg = th["menu_fg"]
        card = th.get("card_bg", "#1F2430" if dark else "#FFFFFF")
        border = th.get("border_hex", "#333947" if dark else "#E2E6EE")
        muted = th.get("muted_hex", "#9BA3B5" if dark else "#64748B")
        accent = th.get("accent", "#2563EB")
        fs = 10 if fam == "Unbounded" else 11
        auto_on = get_autostart()

        page_titles = (
            {
                "home": "Настройки Island",
                "appearance": "Оформление",
                "lyrics": "Текст песен",
                "integrations": "Интеграции",
                "general": "Общее",
            }
            if ru else
            {
                "home": "Island Settings",
                "appearance": "Appearance",
                "lyrics": "Live Lyrics",
                "integrations": "Integrations",
                "general": "General",
            }
        )
        self.lbl_title.setText(page_titles.get(self._cur_page, "Island"))
        self.lbl_home_sub.setText(
            "Выбери раздел для настройки островка"
            if ru else
            "Choose a section to customize Island"
        )
        bento_meta = (
            {
                "appearance": ("Оформление", "Темы, шрифты, японский, ASCII-фон"),
                "lyrics": ("Текст песен", "Живой текст LRCLIB, 3 эффекта"),
                "integrations": ("Интеграции", "Spotify OAuth и Discord RPC"),
                "general": ("Общее", "Язык, автозапуск, закрепление"),
            }
            if ru else
            {
                "appearance": ("Appearance", "Themes, fonts, Japanese, ASCII bg"),
                "lyrics": ("Live Lyrics", "Synced LRCLIB text, 3 effects"),
                "integrations": ("Integrations", "Spotify OAuth & Discord RPC"),
                "general": ("General", "Language, autostart, pinning"),
            }
        )
        for bk, cw in self.bento_cards.items():
            t_txt, s_txt = bento_meta[bk]
            cw.lbl_name.setText(t_txt)
            cw.lbl_sub.setText(s_txt)
            cw.badge.set_accent(accent)

        self.lbl_th.setText("ТЕМА ОФОРМЛЕНИЯ" if ru else "THEME")
        self.lbl_fn.setText("ОСНОВНОЙ ШРИФТ" if ru else "PRIMARY FONT")
        self.lbl_jp_fn.setText("ЯПОНСКИЙ ШРИФТ" if ru else "JAPANESE FONT")
        self.jp_font_btns["auto"].setText("Авто" if ru else "Auto")
        active_jp = getattr(self.island, "jp_font_family", "") or "Yu Gothic UI"
        self.lbl_jp_pair.setText(
            f"Активная пара для {fam}: {active_jp}"
            if ru else
            f"Active pair for {fam}: {active_jp}"
        )
        self.lbl_ascii.setText("ASCII-ФОН ОСТРОВКА" if ru else "ASCII BACKGROUND")
        ascii_labels = (
            {"clouds": "Облачка", "waves": "Волны", "sakura": "Сакура", "stars": "Звёзды", "off": "Выкл"}
            if ru else
            {"clouds": "Clouds", "waves": "Waves", "sakura": "Sakura", "stars": "Stars", "off": "Off"}
        )
        for ak, b in self.ascii_btns.items():
            b.setText(ascii_labels[ak])

        cov_th_on = bool(getattr(self.island, "cover_theme_enabled", False))
        self.lbl_exp.setText("ЭКСПЕРИМЕНТАЛЬНО" if ru else "EXPERIMENTAL")
        self.lbl_exp_desc.setText(
            "Подстраивает палитру, свечение и акценты островка под доминирующие цвета текущей обложки трека."
            if ru else
            "Adapts the island's palette, ambient glow, and accents to the dominant colors of the current album cover."
        )
        self.btn_cover_theme.setText(("Цвета из обложки: Вкл" if cov_th_on else "Цвета из обложки: Выкл") if ru else ("Cover Colors: On" if cov_th_on else "Cover Colors: Off"))
        self.lbl_lyr_prev.setText("ПРЕВЬЮ АНИМАЦИИ" if ru else "ANIMATION PREVIEW")

        self.lbl_lyr_sec.setText("ЖИВОЙ ТЕКСТ ПЕСЕН" if ru else "LIVE LYRICS")
        self.lbl_lyr_desc.setText(
            "Синхронизированный текст трека прямо в свёрнутом островке (LRCLIB). Ширина фиксируется на весь трек, длинные строки переносятся на 2 строчки."
            if ru else
            "Synced song lyrics inside the compact island (LRCLIB). Pill width stays fixed for the whole track with automatic 2-line wrap."
        )
        self.lbl_lyr_fx.setText("ЭФФЕКТ ПОЯВЛЕНИЯ" if ru else "REVEAL EFFECT")
        lyr_on = bool(getattr(self.island, "lyrics_enabled", False))
        lyr_style = getattr(self.island, "lyrics_style", "fill")
        self.btn_lyrics.setText(("Показ текста: Вкл" if lyr_on else "Показ текста: Выкл") if ru else ("Live Lyrics: On" if lyr_on else "Live Lyrics: Off"))
        self.lyrics_style_btns["fill"].setText("Заливка" if ru else "Fill")
        self.lyrics_style_btns["karaoke"].setText("Караоке" if ru else "Karaoke")
        self.lyrics_style_btns["typewriter"].setText("По буквам" if ru else "Typewriter")
        fx_hints = (
            {
                "fill": "Строка появляется целиком и мягко заливается чернилами сверху вниз.",
                "karaoke": "Плавная волна слева направо по строкам в стиле Apple Music.",
                "typewriter": "Плавная побуквенная печать в такт вокалу.",
            }
            if ru else
            {
                "fill": "Full line appears and smoothly fills top-to-bottom like ink.",
                "karaoke": "Smooth left-to-right luminous sweep across lines like Apple Music.",
                "typewriter": "Smooth letter-by-letter typing paced to the vocals.",
            }
        )
        self.lbl_lyr_fx_hint.setText(fx_hints.get(lyr_style, ""))
        off_v = float(getattr(self.island, "lyrics_offset", 0.0))
        self.lbl_lyr_off.setText("СДВИГ СИНХРОНИЗАЦИИ" if ru else "SYNC OFFSET")
        self.btn_lyr_off_r.setText(f"{off_v:+.1f}s" if abs(off_v) >= 0.05 else "0.0s")
        self.lbl_lyr_off_hint.setText(
            "Если текст спешит — убавь (-), если отстаёт — прибавь (+). Нажми на число для сброса."
            if ru else
            "If lyrics are early, decrease (-); if late, increase (+). Click center to reset."
        )
        sub_m = getattr(self.island, "lyrics_sub_mode", "off")
        self.lbl_lyr_sub.setText("ПЕРЕВОД / РОМАДЗИ ПОД СТРОКОЙ" if ru else "TRANSLATION / ROMAJI SUBTITLE")
        self.lyrics_sub_btns["off"].setText("Выкл" if ru else "Off")
        self.lyrics_sub_btns["ru"].setText("Перевод (RU)" if ru else "Translate (RU)")
        self.lyrics_sub_btns["romaji"].setText("Ромадзи (JP)" if ru else "Romaji (JP)")
        self.lbl_lyr_sub_hint.setText(
            "Показывает мелкую строку перевода или японской транскрипции прямо под текущей строкой."
            if ru else
            "Shows a subtle translated or romaji line directly beneath the active lyrics line."
        )

        self.lbl_lg.setText("ЯЗЫК ИНТЕРФЕЙСА" if ru else "LANGUAGE")
        self.lbl_sys.setText("СИСТЕМА И ПОВЕДЕНИЕ" if ru else "SYSTEM & BEHAVIOR")
        self.btn_autostart.setText(("Автозапуск: Вкл" if auto_on else "Автозапуск: Выкл") if ru else ("Autostart: On" if auto_on else "Autostart: Off"))
        pin_on = bool(getattr(self.island, "pinned", True))
        self.btn_pin_opt.setText(("Закреплён: Вкл" if pin_on else "Закреплён: Выкл") if ru else ("Pinned: On" if pin_on else "Pinned: Off"))
        priv_on = bool(getattr(self.island, "privacy_indicator_enabled", True))
        self.btn_priv_opt.setText(("Индикатор микрофона / камеры: Вкл" if priv_on else "Индикатор микрофона / камеры: Выкл") if ru else ("Mic / Camera indicator: On" if priv_on else "Mic / Camera indicator: Off"))
        self.btn_guide_open.setText("Показать стартовый гайд" if ru else "Show welcome guide")
        wx_on = bool(getattr(self.island, "weather_enabled", True))
        self.lbl_wx.setText("ПОГОДА В ПРОСТОЕ" if ru else "IDLE WEATHER")
        self.btn_weather.setText(("Погода рядом с часами: Вкл" if wx_on else "Погода рядом с часами: Выкл") if ru else ("Weather near clock: On" if wx_on else "Weather near clock: Off"))
        self.inp_wx_city.setPlaceholderText("Город (пусто = авто по IP)" if ru else "City (empty = auto by IP)")
        self.btn_wx_save.setText("Применить" if ru else "Apply")

        ver_now = getattr(self.island.updater, "current_version", "1.3.0")
        auto_upd_on = bool(getattr(self.island, "auto_check_updates", True))
        self.lbl_upd.setText("ОБНОВЛЕНИЯ (GITHUB)" if ru else "UPDATES (GITHUB)")
        self.btn_upd_check.setText("Проверить обновления" if ru else "Check for updates")
        self.btn_upd_open.setText("Релизы" if ru else "Releases")
        self.btn_auto_upd.setText(("Автопроверка обновлений: Вкл" if auto_upd_on else "Автопроверка обновлений: Выкл") if ru else ("Auto-check updates: On" if auto_upd_on else "Auto-check updates: Off"))
        u_info = getattr(self.island, "last_update_info", None)
        if u_info is not None:
            self.on_update_result(u_info)
        else:
            self.lbl_upd_status.setText(f"Текущая версия: v{ver_now}" if ru else f"Current version: v{ver_now}")

        self.lbl_sp.setText("SPOTIFY (ЛАЙКИ, SHUFFLE, REPEAT)" if ru else "SPOTIFY (LIKES, SHUFFLE, REPEAT)")
        dc_on = bool(getattr(self.island, "discord_rpc_enabled", False))
        self.lbl_dc.setText("DISCORD RICH PRESENCE")
        self.btn_dc_portal.setText("Открыть Discord Portal" if ru else "Open Discord Portal")
        self.lbl_dc_guide.setText(
            "1. Нажми «Открыть Discord Portal» -> New Application и задай имя (например Island)\n"
            "2. Скопируй Application ID из General Information сюда и нажми «Включить»"
            if ru else
            "1. Click 'Open Discord Portal' -> New Application and name it (e.g. Island)\n"
            "2. Copy Application ID from General Information here and click 'Enable'"
        )
        if dc_on:
            self.lbl_dc_status.setText("Статус активен — треки отображаются в Discord" if ru else "Active — tracks are shown in Discord")
            self.btn_dc_toggle.setText("Выключить" if ru else "Disable")
        else:
            self.lbl_dc_status.setText("Выключено (вставь свой Application ID):" if ru else "Disabled (paste your Application ID):")
            self.btn_dc_toggle.setText("Включить" if ru else "Enable")
        self.btn_copy_redir.setText("Копировать" if ru else "Copy URI")
        self.btn_sp_dash.setText("Открыть Dashboard" if ru else "Open Dashboard")
        self.lbl_sp_guide.setText(
            "1. Нажми «Открыть Dashboard» и войди в Spotify\n"
            "2. Нажми Create app -> вставь URI ниже в Redirect URIs -> отметь Web API -> Save\n"
            "3. Открой Settings приложения, скопируй Client ID сюда и нажми «Войти в Spotify»"
            if ru else
            "1. Click 'Open Dashboard' and sign in to Spotify\n"
            "2. Click Create app -> paste the URI below into Redirect URIs -> check Web API -> Save\n"
            "3. Open app Settings, copy Client ID here, and click 'Sign in Spotify'"
        )

        if self.spotify.is_connected():
            nm = self.spotify.user_name or "Spotify"
            self.lbl_sp_status.setText(f"Подключён: {nm}" if ru else f"Connected: {nm}")
            self.btn_sp_login.setText("Выйти" if ru else "Sign out")
        else:
            self.lbl_sp_status.setText("Не подключён (нужен Client ID для лайков):" if ru else "Not connected (Client ID needed for likes):")
            self.btn_sp_login.setText("Войти в Spotify" if ru else "Sign in Spotify")

        app = QApplication.instance()
        if app:
            f = QFont(fam, 10)
            f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            app.setFont(f)

        ac_q = QColor(accent)
        acc_lum = 0.299 * ac_q.red() + 0.587 * ac_q.green() + 0.114 * ac_q.blue()
        accent_fg = "#0A0A0D" if acc_lum > 165 else "#FFFFFF"

        self.setStyleSheet(f"""
        * {{ font-family: "{fam}"; color: {fg}; }}
        QPushButton, QLineEdit {{ outline: none; }}
        #shell {{ background: {bg}; border: 1px solid {border}; border-radius: 18px; }}
        #sc {{ background: transparent; }}
        #titleLbl {{ font-size: 14px; font-weight: 700; color: {fg}; }}
        #secLbl {{ font-size: 9px; font-weight: 700; color: {muted}; letter-spacing: 0.8px; }}
        #mutedLbl {{ font-size: {fs}px; color: {muted}; }}
        #verLbl {{ font-size: 10px; color: {muted}; padding-top: 4px; }}
        #guideLbl {{ font-size: {max(9, fs - 1)}px; color: {fg}; line-height: 1.45; }}
        #card {{ background: {card}; border: 1px solid {border}; border-radius: 14px; }}
        #bentoCard {{ background: {card}; border: 1px solid {border}; border-radius: 15px; }}
        #bentoCard:hover {{ border: 1px solid {accent}; }}
        #bentoTitle {{ font-size: {fs + 1}px; font-weight: 700; color: {fg}; }}
        #bentoSub {{ font-size: {max(9, fs - 1)}px; color: {muted}; }}
        #inp {{ background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 10px; padding: 6px 10px; font-size: {fs}px; }}
        #accentBtn {{ background: {accent}; color: {accent_fg}; border: none; border-radius: 10px; padding: 6px 14px; font-size: {fs}px; font-weight: 600; }}
        #ghostBtn, #closeBtn {{ background: {card}; color: {fg}; border: 1px solid {border}; border-radius: 9px; padding: 4px 12px; font-size: {fs}px; }}
        QScrollBar:vertical {{ background: transparent; width: 5px; }}
        QScrollBar::handle:vertical {{ background: {border}; border-radius: 2px; min-height: 20px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; height: 0px; }}
        """)

        def style_opt(btn: QPushButton, active: bool, pad_l: int = 12):
            if active:
                btn.setStyleSheet(f"QPushButton{{background:{accent};color:{accent_fg};border:none;border-radius:10px;padding:6px 10px 6px {pad_l}px;font-size:{fs}px;font-weight:600;outline:none;}}")
            else:
                btn.setStyleSheet(f"QPushButton{{background:{card};color:{fg};border:1px solid {border};border-radius:10px;padding:6px 10px 6px {pad_l}px;font-size:{fs}px;font-weight:500;outline:none;}}")

        for k, b in self.theme_btns.items():
            style_opt(b, k == self.island.theme_key, pad_l=28)
        for f, b in self.font_btns.items():
            style_opt(b, f == self.island.font_family)
        jp_cur = getattr(self.island, "jp_font_key", "auto")
        for jk, b in self.jp_font_btns.items():
            style_opt(b, jk == jp_cur)
        asc_cur = getattr(self.island, "ascii_bg", "clouds")
        for ak, b in self.ascii_btns.items():
            style_opt(b, ak == asc_cur)
        for c, b in self.lang_btns.items():
            style_opt(b, c == self.island.lang)
        style_opt(self.btn_autostart, auto_on)
        style_opt(self.btn_pin_opt, pin_on)
        style_opt(self.btn_priv_opt, priv_on)
        style_opt(self.btn_weather, wx_on)
        style_opt(self.btn_cover_theme, cov_th_on)
        style_opt(self.btn_auto_upd, auto_upd_on)
        style_opt(self.btn_lyrics, lyr_on)
        for sk, b in self.lyrics_style_btns.items():
            style_opt(b, lyr_on and sk == lyr_style)
        for mk, b in self.lyrics_sub_btns.items():
            style_opt(b, mk == sub_m)
        self.btn_back.set_colors(fg, card, border, accent)
        self.btn_close.set_colors(fg, card, border)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 52:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None


class GuideStepDots(QWidget):
    def __init__(self, count: int = 4, parent=None):
        super().__init__(parent)
        self._count = count
        self._cur = 0
        self._accent = QColor("#60A5FA")
        self._muted = QColor("#64748B")
        self.setFixedSize(count * 16 + 20, 12)

    def set_state(self, cur: int, accent: str, muted: str):
        self._cur = cur
        self._accent = QColor(accent)
        self._muted = QColor(muted)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        x = 2.0
        cy = self.height() * 0.5
        for i in range(self._count):
            active = i == self._cur
            w = 18.0 if active else 6.0
            c = self._accent if active else QColor(self._muted.red(), self._muted.green(), self._muted.blue(), 110)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, cy - 3.0, w, 6.0), 3.0, 3.0)
            x += w + 6.0
        p.end()


class GuideIllustrationWidget(QWidget):
    def __init__(self, island, parent=None):
        super().__init__(parent)
        self.island = island
        self._step = 0
        self._phase = 0.0
        self.setFixedHeight(198)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_running(self, on: bool):
        if on:
            if not self._timer.isActive():
                self._timer.start(32)
        else:
            self._timer.stop()

    def _tick(self):
        self._phase += 0.032
        self.update()

    def set_step(self, step: int):
        self._step = step
        self.update()

    def _mk_font(self, pt: float, weight, jp: bool = False) -> QFont:
        fam = getattr(self.island, "font_family", "Segoe UI")
        sc = {"Unbounded": 0.84, "Montserrat": 0.94, "JetBrains Mono": 0.90}.get(fam, 1.0)
        f = QFont(fam)
        if jp:
            jf = getattr(self.island, "jp_font_family", "")
            if jf:
                f.setFamilies([fam, jf])
        f.setPointSizeF(pt * sc)
        f.setWeight(weight)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        return f

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = float(self.width()), float(self.height())
        th = self.island._th()
        dark = bool(th.get("dark", False))
        accent = QColor(th.get("accent", "#60A5FA"))
        fg = QColor(th.get("menu_fg", "#F4F6FA" if dark else "#1F2430"))
        muted = QColor(th.get("muted_hex", "#8A909E"))
        bg = QColor(th.get("card_bg", "#14161D" if dark else "#FFFFFF"))
        surf = QColor(255, 255, 255, 16) if dark else QColor(0, 0, 0, 10)
        bdr = QColor(255, 255, 255, 28) if dark else QColor(0, 0, 0, 22)

        outer = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        p.setBrush(bg)
        p.setPen(QPen(bdr, 1.0))
        p.drawRoundedRect(outer, 16.0, 16.0)

        f_b = self._mk_font(9.2, QFont.Weight.DemiBold)
        f_s = self._mk_font(7.4, QFont.Weight.Medium)
        t = self._phase

        if self._step == 0:
            pill = QRectF(w * 0.5 - 128.0, 22.0, 256.0, 42.0)
            p.setBrush(QColor(12, 14, 19) if dark else QColor(246, 248, 252))
            p.setPen(QPen(accent, 1.25))
            p.drawRoundedRect(pill, 21.0, 21.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 65))
            p.drawRoundedRect(QRectF(pill.left() + 10.0, pill.top() + 9.0, 24.0, 24.0), 8.0, 8.0)
            p.setFont(f_b)
            p.setPen(fg)
            p.drawText(QRectF(pill.left() + 44.0, pill.top(), 145.0, pill.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "after rain")
            for bi in range(4):
                bh = 7.0 + 9.0 * (0.5 + 0.5 * math.sin(t * 5.2 + bi * 1.15))
                p.setBrush(accent)
                p.drawRoundedRect(QRectF(pill.right() - 32.0 + bi * 5.0, pill.center().y() - bh * 0.5, 2.8, bh), 1.4, 1.4)

            chips = [
                ("ЛКМ", "Раскрыть островок") if self.island.lang == "ru" else ("LMB", "Expand island"),
                ("ПКМ", "Меню и настройки") if self.island.lang == "ru" else ("RMB", "Menu & settings"),
                ("Верхний край", "Показать скрытый") if self.island.lang == "ru" else ("Top edge", "Reveal hidden"),
            ]
            cw = (w - 48.0) / 3.0
            for idx, (k, v) in enumerate(chips):
                cr = QRectF(16.0 + idx * (cw + 8.0), 90.0, cw, 86.0)
                p.setBrush(surf)
                p.setPen(QPen(bdr, 0.9))
                p.drawRoundedRect(cr, 12.0, 12.0)
                p.setFont(f_b)
                p.setPen(accent)
                p.drawText(QRectF(cr.left() + 8, cr.top() + 14, cr.width() - 16, 22), Qt.AlignmentFlag.AlignCenter, k)
                p.setFont(f_s)
                p.setPen(muted)
                p.drawText(QRectF(cr.left() + 8, cr.top() + 42, cr.width() - 16, 34), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, v)

        elif self._step == 1:
            card = QRectF(26.0, 14.0, w - 52.0, h - 28.0)
            p.setBrush(surf)
            p.setPen(QPen(bdr, 1.0))
            p.drawRoundedRect(card, 16.0, 16.0)
            p.setFont(f_s)
            p.setPen(muted)
            p.drawText(QRectF(card.left() + 14, card.top() + 12, card.width() - 28, 18), Qt.AlignmentFlag.AlignCenter, "Waiting in a car for a ride in the dark")
            f_big = self._mk_font(11.4, QFont.Weight.DemiBold, jp=True)
            p.setFont(f_big)
            p.setPen(fg)
            p.drawText(QRectF(card.left() + 14, card.top() + 40, card.width() - 28, 26), Qt.AlignmentFlag.AlignCenter, "月光が静かに照らす")
            p.setFont(f_s)
            p.setPen(accent)
            p.drawText(QRectF(card.left() + 14, card.top() + 67, card.width() - 28, 18), Qt.AlignmentFlag.AlignCenter, "Gekko ga shizuka ni terasu")
            p.setFont(self._mk_font(7.8, QFont.Weight.Medium, jp=True))
            p.setPen(muted)
            p.drawText(QRectF(card.left() + 14, card.top() + 92, card.width() - 28, 18), Qt.AlignmentFlag.AlignCenter, "夜の街を歩いていく")

            prog = 0.28 + 0.44 * (0.5 + 0.5 * math.sin(t * 1.1))
            by = card.bottom() - 24.0
            bar = QRectF(card.left() + 20.0, by, card.width() - 40.0, 5.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bdr)
            p.drawRoundedRect(bar, 2.5, 2.5)
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * prog, 5.0), 2.5, 2.5)
            hx = bar.left() + bar.width() * prog
            p.drawEllipse(QPointF(hx, bar.center().y()), 5.0, 5.0)
            sec = int(prog * 195)
            tip = QRectF(hx - 21.0, by - 22.0, 42.0, 16.0)
            p.setBrush(bg)
            p.setPen(QPen(accent, 0.9))
            p.drawRoundedRect(tip, 8.0, 8.0)
            p.setFont(f_s)
            p.setPen(fg)
            p.drawText(tip, Qt.AlignmentFlag.AlignCenter, f"{sec // 60}:{sec % 60:02d}")

        elif self._step == 2:
            ru = self.island.lang == "ru"
            tenth = int((t * 10) % 10)
            sec_sw = int(t) % 60
            cards = [
                ("Полка" if ru else "Shelf", "Перетаскивай файлы и картинки" if ru else "Drop & drag files anywhere", "F"),
                ("Буфер" if ru else "Clipboard", "Клик = мгновенная вставка" if ru else "1-click instant Ctrl+V paste", "C"),
                ("Секундомер" if ru else "Stopwatch", f"00:{sec_sw:02d}.{tenth} · круги и таймер" if ru else f"00:{sec_sw:02d}.{tenth} · laps & timer", "T"),
            ]
            cw = (w - 48.0) / 3.0
            for idx, (ttl, sub, sym) in enumerate(cards):
                cr = QRectF(16.0 + idx * (cw + 8.0), 22.0, cw, h - 44.0)
                p.setBrush(surf)
                p.setPen(QPen(accent if idx == 2 else bdr, 1.0))
                p.drawRoundedRect(cr, 14.0, 14.0)
                badge = QRectF(cr.center().x() - 18.0, cr.top() + 18.0, 36.0, 36.0)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 42))
                p.drawRoundedRect(badge, 11.0, 11.0)
                p.setFont(f_b)
                p.setPen(accent)
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, sym)
                p.setPen(fg)
                p.drawText(QRectF(cr.left() + 8, cr.top() + 66, cr.width() - 16, 22), Qt.AlignmentFlag.AlignCenter, ttl)
                p.setFont(f_s)
                p.setPen(muted)
                p.drawText(QRectF(cr.left() + 8, cr.top() + 92, cr.width() - 16, 46), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, sub)

        else:
            pill = QRectF(w * 0.5 - 140.0, 24.0, 280.0, 44.0)
            p.setBrush(QColor(12, 14, 19) if dark else QColor(246, 248, 252))
            p.setPen(QPen(bdr, 1.2))
            p.drawRoundedRect(pill, 22.0, 22.0)
            p.setFont(f_b)
            p.setPen(fg)
            p.drawText(QRectF(pill.left() + 20.0, pill.top(), 80.0, pill.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "23:45")
            p.drawText(QRectF(pill.right() - 96.0, pill.top(), 46.0, pill.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "+14°")
            mcx, mcy = pill.right() - 24.0, pill.center().y()
            p.setPen(QPen(fg, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(mcx - 2.2, mcy - 5.2, 4.4, 6.4), 2.2, 2.2)
            p.drawArc(QRectF(mcx - 4.2, mcy - 2.4, 8.4, 6.6), 180 * 16, 180 * 16)
            p.drawLine(QPointF(mcx, mcy + 4.2), QPointF(mcx, mcy + 6.0))
            pulse_a = int(150 + 105 * (0.5 + 0.5 * math.sin(t * 4.0)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(251, 146, 60, pulse_a))
            p.drawEllipse(QPointF(mcx + 4.6, mcy - 4.4), 2.1, 2.1)

            ru = self.island.lang == "ru"
            notes = [
                ("Погода рядом с часами" if ru else "Weather next to clock"),
                ("Клик по микрофону = быстрый мут" if ru else "Click mic icon = instant mute"),
                ("Обновления прямо в настройках" if ru else "1-click updates right in Settings"),
            ]
            p.setFont(f_s)
            for idx, txt in enumerate(notes):
                nr = QRectF(42.0, 90.0 + idx * 29.0, w - 84.0, 24.0)
                p.setBrush(surf)
                p.setPen(QPen(bdr, 0.8))
                p.drawRoundedRect(nr, 10.0, 10.0)
                p.setPen(fg)
                p.drawText(nr, Qt.AlignmentFlag.AlignCenter, txt)

        p.end()


class WelcomeGuideWindow(QWidget):
    def __init__(self, island, load_cfg_fn, save_cfg_fn):
        super().__init__(None)
        self.island = island
        self._load_cfg = load_cfg_fn
        self._save_cfg = save_cfg_fn
        self._step = 0
        self._drag_pos = None
        self._slide_anim = None
        self._open_anim = None
        self.setWindowTitle("Island")
        if not QApplication.windowIcon().isNull():
            self.setWindowIcon(QApplication.windowIcon())
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(510, 448)
        self._build_ui()

    def showEvent(self, event):
        super().showEvent(event)
        _disable_win11_dwm_border(int(self.winId()))
        self.illus.set_running(True)

    def hideEvent(self, event):
        self.illus.set_running(False)
        super().hideEvent(event)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.shell = QFrame()
        self.shell.setObjectName("shell")
        root.addWidget(self.shell)

        lay = QVBoxLayout(self.shell)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(12)

        top = QHBoxLayout()
        self.lbl_badge = QLabel()
        self.lbl_badge.setObjectName("secLbl")
        top.addWidget(self.lbl_badge)
        top.addStretch()
        self.btn_skip = QPushButton()
        self.btn_skip.setObjectName("ghostBtn")
        self.btn_skip.setFixedHeight(28)
        self.btn_skip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_skip.clicked.connect(self._finish)
        top.addWidget(self.btn_skip)
        lay.addLayout(top)

        self.content_wrap = QWidget()
        c_lay = QVBoxLayout(self.content_wrap)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(12)

        self.illus = GuideIllustrationWidget(self.island)
        c_lay.addWidget(self.illus)

        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("titleLbl")
        self.lbl_title.setWordWrap(True)
        c_lay.addWidget(self.lbl_title)

        self.lbl_body = QLabel()
        self.lbl_body.setObjectName("mutedLbl")
        self.lbl_body.setWordWrap(True)
        c_lay.addWidget(self.lbl_body)
        lay.addWidget(self.content_wrap)

        lay.addStretch()

        btm = QHBoxLayout()
        btm.setSpacing(8)
        self.step_dots = GuideStepDots(4)
        btm.addWidget(self.step_dots)
        btm.addStretch()
        self.btn_prev = QPushButton()
        self.btn_prev.setObjectName("ghostBtn")
        self.btn_prev.setFixedHeight(34)
        self.btn_prev.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.clicked.connect(self._prev_step)
        btm.addWidget(self.btn_prev)
        self.btn_next = QPushButton()
        self.btn_next.setObjectName("accentBtn")
        self.btn_next.setFixedHeight(34)
        self.btn_next.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.clicked.connect(self._next_step)
        btm.addWidget(self.btn_next)
        lay.addLayout(btm)

    def _slides(self):
        if self.island.lang == "ru":
            return [
                ("Знакомься — Island", "Живой островок в верхней части экрана. Кликай левой кнопкой, чтобы раскрыть панель, или правой — для быстрого меню и настроек."),
                ("Музыка, текст и ромадзи", "Управляй любым плеером, наводи на полосу для точного времени, открывай полный текст кнопкой рядом с сердечком и включай перевод или ромадзи в настройках."),
                ("Полка, Буфер и Секундомер", "Кидай файлы и картинки прямо на островок, вставляй историю буфера в один клик и переключай таймер на секундомер с кругами прямо внутри вкладки."),
                ("Микрофон, Погода и Обновления", "В простое рядом с часами видна погода. Если программа использует микрофон, появится иконка — клик по ней сразу мутит микрофон. Обновления ставятся прямо из настроек."),
            ]
        return [
            ("Meet Island", "A fluid top-center utility island for Windows. Left-click to expand the panel, or right-click for the quick menu and Settings."),
            ("Music, Lyrics & Romaji", "Control any media player, hover the progress bar for exact timestamps, open the scrolling lyrics view, and enable Translation or Romaji subtitles in Settings."),
            ("Shelf, Clipboard & Stopwatch", "Drop files or images onto the island, paste clipboard history in one click, and switch between Timer and Stopwatch with laps in one tap."),
            ("Mic, Weather & In-App Updates", "Weather appears next to the clock when idle. A crisp mic icon appears whenever an app listens — click it to mute instantly. Install future updates directly from Settings."),
        ]

    def _refresh(self):
        ru = self.island.lang == "ru"
        th = self.island._th()
        dark = bool(th.get("dark", False))
        bg = th.get("menu_bg", "#14161D" if dark else "#FAF8F4")
        fg = th.get("menu_fg", "#F4F6FA" if dark else "#1F2430")
        card = th.get("card_bg", "#1B1E28" if dark else "#FFFFFF")
        border = th.get("border_hex", "#2A2F3E" if dark else "#E6E2DA")
        muted = th.get("muted_hex", "#8A909E")
        accent = th.get("accent", "#60A5FA")
        ac_q = QColor(accent)
        acc_lum = 0.299 * ac_q.red() + 0.587 * ac_q.green() + 0.114 * ac_q.blue()
        accent_fg = "#0A0A0D" if acc_lum > 165 else "#FFFFFF"
        fam = getattr(self.island, "font_family", "Segoe UI")
        sc = {"Unbounded": 0.84, "Montserrat": 0.94, "JetBrains Mono": 0.90}.get(fam, 1.0)
        fs_t = max(13, int(round(16 * sc)))
        fs_b = max(10, int(round(11.5 * sc)))
        fs_s = max(9, int(round(10 * sc)))

        app = QApplication.instance()
        if app:
            af = QFont(fam, 10)
            af.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            af.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            app.setFont(af)

        self.setStyleSheet(f"""
        * {{ font-family: "{fam}"; color: {fg}; }}
        QPushButton {{ outline: none; }}
        #shell {{ background: {bg}; border: 1px solid {border}; border-radius: 18px; }}
        #titleLbl {{ font-size: {fs_t}px; font-weight: 700; color: {fg}; }}
        #secLbl {{ font-size: {fs_s}px; font-weight: 700; color: {muted}; letter-spacing: 0.8px; }}
        #mutedLbl {{ font-size: {fs_b}px; color: {muted}; line-height: 1.45; }}
        #accentBtn {{ background: {accent}; color: {accent_fg}; border: none; border-radius: 10px; padding: 6px 18px; font-size: {fs_b}px; font-weight: 600; }}
        #ghostBtn {{ background: {card}; color: {fg}; border: 1px solid {border}; border-radius: 10px; padding: 6px 14px; font-size: {fs_b}px; }}
        """)

        slides = self._slides()
        t, b = slides[self._step]
        self.lbl_badge.setText(f"ISLAND · {self._step + 1} / {len(slides)}")
        self.lbl_title.setText(t)
        self.lbl_body.setText(b)
        self.step_dots.set_state(self._step, accent, muted)
        self.btn_skip.setText("Пропустить" if ru else "Skip")
        self.btn_prev.setText("Назад" if ru else "Back")
        self.btn_prev.setVisible(self._step > 0)
        is_last = self._step == len(slides) - 1
        self.btn_next.setText(("Начать" if is_last else "Далее") if ru else ("Get started" if is_last else "Next"))
        self.illus.set_step(self._step)

    def _animate_slide(self, direction: int):
        eff = QGraphicsOpacityEffect(self.content_wrap)
        self.content_wrap.setGraphicsEffect(eff)
        a_op = QPropertyAnimation(eff, b"opacity", self)
        a_op.setDuration(220)
        a_op.setStartValue(0.0)
        a_op.setEndValue(1.0)
        a_op.setEasingCurve(QEasingCurve.Type.OutCubic)
        end_pos = self.content_wrap.pos()
        start_pos = QPoint(end_pos.x() + direction * 22, end_pos.y())
        a_pos = QPropertyAnimation(self.content_wrap, b"pos", self)
        a_pos.setDuration(240)
        a_pos.setStartValue(start_pos)
        a_pos.setEndValue(end_pos)
        a_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        grp = QParallelAnimationGroup(self)
        grp.addAnimation(a_op)
        grp.addAnimation(a_pos)
        grp.finished.connect(lambda: self.content_wrap.setGraphicsEffect(None))
        self._slide_anim = grp
        grp.start()

    def _prev_step(self):
        if self._step > 0:
            self._step -= 1
            self._refresh()
            self._animate_slide(-1)

    def _next_step(self):
        if self._step < 3:
            self._step += 1
            self._refresh()
            self._animate_slide(1)
        else:
            self._finish()

    def _finish(self):
        try:
            cfg = self._load_cfg()
            cfg["onboarding_done"] = True
            self._save_cfg(cfg)
        except Exception:
            pass
        self.hide()

    def open_guide(self):
        self._step = 0
        self._refresh()
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            tx = geo.x() + (geo.width() - self.width()) // 2
            ty = geo.y() + (geo.height() - self.height()) // 2
        else:
            tx, ty = self.x(), self.y()
        self.move(tx, ty + 14)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        a_op = QPropertyAnimation(self, b"windowOpacity", self)
        a_op.setDuration(220)
        a_op.setStartValue(0.0)
        a_op.setEndValue(1.0)
        a_op.setEasingCurve(QEasingCurve.Type.OutCubic)
        a_pos = QPropertyAnimation(self, b"pos", self)
        a_pos.setDuration(240)
        a_pos.setStartValue(QPoint(tx, ty + 14))
        a_pos.setEndValue(QPoint(tx, ty))
        a_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        grp = QParallelAnimationGroup(self)
        grp.addAnimation(a_op)
        grp.addAnimation(a_pos)
        self._open_anim = grp
        grp.start()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 50:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None
