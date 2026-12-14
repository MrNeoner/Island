import os
import sys
import json
import time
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
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QGuiApplication, QCursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QLineEdit, QScrollArea, QApplication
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


class IslandSettingsWindow(QWidget):
    def __init__(self, island, themes: dict, theme_order: list, spotify: SpotifyBridge):
        super().__init__(None)
        self.island = island
        self.themes = themes
        self.theme_order = theme_order
        self.spotify = spotify
        self._drag_pos = None
        self._anim_group = None
        self._closing = False

        self.setWindowTitle("Island")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(600, 690)

        self.spotify.auth_changed.connect(self._on_spotify_auth)
        self._build_ui()
        self.refresh_ui()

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
        ml.setContentsMargins(20, 16, 20, 16)
        ml.setSpacing(10)

        hdr = QHBoxLayout()
        self.lbl_title = QLabel("Island")
        self.lbl_title.setObjectName("titleLbl")
        hdr.addWidget(self.lbl_title)
        hdr.addStretch()
        self.btn_close = CloseIconButton()
        self.btn_close.clicked.connect(self.animate_close)
        hdr.addWidget(self.btn_close)
        ml.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setObjectName("sc")
        body = QWidget()
        body.setObjectName("sc")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 2, 4, 4)
        bl.setSpacing(10)

        self.lbl_th = QLabel()
        self.lbl_th.setObjectName("secLbl")
        bl.addWidget(self.lbl_th)
        self.theme_btns = {}
        for i in range(0, len(self.theme_order), 3):
            row = QHBoxLayout()
            row.setSpacing(8)
            for tk in self.theme_order[i:i + 3]:
                b = QPushButton(self.themes[tk]["name"])
                b.setFixedHeight(34)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda checked=False, k=tk: self._pick_theme(k))
                self.theme_btns[tk] = b
                row.addWidget(b)
            bl.addLayout(row)

        self.lbl_fn = QLabel()
        self.lbl_fn.setObjectName("secLbl")
        bl.addWidget(self.lbl_fn)
        self.font_btns = {}
        fams = self.island.available_fonts
        for i in range(0, len(fams), 3):
            row = QHBoxLayout()
            row.setSpacing(8)
            for fam in fams[i:i + 3]:
                b = QPushButton(fam)
                b.setFixedHeight(34)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda checked=False, f=fam: self._pick_font(f))
                self.font_btns[fam] = b
                row.addWidget(b)
            bl.addLayout(row)

        self.lbl_lg = QLabel()
        self.lbl_lg.setObjectName("secLbl")
        bl.addWidget(self.lbl_lg)
        lrow = QHBoxLayout()
        lrow.setSpacing(8)
        self.lang_btns = {}
        for code, title in (("ru", "Русский"), ("en", "English")):
            b = QPushButton(title)
            b.setFixedHeight(34)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda checked=False, c=code: self._pick_lang(c))
            self.lang_btns[code] = b
            lrow.addWidget(b)
        lrow.addStretch()
        self.btn_autostart = QPushButton()
        self.btn_autostart.setFixedHeight(34)
        self.btn_autostart.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_autostart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_autostart.clicked.connect(self._toggle_autostart)
        lrow.addWidget(self.btn_autostart)
        bl.addLayout(lrow)

        self.lbl_sp = QLabel()
        self.lbl_sp.setObjectName("secLbl")
        bl.addWidget(self.lbl_sp)

        sp_card = QFrame()
        sp_card.setObjectName("card")
        sl = QVBoxLayout(sp_card)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(9)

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

        bl.addWidget(sp_card)
        bl.addStretch()
        scroll.setWidget(body)
        ml.addWidget(scroll, 1)

    def _pick_theme(self, k: str):
        self.island.set_theme(k)
        self.refresh_ui()

    def _pick_font(self, f: str):
        self.island.set_font_family(f)
        self.refresh_ui()

    def _pick_lang(self, c: str):
        if self.island.lang != c:
            self.island.toggle_lang()
        self.refresh_ui()

    def _toggle_autostart(self):
        set_autostart(not get_autostart())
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

        self.lbl_title.setText("Настройки Island" if ru else "Island Settings")
        self.lbl_th.setText("ТЕМА ОФОРМЛЕНИЯ" if ru else "THEME")
        self.lbl_fn.setText("ШРИФТ" if ru else "FONT")
        self.lbl_lg.setText("ЯЗЫК И АВТОЗАПУСК" if ru else "LANGUAGE & AUTOSTART")
        self.lbl_sp.setText("SPOTIFY (ЛАЙКИ, SHUFFLE, REPEAT)" if ru else "SPOTIFY (LIKES, SHUFFLE, REPEAT)")
        self.btn_autostart.setText(("Автозапуск: Вкл" if auto_on else "Автозапуск: Выкл") if ru else ("Autostart: On" if auto_on else "Autostart: Off"))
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

        self.setStyleSheet(f"""
        * {{ font-family: "{fam}"; color: {fg}; }}
        QPushButton, QLineEdit {{ outline: none; }}
        #shell {{ background: {bg}; border: 1px solid {border}; border-radius: 18px; }}
        #sc {{ background: transparent; }}
        #titleLbl {{ font-size: 14px; font-weight: 700; color: {fg}; }}
        #secLbl {{ font-size: 9px; font-weight: 700; color: {muted}; letter-spacing: 0.8px; }}
        #mutedLbl {{ font-size: {fs}px; color: {muted}; }}
        #guideLbl {{ font-size: {max(9, fs - 1)}px; color: {fg}; line-height: 1.45; }}
        #card {{ background: {card}; border: 1px solid {border}; border-radius: 14px; }}
        #inp {{ background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 10px; padding: 6px 10px; font-size: {fs}px; }}
        #accentBtn {{ background: {accent}; color: #FFFFFF; border: none; border-radius: 10px; padding: 6px 14px; font-size: {fs}px; font-weight: 600; }}
        #ghostBtn, #closeBtn {{ background: {card}; color: {fg}; border: 1px solid {border}; border-radius: 9px; padding: 4px 12px; font-size: {fs}px; }}
        QScrollBar:vertical {{ background: transparent; width: 5px; }}
        QScrollBar::handle:vertical {{ background: {border}; border-radius: 2px; min-height: 20px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; height: 0px; }}
        """)

        def style_opt(btn: QPushButton, active: bool):
            if active:
                btn.setStyleSheet(f"QPushButton{{background:{accent};color:#FFFFFF;border:none;border-radius:10px;padding:6px 12px;font-size:{fs}px;font-weight:600;outline:none;}}")
            else:
                btn.setStyleSheet(f"QPushButton{{background:{card};color:{fg};border:1px solid {border};border-radius:10px;padding:6px 12px;font-size:{fs}px;font-weight:500;outline:none;}}")

        for k, b in self.theme_btns.items():
            style_opt(b, k == self.island.theme_key)
        for f, b in self.font_btns.items():
            style_opt(b, f == self.island.font_family)
        for c, b in self.lang_btns.items():
            style_opt(b, c == self.island.lang)
        style_opt(self.btn_autostart, auto_on)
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
