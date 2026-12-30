# -*- coding: utf-8 -*-
"""In-app quick guide: shown on first launch and from the tray menu.

A frameless card matching the Settings window (same palette, rounded corners,
title bar drag), with an RU/EN switch and a scrollable rich-text description of
the status-bar buttons, tray menu and settings.  Purely informational; never
blocks dictation and never touches the network.
"""
import os
import sys

from PySide6.QtCore import Qt, Signal, QRectF, QTimer
from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QPainterPath, QPixmap
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QTextBrowser,
                               QHBoxLayout, QVBoxLayout)

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils import (ConfigManager, APP_NAME, APP_VERSION, clipboard_history_enabled,
                   open_clipboard_settings)

INK = '#404040'
INK_SOFT = '#6b7079'
INK_FAINT = '#9aa0ab'
ACCENT = '#6a82f5'
ACC_A = '#5a93ff'
ACC_B = '#7b6cff'
M = 18
CARD_W = 800
CARD_H = 690
TITLE_H = 58
FOOTER_H = 62
WIN_W = CARD_W + 2 * M
WIN_H = CARD_H + 2 * M


_RU_HTML = """
<style>
  body { font-family: 'Segoe UI', Arial, sans-serif; color: #414858; font-size: 13px; }
  h2 { color: #2c2f36; font-size: 15px; margin-top: 16px; margin-bottom: 4px; }
  p { margin-top: 3px; margin-bottom: 6px; }
  li { margin-bottom: 5px; }
  b { color: #2c2f36; }
  .dim { color: #7a8290; }
  .accent { color: #4a63d8; font-weight: 600; }
  .warn { color: #b96a00; font-weight: 600; }
</style>
<p>Короткая шпаргалка по Skyslamp Whisper. Полные настройки — в <b>Настройки</b>, а эта справка всегда доступна по правому клику на значок в трее: <b>Справка</b>.</p>
<!--CLIPBOARD-->

<h2>Как диктовать</h2>
<ol>
  <li>Нажмите горячую клавишу (по умолчанию — <b>средняя кнопка мыши</b>; меняется в <b>Настройки → Запись</b>).</li>
  <li>Говорите. Запись сама остановится после паузы (~2 секунды) — или нажмите клавишу ещё раз (режим зависит от настройки «Режим записи»).</li>
  <li>Распознанный текст вставится в активное окно и <b>останется в буфере обмена</b> — его можно вставить ещё раз.</li>
  <li>Последние записи сохраняются в <b>unsent_recordings</b>, а тексты — в <b>history.jsonl</b>; в трее есть «История диктовок».</li>
</ol>

<h2>Кнопки на статус-баре</h2>
<ul>
  <li><b>PRO (зелёная/серая точка слева)</b> — переключает полный и <b>упрощённый вид</b> панели. В упрощённом остаются только переключатель темы, крестик и кнопки Пауза/Отмена.</li>
  <li><b>Динамик</b> — звуковые сигналы <b>вкл/выкл</b> (общий выключатель). Отдельные сигналы и громкость — в <b>Настройки → Звук</b>.</li>
  <li><b>RU / EN</b> — язык результата: <b>RU</b> — писать на языке, на котором говорите; <b>EN</b> — перевести речь на английский. <span class="warn">Перевод EN работает через облачный API или локальную модель Whisper large-v3-turbo</span>. Если локальная модель для перевода ещё не скачана, кнопка подсвечивается и предлагает её скачать; GigaAM, Parakeet и Qwen3-ASR только транскрибируют.</li>
  <li><b>Кружок-тема</b> — переключить светлую/тёмную тему статус-бара.</li>
  <li><b>Папка</b> — <b>выбрать аудиофайл</b> (WAV/FLAC/OGG/MP3) и распознать его; диалог открывается в папке сохранённых записей.</li>
  <li><b>resend last</b> — <b>заново распознать последнюю сохранённую запись</b> и вставить результат. Пригодится, если распознавание обрезалось или вышло неудачным; файл не удаляется.</li>
  <li><b>Пауза / Отмена</b> — приостановить запись (и продолжить) или сбросить текущую запись и распознавание. <b>×</b> — закрыть панель и отменить сессию.</li>
  <li><b>Полоски уровня</b> — живой уровень микрофона: двигаются, когда вас слышно. Если стоят на месте — проверьте микрофон в <b>Настройки → Звук</b>.</li>
  <li><b>Цифры в кружках (● 1 / ○ 2)</b> в Pro-режиме — несколько диктовок подряд: красная — ещё пишется, синяя — уже распознаётся; вставка идёт по порядку номеров.</li>
</ul>
<p class="dim">Наведите курсор на любую кнопку — подсказка появится быстро (задержка уменьшена).</p>

<h2>Меню в трее (правый клик по значку)</h2>
<ul>
  <li><b>Skyslamp Whisper — главное окно</b> — маленькое окно с кнопками Старт/Настройки.</li>
  <li><b>Настройки</b> — все параметры приложения.</li>
  <li><b>Справка</b> — открыть это окно в любой момент (и при первом запуске оно показывается само).</li>
  <li><b>История диктовок</b> — последние фразы; клик по записи копирует её в буфер обмена, внизу можно очистить историю.</li>
  <li><b>Выход</b> — полностью закрыть программу.</li>
</ul>

<h2>Настройки — что где</h2>
<ul>
  <li><b>Модель</b> — локальные нейросети (по умолчанию <b>GigaAM v4</b>, русский + английский) или облачный API. Кнопка «Скачать» загружает модель с проверкой SHA-256; под названием показаны память (VRAM/ОЗУ) и скорость, а строка «Железо» показывает ваши GPU/CPU. Если VRAM не хватает, приложение само переходит на CPU.</li>
  <li><b>API</b> — необязательный облачный бэкенд (Groq / OpenAI / совместимый сервер), ключ хранится в <b>API_KEY.txt</b> рядом с программой; там же промпты и <b>личный словарь терминов</b>: <span class="accent">TypeScript, клауд=Claude, опенкод=OpenCode</span>. Словарь работает со всеми моделями и стоит ~0 мс.</li>
  <li><b>Запись</b> — горячая клавиша, режим записи (пауза / повторное нажатие / удержание / непрерывно), частота, длительность тишины, минимальная длительность.</li>
  <li><b>Постобработка</b> — что добавлять в конце фразы (пробел, точка, перенос), регистр, способ вставки (буфер обмена или посимвольный ввод).</li>
  <li><b>Звук</b> — микрофон и уровень, общий выключатель звуков, громкость и отдельные сигналы с кнопкой ▶. По умолчанию включены: старт записи, вставка текста и отмена; «начало распознавания», пауза, конец записи и «ничего не распознано» — выключены.</li>
  <li><b>Прочее</b> — старт в трее, консоль/логи, число резервных записей, число проходов API, таймаут, тема.</li>
</ul>

<h2>Первый запуск и скорость</h2>
<ul>
  <li>Первая диктовка после запуска/обновления драйвера может занять <b>10–20 секунд</b>: модель загружается в память и GPU компилирует шейдеры. Дальше распознавание занимает доли секунды. Приложение старается прогреть модель заранее в фоне.</li>
  <li>Модель можно скачать в <b>Настройки → Модель</b>; офлайн-сборка уже содержит GigaAM v4. На слабом железе выбирайте GigaAM v4/v3 — они самые лёгкие (~0,5 ГБ VRAM/ОЗУ).</li>
  <li>Если текст не распознался: проверьте микрофон и полоски уровня, нажмите <b>resend last</b> или выберите сохранённый файл кнопкой-папкой.</li>
</ul>
"""

_EN_HTML = """
<style>
  body { font-family: 'Segoe UI', Arial, sans-serif; color: #414858; font-size: 13px; }
  h2 { color: #2c2f36; font-size: 15px; margin-top: 16px; margin-bottom: 4px; }
  p { margin-top: 3px; margin-bottom: 6px; }
  li { margin-bottom: 5px; }
  b { color: #2c2f36; }
  .dim { color: #7a8290; }
  .accent { color: #4a63d8; font-weight: 600; }
  .warn { color: #b96a00; font-weight: 600; }
</style>
<p>Quick guide to Skyslamp Whisper. Full options live in <b>Settings</b>; this guide is always available from the tray icon's right-click menu: <b>Справка</b>.</p>
<!--CLIPBOARD-->

<h2>How to dictate</h2>
<ol>
  <li>Press the activation key (default: <b>middle mouse button</b>; change it in <b>Settings → Recording</b>).</li>
  <li>Speak. Recording stops by itself after a pause (~2 s) or when you press the key again (depending on the recording mode).</li>
  <li>The text is pasted into the active window and <b>stays on the clipboard</b>.</li>
  <li>Recent recordings are kept in <b>unsent_recordings</b>, transcriptions in <b>history.jsonl</b>; see «История диктовок» in the tray.</li>
</ol>

<h2>Status bar buttons</h2>
<ul>
  <li><b>PRO (green/grey dot)</b> — toggles the full bar and the <b>simple view</b> (theme, close, Pause/Cancel only).</li>
  <li><b>Speaker</b> — sound cues on/off (master switch). Individual cues and volume: <b>Settings → Sounds</b>.</li>
  <li><b>RU / EN</b> — output mode: <b>RU</b> transcribes what you speak; <b>EN</b> translates speech to English. <span class="warn">EN translation uses the cloud API or the local Whisper large-v3-turbo model</span>: if the local translation model is not downloaded yet, the button is highlighted and offers to download it; GigaAM, Parakeet and Qwen3-ASR only transcribe.</li>
  <li><b>Theme circle</b> — switch the status bar between light and dark.</li>
  <li><b>Folder</b> — <b>choose an audio file</b> (WAV/FLAC/OGG/MP3) and transcribe it.</li>
  <li><b>resend last</b> — <b>transcribe the last saved recording again</b> and paste the result (useful if a take was cut off or wrong).</li>
  <li><b>Pause / Cancel</b> — pause/resume recording or drop the current take. <b>×</b> closes the bar and cancels.</li>
  <li><b>Level bars</b> — live microphone level; if they do not move, check the mic in <b>Settings → Sounds</b>.</li>
  <li><b>Numbered pills (● 1 / ○ 2)</b> in Pro mode — pipelined takes: red = recording, blue = transcribing; results are inserted in order.</li>
</ul>

<h2>Tray menu (right click)</h2>
<ul>
  <li><b>Main window</b>, <b>Settings</b>, <b>Справка</b> (this window; also shown on first launch).</li>
  <li><b>История диктовок</b> — recent transcriptions; click one to copy it back to the clipboard, or clear the history.</li>
  <li><b>Exit</b> — quit the app completely.</li>
</ul>

<h2>Settings at a glance</h2>
<ul>
  <li><b>Model</b> — local models (default <b>GigaAM v4</b>, Russian + English) or cloud API. Download with SHA-256 verification; each card shows memory (VRAM/RAM) and speed; the «Hardware» line shows your GPU/CPU. Falls back to CPU automatically if VRAM is insufficient.</li>
  <li><b>API</b> — optional Groq / OpenAI / compatible server; key in <b>API_KEY.txt</b>; prompts and the <b>personal glossary</b>: <span class="accent">TypeScript, клауд=Claude, опенкод=OpenCode</span> (works with every model, ~0 ms).</li>
  <li><b>Recording</b> — hotkey, mode, sample rate, silence duration, minimum duration.</li>
  <li><b>Post-processing</b> — ending punctuation, capitalization, paste method.</li>
  <li><b>Sounds</b> — microphone + level, master switch, volume, per-event toggles with ▶ preview. Defaults on: recording start, text inserted, cancel.</li>
  <li><b>Misc</b> — start in tray, console/logs, backup count, API passes, timeout, theme.</li>
</ul>

<h2>First launch and speed</h2>
<p>The first dictation after launch or a GPU driver update can take <b>10–20 seconds</b> (model load + shader compilation); afterwards recognition takes a fraction of a second. The app prewarms the model in the background when possible.</p>
"""


class HelpWindow(QWidget):
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.lang = ConfigManager.get_config_value('misc', 'ui_language') or 'ru'
        self._drag = None
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setWindowTitle(f'{APP_NAME} — инструкция')
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)
        self.setStyleSheet(self._qss())
        self._build()
        self.setLang(self.lang, persist=False)

    @staticmethod
    def _qss():
        return f"""
        QLabel#helpTitle {{ color:#2c2f36; font-size:15px; font-weight:700; background:transparent; }}
        QLabel#helpSub {{ color:{INK_FAINT}; font-size:11px; font-weight:600; background:transparent; }}
        QLabel#helpFoot {{ color:{INK_SOFT}; font-size:11.5px; background:transparent; }}
        QPushButton#winclose {{ border:none; border-radius:8px; background:transparent; color:{INK_FAINT}; font-size:14px; font-weight:600; }}
        QPushButton#winclose:hover {{ background:#e0483d; color:#fff; }}
        QPushButton#ghost {{ background:#fff; border:1px solid rgba(40,44,56,0.16); border-radius:10px; padding:0 18px; color:{INK_SOFT}; font-size:13px; font-weight:600; }}
        QPushButton#ghost:hover {{ border-color:{INK_FAINT}; color:{INK}; }}
        QPushButton#primary {{ border:none; border-radius:10px; padding:0 24px; color:#fff; font-size:13px; font-weight:600;
            background:qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {ACC_A}, stop:1 {ACC_B}); }}
        QTextBrowser#helpBody {{ background:transparent; border:none; padding:2px 6px 2px 2px;
            color:#414858; font-family:'Segoe UI', Arial, sans-serif; font-size:13px; }}
        QScrollBar:vertical {{ width:8px; background:transparent; margin:2px; }}
        QScrollBar::handle:vertical {{ background:rgba(64,72,92,0.28); border-radius:4px; min-height:24px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
        """

    def _build(self):
        # title bar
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
        self._title = QLabel()
        self._title.setObjectName('helpTitle')
        self._sub = QLabel()
        self._sub.setObjectName('helpSub')
        titlecol.addWidget(self._title)
        titlecol.addWidget(self._sub)
        h.addLayout(titlecol)
        h.addStretch(1)

        self.lang_box = QWidget()
        self.lang_box.setObjectName('langbox')
        self.lang_box.setStyleSheet('QWidget#langbox { background:rgba(64,72,92,0.08); border-radius:9px; }')
        lh = QHBoxLayout(self.lang_box)
        lh.setContentsMargins(3, 3, 3, 3)
        lh.setSpacing(2)
        self.lang_ru = QPushButton('RU')
        self.lang_en = QPushButton('EN')
        for b, code in ((self.lang_ru, 'ru'), (self.lang_en, 'en')):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _c=False, x=code: self.setLang(x))
            lh.addWidget(b)
        h.addWidget(self.lang_box, 0, Qt.AlignVCenter)
        close = QPushButton('✕')
        close.setObjectName('winclose')
        close.setFixedSize(30, 30)
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.close)
        h.addWidget(close, 0, Qt.AlignVCenter)

        # body
        self.body = QTextBrowser(self)
        self.body.setObjectName('helpBody')
        self.body.setGeometry(M + 14, M + TITLE_H + 8, CARD_W - 28, CARD_H - TITLE_H - FOOTER_H - 16)
        self.body.setFrameShape(QTextBrowser.NoFrame)
        self.body.setOpenExternalLinks(False)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.document().setDocumentMargin(4)
        self.body.anchorClicked.connect(self._on_anchor)

        # footer
        foot = QWidget(self)
        foot.setGeometry(M, M + CARD_H - FOOTER_H, CARD_W, FOOTER_H)
        fh = QHBoxLayout(foot)
        fh.setContentsMargins(22, 10, 22, 14)
        fh.setSpacing(10)
        self._foot_lbl = QLabel()
        self._foot_lbl.setObjectName('helpFoot')
        self._foot_lbl.setWordWrap(True)
        fh.addWidget(self._foot_lbl, 1)
        self.clip_btn = None
        if sys.platform.startswith('win'):
            self.clip_btn = QPushButton()
            self.clip_btn.setObjectName('ghost')
            self.clip_btn.setCursor(Qt.PointingHandCursor)
            self.clip_btn.setFixedHeight(36)
            self.clip_btn.clicked.connect(self._open_clipboard_settings)
            fh.addWidget(self.clip_btn, 0, Qt.AlignVCenter)
        self.ok_btn = QPushButton()
        self.ok_btn.setObjectName('primary')
        self.ok_btn.setCursor(Qt.PointingHandCursor)
        self.ok_btn.setFixedHeight(36)
        self.ok_btn.clicked.connect(self.close)
        fh.addWidget(self.ok_btn, 0, Qt.AlignVCenter)

    def setLang(self, lang, persist=True):
        if lang not in ('ru', 'en'):
            lang = 'ru'
        self.lang = lang
        if persist:
            try:
                ConfigManager.set_config_value(lang, 'misc', 'ui_language')
                ConfigManager.save_config()
            except Exception:
                pass
        for b, code in ((self.lang_ru, 'ru'), (self.lang_en, 'en')):
            active = (code == lang)
            b.setStyleSheet(
                'QPushButton{border:none; border-radius:7px; padding:0 11px; font-size:11px; font-weight:700; '
                + ('background:#fff; color:#3a3f7a;' if active else f'background:transparent; color:{INK_SOFT};')
                + '}')
        if lang == 'ru':
            self._title.setText(f'{APP_NAME} — справка')
            self._sub.setText(f'версия {APP_VERSION} · инструкция и шпаргалка по кнопкам')
            self._foot_lbl.setText('Правый клик по значку в трее → «Справка» открывает это окно снова')
            self.ok_btn.setText('Понятно')
            if self.clip_btn is not None:
                self.clip_btn.setText('История буфера Windows')
                self.clip_btn.setToolTip('Открыть Параметры Windows → Система → Буфер обмена')
            self.body.setHtml(self._html(_RU_HTML, 'ru'))
        else:
            self._title.setText(f'{APP_NAME} — quick guide')
            self._sub.setText(f'version {APP_VERSION} · buttons and settings at a glance')
            self._foot_lbl.setText('Right-click the tray icon → “Справка” reopens this window')
            self.ok_btn.setText('Got it')
            if self.clip_btn is not None:
                self.clip_btn.setText('Windows clipboard history')
                self.clip_btn.setToolTip('Open Windows Settings → System → Clipboard')
            self.body.setHtml(self._html(_EN_HTML, 'en'))
        self.body.verticalScrollBar().setValue(0)

    @staticmethod
    def _clipboard_html(lang):
        """Dynamic callout: is Windows clipboard history enabled right now?"""
        enabled = clipboard_history_enabled()
        if lang == 'ru':
            if enabled is True:
                return ('<div style="background:#eaf7f0; border:1px solid #b9e2cd; padding:8px 10px; margin:8px 0;">'
                        '<b>История буфера обмена Windows: включена ✓</b><br>'
                        'Skyslamp оставляет каждую диктовку в буфере — нажмите <b>Win+V</b>, чтобы найти любой из последних текстов.</div>')
            if enabled is False:
                return ('<div style="background:#fff4e2; border:1px solid #f0d3a4; padding:8px 10px; margin:8px 0;">'
                        '<b>История буфера обмена Windows: выключена.</b> Skyslamp копирует каждую диктовку в буфер, '
                        'но без истории Windows хранит только последнюю. Включите: <b>Параметры → Система → Буфер обмена → '
                        'История буфера обмена</b> (или Win+V → «Включить»). '
                        '<a href="clipboard-settings" style="color:#3b5bdb; font-weight:600;">Открыть настройки Windows</a></div>')
            return ('<div style="background:#eef2ff; border:1px solid #c7d2fe; padding:8px 10px; margin:8px 0;">'
                    '<b>История буфера обмена Windows.</b> Skyslamp оставляет текст в буфере; включите историю '
                    '(Параметры → Система → Буфер обмена, или Win+V), чтобы все диктовки сохранялись.</div>')
        if enabled is True:
            return ('<div style="background:#eaf7f0; border:1px solid #b9e2cd; padding:8px 10px; margin:8px 0;">'
                    '<b>Windows clipboard history: ON ✓</b><br>Every transcription stays on the clipboard — press <b>Win+V</b> to recall recent ones.</div>')
        if enabled is False:
            return ('<div style="background:#fff4e2; border:1px solid #f0d3a4; padding:8px 10px; margin:8px 0;">'
                    '<b>Windows clipboard history: OFF.</b> Skyslamp copies each dictation to the clipboard, but Windows keeps only the last one. '
                    'Turn it on: <b>Settings → System → Clipboard → Clipboard history</b> (or Win+V → Turn on). '
                    '<a href="clipboard-settings" style="color:#3b5bdb; font-weight:600;">Open Windows Settings</a></div>')
        return ('<div style="background:#eef2ff; border:1px solid #c7d2fe; padding:8px 10px; margin:8px 0;">'
                '<b>Windows clipboard history.</b> Skyslamp keeps each result on the clipboard; enable history (Settings → System → Clipboard, or Win+V) to keep them all.</div>')

    def _html(self, template, lang):
        return template.replace('<!--CLIPBOARD-->', self._clipboard_html(lang))

    def _open_clipboard_settings(self):
        open_clipboard_settings()
        QTimer.singleShot(1200, self.reload_language)

    def _on_anchor(self, url):
        if 'clipboard-settings' in str(url.toString()):
            self._open_clipboard_settings()

    def reload_language(self):
        self.setLang(ConfigManager.get_config_value('misc', 'ui_language') or self.lang, persist=False)

    def show_and_raise(self):
        self.reload_language()
        center = QApplication.primaryScreen().availableGeometry().center()
        g = self.frameGeometry()
        g.moveCenter(center)
        self.move(g.topLeft())
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and M <= e.position().toPoint().y() <= M + TITLE_H:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and (e.buttons() & Qt.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def closeEvent(self, e):
        try:
            self.closed.emit()
        except Exception:
            pass
        super().closeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        card = QRectF(M, M, CARD_W, CARD_H)
        for i in range(M, 0, -4):
            a = int(10 * (1 - i / M)) + 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(35, 40, 55, a))
            p.drawRoundedRect(card.adjusted(-i, -i + 4, i, i + 4), 22, 22)
        path = QPainterPath()
        path.addRoundedRect(card, 18, 18)
        p.setClipPath(path)
        p.fillPath(path, QBrush(QColor(253, 253, 254, 250)))
        p.fillRect(QRectF(M, M, CARD_W, TITLE_H), QColor(64, 72, 92, 8))
        p.fillRect(QRectF(M, M + CARD_H - FOOTER_H, CARD_W, FOOTER_H), QColor(64, 72, 92, 8))
        p.setPen(QPen(QColor(40, 44, 56, 26), 1))
        y1 = M + TITLE_H
        y2 = M + CARD_H - FOOTER_H
        p.drawLine(int(M), int(y1), int(M + CARD_W), int(y1))
        p.drawLine(int(M), int(y2), int(M + CARD_W), int(y2))
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 130), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(card, 18, 18)
        p.end()
