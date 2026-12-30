# -*- coding: utf-8 -*-
"""Settings window for Skyslamp Whisper.

A frameless card with a title bar (logo, name, RU/EN switch) and six tabs:
Model (local GGUF models + backend switch), API (optional cloud backend),
Recording, Post-processing, Sounds and Misc.  Local model download/selection is
applied immediately; the Save button commits the remaining fields.

The optional cloud API key lives in API_KEY.txt next to the program (git-ignored)
and is never bundled into the repository.
"""
import os
import time
import sys
import threading

from PySide6.QtCore import (Qt, QSize, QRectF, QTimer, Signal, QThread,
                          Property, QPropertyAnimation)
from PySide6.QtGui import (QPainter, QColor, QBrush, QPen, QPainterPath, QPixmap,
                         QLinearGradient, QCursor)
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QProgressBar,
                             QToolButton, QComboBox, QLineEdit, QHBoxLayout,
                             QVBoxLayout, QStackedWidget, QScrollArea,
                             QAbstractButton, QSlider, QDialog, QToolTip, QMessageBox)

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from ui.key_recorder_dialog import KeyRecorderDialog
from utils import (ConfigManager, list_input_devices, read_api_key_file,
                   write_api_key_file, MicMonitor, APP_NAME, APP_VERSION, play_sound,
                   clipboard_history_enabled, open_clipboard_settings)
import local_models


# ---------------------------------------------------------------------------
# Palette (from the design tokens)
# ---------------------------------------------------------------------------
INK = '#404040'
INK_SOFT = '#6b7079'
INK_FAINT = '#9aa0ab'
ACCENT = '#6a82f5'
ACC_A = '#5a93ff'
ACC_B = '#7b6cff'
GREEN = '#2f9e6a'
DANGER = '#e0483d'

# Geometry
M = 20                       # transparent margin around the card (for the shadow)
CARD_W = 920
TITLE_H = 56
TABS_H = 44
PANEL_H = 432
FOOTER_H = 68
CARD_H = TITLE_H + TABS_H + PANEL_H + FOOTER_H
WIN_W = CARD_W + 2 * M
WIN_H = CARD_H + 2 * M


# ---------------------------------------------------------------------------
# iOS-style toggle switch
# ---------------------------------------------------------------------------
class ToggleSwitch(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.PointingHandCursor)
        self._p = 0.0
        self._anim = QPropertyAnimation(self, b'knobPos', self)
        self._anim.setDuration(150)
        self.toggled.connect(self._on_toggled)

    def _on_toggled(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._p)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def getP(self):
        return self._p

    def setP(self, v):
        self._p = v
        self.update()

    knobPos = Property(float, getP, setP)

    def setChecked(self, on):
        super().setChecked(on)
        self._p = 1.0 if on else 0.0
        self.update()

    def sizeHint(self):
        return QSize(44, 24)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        w, h = self.width(), self.height()
        track = QRectF(0, 0, w, h)
        if self.isChecked():
            g = QLinearGradient(0, 0, w, 0)
            g.setColorAt(0, QColor(ACC_A))
            g.setColorAt(1, QColor(ACC_B))
            p.setBrush(QBrush(g))
        else:
            p.setBrush(QColor(64, 72, 92, 60))
        p.drawRoundedRect(track, h / 2, h / 2)
        d = h - 4
        x = 2 + self._p * (w - d - 4)
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QRectF(x, 2, d, d))


# ---------------------------------------------------------------------------
# Live microphone level meter (Settings → Sounds)
# ---------------------------------------------------------------------------
class LevelMeter(QWidget):
    """A live input-level bar for the mic test. Polls a MicMonitor and paints a
    green→amber→red fill that rises with the mic input (fast attack, slow decay), so the
    user can SEE the selected microphone is actually delivering sound."""

    def __init__(self, monitor, parent=None):
        super().__init__(parent)
        self._monitor = monitor
        self._level = 0.0                 # smoothed display level, 0..1
        self.setFixedHeight(16)
        self.setMinimumWidth(180)
        self._timer = QTimer(self)
        self._timer.setInterval(40)       # ~25 fps
        self._timer.timeout.connect(self._tick)

    def start(self):
        if not self._timer.isActive():
            self._timer.start()

    def stop(self):
        self._timer.stop()
        self._level = 0.0
        self.update()

    def _tick(self):
        import math
        try:
            peak = float(self._monitor.level())
        except Exception:
            peak = 0.0
        # peak(0..1) → dBFS → 0..1 over a -60..0 dB window (perceptual + responsive to speech)
        db = 20 * math.log10(peak) if peak > 1e-6 else -120.0
        target = max(0.0, min(1.0, (db + 60.0) / 60.0))
        k = 0.6 if target > self._level else 0.2      # fast attack, slow decay
        self._level += (target - self._level) * k
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(64, 72, 92, 40))
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)
        fw = max(0.0, min(1.0, self._level)) * w
        if fw > 1:
            grad = QLinearGradient(0, 0, w, 0)
            grad.setColorAt(0.0, QColor('#2f9e6a'))
            grad.setColorAt(0.6, QColor('#8bd450'))
            grad.setColorAt(0.82, QColor('#e0b000'))
            grad.setColorAt(1.0, QColor('#e0483d'))
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, fw, h), r, r)
            p.setClipPath(clip)
            p.fillRect(QRectF(0, 0, w, h), QBrush(grad))
            p.setClipping(False)
        p.end()


def _fmt_duration(seconds, t):
    """'через …' text for the quota panel: under a minute / N min / H h M min."""
    seconds = max(0.0, float(seconds or 0))
    if seconds < 60:
        return t('usage_lt_min')
    m = int(seconds // 60)
    if m < 60:
        return f"{m} {t('usage_m')}"
    return f"{m // 60} {t('usage_h')} {m % 60} {t('usage_m')}"


class UsagePanel(QWidget):
    """Settings → API: the Groq quota at a glance (see src/usage.py for where the numbers
    come from). Three bars: audio this hour, audio today (both counted locally per upload),
    requests today (exact, from the server's rate-limit headers) — each with how much is used
    and when the window frees up — plus the server's last 'rate limit' message, if any.
    Refreshed by SettingsWindow while it is visible."""

    def __init__(self, t, parent=None):
        super().__init__(parent)
        self._t = t
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 0, 2)
        v.setSpacing(3)
        self._rows = {}
        for key in ('audio_hour', 'audio_day', 'requests'):
            cap = QLabel('')
            cap.setObjectName('usagecap')
            cap.setWordWrap(True)
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            v.addWidget(cap)
            v.addWidget(bar)
            self._rows[key] = (cap, bar)
        self._note = QLabel('')
        self._note.setObjectName('usagenote')
        self._note.setWordWrap(True)
        self._note.setStyleSheet('color: #7a8290; font-size: 11px;')
        v.addWidget(self._note)

    def _set(self, key, frac, text):
        cap, bar = self._rows[key]
        cap.setText(f"{self._t('usage_' + key)}: {text}")
        frac = max(0.0, min(1.0, frac))
        bar.setValue(int(frac * 1000))
        colour = '#4caf50' if frac < 0.7 else ('#f0a030' if frac < 0.9 else '#d9534f')
        bar.setStyleSheet('QProgressBar{border:1px solid #c8ccd4;border-radius:4px;background:#eef0f4;}'
                          f'QProgressBar::chunk{{background:{colour};border-radius:3px;}}')

    def refresh(self):
        t = self._t
        try:
            import usage
            lim_h = int(ConfigManager.get_config_value('model_options', 'api', 'quota_audio_seconds_hour')
                        or usage.DEFAULT_AUDIO_HOUR)
            lim_d = int(ConfigManager.get_config_value('model_options', 'api', 'quota_audio_seconds_day')
                        or usage.DEFAULT_AUDIO_DAY)
            snap = usage.snapshot(lim_h, lim_d)
        except Exception as e:
            self._note.setText(f'usage: {e}')
            return

        def mins(sec):
            return f'{sec / 60:.1f}' if sec < 600 else f'{sec / 60:.0f}'

        for key in ('audio_hour', 'audio_day'):
            d = snap[key]
            used, lim = d['used'], d['limit']
            text = f"{mins(used)} / {mins(lim)} {t('usage_min')}"
            if used > 0 and d['frees_in'] > 0:
                text += f"  ·  {t('usage_frees')} {_fmt_duration(d['frees_in'], t)}"
            self._set(key, (used / lim) if lim else 0.0, text)
        req = snap.get('requests')
        if req and req.get('limit'):
            used = max(0, int(req['limit']) - int(req['remaining']))
            text = f"{used} / {req['limit']}"
            if req.get('reset_in'):
                text += f"  ·  {t('usage_restores')} {_fmt_duration(req['reset_in'], t)}"
            self._set('requests', used / float(req['limit']), text)
        else:
            self._set('requests', 0.0, t('usage_no_data'))
        note = t('usage_note')
        last = snap.get('last_429')
        if last and time.time() - float(last.get('at', 0)) < 6 * 3600:
            when = time.strftime('%H:%M', time.localtime(float(last['at'])))
            note = f"{t('usage_429')} {when}: {(last.get('message') or '')[:160]}\n{note}"
        self._note.setText(note)


# ---------------------------------------------------------------------------
# Local models (Model tab): download / select / delete GGUF models
# ---------------------------------------------------------------------------
class ModelDownloadThread(QThread):
    """Download + verify one model on a worker thread (never blocks the GUI)."""
    progress = Signal(str, int, int, int)     # model_id, percent, done_bytes, total_bytes
    succeeded = Signal(str, str)              # model_id, path
    failed = Signal(str, str)                 # model_id, message
    cancelled = Signal(str)                   # model_id

    def __init__(self, model_id, parent=None):
        super().__init__(parent)
        self.model_id = model_id
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            path = local_models.download_model(
                self.model_id,
                progress=lambda p, d, t: self.progress.emit(self.model_id, p, d, t),
                cancel=self._cancel)
            self.succeeded.emit(self.model_id, path)
        except local_models.LocalModelDownloadCancelled:
            self.cancelled.emit(self.model_id)
        except Exception as e:
            self.failed.emit(self.model_id, str(e))


def _fmt_gb(mb, lang='ru'):
    """512 -> '0.5' (ru '0,5'), 1024 -> '1', 1536 -> '1.5'."""
    s = f'{float(mb) / 1024.0:.1f}'.rstrip('0').rstrip('.')
    return s.replace('.', ',') if lang == 'ru' else s


class LocalModelsPanel(QWidget):
    """A list of local speech models with Download / Use / Delete actions.

    Every action persists immediately (the Save button is for the other settings):
    a downloaded model becomes the selected local model and the backend switches
    to local, so a user who just clicks "Download" can dictate right away.
    """
    modelActivated = Signal(str)

    def __init__(self, t, lang='ru', parent=None):
        super().__init__(parent)
        self._t = t
        self.lang = lang
        self._cards = {}
        self._thread = None
        self._active_id = None
        self._error = {}
        self._build()

    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        for m in local_models.list_models():
            v.addWidget(self._build_card(m))
        v.addStretch(1)
        self.retranslate(self.lang, self._t)

    def _build_card(self, m):
        card = QWidget()
        card.setObjectName('modelcard')
        card.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(card)
        h.setContentsMargins(14, 10, 12, 10)
        h.setSpacing(12)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        name = QLabel()
        name.setTextFormat(Qt.RichText)
        req = QLabel()
        req.setWordWrap(True)
        req.setStyleSheet('color:#3b4f8f; font-size:11px; font-weight:600; background:transparent;')
        desc = QLabel()
        desc.setWordWrap(True)
        desc.setStyleSheet('color:#6b7079; font-size:11.5px; background:transparent;')
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setStyleSheet(
            'QProgressBar{border:none;border-radius:3px;background:rgba(64,72,92,0.14);}'
            f'QProgressBar::chunk{{border-radius:3px;background:{ACCENT};}}')
        bar.setVisible(False)
        status = QLabel()
        status.setStyleSheet('color:#6b7079; font-size:11px; background:transparent;')
        status.setVisible(False)
        left.addWidget(name)
        left.addWidget(req)
        left.addWidget(desc)
        left.addWidget(bar)
        left.addWidget(status)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(5)
        right.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        btn = QPushButton()
        btn.setObjectName('modelbtn')
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedWidth(148)
        btn.clicked.connect(lambda _c=False, mid=m.id: self._on_action(mid))
        dele = QPushButton()
        dele.setObjectName('modeldelete')
        dele.setCursor(Qt.PointingHandCursor)
        dele.clicked.connect(lambda _c=False, mid=m.id: self._on_delete(mid))
        right.addWidget(btn, 0, Qt.AlignRight)
        right.addWidget(dele, 0, Qt.AlignRight)

        h.addLayout(left, 1)
        h.addLayout(right, 0)
        self._cards[m.id] = {'frame': card, 'name': name, 'req': req, 'desc': desc,
                             'bar': bar, 'status': status, 'btn': btn, 'del': dele}
        return card

    # ---- text / state rendering ----
    def retranslate(self, lang, t):
        self.lang = lang if lang in ('ru', 'en') else 'ru'
        self._t = t
        for m in local_models.list_models():
            c = self._cards[m.id]
            badge = m.lang_badge_ru if self.lang == 'ru' else m.lang_badge_en
            meta = f'{badge} · {m.size_mb} {t("mb")} · {m.license}'
            rec = (f" <span style='color:#2f9e6a;font-weight:700;'>★ {t('model_recommended')}</span>"
                   if m.recommended else '')
            c['name'].setText(
                f"<span style='font-size:13px;font-weight:700;color:#2c2f36;'>{m.name}</span>"
                f" <span style='font-size:11px;color:#9aa0ab;font-weight:600;'>{meta}</span>{rec}")
            # System requirements + relative speed right under the model name.
            vram = _fmt_gb(m.vram_mb, self.lang)
            ram = _fmt_gb(m.ram_mb, self.lang)
            if self.lang == 'ru':
                req = (f'Память: GPU ~{vram} ГБ VRAM · CPU ~{ram} ГБ ОЗУ   ·   '
                       f'Скорость: GPU {m.speed_gpu_ru} · CPU {m.speed_cpu_ru}')
            else:
                req = (f'Memory: GPU ~{vram} GB VRAM · CPU ~{ram} GB RAM   ·   '
                       f'Speed: GPU {m.speed_gpu_en} · CPU {m.speed_cpu_en}')
            c['req'].setText(req)
            c['req'].setToolTip(t('model_req_tip'))
            c['desc'].setText(m.description_ru if self.lang == 'ru' else m.description_en)
            c['del'].setText(t('model_delete'))
            c['del'].setToolTip(t('model_delete_tip').format(path=local_models.model_path(m.id)))
            c['bar'].setToolTip('')
        self._update_all()

    def _update_all(self):
        selected = local_models.selected_model_id()
        for m in local_models.list_models():
            self._update_card(m, selected)

    def _update_card(self, m, selected=None):
        t = self._t
        c = self._cards[m.id]
        selected = local_models.selected_model_id() if selected is None else selected
        installed = local_models.is_installed(m.id)
        downloading = (self._active_id == m.id and self._thread is not None)
        busy_other = (self._active_id is not None and self._active_id != m.id)

        c['del'].setVisible(installed and not downloading)
        c['del'].setEnabled(not downloading)
        if downloading:
            c['btn'].setText(t('model_cancel'))
            c['btn'].setEnabled(True)
            c['bar'].setVisible(True)
            c['status'].setStyleSheet('color:#6b7079; font-size:11px; background:transparent;')
            c['status'].setVisible(True)
        elif installed:
            if selected:
                c['btn'].setText('✓ ' + t('model_selected'))
                c['btn'].setEnabled(False)
            else:
                c['btn'].setText(t('model_use'))
                c['btn'].setEnabled(not busy_other)
            c['bar'].setVisible(False)
            c['status'].setVisible(False)
            c['desc'].setVisible(True)
        else:
            c['btn'].setText(f"{t('model_download')} · {m.size_mb} {t('mb')}")
            c['btn'].setEnabled(not busy_other)
            c['bar'].setVisible(False)
            err = self._error.get(m.id)
            if err:
                c['status'].setStyleSheet('color:#d9534f; font-size:11px; background:transparent;')
                c['status'].setText(err)
                c['status'].setVisible(True)
            else:
                c['status'].setVisible(False)

    # ---- actions ----
    def _on_action(self, mid):
        if self._active_id == mid and self._thread is not None:
            self._thread.cancel()
            c = self._cards[mid]
            c['btn'].setEnabled(False)
            c['status'].setText(self._t('model_cancelling'))
            return
        if local_models.is_installed(mid):
            self._select(mid)
        else:
            self.start_download(mid)

    def _select(self, mid, notify=True):
        ConfigManager.set_config_value(mid, 'model_options', 'local', 'model')
        # Choosing a local model makes the local backend active (no key needed).
        ConfigManager.set_config_value(False, 'model_options', 'use_api')
        try:
            ConfigManager.save_config()
        except Exception:
            pass
        self._error.pop(mid, None)
        self._update_all()
        if notify:
            self.modelActivated.emit(mid)

    def start_download(self, mid):
        if self._active_id is not None:
            return
        if local_models.is_installed(mid):
            self._select(mid)
            return
        try:
            local_models.get_model(mid)
        except Exception:
            return
        self._error.pop(mid, None)
        th = ModelDownloadThread(mid, self)
        th.progress.connect(self._on_progress)
        th.succeeded.connect(self._on_succeeded)
        th.failed.connect(self._on_failed)
        th.cancelled.connect(self._on_cancelled)
        self._thread = th
        self._active_id = mid
        self._update_card(local_models.get_model(mid))
        self._update_all()
        th.start()

    def _on_progress(self, mid, percent, done, total):
        if mid != self._active_id:
            return
        c = self._cards[mid]
        c['bar'].setValue(max(0, min(1000, int(percent * 10))))
        done_mb = done / 1_000_000.0
        total_mb = max(1.0, total / 1_000_000.0)
        c['status'].setText(
            f"{self._t('model_downloading')} {percent}% · {done_mb:.0f} / {total_mb:.0f} {self._t('mb')}")

    def _on_succeeded(self, mid, path):
        if mid != self._active_id:
            return
        self._thread = None
        self._active_id = None
        selected = local_models.selected_model_id()
        if not local_models.is_installed(selected):
            # First model on disk: select it and make the local backend active.
            self._select(mid)
        else:
            # Keep the current RU model (e.g. GigaAM v4) when adding another one
            # (e.g. Whisper large-v3-turbo just for EN translation); both stay installed.
            self._error.pop(mid, None)
            self._update_all()
            self.modelActivated.emit(mid)

    def _on_failed(self, mid, msg):
        if mid != self._active_id:
            return
        self._thread = None
        self._active_id = None
        self._error[mid] = f"{self._t('model_error')}: {msg}"
        self._update_all()

    def _on_cancelled(self, mid):
        if mid != self._active_id:
            return
        self._thread = None
        self._active_id = None
        self._error[mid] = self._t('model_cancelled')
        self._update_all()

    def _on_delete(self, mid):
        if self._active_id is not None:
            return
        m = local_models.get_model(mid)
        lang = self.lang
        text = (f'Удалить модель {m.name} (≈ {m.size_mb} МБ)?\n'
                f'Файл {local_models.model_path(mid)} будет удалён. Его можно скачать заново.'
                if lang == 'ru' else
                f'Delete {m.name} (≈ {m.size_mb} MB)?\n'
                f'{local_models.model_path(mid)} will be removed. You can download it again later.')
        ans = QMessageBox.question(self, APP_NAME, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        try:
            local_models.delete_model(mid)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self._error.pop(mid, None)
        was_selected = (local_models.selected_model_id() == mid)
        if was_selected:
            remaining = local_models.installed_models()
            new_id = remaining[0] if remaining else local_models.DEFAULT_MODEL_ID
            ConfigManager.set_config_value(new_id, 'model_options', 'local', 'model')
            try:
                ConfigManager.save_config()
            except Exception:
                pass
        self._update_all()
        if was_selected:
            self.modelActivated.emit(local_models.selected_model_id())


# ---------------------------------------------------------------------------
# Settings window
# ---------------------------------------------------------------------------
class SettingsWindow(QWidget):
    settings_closed = Signal()
    settings_saved = Signal(bool)        # bool: whether a full restart is needed
    key_recording_started = Signal()
    key_recording_finished = Signal()

    # Changing one of these needs a long-lived component re-initialised → restart.
    # (Backend switching local <-> API is live: transcription reads the config on
    # every take and local_models loads/unloads lazily.)
    RESTART_REQUIRED_KEYS = (
        ('post_processing', 'input_method'),
        ('recording_options', 'input_backend'),
        ('misc', 'hide_status_window'),
    )

    SOUNDS_TAB = 4        # index of the "Sounds" tab (see _build_tabs order) — holds the mic meter

    def __init__(self):
        super().__init__()
        self.lang = ConfigManager.get_config_value('misc', 'ui_language') or 'ru'
        self._all_fields = []
        self._tab_buttons = []
        self._volume_widget = None
        self._save_flashing = False
        self._loading = False
        self._drag = None
        self._mic_monitor = None     # live mic-test stream (Sounds tab)
        self._mic_meter = None       # the LevelMeter widget
        self._mic_combo = None       # the microphone selector combo
        self._models_panel = None    # LocalModelsPanel (Model tab)
        self._backend_combo = None   # local/API switch (Model tab)
        self._local_hint = None
        self._hw_label = None
        self._site_label = None
        self.I18N = build_i18n()

        # A normal top-level window (NOT Qt.Tool) so it gets a taskbar entry and the
        # user can always find/raise it; frameless because we paint our own chrome.
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)
        self.setStyleSheet(_WINDOW_QSS)

        self._build()
        self.setLang(self.lang, persist=False)

    # ---- i18n helper ----
    def t(self, key):
        return self.I18N.get(self.lang, {}).get(key) or self.I18N['en'].get(key, key)

    # ---------------- build UI ----------------
    def _build(self):
        self._build_titlebar()
        self._build_tabs()
        self._build_panel()
        self._build_footer()

    def _build_titlebar(self):
        bar = QWidget(self)
        bar.setGeometry(M, M, CARD_W, TITLE_H)
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 0, 12, 0)
        h.setSpacing(11)

        logo = QLabel()
        pm = QPixmap(os.path.join('assets', 'app-icon.png'))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setFixedSize(38, 38)
        h.addWidget(logo, 0, Qt.AlignVCenter)

        titlecol = QVBoxLayout()
        titlecol.setContentsMargins(0, 0, 0, 0)
        titlecol.setSpacing(1)
        app = QLabel(f'{APP_NAME} <span style="color:#9aa0ab; font-size:11px; '
                     f'font-weight:600;">{APP_VERSION}</span>')
        app.setStyleSheet('color:#2c2f36; font-size:15px; font-weight:700;')
        site = QLabel('open source · local dictation')
        site.setStyleSheet(f'color:{INK_FAINT}; font-size:11px; font-weight:600;')
        self._site_label = site
        titlecol.addWidget(app)
        titlecol.addWidget(site)
        h.addLayout(titlecol)

        h.addStretch(1)

        # RU / EN segmented switch
        self.lang_box = QWidget()
        self.lang_box.setObjectName('langbox')
        lh = QHBoxLayout(self.lang_box)
        lh.setContentsMargins(3, 3, 3, 3)
        lh.setSpacing(2)
        self.lang_ru = QPushButton('RU')
        self.lang_en = QPushButton('EN')
        for b, code in ((self.lang_ru, 'ru'), (self.lang_en, 'en')):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _c, x=code: self.setLang(x))
            lh.addWidget(b)
        h.addWidget(self.lang_box, 0, Qt.AlignVCenter)

        close = QPushButton('✕')
        close.setObjectName('winclose')
        close.setFixedSize(30, 30)
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.close)
        h.addWidget(close, 0, Qt.AlignVCenter)

    def _build_tabs(self):
        bar = QWidget(self)
        bar.setGeometry(M, M + TITLE_H, CARD_W, TABS_H)
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 6, 16, 0)
        h.setSpacing(2)
        tab_keys = [('tab_model', 'model'), ('tab_api', 'api'), ('tab_recording', 'recording'),
                    ('tab_post', 'post'), ('tab_sounds', 'sounds'), ('tab_misc', 'misc')]
        for i, (key, _pid) in enumerate(tab_keys):
            btn = QPushButton(self.t(key))
            btn.setObjectName('tab')
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c, idx=i: self._switch_tab(idx))
            h.addWidget(btn)
            self._tab_buttons.append((key, btn))
        h.addStretch(1)

    def _build_panel(self):
        self.stack = QStackedWidget(self)
        self.stack.setGeometry(M, M + TITLE_H + TABS_H, CARD_W, PANEL_H)
        pages = (self._build_model_page(), self._make_page(self._fields_api()),
                 self._make_page(self._fields_recording()), self._make_page(self._fields_post()),
                 self._make_page(self._fields_sounds()), self._make_page(self._fields_misc()))
        for page in pages:
            self.stack.addWidget(page)
        self._switch_tab(0)

    def _build_model_page(self):
        """Model tab: backend switch (Local / API) + local model cards."""
        scroll = QScrollArea()
        scroll.setObjectName('panelscroll')
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setStyleSheet('background:transparent;')

        inner = QWidget()
        inner.setStyleSheet('background:transparent;')
        v = QVBoxLayout(inner)
        v.setContentsMargins(10, 4, 10, 8)
        v.setSpacing(0)
        field = {'i18n': 'backend', 'type': 'backend', 'path': ('model_options', 'use_api')}
        v.addWidget(self._make_row(field))
        self._all_fields.append(field)

        hint = QLabel('')
        hint.setWordWrap(True)
        hint.setStyleSheet('color:#6b7079; font-size:11.5px; padding:2px 10px 5px 10px; background:transparent;')
        self._local_hint = hint
        v.addWidget(hint)

        hw = QLabel('')
        hw.setWordWrap(True)
        hw.setStyleSheet('color:#3b4f8f; font-size:11px; font-weight:600; padding:0 10px 8px 10px; background:transparent;')
        self._hw_label = hw
        v.addWidget(hw)

        wrap = QWidget()
        wrap.setStyleSheet('background:transparent;')
        wv = QVBoxLayout(wrap)
        wv.setContentsMargins(4, 0, 4, 4)
        self._models_panel = LocalModelsPanel(self.t, self.lang)
        self._models_panel.modelActivated.connect(self._on_model_activated)
        wv.addWidget(self._models_panel)
        v.addWidget(wrap)
        v.addStretch(1)
        scroll.setWidget(inner)
        return scroll

    def open_model_tab(self):
        """Show Settings on the Model tab (used by the missing-model prompt)."""
        self.show_and_raise()
        self._switch_tab(0)

    def open_model_tab_and_download(self, model_id):
        """Show Settings on Model and start downloading ``model_id``."""
        self.open_model_tab()
        if self._models_panel is not None:
            QTimer.singleShot(150, lambda: self._models_panel.start_download(model_id))

    @staticmethod
    def _fmt_mem_gb(mb, lang='ru'):
        s = f'{float(mb) / 1024.0:.1f}'.rstrip('0').rstrip('.')
        return s.replace('.', ',') if lang == 'ru' else s

    def _hardware_text(self):
        """One-line description of the detected compute devices (transcribe.cpp backends)."""
        try:
            hw = local_models.hardware_info()
        except Exception:
            return ''
        if not hw.get('ok'):
            return ''
        ru = self.lang == 'ru'
        parts = []
        for g in hw.get('gpus') or []:
            mem = ''
            if g.get('memory_mb'):
                mem = self._fmt_mem_gb(g['memory_mb'], self.lang) + (' ГБ' if ru else ' GB')
            if g.get('type') == 'igpu':
                shared = ('общая память' if ru else 'shared memory')
                extra = f'{shared} ~{mem}' if mem else shared
                parts.append(f"{g['name']} ({extra})")
            else:
                extra = f'{mem} VRAM' if mem else 'GPU'
                parts.append(f"{g['name']} ({extra})")
        gpu_txt = ' · '.join(parts) if parts else ('GPU не найден — только CPU' if ru else 'no GPU — CPU only')
        cpu = hw.get('cpu') or 'CPU'
        if ru:
            return (f'Железо: {gpu_txt} · процессор: {cpu}. Модели на GPU занимают VRAM; '
                    f'если её не хватает, приложение автоматически считает на CPU.')
        return (f'Hardware: {gpu_txt} · CPU: {cpu}. GPU models need VRAM; if it does not fit, '
                f'the app falls back to CPU automatically.')

    def _on_model_activated(self, _model_id):
        """The model panel changed the backend/model (it saved config immediately)."""
        # Keep unsaved edits in the other fields intact: only sync the backend combo.
        if self._backend_combo is not None:
            use_api = bool(ConfigManager.get_config_value('model_options', 'use_api'))
            idx = self._backend_combo.findData(use_api)
            if idx >= 0:
                self._backend_combo.setCurrentIndex(idx)
        self._models_panel.retranslate(self.lang, self.t)
        self.settings_saved.emit(False)

    def _build_footer(self):
        bar = QWidget(self)
        bar.setGeometry(M, M + TITLE_H + TABS_H + PANEL_H, CARD_W, FOOTER_H)
        h = QHBoxLayout(bar)
        h.setContentsMargins(22, 14, 22, 16)
        h.setSpacing(10)
        h.addStretch(1)
        self.reset_btn = QPushButton(self.t('reset'))
        self.reset_btn.setObjectName('ghost')
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.setFixedHeight(38)
        self.reset_btn.clicked.connect(self._reset)
        self.save_btn = QPushButton(self.t('save'))
        self.save_btn.setObjectName('primary')
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.setFixedHeight(38)
        self.save_btn.clicked.connect(self._save)
        h.addWidget(self.reset_btn)
        h.addWidget(self.save_btn)

    # ---------------- page / row construction ----------------
    def _make_page(self, fields):
        scroll = QScrollArea()
        scroll.setObjectName('panelscroll')
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setStyleSheet('background:transparent;')

        inner = QWidget()
        inner.setStyleSheet('background:transparent;')
        v = QVBoxLayout(inner)
        v.setContentsMargins(10, 4, 10, 8)
        v.setSpacing(0)
        for f in fields:
            v.addWidget(self._make_row(f))
            self._all_fields.append(f)
        v.addStretch(1)
        scroll.setWidget(inner)
        return scroll

    def _make_row(self, field):
        row = QWidget()
        row.setObjectName('srow')
        row.setAttribute(Qt.WA_StyledBackground, True)
        row.setMinimumHeight(field.get('h', 47))
        hl = QHBoxLayout(row)
        hl.setContentsMargins(4, 4, 2, 4)
        hl.setSpacing(12)

        lbl = QLabel(self.t(field['i18n']))
        lbl.setObjectName('rowlbl')
        lbl.setFixedWidth(206)
        lbl.setWordWrap(True)
        hl.addWidget(lbl, 0, Qt.AlignVCenter)
        field['label_w'] = lbl

        ctrl = QHBoxLayout()
        ctrl.setContentsMargins(0, 0, 0, 0)
        ctrl.setSpacing(8)
        typ = field['type']
        w = self._build_control(field)
        if typ == 'select' and field.get('editable'):
            # hand-editable model / server address gets the full row width
            ctrl.addWidget(w, 1)
        elif typ == 'backend':
            # The backend switch uses every available pixel of the row: the labels
            # ("Локальные модели (на этом ПК)" / "Облачный API (Groq / OpenAI)")
            # must never be clipped when there is plenty of free space beside them.
            ctrl.addWidget(w, 1)
        elif typ in ('toggle', 'select', 'lselect', 'soundcue', 'devices'):
            ctrl.addStretch(1)
            ctrl.addWidget(w, 0, Qt.AlignVCenter)
            if typ == 'devices':
                w.setFixedWidth(304)
            elif typ in ('select', 'lselect'):
                w.setFixedWidth(232)
        elif typ == 'record':
            ctrl.addWidget(w, 1)
            ctrl.addWidget(field['record_btn'], 0, Qt.AlignVCenter)
        else:
            ctrl.addWidget(w, 1)
        hl.addLayout(ctrl, 1)

        help_btn = QToolButton()
        help_btn.setObjectName('help')
        help_btn.setText('?')
        help_btn.setFixedSize(18, 18)
        help_btn.setCursor(Qt.PointingHandCursor)
        help_btn.setToolTip(self.t('h_' + field['i18n']))
        help_btn.clicked.connect(lambda _c, k='h_' + field['i18n']: self._show_help(k))
        hl.addWidget(help_btn, 0, Qt.AlignVCenter)
        field['help_w'] = help_btn

        field['row'] = row
        return row

    def _show_help(self, key):
        """Show a field's help text as a styled, width-limited popup at the cursor.
        The fixed-width table forces word-wrap — a plain tooltip runs off the screen
        in one long line for the longer descriptions."""
        text = self.t(key).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        html = f"<table width='300' cellspacing='0' cellpadding='0'><tr><td>{text}</td></tr></table>"
        QToolTip.showText(QCursor.pos(), html, self)

    def _start_usage_refresh(self):
        """Quota panel (Model tab): fresh numbers on open, then every 5 s while the window is up."""
        panel = getattr(self, '_usage_panel', None)
        if panel is None:
            return
        try:
            panel.refresh()
        except Exception:
            pass
        if getattr(self, '_usage_timer', None) is None:
            self._usage_timer = QTimer(self)
            self._usage_timer.setInterval(5000)
            self._usage_timer.timeout.connect(panel.refresh)
        self._usage_timer.start()

    def _stop_usage_refresh(self):
        timer = getattr(self, '_usage_timer', None)
        if timer is not None:
            timer.stop()

    def show_and_raise(self):
        """Show the window and force it to the front (it has no taskbar-style focus
        grab when another big window is active, so clicking 'Open Settings' must
        explicitly un-minimise, raise and activate it)."""
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def _style_combo(self, combo):
        """Force the dropdown popup to a neutral light palette so it stays readable
        on BOTH light and dark Windows themes (the native popup otherwise goes
        black-on-black under Windows dark mode)."""
        combo.view().setStyleSheet(
            'background:#eef0f3; color:#2c2f36;'
            'selection-background-color:%s; selection-color:#ffffff;'
            'border:1px solid rgba(40,44,56,0.18); outline:0;' % ACCENT
        )

    def _select_lselect(self, combo, value):
        """Select a localised-combo item by its stored value, falling back to the
        empty/auto option when the value is missing (e.g. language = null)."""
        idx = combo.findData(value)
        if idx < 0 and value in (None, ''):
            idx = combo.findData('')
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _build_control(self, field):
        typ = field['type']
        path = field.get('path')
        val = ConfigManager.get_config_value(*path) if path else None   # meter has no config path

        if typ == 'toggle':
            sw = ToggleSwitch()
            sw.setChecked(bool(val))
            field['widget'] = sw
            return sw

        if typ == 'select':
            cb = QComboBox()
            cb.addItems([str(o) for o in field['options']])
            if field.get('editable'):
                # 0.56: any model / server can be typed in by hand, not only the list.
                cb.setEditable(True)
                cb.setInsertPolicy(QComboBox.NoInsert)
            if val is not None:
                cb.setCurrentText(str(val))
            self._style_combo(cb)
            field['widget'] = cb
            return cb

        if typ == 'lselect':
            # Localised select: shows translated labels, stores stable values.
            cb = QComboBox()
            for value, key in field['options']:
                cb.addItem(self.t(key), value)
            self._select_lselect(cb, val)
            self._style_combo(cb)
            field['widget'] = cb
            return cb

        if typ == 'backend':
            # Local (False) vs API (True); stores model_options.use_api as a bool.
            cb = QComboBox()
            cb.addItem(self.t('backend_local'), False)
            cb.addItem(self.t('backend_api'), True)
            cb.setCurrentIndex(1 if bool(val) else 0)
            self._style_combo(cb)
            field['widget'] = cb
            self._backend_combo = cb
            return cb

        if typ == 'soundcue':
            # Per-event toggle + a ▶ preview button that plays the cue right away.
            box = QWidget()
            hl = QHBoxLayout(box)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(4)
            sw = ToggleSwitch()
            sw.setChecked(bool(val))
            btn = QPushButton('▶')
            btn.setObjectName('playbtn')
            btn.setFixedSize(28, 24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(self.t('sound_preview'))
            ev = field.get('event')
            btn.clicked.connect(lambda _c=False, e=ev: self._preview_sound(e))
            hl.addWidget(sw, 0, Qt.AlignVCenter)
            hl.addWidget(btn, 0, Qt.AlignVCenter)
            field['widget'] = box
            field['toggle'] = sw
            field['play_btn'] = btn
            return box

        if typ == 'devices':
            # Microphone picker: first item = system default ('' value), then each
            # input device by name (sounddevice matches a device by name substring).
            cb = QComboBox()
            # Long device names must not stretch the whole tab past the card width.
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(16)
            cb.addItem(self.t('dev_default'), '')
            for name in list_input_devices():
                cb.addItem(name, name)
            self._select_lselect(cb, val)
            self._style_combo(cb)
            field['widget'] = cb
            self._mic_combo = cb
            cb.currentIndexChanged.connect(self._on_mic_changed)
            return cb

        if typ == 'usage':
            # Groq quota panel (API tab): display-only, refreshed while the window is visible.
            self._usage_panel = UsagePanel(self.t)
            field['widget'] = self._usage_panel
            return self._usage_panel

        if typ == 'meter':
            # Live mic-level bar (Sounds tab): its own MicMonitor stream, started/stopped with
            # the tab's visibility (see _switch_tab/_start_mic_monitor). No config value.
            self._mic_monitor = MicMonitor()
            self._mic_meter = LevelMeter(self._mic_monitor)
            field['widget'] = self._mic_meter
            return self._mic_meter

        if typ == 'clipboard_history':
            # Windows clipboard-history helper row (display + buttons, no config value).
            box = QWidget()
            hl = QHBoxLayout(box)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(8)
            status = QLabel('')
            status.setWordWrap(True)
            status.setStyleSheet('background:transparent; font-size:12px; font-weight:600;')
            btn_check = QPushButton(self.t('clip_check'))
            btn_check.setObjectName('clipbtn')
            btn_check.setCursor(Qt.PointingHandCursor)
            btn_check.clicked.connect(self._refresh_clipboard_fields)
            btn_open = QPushButton(self.t('clip_open'))
            btn_open.setObjectName('clipbtn')
            btn_open.setCursor(Qt.PointingHandCursor)
            btn_open.clicked.connect(self._open_clipboard_settings)
            hl.addWidget(status, 1)
            hl.addWidget(btn_check, 0, Qt.AlignVCenter)
            hl.addWidget(btn_open, 0, Qt.AlignVCenter)
            field['widget'] = box
            field['status_label'] = status
            field['check_btn'] = btn_check
            field['open_btn'] = btn_open
            self._refresh_clipboard_field(field)
            return box

        if typ == 'slider':
            s = QSlider(Qt.Horizontal)
            s.setRange(0, 100)
            s.setValue(int(val) if val is not None else 100)
            field['widget'] = s
            self._volume_widget = s
            vlabel = QLabel(f'{s.value()}%')
            vlabel.setObjectName('vol')
            vlabel.setFixedWidth(42)
            field['val_label'] = vlabel
            s.valueChanged.connect(lambda v: vlabel.setText(f'{v}%'))
            return s

        # text / password / record → QLineEdit
        le = QLineEdit('' if val is None else str(val))
        if typ == 'password' or field.get('is_api_key'):
            le.setEchoMode(QLineEdit.Password)
            if field.get('is_api_key'):
                le.setPlaceholderText('Groq: gsk_… / OpenAI: sk-…')
                # The key lives in API_KEY.txt at the program root (file → config → env).
                le.setText(read_api_key_file() or ('' if val is None else str(val))
                           or os.getenv('GROQ_API_KEY') or os.getenv('OPENAI_API_KEY') or '')
        le.setCursorPosition(0)
        field['widget'] = le
        if typ == 'record':
            btn = QPushButton('●  ' + self.t('record'))
            btn.setObjectName('recordbtn')
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda: self._record_key(le))
            field['record_btn'] = btn
        return le

    # ---------------- field schemas ----------------
    def _opt(self, *path):
        node = ConfigManager.get_schema()
        for k in path:
            node = node[k]
        return node.get('options', [])

    def _fields_api(self):
        # Optional cloud backend. The local models live on the Model tab; prompts
        # and temperature are shared by API Whisper and local Whisper/Qwen3-ASR.
        # Language is auto-detected; the only language control is the RU/EN switch
        # on the status bar (RU = transcribe, EN = translate to English).
        return [
            {'i18n': 'temperature', 'type': 'text', 'vtype': 'float', 'path': ('model_options', 'common', 'temperature')},
            {'i18n': 'initial_prompt', 'type': 'text', 'path': ('model_options', 'common', 'initial_prompt')},
            {'i18n': 'initial_prompt_en', 'type': 'text', 'path': ('model_options', 'common', 'initial_prompt_en')},
            {'i18n': 'glossary', 'type': 'text', 'path': ('model_options', 'common', 'glossary')},
            {'i18n': 'model', 'type': 'select', 'editable': True, 'options': self._opt('model_options', 'api', 'model'), 'path': ('model_options', 'api', 'model')},
            {'i18n': 'base_url', 'type': 'select', 'editable': True, 'options': self._opt('model_options', 'api', 'base_url'), 'path': ('model_options', 'api', 'base_url')},
            {'i18n': 'api_key', 'type': 'password', 'is_api_key': True, 'path': ('model_options', 'api', 'api_key')},
            {'i18n': 'use_proxy', 'type': 'toggle', 'path': ('model_options', 'api', 'use_proxy')},
            {'i18n': 'proxy', 'type': 'text', 'path': ('model_options', 'api', 'proxy')},
            # Quota at a glance (display-only) + the two audio limits it is measured against.
            {'i18n': 'api_usage', 'type': 'usage', 'path': None, 'h': 150},
            {'i18n': 'quota_audio_hour', 'type': 'text', 'vtype': 'int', 'path': ('model_options', 'api', 'quota_audio_seconds_hour')},
            {'i18n': 'quota_audio_day', 'type': 'text', 'vtype': 'int', 'path': ('model_options', 'api', 'quota_audio_seconds_day')},
        ]

    def _fields_recording(self):
        # The microphone selector lives on the Sounds tab next to its live level meter.
        return [
            {'i18n': 'activation_key', 'type': 'record', 'path': ('recording_options', 'activation_key')},
            {'i18n': 'input_backend', 'type': 'select', 'options': self._opt('recording_options', 'input_backend'), 'path': ('recording_options', 'input_backend')},
            {'i18n': 'recording_mode', 'type': 'select', 'options': self._opt('recording_options', 'recording_mode'), 'path': ('recording_options', 'recording_mode')},
            {'i18n': 'sample_rate', 'type': 'text', 'vtype': 'int', 'path': ('recording_options', 'sample_rate')},
            {'i18n': 'silence_duration', 'type': 'text', 'vtype': 'int', 'path': ('recording_options', 'silence_duration')},
            {'i18n': 'min_duration', 'type': 'text', 'vtype': 'int', 'path': ('recording_options', 'min_duration')},
        ]

    def _fields_post(self):
        return [
            {'i18n': 'trailing', 'type': 'lselect', 'path': ('post_processing', 'trailing'),
             'options': [('none', 'tr_none'), ('space', 'tr_space'), ('period', 'tr_period'),
                         ('period_newline', 'tr_period_nl'), ('period_double_newline', 'tr_period_2nl')]},
            {'i18n': 'remove_caps', 'type': 'toggle', 'path': ('post_processing', 'remove_capitalization')},
            {'i18n': 'input_method', 'type': 'select', 'options': self._opt('post_processing', 'input_method'), 'path': ('post_processing', 'input_method')},
            {'i18n': 'writing_delay', 'type': 'text', 'vtype': 'float', 'path': ('post_processing', 'writing_key_press_delay')},
        ]

    def _fields_sounds(self):
        # Microphone picker + a LIVE input-level meter, then the sound-cue mixer:
        # master switch, volume, and per-event toggles with instant ▶ preview.
        return [
            {'i18n': 'sound_device', 'type': 'devices', 'path': ('recording_options', 'sound_device')},
            {'i18n': 'mic_level', 'type': 'meter', 'path': None},
            {'i18n': 'snd_enabled', 'type': 'toggle', 'path': ('sounds', 'enabled')},
            {'i18n': 'snd_volume', 'type': 'slider', 'path': ('sounds', 'volume')},
            {'i18n': 'snd_start', 'type': 'soundcue', 'event': 'start', 'path': ('sounds', 'start')},
            {'i18n': 'snd_transcribe', 'type': 'soundcue', 'event': 'transcribe', 'path': ('sounds', 'transcribe')},
            {'i18n': 'snd_finished', 'type': 'soundcue', 'event': 'finished', 'path': ('sounds', 'finished')},
            {'i18n': 'snd_pause', 'type': 'soundcue', 'event': 'pause', 'path': ('sounds', 'pause')},
            {'i18n': 'snd_cancel', 'type': 'soundcue', 'event': 'cancel', 'path': ('sounds', 'cancel')},
            {'i18n': 'snd_stop', 'type': 'soundcue', 'event': 'stop', 'path': ('sounds', 'stop')},
            {'i18n': 'snd_empty', 'type': 'soundcue', 'event': 'empty', 'path': ('sounds', 'empty')},
        ]

    def _preview_sound(self, event):
        """Preview a sound cue from the Sounds tab (uses the slider's current volume)."""
        try:
            vol = int(self._volume_widget.value()) if self._volume_widget is not None else None
            play_sound(event, force=True, volume=vol)
        except Exception:
            pass

    # ---------------- Windows clipboard history helpers ----------------
    def _refresh_clipboard_field(self, field):
        try:
            enabled = clipboard_history_enabled()
            lbl = field.get('status_label')
            if lbl is None:
                return
            if enabled is True:
                lbl.setText(self.t('clip_status_on'))
                lbl.setStyleSheet('background:transparent; font-size:12px; font-weight:600; color:#1f7a4d;')
            elif enabled is False:
                lbl.setText(self.t('clip_status_off'))
                lbl.setStyleSheet('background:transparent; font-size:12px; font-weight:600; color:#b96a00;')
            else:
                lbl.setText(self.t('clip_status_na'))
                lbl.setStyleSheet('background:transparent; font-size:12px; font-weight:600; color:#7a8290;')
            if field.get('open_btn') is not None:
                field['open_btn'].setEnabled(enabled is not None)
            if field.get('check_btn') is not None:
                field['check_btn'].setEnabled(enabled is not None)
        except Exception:
            pass

    def _refresh_clipboard_fields(self):
        for f in self._all_fields:
            if f.get('type') == 'clipboard_history':
                self._refresh_clipboard_field(f)

    def _open_clipboard_settings(self):
        open_clipboard_settings()
        # The user may toggle the switch in Windows Settings and come back; re-check.
        QTimer.singleShot(1200, self._refresh_clipboard_fields)
        QTimer.singleShot(3500, self._refresh_clipboard_fields)

    def _fields_misc(self):
        return [
            {'i18n': 'clipboard_history', 'type': 'clipboard_history', 'path': None, 'h': 56},
            {'i18n': 'start_minimized', 'type': 'toggle', 'path': ('misc', 'start_minimized')},
            {'i18n': 'show_console', 'type': 'toggle', 'path': ('misc', 'show_console')},
            {'i18n': 'print_terminal', 'type': 'toggle', 'path': ('misc', 'print_to_terminal')},
            {'i18n': 'hide_status', 'type': 'toggle', 'path': ('misc', 'hide_status_window')},
            {'i18n': 'classic_meter', 'type': 'toggle', 'path': ('misc', 'classic_show_meter')},
            {'i18n': 'unsent_keep', 'type': 'text', 'vtype': 'int', 'path': ('misc', 'unsent_keep')},
            {'i18n': 'transcribe_passes', 'type': 'text', 'vtype': 'int', 'path': ('misc', 'transcribe_passes')},
            {'i18n': 'request_timeout', 'type': 'text', 'vtype': 'int', 'path': ('misc', 'request_timeout')},
            {'i18n': 'theme', 'type': 'select', 'options': self._opt('misc', 'theme'), 'path': ('misc', 'theme')},
        ]

    # ---------------- behaviour ----------------
    def _switch_tab(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, (_key, btn) in enumerate(self._tab_buttons):
            btn.setProperty('active', i == idx)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        # The live mic meter holds a stream open — run it ONLY while the Sounds tab is showing.
        if idx == self.SOUNDS_TAB and self.isVisible():
            self._start_mic_monitor()
        else:
            self._stop_mic_monitor()

    # ---------------- live mic meter ----------------
    def _start_mic_monitor(self):
        """Open the mic-test stream on the currently-selected device and run the level bar."""
        if self._mic_monitor is None or self._mic_meter is None:
            return
        dev = self._mic_combo.currentData() if self._mic_combo is not None else None
        self._mic_monitor.start(dev or None)
        self._mic_meter.start()

    def _stop_mic_monitor(self):
        if self._mic_meter is not None:
            self._mic_meter.stop()
        if self._mic_monitor is not None:
            self._mic_monitor.stop()

    def _on_mic_changed(self, _idx=0):
        """Selected microphone changed → re-point the live meter at it (only while it's running,
        i.e. the Sounds tab is open; skipped during initial load to avoid restart storms)."""
        if self._loading:
            return
        if self.isVisible() and self.stack.currentIndex() == self.SOUNDS_TAB:
            self._start_mic_monitor()

    def _record_key(self, target_edit):
        self.key_recording_started.emit()
        try:
            dlg = KeyRecorderDialog(self)
            result = dlg.exec()
        finally:
            self.key_recording_finished.emit()
        if result == QDialog.Accepted and dlg.result_string:
            target_edit.setText(dlg.result_string)

    def _collect(self, field):
        typ = field['type']
        w = field['widget']
        if typ in ('meter', 'usage', 'clipboard_history'):
            return None                     # display-only, no config value
        if typ == 'toggle':
            return bool(w.isChecked())
        if typ == 'soundcue':
            return bool(field['toggle'].isChecked())
        if typ == 'backend':
            return bool(w.currentData())
        if typ == 'select':
            return w.currentText() or None
        if typ in ('lselect', 'devices'):
            return w.currentData() or None
        if typ == 'slider':
            return int(w.value())
        text = w.text().strip()
        vt = field.get('vtype')
        try:
            if vt == 'int':
                return int(text) if text else None
            if vt == 'float':
                return float(text) if text else None
        except ValueError:
            return ConfigManager.get_config_value(*field['path'])  # keep old on bad input
        return text or None

    def _load_values(self):
        self._loading = True
        try:
            for f in self._all_fields:
                typ = f['type']
                if typ in ('meter', 'usage'):
                    continue                    # display-only, nothing to load
                if typ == 'clipboard_history':
                    self._refresh_clipboard_field(f)
                    continue
                val = ConfigManager.get_config_value(*f['path'])
                if typ == 'soundcue':
                    f['toggle'].setChecked(bool(val))
                    continue
                w = f['widget']
                if typ == 'toggle':
                    w.setChecked(bool(val))
                elif typ == 'backend':
                    idx = w.findData(bool(val))
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif typ == 'select':
                    if val is not None:
                        w.setCurrentText(str(val))
                elif typ in ('lselect', 'devices'):
                    self._select_lselect(w, val)
                elif typ == 'slider':
                    v = int(val) if val is not None else 100
                    w.setValue(v)
                    f['val_label'].setText(f'{v}%')
                else:
                    if f.get('is_api_key'):
                        w.setText(read_api_key_file() or ('' if val is None else str(val))
                                  or os.getenv('GROQ_API_KEY') or os.getenv('OPENAI_API_KEY') or '')
                    else:
                        w.setText('' if val is None else str(val))
                    w.setCursorPosition(0)
            if self._models_panel is not None:
                self._models_panel.retranslate(self.lang, self.t)
        finally:
            self._loading = False

    def _reset(self):
        ConfigManager.reload_config()
        self._load_values()

    def _save(self):
        before = {k: ConfigManager.get_config_value(*k) for k in self.RESTART_REQUIRED_KEYS}
        for f in self._all_fields:
            if f['type'] in ('meter', 'usage', 'clipboard_history'):
                continue                        # display-only, nothing to save
            value = self._collect(f)
            if f.get('is_api_key'):
                # Single source of truth = API_KEY.txt at the program root (git-ignored).
                # Keep a config copy only if the file write failed, so the key is not lost.
                ok = write_api_key_file(value or '')
                ConfigManager.set_config_value('' if ok else value, 'model_options', 'api', 'api_key')
                os.environ['OPENAI_API_KEY'] = value or ''
            else:
                ConfigManager.set_config_value(value, *f['path'])
        ConfigManager.save_config()
        after = {k: ConfigManager.get_config_value(*k) for k in self.RESTART_REQUIRED_KEYS}
        needs_restart = any(before[k] != after[k] for k in self.RESTART_REQUIRED_KEYS)
        # The backend may have been switched (local <-> API): keep the Model tab in sync.
        if self._models_panel is not None:
            self._models_panel.retranslate(self.lang, self.t)

        # green "Saved ✓" flash, then close / hand off to main.
        self._save_flashing = True
        self.save_btn.setText(self.t('saved'))
        self.save_btn.setProperty('saved', True)
        self.save_btn.style().unpolish(self.save_btn)
        self.save_btn.style().polish(self.save_btn)
        self._saved_via_button = True
        QTimer.singleShot(650, lambda: self._finish_save(needs_restart))

    def _finish_save(self, needs_restart):
        self.settings_saved.emit(needs_restart)
        self.close()

    def _reset_save_btn(self):
        self._save_flashing = False
        self.save_btn.setProperty('saved', False)
        self.save_btn.setText(self.t('save'))
        self.save_btn.style().unpolish(self.save_btn)
        self.save_btn.style().polish(self.save_btn)

    # ---------------- language ----------------
    def setLang(self, lang, persist=True):
        if lang not in ('ru', 'en'):
            lang = 'ru'
        self.lang = lang
        if persist:
            ConfigManager.set_config_value(lang, 'misc', 'ui_language')
            try:
                ConfigManager.save_config()
            except Exception:
                pass
        self._style_lang_buttons()
        for f in self._all_fields:
            f['label_w'].setText(self.t(f['i18n']))
            f['help_w'].setToolTip(self.t('h_' + f['i18n']))
            if f.get('record_btn'):
                f['record_btn'].setText('●  ' + self.t('record'))
            if f['type'] == 'lselect':
                w = f['widget']
                for i, (_value, key) in enumerate(f['options']):
                    w.setItemText(i, self.t(key))
            if f['type'] == 'devices':
                f['widget'].setItemText(0, self.t('dev_default'))
            if f['type'] == 'backend':
                w = f['widget']
                w.setItemText(0, self.t('backend_local'))
                w.setItemText(1, self.t('backend_api'))
            if f['type'] == 'soundcue' and f.get('play_btn') is not None:
                f['play_btn'].setToolTip(self.t('sound_preview'))
            if f['type'] == 'clipboard_history':
                if f.get('open_btn') is not None:
                    f['open_btn'].setText(self.t('clip_open'))
                if f.get('check_btn') is not None:
                    f['check_btn'].setText(self.t('clip_check'))
                self._refresh_clipboard_field(f)
        if self._local_hint is not None:
            self._local_hint.setText(self.t('model_local_hint'))
        if self._hw_label is not None:
            self._hw_label.setText(self._hardware_text())
        if self._site_label is not None:
            self._site_label.setText(self.t('tagline'))
        if self._models_panel is not None:
            self._models_panel.retranslate(lang, self.t)
        for key, btn in self._tab_buttons:
            btn.setText(self.t(key))
        self.reset_btn.setText(self.t('reset'))
        if not self._save_flashing:
            self.save_btn.setText(self.t('save'))

    def _style_lang_buttons(self):
        for b, code in ((self.lang_ru, 'ru'), (self.lang_en, 'en')):
            active = (code == self.lang)
            b.setStyleSheet(
                'QPushButton{border:none; border-radius:7px; padding:0 11px; '
                'font-size:11px; font-weight:700; '
                + (f'background:#fff; color:#3a3f7a;' if active
                   else f'background:transparent; color:{INK_SOFT};')
                + '}'
            )

    # ---------------- window chrome ----------------
    def showEvent(self, e):
        self._load_values()
        self._reset_save_btn()
        self.setLang(ConfigManager.get_config_value('misc', 'ui_language') or self.lang, persist=False)
        center = QApplication.primaryScreen().availableGeometry().center()
        g = self.frameGeometry()
        g.moveCenter(center)
        self.move(g.topLeft())
        super().showEvent(e)
        # Kick the live meter if we opened straight onto the Sounds tab.
        if self.stack.currentIndex() == self.SOUNDS_TAB:
            self._start_mic_monitor()
        self._start_usage_refresh()   # Groq quota panel (API tab)

    def hideEvent(self, e):
        self._stop_mic_monitor()      # never hold the mic open once the window is hidden
        self._stop_usage_refresh()
        super().hideEvent(e)

    def closeEvent(self, e):
        self._stop_mic_monitor()
        if getattr(self, '_saved_via_button', False):
            self._saved_via_button = False
            e.accept()
            return
        # Discarded: drop unsaved widget edits so the next open reflects saved config.
        ConfigManager.reload_config()
        self._load_values()
        self.settings_closed.emit()
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and M <= e.position().toPoint().y() <= M + TITLE_H:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()

    def mouseReleaseEvent(self, _e):
        self._drag = None

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        card = QRectF(M, M, CARD_W, CARD_H)

        # Soft drop shadow: a few expanding translucent rounded rects.
        for i in range(M, 0, -4):
            a = int(10 * (1 - i / M)) + 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(35, 40, 55, a))
            p.drawRoundedRect(card.adjusted(-i, -i + 4, i, i + 4), 22, 22)

        # Card
        path = QPainterPath()
        path.addRoundedRect(card, 18, 18)
        p.setClipPath(path)
        p.fillPath(path, QBrush(QColor(253, 253, 254, 250)))

        # Footer tint
        p.fillRect(QRectF(M, M + TITLE_H + TABS_H + PANEL_H, CARD_W, FOOTER_H),
                   QColor(64, 72, 92, 8))
        # Titlebar tint
        p.fillRect(QRectF(M, M, CARD_W, TITLE_H), QColor(64, 72, 92, 8))

        # Hairlines
        line = QPen(QColor(40, 44, 56, 26), 1)
        p.setPen(line)
        y1 = M + TITLE_H
        p.drawLine(int(M), int(y1), int(M + CARD_W), int(y1))
        y2 = M + TITLE_H + TABS_H
        p.drawLine(int(M), int(y2), int(M + CARD_W), int(y2))
        y3 = M + TITLE_H + TABS_H + PANEL_H
        p.drawLine(int(M), int(y3), int(M + CARD_W), int(y3))

        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 130), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(card, 18, 18)
        p.end()


# ---------------------------------------------------------------------------
# Stylesheet for standard widgets inside the window
# ---------------------------------------------------------------------------
_WINDOW_QSS = f"""
QLabel#rowlbl {{ color:{INK}; font-size:13px; font-weight:600; }}
QLabel#vol {{ color:{INK_FAINT}; font-size:12px; font-weight:600; }}

QWidget#srow {{ border-bottom:1px solid rgba(40,44,56,0.06); }}

QWidget#langbox {{ background:rgba(64,72,92,0.08); border-radius:9px; }}

QLineEdit {{
    background:#ffffff; border:1px solid rgba(40,44,56,0.16);
    border-radius:9px; padding:6px 11px; color:{INK}; font-size:13px;
    selection-background-color:{ACCENT}; selection-color:#fff; min-height:20px;
}}
QLineEdit:focus {{ border:1px solid {ACCENT}; }}

QComboBox {{
    background:#ffffff; border:1px solid rgba(40,44,56,0.16);
    border-radius:9px; padding:5px 11px; color:{INK}; font-size:13px; min-height:22px;
}}
QComboBox:focus {{ border:1px solid {ACCENT}; }}
QComboBox::drop-down {{ border:none; width:24px; }}
QComboBox QAbstractItemView {{
    background:#eef0f3; color:#2c2f36; border:1px solid rgba(40,44,56,0.18);
    border-radius:8px; selection-background-color:{ACCENT}; selection-color:#ffffff;
    outline:none; padding:4px;
}}
QComboBox QAbstractItemView::item {{ color:#2c2f36; background:transparent; min-height:24px; padding:3px 8px; }}
QComboBox QAbstractItemView::item:selected {{ background:{ACCENT}; color:#ffffff; }}

QPushButton#tab {{
    border:none; background:transparent; color:{INK_SOFT};
    font-size:13px; font-weight:600; padding:6px 14px 12px;
}}
QPushButton#tab:hover {{ color:{INK}; }}
QPushButton#tab[active="true"] {{ color:#3a3f7a; border-bottom:2px solid {ACCENT}; }}

QPushButton#recordbtn {{
    background:#fff; border:1px solid rgba(40,44,56,0.16); border-radius:9px;
    padding:6px 14px; color:{INK}; font-size:12px; font-weight:600;
}}
QPushButton#recordbtn:hover {{ border-color:rgba(224,72,61,0.45); color:{DANGER}; }}

QPushButton#winclose {{
    border:none; border-radius:8px; background:transparent;
    color:{INK_FAINT}; font-size:14px; font-weight:600;
}}
QPushButton#winclose:hover {{ background:{DANGER}; color:#fff; }}

QPushButton#ghost {{
    background:#fff; border:1px solid rgba(40,44,56,0.16); border-radius:10px;
    padding:0 18px; color:{INK_SOFT}; font-size:13px; font-weight:600;
}}
QPushButton#ghost:hover {{ border-color:{INK_FAINT}; color:{INK}; }}

QPushButton#primary {{
    border:none; border-radius:10px; padding:0 22px; color:#fff;
    font-size:13px; font-weight:600;
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {ACC_A}, stop:1 {ACC_B});
}}
QPushButton#primary[saved="true"] {{ background:{GREEN}; }}

QWidget#modelcard {{
    background:#ffffff; border:1px solid rgba(40,44,56,0.10); border-radius:12px;
}}
QPushButton#modelbtn {{
    background:#ffffff; border:1px solid rgba(40,44,56,0.18); border-radius:9px;
    padding:6px 10px; color:{INK}; font-size:12px; font-weight:600;
}}
QPushButton#modelbtn:hover {{ border-color:{ACCENT}; color:#3a3f7a; }}
QPushButton#modelbtn:disabled {{ color:{GREEN}; border-color:rgba(47,158,106,0.35); background:rgba(47,158,106,0.08); }}
QPushButton#modeldelete {{
    background:transparent; border:none; color:{INK_FAINT}; font-size:11px; font-weight:600; padding:1px 4px;
}}
QPushButton#modeldelete:hover {{ color:{DANGER}; }}
QPushButton#playbtn {{
    background:#ffffff; border:1px solid rgba(40,44,56,0.18); border-radius:8px;
    color:#3a3f7a; font-size:11px; font-weight:700; padding:0;
}}
QPushButton#playbtn:hover {{ border-color:{ACCENT}; background:#f2f5ff; }}
QPushButton#playbtn:pressed {{ background:#e4eaff; }}
QPushButton#clipbtn {{
    background:#ffffff; border:1px solid rgba(40,44,56,0.18); border-radius:8px;
    padding:5px 10px; color:{INK}; font-size:11px; font-weight:600;
}}
QPushButton#clipbtn:hover {{ border-color:{ACCENT}; color:#3a3f7a; }}
QPushButton#clipbtn:disabled {{ color:{INK_FAINT}; border-color:rgba(40,44,56,0.08); }}

QToolButton#help {{
    border:1.4px solid {INK_FAINT}; border-radius:9px; color:{INK_FAINT};
    font-size:11px; font-weight:700;
}}
QToolButton#help:hover {{ border-color:{ACCENT}; color:{ACCENT}; }}

QToolTip {{
    background:#262932; color:#f3f4f7; border:none;
    padding:7px 9px; border-radius:8px; font-size:12px;
}}

QSlider::groove:horizontal {{
    height:5px; border-radius:3px; background:rgba(64,72,92,0.20);
}}
QSlider::sub-page:horizontal {{
    height:5px; border-radius:3px;
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACC_A}, stop:1 {ACC_B});
}}
QSlider::handle:horizontal {{
    width:16px; height:16px; margin:-6px 0; border-radius:8px;
    background:#fff; border:1px solid rgba(40,44,56,0.18);
}}

QScrollArea#panelscroll {{ background:transparent; border:none; }}
QScrollBar:vertical {{ width:8px; background:transparent; margin:2px; }}
QScrollBar::handle:vertical {{ background:rgba(64,72,92,0.28); border-radius:4px; min-height:24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
"""


# ---------------------------------------------------------------------------
# i18n strings (RU / EN)
# ---------------------------------------------------------------------------
def build_i18n():
    return {
        'en': {
            'reset': 'Reset to saved', 'save': 'Save', 'saved': 'Saved ✓', 'record': 'Record',
            'tab_model': 'Model', 'tab_api': 'API', 'tab_recording': 'Recording', 'tab_post': 'Post-processing',
            'tab_sounds': 'Sounds', 'tab_misc': 'Misc',
            'tagline': 'open source · local dictation',
            'backend': 'Recognition backend', 'backend_local': 'Local models (on this computer)',
            'backend_api': 'Cloud API (Groq / OpenAI)',
            'h_backend': 'Local models run on your computer and need no API key; the first use downloads the model you pick below (internet is needed only for the download). Cloud API sends audio to the server in Settings → API.',
            'model_local_hint': 'Choose and download a model below — the choice is saved immediately. Recommended: GigaAM v4 (Russian + English, 255 MB). Models are stored in the models/ folder next to the app.',
            'model_req_tip': 'Estimates for Q8_0: model weights plus compute buffers. GPU (Vulkan/CUDA/Metal) copies weights into VRAM; CPU memory-maps them from RAM. Speed ≈ times faster than real time, measured by transcribe.cpp on a Ryzen 7 4750U (Vulkan iGPU / CPU); a discrete GPU is usually much faster. If the GPU lacks VRAM for a model, the app falls back to CPU automatically.',
            'mb': 'MB', 'model_recommended': 'recommended', 'model_download': 'Download',
            'model_use': 'Use', 'model_selected': 'Selected', 'model_cancel': 'Cancel',
            'model_cancelling': 'Cancelling…', 'model_downloading': 'Downloading',
            'model_delete': 'Delete', 'model_delete_tip': 'Delete file:\n{path}',
            'model_cancelled': 'Download cancelled',
            'model_error': 'Download failed',
            'language': 'Language', 'temperature': 'Temperature',
            'initial_prompt': 'Initial prompt', 'initial_prompt_en': 'Initial prompt (EN)',
            'glossary': 'Personal glossary',
            'model': 'Model', 'base_url': 'Base URL',
            'api_key': 'API key', 'use_proxy': 'Use proxy', 'proxy': 'Proxy',
            'api_usage': 'Groq quota', 'quota_audio_hour': 'Audio limit per hour, s', 'quota_audio_day': 'Audio limit per day, s',
            'usage_audio_hour': 'Audio this hour', 'usage_audio_day': 'Audio today', 'usage_requests': 'Requests today',
            'usage_min': 'min', 'usage_frees': 'frees up in', 'usage_restores': 'fully restored in',
            'usage_no_data': 'no data yet — appears after the first dictation',
            'usage_lt_min': 'under a minute', 'usage_h': 'h', 'usage_m': 'min',
            'usage_429': 'Server refused (limit reached) at',
            'usage_note': 'Audio is counted locally per upload (each recognition pass is one upload); requests come from the server\'s own counters. Windows are rolling: an hour / a day back from each upload, not from midnight.',
            'h_api_usage': 'Cloud API only. How much of the Groq free tier is used: audio minutes per hour/day are counted locally from uploads, request counts come from the server. When a bar is full, dictation fails with "rate limit" until the window frees up.',
            'h_quota_audio_hour': 'Your tier\'s audio limit per hour, in seconds (free tier: 7200). Only scales the bar above.',
            'h_quota_audio_day': 'Your tier\'s audio limit per day, in seconds (free tier: 28800). Only scales the bar above.',
            'activation_key': 'Activation key', 'input_backend': 'Input backend',
            'recording_mode': 'Recording mode', 'sound_device': 'Microphone',
            'dev_default': 'Default (system mic)', 'mic_level': 'Mic level (test)',
            'sample_rate': 'Sample rate', 'silence_duration': 'Silence duration', 'min_duration': 'Min duration',
            'writing_delay': 'Writing key delay', 'remove_caps': 'Remove capitalization', 'input_method': 'Input method',
            'trailing': 'End of phrase',
            'tr_none': 'Nothing', 'tr_space': 'Space', 'tr_period': 'Period',
            'tr_period_nl': 'Period + new line', 'tr_period_2nl': 'Period + blank line',
            'start_minimized': 'Start in tray',
            'lang_auto': 'Auto (detect)', 'lang_ru': 'Русский', 'lang_en': 'English',
            'lang_uk': 'Українська', 'lang_de': 'Deutsch', 'lang_es': 'Español',
            'lang_fr': 'Français', 'lang_it': 'Italiano',
            'clipboard_history': 'Clipboard history (Windows)',
            'clip_status_on': '✓ On — every dictation stays in clipboard history (Win+V)',
            'clip_status_off': 'Off — enable it so every dictation stays in clipboard history (Win+V)',
            'clip_status_na': 'Only available on Windows',
            'clip_open': 'Open Windows Settings', 'clip_check': 'Check',
            'snd_enabled': 'Sound cues', 'snd_volume': 'Cue volume',
            'snd_start': 'Recording start', 'snd_transcribe': 'Recognition start',
            'snd_finished': 'Text inserted', 'snd_pause': 'Pause / resume',
            'snd_cancel': 'Cancel', 'snd_stop': 'Recording stop', 'snd_empty': 'Nothing recognised',
            'sound_preview': 'Play preview',
            'show_console': 'Show console', 'print_terminal': 'Print to terminal',
            'hide_status': 'Hide status bar', 'classic_meter': 'Sound bars in simple view',
            'unsent_keep': 'Backup recordings', 'transcribe_passes': 'Recognition passes', 'request_timeout': 'Response timeout (s)', 'theme': 'Status bar theme',
            'h_language': 'The language you dictate in. Pick it from the list. "Auto (detect)" lets the model guess (a touch slower and less reliable, so set it if you always speak one language).',
            'h_temperature': 'Sampling temperature. 0 is the most predictable (whisper-1 only).',
            'h_initial_prompt': 'Context hint for models that support prompts (API Whisper, local Whisper large-v3-turbo and Qwen3-ASR): names, terms, spellings. GigaAM and Parakeet ignore it.',
            'h_initial_prompt_en': 'Prompt used in EN mode (RU/EN switch on the status bar set to EN, which translates your speech to English). Works with the API and local Whisper large-v3-turbo. Optional.',
            'h_glossary': 'Comma-separated terms that must keep their spelling, e.g. TypeScript, OpenCode, GigaAM. For Russian transliterations write heard=preferred: клауд=Claude, опенкод=OpenCode. Works with every model and costs ~0 ms: Parakeet gets them as vocabulary bias, Whisper/Qwen3/API get them in the prompt, and every result (including GigaAM, which ignores prompts) gets instant deterministic spell correction.',
            'h_model': 'Cloud API model. whisper-large-v3 (Groq default) is the most accurate and translates to English; whisper-large-v3-turbo is faster; OpenAI models need base URL https://api.openai.com/v1.',
            'h_base_url': 'Server address (OpenAI-compatible). Groq: https://api.groq.com/openai/v1 (default). OpenAI: https://api.openai.com/v1. Any compatible address can be typed in.',
            'h_api_key': 'Optional cloud API key (Groq keys start with gsk_, OpenAI keys with sk-). Stored in API_KEY.txt next to the program (git-ignored) — you can also edit that file in Notepad. Local models need no key. Never commit API_KEY.txt.',
            'h_use_proxy': 'Turn the proxy on or off WITHOUT clearing the address below. The proxy is used for cloud API requests and for downloading local models from Hugging Face. When off, Skyslamp Whisper connects directly.',
            'h_proxy': 'Proxy for cloud API requests and model downloads. Format: http://address:port or socks5://address:port (http:// may be omitted). Empty field: HTTPS_PROXY / HTTP_PROXY / ALL_PROXY environment variables are used, if set.',
            'h_activation_key': 'The key or mouse button you press to dictate. Click "Record" and press the combination you want. Default: the middle mouse button.',
            'h_input_backend': 'Library used to detect the activation key. Leave on "auto".',
            'h_recording_mode': 'How recording starts/stops: voice_activity_detection stops after a pause in speech; press_to_toggle stops on the next press; hold_to_record records while held; continuous keeps going until pressed again.',
            'h_sound_device': 'Which microphone to record from. "Default" uses the system default input — the same mic Teams and the browser use; usually the best choice. If nothing gets transcribed, pick your real mic here and check it is not muted / at 0 volume in the system sound settings. Linux: raw sound cards ("... (hw:0,0)", sysdefault) and ".monitor" (speaker output) are not listed — the sound server (PipeWire/PulseAudio) owns the card. If the chosen mic cannot be opened, the system default is used. Check from a terminal: ./run.sh --mic',
            'h_mic_level': 'Live input level from the microphone selected above. Say something — the bar should move. If it stays flat, the mic is muted, at zero volume, or the wrong device is picked. Purely a test indicator; it changes nothing.',
            'h_sample_rate': 'Audio sample rate in hertz.',
            'h_silence_duration': 'How long a pause in speech auto-stops the recording, in milliseconds. After you un-pause, this wait is doubled so the start of the resumed phrase is not cut off.',
            'h_min_duration': 'Minimum recording length, in milliseconds.',
            'h_writing_delay': 'Delay between simulated key presses, in seconds.',
            'h_remove_caps': 'Lowercase the result.',
            'h_input_method': 'How recognised text lands in the active app. clipboard = paste via Ctrl+V (fast, recommended). pynput = type it character by character (slow).',
            'h_clipboard_history': 'Skyslamp leaves every recognised text in the clipboard, but Windows stores only the last item until clipboard history is enabled. Turn it on in Settings → System → Clipboard → Clipboard history (or press Win+V → Turn on), then Win+V in any app lists all recent dictations. This button opens the right Windows Settings page; the status is refreshed on window open and with «Check». Skyslamp itself never reads your clipboard.',
            'h_snd_enabled': 'Master switch for all sound cues. The speaker button on the status bar toggles the same setting. Each cue below has its own switch and a ▶ preview button; the sounds are original fragments of Skyslamp melodies.',
            'h_snd_volume': 'Playback volume for all cues (0–100).',
            'h_snd_start': 'start.wav — “Sand start”: plays the moment recording begins.',
            'h_snd_transcribe': 'transcribe.wav — “Your Soul” (transcribe): plays when recognition starts.',
            'h_snd_finished': 'finished.wav — “Your Soul” (pasted-finished): plays when the recognised text has been inserted.',
            'h_snd_pause': 'pause.wav — “Dark pause”: plays when recording is paused or resumed.',
            'h_snd_cancel': 'cancel.wav — “Spr!te stop”: plays when an active dictation is cancelled.',
            'h_snd_stop': 'stop.wav — “Spr!te stop”: plays when recording stops, before recognition. Usually keep this off while “Recognition start” is on, so the two cues do not cut each other off.',
            'h_snd_empty': 'beep.wav: short signal when a take produced no text (silence or filtered noise).',
            'h_start_minimized': 'When ON, the app launches straight into the tray (the icons next to the clock) and starts listening right away — no big window. When OFF, a small window with Start and Settings opens first. Applies on the next launch.',
            'h_show_console': 'The console is a small black text window that shows what the program is doing inside (technical logs). You normally do NOT need it. Turn it ON only if something is broken and you were asked to send logs — then a black window opens on launch and you can copy what is written there. OFF = the program runs silently in the tray. Applies on the next launch.',
            'h_print_terminal': 'Whether to write those technical details into the console window. Only matters if "Show console" above is ON — otherwise there is nowhere to write them. Leave as is unless you are debugging.',
            'h_hide_status': "Don't show the little floating bar (microphone + Pause/Cancel) while dictating.",
            'h_classic_meter': 'The small green bars on the recording bar that move when the mic hears your voice. In the full (Pro) view they are always shown. Turn this ON to also see them in the simple view (green dot off) — handy to check the mic is picking you up.',
            'h_unsent_keep': 'How many recent recordings to keep as a backup. Every take is saved and kept even after it is inserted, so you can re-send a .wav if recognition came back wrong. Only the newest N are kept. 0 = keep none.',
            'h_transcribe_passes': 'Cloud API only: how many recognition passes run in parallel (half with the prompt, half without); the cleanest/fullest result is picked. More passes = more reliable but more API cost. Range 1-6, default 2. Local models always run a single pass.',
            'h_request_timeout': 'Cloud API only: seconds to wait for the server to answer before the take fails. A normal dictation returns in 2-4s; the status bar then shows whether the proxy or the API did not answer. Default 60.',
            'h_theme': 'Light or dark colours for the floating status bar. You can also flip it with the small circle on the bar itself.',
            'h_trailing': 'What to add after each dictated phrase. "Space" keeps writing on the same line. "Period" makes sure it ends with a full stop. The "new line"/"blank line" options also move the next phrase down — handy for chat-style notes.',
        },
        'ru': {
            'reset': 'Сбросить', 'save': 'Сохранить', 'saved': 'Сохранено ✓', 'record': 'Записать',
            'tab_model': 'Модель', 'tab_api': 'API', 'tab_recording': 'Запись', 'tab_post': 'Постобработка',
            'tab_sounds': 'Звук', 'tab_misc': 'Прочее',
            'tagline': 'open source · локальная диктовка',
            'backend': 'Движок распознавания', 'backend_local': 'Локальные модели (на этом ПК)',
            'backend_api': 'Облачный API (Groq / OpenAI)',
            'h_backend': 'Локальные модели работают на вашем компьютере и не требуют API-ключа; при первом использовании выбранная ниже модель скачивается (интернет нужен только для загрузки). Облачный API отправляет аудио на сервер — вкладка «API».',
            'model_local_hint': 'Выберите и скачайте модель ниже — выбор сохраняется сразу. Рекомендуется GigaAM v4 (русский + английский, 255 МБ). Модели хранятся в папке models/ рядом с программой.',
            'model_req_tip': 'Оценка для Q8_0: веса модели плюс вычислительные буферы. GPU (Vulkan/CUDA/Metal) копирует веса в видеопамять (VRAM); CPU держит их в оперативной памяти (mmap). Скорость ≈ во сколько раз быстрее реального времени; замеры transcribe.cpp на Ryzen 7 4750U (встроенная графика Vulkan / CPU); дискретная видеокарта обычно заметно быстрее. Если VRAM не хватает, приложение автоматически переходит на CPU.',
            'mb': 'МБ', 'model_recommended': 'рекомендуется', 'model_download': 'Скачать',
            'model_use': 'Выбрать', 'model_selected': 'Выбрана', 'model_cancel': 'Отмена',
            'model_cancelling': 'Отмена…', 'model_downloading': 'Загрузка',
            'model_delete': 'Удалить', 'model_delete_tip': 'Удалить файл:\n{path}',
            'model_cancelled': 'Загрузка отменена',
            'model_error': 'Ошибка загрузки',
            'language': 'Язык', 'temperature': 'Температура',
            'initial_prompt': 'Начальный промпт', 'initial_prompt_en': 'Промпт для EN',
            'glossary': 'Личный словарь терминов',
            'model': 'Модель', 'base_url': 'Базовый URL',
            'api_key': 'Ключ API', 'use_proxy': 'Использовать прокси', 'proxy': 'Прокси',
            'api_usage': 'Лимиты Groq', 'quota_audio_hour': 'Лимит аудио в час, с', 'quota_audio_day': 'Лимит аудио в сутки, с',
            'usage_audio_hour': 'Аудио за час', 'usage_audio_day': 'Аудио за сутки', 'usage_requests': 'Запросов за сутки',
            'usage_min': 'мин', 'usage_frees': 'освободится через', 'usage_restores': 'восстановится через',
            'usage_no_data': 'пока нет данных — появятся после первой диктовки',
            'usage_lt_min': 'меньше минуты', 'usage_h': 'ч', 'usage_m': 'мин',
            'usage_429': 'Сервер отказал (лимит) в',
            'usage_note': 'Аудио считается самой программой по отправленным записям (каждый проход распознавания — отдельная отправка); запросы — по счётчикам сервера. Окна скользящие: час и сутки отсчитываются назад от каждой отправки, а не с полуночи.',
            'h_api_usage': 'Только для облачного API. Сколько использовано из бесплатного тарифа Groq: минуты аудио за час и за сутки программа считает сама по отправленному, запросы за сутки — данные сервера. Когда полоска заполнена, диктовка будет отваливаться с ошибкой «лимит», пока окно не освободится.',
            'h_quota_audio_hour': 'Лимит аудио вашего тарифа за час, в секундах (бесплатный: 7200). Влияет только на шкалу полоски выше.',
            'h_quota_audio_day': 'Лимит аудио вашего тарифа за сутки, в секундах (бесплатный: 28800). Влияет только на шкалу полоски выше.',
            'activation_key': 'Клавиша активации', 'input_backend': 'Бэкенд ввода',
            'recording_mode': 'Режим записи', 'sound_device': 'Микрофон',
            'dev_default': 'По умолчанию (системный)', 'mic_level': 'Уровень микрофона',
            'sample_rate': 'Частота дискретизации', 'silence_duration': 'Длительность тишины', 'min_duration': 'Мин. длительность',
            'writing_delay': 'Задержка набора', 'remove_caps': 'Убирать заглавные', 'input_method': 'Метод ввода',
            'trailing': 'В конце фразы',
            'tr_none': 'Ничего', 'tr_space': 'Пробел', 'tr_period': 'Точка',
            'tr_period_nl': 'Точка + перенос', 'tr_period_2nl': 'Точка + пустая строка',
            'start_minimized': 'Старт в трее',
            'lang_auto': 'Авто (определять)', 'lang_ru': 'Русский', 'lang_en': 'English',
            'lang_uk': 'Українська', 'lang_de': 'Deutsch', 'lang_es': 'Español',
            'lang_fr': 'Français', 'lang_it': 'Italiano',
            'clipboard_history': 'История буфера обмена (Windows)',
            'clip_status_on': '✓ Включена — все диктовки сохраняются в истории (Win+V)',
            'clip_status_off': 'Выключена — включите, чтобы все диктовки оставались в истории (Win+V)',
            'clip_status_na': 'Доступно только в Windows',
            'clip_open': 'Открыть настройки Windows', 'clip_check': 'Проверить',
            'snd_enabled': 'Звуковые сигналы', 'snd_volume': 'Громкость сигналов',
            'snd_start': 'Начало записи', 'snd_transcribe': 'Начало распознавания',
            'snd_finished': 'Текст вставлен', 'snd_pause': 'Пауза / продолжение',
            'snd_cancel': 'Отмена', 'snd_stop': 'Конец записи', 'snd_empty': 'Ничего не распознано',
            'sound_preview': 'Прослушать',
            'show_console': 'Показывать консоль', 'print_terminal': 'Вывод в терминал',
            'hide_status': 'Скрывать статус-бар', 'classic_meter': 'Полоски звука в простом виде',
            'unsent_keep': 'Бэкап записей', 'transcribe_passes': 'Потоков распознавания', 'request_timeout': 'Таймаут ответа (сек)', 'theme': 'Тема статус-бара',
            'h_language': 'Язык, на котором ты диктуешь. Выбери из списка. «Авто (определять)» — модель определит сама (чуть медленнее и менее надёжно, так что если язык всегда один — лучше указать).',
            'h_temperature': 'Температура. 0 — самый предсказуемый (только whisper-1).',
            'h_initial_prompt': 'Подсказка-контекст для моделей, которые её понимают (API Whisper, локальные Whisper large-v3-turbo и Qwen3-ASR): имена, термины, написание. GigaAM и Parakeet её игнорируют.',
            'h_initial_prompt_en': 'Промпт для режима EN (переключатель RU/EN на статус-баре в положении EN — перевод речи на английский). Работает с API и локальной Whisper large-v3-turbo. Необязательно.',
            'h_glossary': 'Термины через запятую, которые нужно писать именно так: TypeScript, OpenCode, GigaAM. Для русских огласовок пиши «как слышится=как писать»: клауд=Claude, опенкод=OpenCode. Работает со всеми моделями и стоит ~0 мс: Parakeet получает термины как vocabulary-подсказку, Whisper/Qwen3/API — в промпт, а для любого результата (включая GigaAM, который промпты игнорирует) выполняется мгновенная детерминированная замена написания.',
            'h_model': 'Модель облачного API. whisper-large-v3 (Groq по умолчанию) — самая точная и умеет переводить на английский; whisper-large-v3-turbo быстрее; для моделей OpenAI укажите адрес https://api.openai.com/v1.',
            'h_base_url': 'Адрес сервера (OpenAI-совместимый). Groq: https://api.groq.com/openai/v1 (по умолчанию). OpenAI: https://api.openai.com/v1. Можно вписать любой совместимый адрес.',
            'h_api_key': 'Необязательный ключ облачного API (Groq начинается с gsk_, OpenAI — с sk-). Хранится в файле API_KEY.txt рядом с программой (добавлен в .gitignore) — его можно править в Блокноте. Локальным моделям ключ не нужен. Не коммитьте API_KEY.txt.',
            'h_use_proxy': 'Включить или выключить прокси, НЕ стирая адрес ниже. Прокси используется для запросов к облачному API и для скачивания локальных моделей с Hugging Face. Когда выкл — Skyslamp Whisper подключается напрямую.',
            'h_proxy': 'Прокси для облачного API и загрузки моделей. Формат: http://адрес:порт или socks5://адрес:порт (http:// можно не писать). Пустое поле — берутся переменные окружения HTTPS_PROXY / HTTP_PROXY / ALL_PROXY, если они заданы.',
            'h_activation_key': 'Клавиша или кнопка мыши, которой ты запускаешь диктовку. Нажми «Записать» и нажми нужную комбинацию. По умолчанию — средняя кнопка мыши.',
            'h_input_backend': 'Библиотека для отслеживания клавиши активации. Оставь «auto».',
            'h_recording_mode': 'Как начинается/заканчивается запись: voice_activity_detection — стоп после паузы в речи; press_to_toggle — стоп по повторному нажатию; hold_to_record — пишет, пока удерживаешь; continuous — пишет, пока не нажмёшь снова.',
            'h_sound_device': 'С какого микрофона писать. «По умолчанию» — системный микрофон, тот же, что у Teams и браузера; обычно лучший выбор. Если ничего не распознаётся — выбери здесь свой реальный микрофон и проверь, что он не выключен и громкость не на 0 в настройках звука системы. Linux: «голые» звуковые карты («… (hw:0,0)», sysdefault) и «.monitor» (звук колонок) в списке не показываются — картой владеет звуковой сервер (PipeWire/PulseAudio). Если выбранный микрофон не открывается, запись идёт с системного по умолчанию. Проверка из терминала: ./run.sh --mic',
            'h_mic_level': 'Живой уровень сигнала с выбранного выше микрофона. Скажи что-нибудь — полоска должна двигаться. Если стоит на месте — микрофон выключен, громкость на нуле или выбран не тот. Это просто индикатор для проверки, он ничего не меняет.',
            'h_sample_rate': 'Частота дискретизации в герцах.',
            'h_silence_duration': 'Через сколько тишины запись сама останавливается, в миллисекундах. После снятия паузы это время удваивается, чтобы не обрезать начало продолжения фразы.',
            'h_min_duration': 'Минимальная длина записи, миллисекунды.',
            'h_writing_delay': 'Задержка между нажатиями клавиш, секунды.',
            'h_remove_caps': 'Приводить результат к нижнему регистру.',
            'h_input_method': 'Как распознанный текст попадает в активное приложение. clipboard — вставка через Ctrl+V (быстро, рекомендуется). pynput — печать по символу (медленно).',
            'h_clipboard_history': 'Skyslamp оставляет каждый распознанный текст в буфере обмена, но Windows хранит только последний, пока не включена история буфера. Включите её в Параметры → Система → Буфер обмена → История буфера обмена (или Win+V → «Включить») — и Win+V в любом приложении покажет все последние диктовки. Кнопка открывает нужную страницу Параметров Windows; статус обновляется при открытии окна и по кнопке «Проверить». Сам Skyslamp ваш буфер не читает.',
            'h_snd_enabled': 'Общий выключатель всех звуковых сигналов. Кнопка-динамик на статус-баре переключает это же. У каждого сигнала ниже свой переключатель и кнопка ▶ для прослушивания; это оригинальные фрагменты мелодий Skyslamp.',
            'h_snd_volume': 'Громкость всех сигналов (0–100).',
            'h_snd_start': 'start.wav — «Sand start»: звучит в момент начала записи.',
            'h_snd_transcribe': 'transcribe.wav — «Your Soul» (transcribe): звучит, когда начинается распознавание.',
            'h_snd_finished': 'finished.wav — «Your Soul» (pasted-finished): звучит, когда распознанный текст уже вставлен.',
            'h_snd_pause': 'pause.wav — «Dark pause»: звучит при постановке на паузу и при продолжении.',
            'h_snd_cancel': 'cancel.wav — «Spr!te stop»: звучит при отмене активной диктовки.',
            'h_snd_stop': 'stop.wav — «Spr!te stop»: звучит, когда запись остановилась, перед распознаванием. Обычно лучше держать выключенным, если включено «Начало распознавания», чтобы сигналы не перебивали друг друга.',
            'h_snd_empty': 'beep.wav: короткий сигнал, когда запись не дала текста (тишина или отфильтрованный шум).',
            'h_start_minimized': 'ВКЛ — программа запускается сразу в трей (значки у часов) и сразу слушает, без большого окна. ВЫКЛ — сначала открывается маленькое окно с кнопками «Старт» и «Настройки». Применяется при следующем запуске.',
            'h_show_console': 'Консоль — это маленькое чёрное окно с технической информацией (логами) о том, что программа делает внутри. Обычно она НЕ нужна. Включай только если что-то сломалось и тебя попросили прислать логи: тогда при запуске откроется чёрное окно, откуда можно скопировать написанное. ВЫКЛ — программа работает тихо в трее. Применяется при следующем запуске.',
            'h_print_terminal': 'Писать ли эти технические подробности в чёрное окно консоли. Имеет смысл, только если выше включено «Показывать консоль» — иначе писать некуда. Оставь как есть, если не отлаживаешь.',
            'h_hide_status': 'Не показывать маленькую плавающую панель (микрофон + Пауза/Отмена) во время диктовки.',
            'h_classic_meter': 'Маленькие зелёные полоски на панели записи, которые дёргаются, когда микрофон тебя слышит. В полном (Pro) виде они есть всегда. Включи — и они будут видны и в простом виде (когда зелёный кружок выключен). Удобно проверять, что голос ловится.',
            'h_unsent_keep': 'Сколько последних записей хранить как бэкап. Каждая запись сохраняется и НЕ удаляется после вставки — если распознавание вернуло не то, можно переслать .wav заново. Хранятся только новейшие N. 0 — не хранить.',
            'h_transcribe_passes': 'Только для облачного API: сколько проходов распознавания идут параллельно (половина с промптом, половина без); берётся самый чистый и полный вариант. Больше проходов — надёжнее, но дороже по API. 1–6, по умолчанию 2. Локальные модели всегда работают в один проход.',
            'h_request_timeout': 'Только для облачного API: сколько секунд ждать ответа сервера, прежде чем считать, что он не отвечает. Нормальная надиктовка возвращается за 2–4 сек; в статус-баре будет видно, кто не ответил — прокси или API. По умолчанию 60.',
            'h_theme': 'Светлые или тёмные цвета плавающего статус-бара. Можно также переключить кружком на самом баре.',
            'h_trailing': 'Что добавлять в конце каждой надиктованной фразы. «Пробел» — продолжать на той же строке. «Точка» — гарантированно поставить точку. Варианты с переносом/пустой строкой ещё и переводят следующую фразу на новую строку — удобно для заметок в стиле чата.',
        },
    }
