import sys
import os
from PySide6.QtCore import (Qt, Signal, Slot, QByteArray, QPropertyAnimation,
                          QPoint, QRect, QSize, QRectF, QTimer, QEvent)
from PySide6.QtGui import QPainter, QColor, QPixmap, QIcon, QFont, QFontMetrics, QPainterPath, QBrush, QPen
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QGraphicsOpacityEffect, QToolTip
)
from PySide6.QtSvg import QSvgRenderer

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils import ConfigManager, list_journals
import local_models

# ---------------------------------------------------------------------------
# Design spec (from Claude Design handoff): a 400x60 frosted, always-on-top
# status bar. A 20px "grip" strip on top (drag handle + dots + theme/close),
# then a row: status icon + label + Pause/Cancel buttons. Light & dark themes.
# ---------------------------------------------------------------------------

BAR_W, BAR_H, GRIP_H = 400, 60, 20
ROW_H = 40      # the main row (icon + label + Pause/Cancel); GRIP_H + ROW_H == BAR_H
STRIP_H = 16    # extra bottom strip in Pro: the поточность take-pills row

# SVG icons (stroke/fill use the literal token COLOR, swapped at render time).
_SVG = {
    'mic':    '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><line x1="12" y1="17" x2="12" y2="21"/><line x1="8.5" y1="21" x2="15.5" y2="21"/></svg>',
    'pencil': '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z"/><path d="M14.5 5.5l3 3"/></svg>',
    'pause':  '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="9" y1="5" x2="9" y2="19"/><line x1="15" y1="5" x2="15" y2="19"/></svg>',
    'play':   '<svg viewBox="0 0 24 24" fill="COLOR" stroke="COLOR" stroke-width="1.5" stroke-linejoin="round"><path d="M7 5l12 7-12 7Z"/></svg>',
    'trash':  '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16"/><path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/><path d="M6 7l1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13"/></svg>',
    'close':  '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="2.4" stroke-linecap="round"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>',
    'theme':  '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18 z" fill="COLOR" stroke="none"/></svg>',
    'speaker': '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9v6h4l5 4V5L8 9H4z" fill="COLOR" stroke="none"/><path d="M16 9a4 4 0 0 1 0 6"/><path d="M18.6 6.4a8 8 0 0 1 0 11.2"/></svg>',
    'speaker_off': '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9v6h4l5 4V5L8 9H4z" fill="COLOR" stroke="none"/><line x1="16" y1="9.5" x2="21" y2="14.5"/><line x1="21" y1="9.5" x2="16" y2="14.5"/></svg>',
    'folder': '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h3.5l2 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/></svg>',
    'warning': '<svg viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.2 22.5 21H1.5Z"/><line x1="12" y1="9" x2="12" y2="14"/><circle cx="12" cy="17.4" r="0.85" fill="COLOR" stroke="none"/></svg>',
}


def svg_icon(name, color, size):
    """Render an SVG icon tinted to `color` into a crisp QPixmap."""
    data = _SVG[name].replace('COLOR', color)
    renderer = QSvgRenderer(QByteArray(data.encode('utf-8')))
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    renderer.render(p)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


class _MiniMeter(QWidget):
    """A tiny 5-bar input-level meter shown to the right of 'Recording…' on the status bar.
    Fed live peaks via setLevel(); bars light green→amber→red and fall back on their own so
    the user can see at a glance that the mic is picking up sound during a take."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._level = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._decay)

    def setLevel(self, v):
        import math
        v = max(0.0, min(1.0, float(v)))
        db = 20 * math.log10(v) if v > 1e-6 else -120.0
        disp = max(0.0, min(1.0, (db + 55.0) / 55.0))     # -55..0 dBFS → 0..1
        if disp > self._level:
            self._level = disp
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def reset(self):
        self._level = 0.0
        self._timer.stop()
        self.update()

    def _decay(self):
        self._level *= 0.72
        if self._level < 0.02:
            self._level = 0.0
            self._timer.stop()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        n = 5
        gap = 2.0
        bw = (w - gap * (n - 1)) / n
        for i in range(n):
            thr = (i + 0.5) / n                              # bar lights past its midpoint
            bh = h * (0.40 + 0.60 * (i / (n - 1)))           # rising bar heights (VU look)
            x = i * (bw + gap)
            base = QColor('#2f9e6a') if i < 3 else (QColor('#e0b000') if i == 3 else QColor('#e0483d'))
            if self._level < thr:
                base = QColor(base.red(), base.green(), base.blue(), 45)   # unlit = dim
            p.setPen(Qt.NoPen)
            p.setBrush(base)
            p.drawRoundedRect(QRectF(x, h - bh, bw, bh), 1.0, 1.0)
        p.end()


class _ThreadStrip(QWidget):
    """Поточность row (Pro bar): one small pill per active take — red '● N' while take N is
    still being recorded, blue '✍ N' while it is recognised in the background. This is how
    the user sees 'я уже диктую №3, а №1–2 ещё распознаются'. Display only; results are
    inserted strictly in take order by main.TakeOrderer."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self.setToolTip('Потоки диктовки. Красный — идёт запись, синий — распознаётся.\n'
                        'Готовые куски вставляются в текст по порядку номеров.')

    def setItems(self, items):
        self._items = list(items)[-4:]   # at most the last 4 pills fit comfortably
        self.update()

    def paintEvent(self, _e):
        if not self._items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = getattr(self.parent(), 'dark', False)
        f = QFont('Segoe UI', 7)
        f.setBold(True)
        p.setFont(f)
        n = len(self._items)
        gap = 6.0
        h = self.height()
        w = min(92.0, (self.width() - gap * (n - 1)) / n)
        x = 0.0
        for seq, st in self._items:
            # ●/○ only — glyphs guaranteed in Segoe UI ('✍' renders as a tofu box there).
            col = QColor('#e0483d') if st == 'rec' else QColor('#4a8cff')
            txt = ('● %d' if st == 'rec' else '○ %d') % seq
            bg = QColor(col); bg.setAlpha(36 if dark else 26)
            bd = QColor(col); bd.setAlpha(110)
            r = QRectF(x, 0.5, w, h - 1)
            p.setPen(QPen(bd, 1)); p.setBrush(QBrush(bg))
            p.drawRoundedRect(r, (h - 1) / 2, (h - 1) / 2)
            p.setPen(QPen(col))
            p.drawText(r, Qt.AlignCenter, txt)
            x += w + gap
        p.end()


class StatusWindow(QWidget):
    """Always-on-top status bar with Pause/Continue + Cancel + light/dark theme."""

    statusSignal = Signal(str)
    closeSignal = Signal()       # close (×) — cancels the session
    cancelSignal = Signal()      # Cancel button — cancels the session
    pauseSignal = Signal()       # Pause/Continue toggle
    resendSignal = Signal()      # "resend last" — re-recognise the last saved recording
    pickFileSignal = Signal()    # folder icon — pick any audio file and recognise it
    langToggleSignal = Signal(str)  # RU/EN output-language switch (emits the new mode)
    langModelNeeded = Signal()      # user tried to enable EN but no local translation model

    def __init__(self):
        super().__init__()
        self.state = 'recording'
        # Fast hover hints (180 ms instead of the OS default ~700 ms).
        self._tip_widget = None
        self._tip_text = ''
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(180)
        self._tip_timer.timeout.connect(self._show_hover_tip)
        self.dark = (ConfigManager.get_config_value('misc', 'theme') == 'dark')
        self._lang = ConfigManager.get_config_value('misc', 'return_language') or 'ru'
        _pro = ConfigManager.get_config_value('misc', 'pro_interface')
        self.pro = True if _pro is None else bool(_pro)     # Pro (full) vs Classic (minimal) bar
        self._drag_offset = None
        self._user_pos = None       # where the user last dragged the bar (remembered across takes)
        self._gb_press = None       # grip-button press point (for drag-through)
        self._gb_dragging = False
        self._threads = []          # поточность pills: [(take_seq, 'rec'|'txn'), ...]
        self._init_ui()
        self.statusSignal.connect(self.updateStatus)

    # ---------------- construction ----------------
    def _init_ui(self):
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        # Поточность strip (Pro only, bottom row) + the classic '✍ N' badge on the grip.
        self.strip = _ThreadStrip(self)
        self.badge = QLabel(self)
        self.badge.setGeometry(34, 2, 46, 16)
        self.badge.setVisible(False)
        self._apply_height()

        # Grip buttons
        # Pro-interface toggle (leftmost pill): flips the whole bar between the full "Pro"
        # layout and a minimal "Classic" one (theme + close + Pause/Cancel only). The switch
        # lives right on the bar, not buried in Settings. Exact geometry: _layout_grip().
        self.pro_btn = QPushButton(self)
        self.pro_btn.setObjectName('proBtn')
        self.pro_btn.setCursor(Qt.PointingHandCursor)
        self.pro_btn.setToolTip('PRO: вкл — полный статус-бар со всеми кнопками; выкл — упрощённый вид (тема и Пауза/Отмена).')
        self.pro_btn.clicked.connect(self._toggle_pro)

        self.theme_btn = QPushButton(self)
        self.theme_btn.setGeometry(10, (GRIP_H - 18) // 2, 18, 18)
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setToolTip('Сменить тему статус-бара: светлая / тёмная.')
        self.theme_btn.clicked.connect(self._toggle_theme)

        # Sound on/off toggle, right next to the theme circle.
        self.sound_btn = QPushButton(self)
        self.sound_btn.setGeometry(10 + 18 + 3, (GRIP_H - 18) // 2, 18, 18)
        self.sound_btn.setCursor(Qt.PointingHandCursor)
        self.sound_btn.setToolTip('Звуковые сигналы: вкл / выкл (общий выключатель; отдельные звуки — в Настройки → Звук).')
        self.sound_btn.clicked.connect(self._toggle_sound)

        # RU/EN output-language switch, on the grip next to the theme/sound toggles.
        # RU = transcribe what you speak; EN = translate the speech to English.
        self.lang_btn = QPushButton(self)
        self.lang_btn.setGeometry(10 + 18 + 3 + 18 + 6, 2, 30, 16)
        self.lang_btn.setObjectName('langBtn')
        self.lang_btn.setCursor(Qt.PointingHandCursor)
        self.lang_btn.setToolTip('Язык результата: RU — как говоришь, EN — перевод на английский. Клик — переключить.')  # updated in _update_lang_btn
        self.lang_btn.clicked.connect(self._toggle_lang)

        self.close_btn = QPushButton(self)
        self.close_btn.setGeometry(BAR_W - 10 - 18, (GRIP_H - 18) // 2, 18, 18)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setObjectName('closeBtn')
        self.close_btn.setToolTip('Закрыть панель и отменить текущую запись.')
        self.close_btn.clicked.connect(self.closeSignal.emit)

        # "resend last": re-recognise the most recent saved recording. Tiny lowercase text
        # button, just left of the ×. Lit purple when there's a saved recording, faint grey
        # when there's nothing.
        # Size the button to HUG its text so there's no dead clickable strip to its left
        # (the old 78px button was much wider than "resend last"). Right edge sits 6px
        # left of the × button.
        _rf = QFont('Segoe UI'); _rf.setBold(True); _rf.setPixelSize(9)
        # Snug to the text on the real machine (Segoe UI present ≈ 55px); clamp [50,72] so a
        # headless / missing-font fallback (which over-measures) can't balloon it back out.
        resend_w = max(50, min(QFontMetrics(_rf).horizontalAdvance('resend last') + 3, 72))
        resend_x = (BAR_W - 10 - 18 - 6) - resend_w
        self.resend_btn = QPushButton('resend last', self)
        self.resend_btn.setGeometry(resend_x, 2, resend_w, 16)
        self.resend_btn.setObjectName('resendBtn')
        self.resend_btn.setCursor(Qt.PointingHandCursor)
        self.resend_btn.setToolTip('resend last: заново распознать последнюю сохранённую запись и вставить текст (если результат вышел неудачным).')
        self.resend_btn.clicked.connect(self.resendSignal.emit)

        # Folder icon, just LEFT of 'resend last': open a file picker (starting in the
        # backups folder) and recognise whatever audio file you choose — your own old
        # recording, someone else's, etc. Uses the same context/prompt from Settings.
        self.open_btn = QPushButton(self)
        self.open_btn.setGeometry(resend_x - 6 - 16, (GRIP_H - 16) // 2, 16, 16)
        self.open_btn.setObjectName('openBtn')
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.setToolTip('Папка: выбрать аудиофайл (WAV/FLAC/OGG/MP3) и распознать его.')
        self.open_btn.clicked.connect(self.pickFileSignal.emit)

        # Row: status icon
        row_y = GRIP_H
        self.icon_label = QLabel(self)
        self.icon_label.setGeometry(10, row_y + (ROW_H - 26) // 2, 26, 26)
        self.icon_label.setAlignment(Qt.AlignCenter)
        self._opacity = QGraphicsOpacityEffect(self.icon_label)
        self._opacity.setOpacity(1.0)
        self.icon_label.setGraphicsEffect(self._opacity)
        self._pulse = QPropertyAnimation(self._opacity, b'opacity', self)
        self._pulse.setDuration(1800)
        self._pulse.setStartValue(1.0)
        self._pulse.setKeyValueAt(0.5, 0.55)
        self._pulse.setEndValue(1.0)
        self._pulse.setLoopCount(-1)

        # Label — slightly smaller (11→10) and nudged 2px left, vertically centred on the
        # mic icon's row.
        self.label = QLabel(self)
        self.label.setGeometry(42, row_y, 110, ROW_H)
        f = QFont('Segoe UI', 10)
        f.setBold(True)
        self.label.setFont(f)
        self.label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)

        # Action buttons (110px each, on the right)
        btn_y = row_y + (ROW_H - 34) // 2
        self.cancel_btn = QPushButton(self)
        self.cancel_btn.setGeometry(BAR_W - 10 - 110, btn_y, 110, 34)
        self.cancel_btn.setFixedSize(110, 34)          # lock size — a theme restyle must not reflow it
        self.cancel_btn.setIconSize(QSize(15, 15))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setText('Cancel')
        self.cancel_btn.clicked.connect(self.cancelSignal.emit)

        self.pause_btn = QPushButton(self)
        self.pause_btn.setGeometry(BAR_W - 10 - 110 - 8 - 110, btn_y, 110, 34)
        self.pause_btn.setFixedSize(110, 34)
        self.pause_btn.setIconSize(QSize(15, 15))
        self.pause_btn.setCursor(Qt.PointingHandCursor)
        self.pause_btn.setToolTip('Пауза / продолжить запись.')
        self.pause_btn.clicked.connect(self.pauseSignal.emit)

        self.cancel_btn.setToolTip('Отмена: сбросить запись и распознавание.')

        # Mini input-level meter, just left of Pause (shown in Pro mode while the mic is live).
        self.meter = _MiniMeter(self)
        self.meter.setGeometry(BAR_W - 10 - 110 - 8 - 110 - 6 - 30, GRIP_H + 12, 30, 16)
        self.meter.setToolTip('Уровень микрофона: полоски двигаются, когда вас слышно.')
        self.meter.setVisible(False)

        self._layout_grip()
        self._restyle()
        self._render_state()

        # Drag-through: pressing + moving on any button drags the whole bar instead of
        # firing the button, so you can grab the grip anywhere (even over a button) to move
        # the window without accidentally triggering resend/folder/etc.  The same filter
        # also shows hover hints after just 180 ms instead of the OS ~700 ms delay.
        for b in (self.pro_btn, self.theme_btn, self.sound_btn, self.lang_btn, self.open_btn,
                  self.resend_btn, self.close_btn, self.pause_btn, self.cancel_btn, self.meter):
            b.installEventFilter(self)

    # ---------------- fast hover hints (180 ms) ----------------
    def _show_hover_tip(self):
        w = self._tip_widget
        if w is None or not self._tip_text:
            return
        try:
            if w.isVisible() and w.underMouse():
                QToolTip.showText(w.mapToGlobal(w.rect().bottomLeft()), self._tip_text, w)
        except Exception:
            pass

    def _hide_hover_tip(self):
        try:
            self._tip_timer.stop()
        except Exception:
            pass
        self._tip_widget = None
        self._tip_text = ''
        try:
            QToolTip.hideText()
        except Exception:
            pass

    def eventFilter(self, obj, event):
        """Fast hover tooltips + 'drag-through' buttons: a press+move becomes a window
        drag (and the click is suppressed); only a clean tap in place fires the button."""
        et = event.type()
        if et == QEvent.Enter and hasattr(obj, 'toolTip'):
            txt = obj.toolTip() or ''
            if txt:
                self._tip_widget = obj
                self._tip_text = txt
                self._tip_timer.start()
        elif et in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Hide):
            self._hide_hover_tip()
        elif et == QEvent.ToolTip:
            return True          # custom timer already shows the hint much sooner
        if et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self._gb_press = event.globalPosition().toPoint()
            self._gb_dragging = False
        elif et == QEvent.MouseMove and (event.buttons() & Qt.LeftButton) and self._gb_press is not None:
            gp = event.globalPosition().toPoint()
            if (gp - self._gb_press).manhattanLength() > 6:
                if not self._gb_dragging:
                    self._gb_dragging = True
                    self._drag_offset = self._gb_press - self.frameGeometry().topLeft()
                self.move(gp - self._drag_offset)
                return True
        elif et == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            dragged = self._gb_dragging
            self._gb_press = None
            self._gb_dragging = False
            if dragged:
                self._user_pos = self.frameGeometry().topLeft()
                self._drag_offset = None
                return True   # swallow the release → the button does NOT emit clicked
        return super().eventFilter(obj, event)

    # ---------------- painting (bar bg + grip + dots) ----------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0.5, 0.5, BAR_W - 1, self.height() - 1)  # Pro is taller (поточность strip)

        if self.dark:
            bar_bg = QColor(30, 32, 38, 235)
            border = QColor(255, 255, 255, 36)
            grip_bg = QColor(255, 255, 255, 15)
            grip_line = QColor(255, 255, 255, 26)
            dot = QColor(255, 255, 255, 115)
        else:
            bar_bg = QColor(255, 255, 255, 235)
            border = QColor(40, 44, 56, 31)
            grip_bg = QColor(64, 72, 92, 18)
            grip_line = QColor(40, 44, 56, 20)
            dot = QColor(64, 72, 92, 107)

        # Body
        body = QPainterPath()
        body.addRoundedRect(rect, 14, 14)
        p.setClipPath(body)
        p.fillPath(body, QBrush(bar_bg))

        # Grip strip
        p.fillRect(QRectF(0, 0, BAR_W, GRIP_H), QBrush(grip_bg))
        p.setPen(QPen(grip_line, 0.5))
        p.drawLine(0, GRIP_H, BAR_W, GRIP_H)

        # Grip dots (centered ~30px wide, 5px pitch)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dot))
        cx, cy = BAR_W / 2, GRIP_H / 2
        for i in range(-3, 4):
            p.drawEllipse(QPoint(int(cx + i * 5), int(cy)), 1, 1)

        # Border
        p.setClipping(False)
        p.setPen(QPen(border, 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, 14, 14)
        p.end()

    # ---------------- styling ----------------
    def _restyle(self):
        # Round icon-buttons on the grip
        grip_btn = "QPushButton{border:none;border-radius:9px;background:transparent;}"
        self.theme_btn.setStyleSheet(grip_btn)
        self.close_btn.setStyleSheet(
            "QPushButton{border:none;border-radius:9px;background:transparent;}"
            "QPushButton:hover{background:rgba(224,72,61,0.85);}"
        )
        self.sound_btn.setStyleSheet(grip_btn)
        grip_icon_col = '#aab0bb' if self.dark else '#8b909c'
        self.theme_btn.setIcon(QIcon(svg_icon('theme', grip_icon_col, 14)))
        self.close_btn.setIcon(QIcon(svg_icon('close', grip_icon_col, 13)))
        sound_on = bool(ConfigManager.get_config_value('sounds', 'enabled'))
        self.sound_btn.setIcon(QIcon(svg_icon('speaker' if sound_on else 'speaker_off', grip_icon_col, 14)))
        self.open_btn.setStyleSheet(grip_btn)
        self.open_btn.setIcon(QIcon(svg_icon('folder', grip_icon_col, 13)))
        # Classic '✍ N' badge (сколько кусков ещё распознаётся) — quiet grey, theme-aware.
        self.badge.setStyleSheet(
            f"color:{grip_icon_col};background:transparent;"
            "font-family:'Segoe UI';font-size:9px;font-weight:700;")

        # Action buttons base style (neutral border/text; icon carries color)
        if self.dark:
            base = ("color:#E4E5E8;border:1px solid rgba(255,255,255,0.16);"
                    "border-radius:14px;background:rgba(255,255,255,0.05);")
            hover = "QPushButton:hover{background:rgba(255,255,255,0.10);border-color:rgba(255,255,255,0.26);}"
            disabled = ("QPushButton:disabled{color:rgba(255,255,255,0.30);"
                        "background:rgba(255,255,255,0.03);border-color:rgba(255,255,255,0.08);}")
            lbl_col = '#ECEDEF'
        else:
            base = ("color:#404040;border:1px solid rgba(40,44,56,0.16);"
                    "border-radius:14px;background:rgba(255,255,255,0.55);")
            hover = "QPushButton:hover{background:rgba(255,255,255,0.95);border-color:rgba(40,44,56,0.28);}"
            disabled = ("QPushButton:disabled{color:#b8b8b8;background:rgba(255,255,255,0.3);"
                        "border-color:rgba(40,44,56,0.08);}")
            lbl_col = '#404040'

        btn_font = "font-family:'Segoe UI';font-size:12px;font-weight:600;"
        self.cancel_btn.setStyleSheet(
            f"QPushButton{{{base}{btn_font}}}"
            "QPushButton:hover{background:rgba(224,72,61,0.09);border-color:rgba(224,72,61,0.35);}"
        )
        self._pause_base_qss = f"QPushButton{{{base}{btn_font}}}{hover}{disabled}"
        self.label.setStyleSheet(f"color:{lbl_col};background:transparent;")
        self.refresh_resend()
        self._update_lang_btn()
        self._update_pro_btn()

    @staticmethod
    def _en_available():
        """True if EN translation can work now: cloud API, or Whisper turbo installed."""
        try:
            if ConfigManager.get_config_value('model_options', 'use_api'):
                return True
            return local_models.is_installed(local_models.translation_model_id())
        except Exception:
            return True

    def _lang_needs_model(self):
        return (not self._en_available())

    def _update_lang_btn(self):
        """Reflect the current output mode on the RU/EN pill.

        - EN active and available: amber accent (translation mode).
        - RU active: subtle/neutral.
        - Local mode without Whisper large-v3-turbo: the pill is highlighted amber
          (RU) or red (EN) as a reminder that EN needs that model downloaded;
          clicking EN then offers the download instead of switching.
        """
        en = (self._lang == 'en')
        needs = self._lang_needs_model()
        self.lang_btn.setText('EN' if en else 'RU')
        if en and not needs:
            col, bg, bd = '#e0930a', 'rgba(224,147,10,0.16)', 'rgba(224,147,10,0.55)'
        elif en and needs:
            col, bg, bd = '#e0483d', 'rgba(224,72,61,0.18)', 'rgba(224,72,61,0.70)'
        elif needs:
            col, bg, bd = '#e0930a', 'rgba(224,147,10,0.10)', 'rgba(224,147,10,0.60)'
        else:
            col = '#aab0bb' if self.dark else '#8b909c'
            bg = 'transparent'
            bd = 'rgba(255,255,255,0.18)' if self.dark else 'rgba(64,72,92,0.22)'
        self.lang_btn.setStyleSheet(
            "QPushButton#langBtn{border:1px solid %s;border-radius:8px;background:%s;"
            "font-family:'Segoe UI';font-size:9px;font-weight:700;color:%s;}"
            "QPushButton#langBtn:hover{border-color:%s;}" % (bd, bg, col, col))
        try:
            if needs:
                self.lang_btn.setToolTip(
                    'RU — как говоришь; EN — перевод на английский. Для EN нужна локальная модель '
                    'Whisper large-v3-turbo (~886 МБ) — нажмите на EN, чтобы скачать её. '
                    'Обе модели могут быть скачаны одновременно: RU использует выбранную, EN — Whisper.')
            else:
                self.lang_btn.setToolTip(
                    'Язык результата: RU — как говоришь; EN — перевод на английский '
                    '(облачный API или локальная Whisper large-v3-turbo). Клик — переключить.')
        except Exception:
            pass

    def refresh_lang_button(self):
        """Re-read backend/model availability (called after Settings save/download)."""
        try:
            self._update_lang_btn()
        except Exception:
            pass

    def set_output_lang(self, lang):
        """Programmatically reflect the output mode (e.g. after EN model download)."""
        self._lang = 'en' if lang == 'en' else 'ru'
        self._update_lang_btn()

    def _toggle_lang(self):
        """Flip RU<->EN and tell main. In local mode EN is refused (and explained)
        until the translation model Whisper large-v3-turbo is downloaded."""
        if self._lang == 'ru':
            if not self._en_available():
                self._update_lang_btn()
                self.langModelNeeded.emit()
                return
            self._lang = 'en'
        else:
            self._lang = 'ru'
        self._update_lang_btn()
        self.langToggleSignal.emit(self._lang)

    # ---------------- Pro / Classic interface ----------------
    def _apply_height(self):
        """Bar height per mode: classic = grip+row (60); Pro adds the поточность strip
        below the main row. The strip lives at the very bottom, inside the rounded body."""
        h = GRIP_H + ROW_H + (STRIP_H if self.pro else 0)
        self.setFixedSize(BAR_W, h)
        self.strip.setGeometry(10, GRIP_H + ROW_H - 1, BAR_W - 20, STRIP_H - 4)
        self.strip.setVisible(self.pro)

    def setThreads(self, items):
        """Поточность display: items = [(take_seq, 'rec'|'txn'), ...] in take order.
        Pro → the bottom strip of pills; classic → a tiny '✍ N' badge on the grip
        (N = сколько кусков ещё распознаётся в фоне)."""
        self._threads = list(items or [])
        self.strip.setItems(self._threads)
        n_txn = sum(1 for _s, st in self._threads if st == 'txn')
        show_badge = (not self.pro) and n_txn > 0
        if show_badge:
            self.badge.setText(f'○ {n_txn}')   # ○ = столько кусков ещё распознаётся ('✍' is tofu in Segoe UI)
        self.badge.setVisible(show_badge)

    def _layout_grip(self):
        """Position + show/hide the grip-strip buttons for the current mode. Pro shows the full
        set (● | sound | RU/EN | theme … folder resend ×). Classic shows only the ● Pro dot and
        the × — colour switching (theme) now lives in Pro too. Mini meter is gated in
        _render_state."""
        cy = (GRIP_H - 18) // 2
        # x=16 centres the 14px dot on x=23 — the same centre as the mic icon below it
        # (icon_label at x=10, 26 wide).
        self.pro_btn.setGeometry(16, (GRIP_H - 14) // 2, 14, 14)   # small round dot, no label
        if self.pro:
            self.sound_btn.setGeometry(34, cy, 18, 18)
            self.lang_btn.setGeometry(56, 2, 30, 16)
            self.theme_btn.setGeometry(90, cy, 18, 18)             # theme just right of the RU/EN pill
        for w in (self.sound_btn, self.lang_btn, self.theme_btn, self.open_btn, self.resend_btn):
            w.setVisible(self.pro)

    def _update_pro_btn(self):
        """The Pro toggle is a small round dot, NO text: solid green when Pro is ON, a hollow
        grey ring when Classic (stays visible/clickable so you can switch back to Pro)."""
        if self.pro:
            self.pro_btn.setStyleSheet(
                "QPushButton#proBtn{background:#2f9e6a;border:none;border-radius:7px;}"
                "QPushButton#proBtn:hover{background:#38b57c;}")
        else:
            ring = '#aab0bb' if self.dark else '#8b909c'
            self.pro_btn.setStyleSheet(
                "QPushButton#proBtn{background:transparent;border:1.6px solid %s;border-radius:7px;}"
                "QPushButton#proBtn:hover{border-color:#2f9e6a;}" % ring)

    def _toggle_pro(self):
        """Flip Pro/Classic, persist it, and relayout the bar in place (no restart)."""
        self.pro = not self.pro
        ConfigManager.set_config_value(bool(self.pro), 'misc', 'pro_interface')
        try:
            ConfigManager.save_config()
        except Exception:
            pass
        self._apply_height()          # Pro is taller (поточность strip)
        self.setThreads(self._threads)  # re-route pills vs badge for the new mode
        self._layout_grip()
        self._update_pro_btn()
        self._render_state()
        self.update()

    @Slot(float)
    def setLevel(self, v):
        """Feed the mini meter a live input peak (0..1) from the recording thread; ignored when
        the meter isn't shown (Classic mode / non-recording states)."""
        if self.meter.isVisible():
            self.meter.setLevel(v)

    def refresh_resend(self):
        """Light the 'resend last' button purple when a saved recording exists, faint grey
        when there's nothing to resend. Cheap file check; safe to call often."""
        try:
            has = bool(list_journals())
        except Exception:
            has = False
        if has:
            col, hov = '#7b6cff', '#6a82f5'
        else:
            col = 'rgba(255,255,255,0.30)' if self.dark else 'rgba(64,72,92,0.34)'
            hov = col
        self.resend_btn.setStyleSheet(
            "QPushButton#resendBtn{border:none;background:transparent;text-align:right;"
            "font-family:'Segoe UI';font-size:9px;font-weight:600;"
            f"color:{col};}}QPushButton#resendBtn:hover{{color:{hov};}}")

    # ---------------- state rendering ----------------
    def _render_state(self):
        st = self.state
        neutral_icon = '#ECEDEF' if self.dark else '#404040'

        # no_mic: the take is aborted → no buttons, label spans the bar. warn (a proxy/API
        # error): KEEP Cancel so it can DISMISS the bar - hide only Pause - and widen the
        # message label up to the Cancel button.
        no_btns = (st == 'no_mic')
        warn = (st == 'warn')
        self.pause_btn.setVisible(not (no_btns or warn))
        self.cancel_btn.setVisible(not no_btns)
        # Mini level meter while the mic is live for this take. Always in Pro; in Classic only
        # when misc.classic_show_meter is on (the "is my voice heard" bars are the one
        # thing worth keeping on the minimal bar; everything else can stay hidden).
        classic_meter = bool(ConfigManager.get_config_value('misc', 'classic_show_meter'))
        show_meter = (self.pro or classic_meter) and st in ('recording', 'no_speech', 'paused')
        self.meter.setVisible(show_meter)
        if not show_meter:
            self.meter.reset()
        if no_btns:
            lbl_w = BAR_W - 84
        elif warn:
            lbl_w = (BAR_W - 10 - 110 - 8) - 42   # icon row up to just left of Cancel
        elif show_meter:
            lbl_w = (self.meter.x() - 6) - 42     # leave room for the meter before Pause
        else:
            lbl_w = 110
        self.label.setGeometry(42, GRIP_H, lbl_w, ROW_H)

        if st == 'recording':
            self.label.setText('Recording…')
            self.icon_label.setPixmap(svg_icon('mic', '#e0483d', 21))
            if self._pulse.state() != QPropertyAnimation.Running:
                self._pulse.start()
        elif st == 'no_speech':
            # Recording, but no speech captured for ~0.5s → likely a mic problem.
            self.label.setText('Нет звука?')
            self.icon_label.setPixmap(svg_icon('speaker_off', '#e0930a', 22))
            if self._pulse.state() != QPropertyAnimation.Running:
                self._pulse.start()
        elif st == 'no_mic':
            # The microphone could not be opened at all → recording was aborted.
            self.label.setText('Нет микрофона')
            self.icon_label.setPixmap(svg_icon('speaker_off', '#e0483d', 22))
            self._stop_pulse()
        elif st == 'transcribing':
            self.label.setText('Transcribing…')
            self.icon_label.setPixmap(svg_icon('pencil', '#4a8cff', 21))
            self._stop_pulse()
        elif st == 'warn':
            # A transcription error (proxy/API/local model did not answer) - show WHY
            # right in the bar with a warning triangle instead of silently closing.
            wmsg = getattr(self, '_warn_msg', 'Ошибка распознавания')
            self.label.setText(wmsg)
            self.label.setToolTip(wmsg)
            self.icon_label.setPixmap(svg_icon('warning', '#e0930a', 22))
            self._stop_pulse()
        elif st == 'paused':
            self.label.setText('Paused')
            self.icon_label.setPixmap(svg_icon('mic', neutral_icon, 21))
            self._stop_pulse()
        else:
            self.label.setText('…')
            self.icon_label.setPixmap(svg_icon('mic', neutral_icon, 21))
            self._stop_pulse()

        # Pause / Continue button
        pause_disabled = (st == 'transcribing')
        self.pause_btn.setEnabled(not pause_disabled)
        self.cancel_btn.setIcon(QIcon(svg_icon('trash', '#e0483d', 15)))
        self.cancel_btn.setIconSize(self.cancel_btn.iconSize())

        if st == 'paused':
            # Continue: fully green (label + border + icon)
            self.pause_btn.setText('Continue')
            self.pause_btn.setIcon(QIcon(svg_icon('play', '#2f9e6a', 15)))
            self.pause_btn.setStyleSheet(
                "QPushButton{color:#2f9e6a;border:1px solid rgba(47,158,106,0.6);border-radius:14px;"
                "background:rgba(47,158,106,0.08);font-family:'Segoe UI';font-size:12px;font-weight:600;}"
                "QPushButton:hover{background:rgba(47,158,106,0.18);border-color:rgba(47,158,106,0.85);}"
            )
        else:
            self.pause_btn.setText('Pause')
            amber = '#e0930a' if not pause_disabled else ('rgba(255,255,255,0.30)' if self.dark else '#b8b8b8')
            self.pause_btn.setIcon(QIcon(svg_icon('pause', amber, 15)))
            extra = "" if pause_disabled else \
                "QPushButton:hover{background:rgba(224,147,10,0.09);border-color:rgba(224,147,10,0.35);}"
            self.pause_btn.setStyleSheet(self._pause_base_qss + extra)

    def _stop_pulse(self):
        if self._pulse.state() == QPropertyAnimation.Running:
            self._pulse.stop()
        self._opacity.setOpacity(1.0)

    # ---------------- public slot ----------------
    @Slot(str)
    def updateStatus(self, status):
        if status.startswith('warn:'):
            # A transcription failure -> show the reason (proxy / API) in the bar with a
            # warning triangle, then auto-hide. (Previously 'error' silently closed the bar.)
            self._warn_msg = status[5:] or 'Ошибка распознавания'
            self.state = 'warn'
            self._render_state()
            if not self.isVisible():
                self.show()
            QTimer.singleShot(6000, lambda: self._auto_close_if('warn'))
            return
        if status in ('recording', 'transcribing', 'paused', 'no_speech'):
            self.state = status
            self._render_state()
            if not self.isVisible():
                self.show()
        elif status == 'no_mic':
            # Show the warning even though the take was aborted, then auto-hide it.
            self.state = status
            self._render_state()
            if not self.isVisible():
                self.show()
            QTimer.singleShot(2600, lambda: self._auto_close_if('no_mic'))
        elif status in ('idle', 'error', 'cancel'):
            self._stop_pulse()
            self.close()

    def _auto_close_if(self, state):
        """Close the bar only if it is STILL in `state` - so a warning/no-mic auto-hide timer
        can't close the bar after the user already started the next take."""
        if self.state == state:
            self.close()

    def force_close(self):
        """Hard reset + hide the bar (used by Cancel): stop the pulse and forget any
        paused/transcribing state so nothing lingers into the next take."""
        self._hide_hover_tip()
        self._stop_pulse()
        self.state = 'recording'
        self.setThreads([])
        self.close()

    # ---------------- theme ----------------
    def _toggle_theme(self):
        self.dark = not self.dark
        ConfigManager.set_config_value('dark' if self.dark else 'light', 'misc', 'theme')
        try:
            ConfigManager.save_config()
        except Exception:
            pass
        self._layout_grip()      # re-assert grip positions so a restyle can't drift the layout
        self._restyle()
        self._render_state()
        self.update()

    # ---------------- sound on/off ----------------
    def _toggle_sound(self):
        cur = bool(ConfigManager.get_config_value('sounds', 'enabled'))
        ConfigManager.set_config_value(not cur, 'sounds', 'enabled')
        try:
            ConfigManager.save_config()
        except Exception:
            pass
        self._restyle()  # refresh the speaker icon

    # ---------------- show / drag ----------------
    def show(self):
        # Restore where the user last dragged the bar (don't jump back to centre every take).
        # Fall back to the default bottom-centre if there's no saved spot or it's now off the
        # current screen (resolution change / unplugged monitor).
        if not self._restore_user_pos():
            screen = QApplication.primaryScreen().availableGeometry()
            self.move(screen.x() + (screen.width() - BAR_W) // 2,
                      screen.y() + screen.height() - self.height() - 120)
            self._user_pos = None
        self.refresh_resend()   # reflect whether there's a saved recording to resend
        super().show()

    def _restore_user_pos(self):
        """Move to the user's last-dragged position if it's still substantially on a screen.
        Returns True if applied, False if there's no valid saved position."""
        pos = self._user_pos
        if pos is None:
            return False
        r = QRect(pos, QSize(BAR_W, self.height()))
        scr = QApplication.screenAt(r.center())
        if scr is None:
            return False
        vis = scr.availableGeometry().intersected(r)
        if vis.width() < BAR_W * 0.6 or vis.height() < BAR_H * 0.6:
            return False   # mostly off-screen → reset to default
        self.move(pos)
        return True

    def closeEvent(self, event):
        # NOTE: do NOT emit closeSignal here. The window closes programmatically on
        # every 'idle'/'error' (i.e. after each transcription); emitting closeSignal
        # would fire cancel_session (cancel cue + stop) on normal completion. The ×
        # button cancels explicitly via its own clicked→closeSignal connection.
        self._hide_hover_tip()
        super().closeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.position().toPoint().y() <= GRIP_H:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None:
            self._user_pos = self.frameGeometry().topLeft()   # remember where the bar was left
        self._drag_offset = None
