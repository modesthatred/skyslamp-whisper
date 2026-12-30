import os
import sys
import time
import threading
from PySide6.QtCore import QObject, QProcess, QSharedMemory, QTimer, Signal
from PySide6.QtGui import QIcon, QAction
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox

from key_listener import KeyListener
from result_thread import (ResultThread, ResendThread,
                           ensure_recording_deps, ensure_transcription)
from ui.main_window import MainWindow
from ui.settings_window import SettingsWindow
from ui.status_window import StatusWindow
from input_simulation import InputSimulator
from utils import (ConfigManager, play_inserted, play_sound, prebuild_sounds,
                   list_journals, prune_journal, unsent_dir, log_error,
                   APP_NAME, APP_VERSION)
import history as history_store


class TakeOrderer:
    """Strict-order insert buffer for поточность (pipelined dictation): the user can start
    dictating take N+1 while take N is still transcribing, but results must be INSERTED in
    take order or the document turns into interleaved word salad. Pure Python (no Qt) so it
    is unit-testable. Rules:
      - deliver(seq, text) parks the text until every earlier take has inserted, then
        returns the ready-to-insert texts in order.
      - skip(seq) fills the slot of a take that will never deliver (too short / abandoned /
        crashed) with emptiness, so it can't dam the queue forever. Safe to call after a
        real deliver — it never overwrites a pending or already-inserted result.
      - drop_all() is Cancel: nothing older than "now" may ever insert.
      - maybe_reset() renumbers back to 1 once everything is quiet, so the on-bar take
        numbers stay small (П1..П3) instead of growing all session."""

    def __init__(self):
        self.last_started = 0   # seq of the most recently STARTED take
        self.insert_next = 1    # the only take allowed to insert now
        self.pending = {}       # seq -> text, waiting for its turn

    def start(self):
        self.last_started += 1
        return self.last_started

    def deliver(self, seq, text):
        if seq < self.insert_next:
            return []                     # stale (already inserted/skipped) — ignore
        self.pending[seq] = text or ''
        out = []
        while self.insert_next in self.pending:
            out.append(self.pending.pop(self.insert_next))
            self.insert_next += 1
        return out

    def skip(self, seq):
        if seq < self.insert_next or seq in self.pending:
            return []                     # already handled, or a real result is waiting
        return self.deliver(seq, '')

    def drop_all(self):
        self.pending.clear()
        self.insert_next = self.last_started + 1

    def idle(self):
        return not self.pending and self.insert_next == self.last_started + 1

    def maybe_reset(self, anything_active):
        if not anything_active and self.idle():
            self.last_started = 0
            self.insert_next = 1


class SkyslampWhisperApp(QObject):
    # Поточность UI updates MUST cross into the GUI thread via a signal. on_activation runs
    # in the pynput KEY-LISTENER thread; calling status_window.setThreads (QLabel.setText /
    # setVisible / update) directly from there froze the app dead in the first 0.54 build —
    # widgets may only be touched from the thread that owns them. Emitting this signal is
    # thread-safe from anywhere; the connection (made on the main thread at init) delivers
    # queued into the GUI thread.
    threadsChanged = Signal(list)
    # Linux: a middle click pastes the PRIMARY selection (any text selected anywhere) into the
    # field under the cursor. With the middle button as the record key that would drop a random
    # piece of text into the document on every take, so the selection is cleared on press and
    # release. Emitted from the key-listener thread, handled in the GUI thread (clipboard is GUI).
    clearPrimary = Signal()
    # Local model is missing when a dictation (or resend) is requested: ask the
    # GUI thread to offer downloading it. Emitted from key-listener threads with
    # the model id that is needed (selected model, or the EN translate model).
    modelNeeded = Signal(str)

    def __init__(self):
        """
        Initialize the application, opening settings window if no configuration file is found.
        """
        super().__init__()
        # Uncaught Python exceptions must land in the persistent error log + console —
        # a silent process death is otherwise undebuggable. Qt-level fatals (qFatal)
        # can't be caught, but they print to the console on their way out; this covers
        # the Python side.
        def _excepthook(t, v, tb):
            import traceback
            try:
                log_error('uncaught', v)
            except Exception:
                pass
            traceback.print_exception(t, v, tb)
        sys.excepthook = _excepthook
        # Native-level crash tracebacks (access violations etc.) go to a file that
        # SURVIVES the process — the console dies with the app, so it can't be the only
        # witness. logs/faulthandler.log next to the exe.
        try:
            import faulthandler
            os.makedirs('logs', exist_ok=True)
            self._fh_file = open(os.path.join('logs', 'faulthandler.log'), 'a', buffering=1, encoding='utf-8', errors='replace')
            faulthandler.enable(file=self._fh_file)
        except Exception:
            pass
        self.app = QApplication(sys.argv)
        self.app.setApplicationName(APP_NAME)
        self.app.setApplicationDisplayName(APP_NAME)
        # A clean-but-unexpected quit (e.g. a stray WM_QUIT) leaves a trace too.
        self.app.aboutToQuit.connect(lambda: ConfigManager.console_print('[flow] aboutToQuit — приложение завершается'))

        # Single-instance guard. With start-in-tray there is no visible window, so a
        # second launch (or an older version left running in the tray) would silently
        # double-hook the activation key and record / insert / play sounds twice.
        self._single_instance = QSharedMemory('SkyslampWhisper_SingleInstance', self.app)
        # Linux/Unix: a System V shared-memory segment OUTLIVES an owner that died without
        # running destructors (crash, kill, end of the desktop session). Without this
        # attach+detach the next launch found the stale segment, said «уже запущен» and
        # quit — the app could not be started again until reboot. attach()+detach()
        # releases a segment nobody is attached to; a REAL running instance keeps it, so
        # create() below still fails for a genuine second launch. No-op on Windows.
        if self._single_instance.attach():
            self._single_instance.detach()
        if not self._single_instance.create(1):
            # Already running: CLOSE the PyInstaller boot splash first, otherwise the frozen
            # "ЗАПУСК" splash stays on screen ON TOP of this (invisible-behind) dialog — the
            # user sees a hung launch they can't dismiss or exit. Close splash, then inform+exit.
            self._close_splash()
            QMessageBox.information(
                None, APP_NAME,
                f'{APP_NAME} уже запущен — ищите значок рядом с часами (в трее).'
            )
            sys.exit(0)

        self.app.setWindowIcon(QIcon(os.path.join('assets', 'app-icon.png')))
        # This is a tray-resident app: do NOT quit when the last window closes.
        # The main window hides itself after Start, so closing the Settings window
        # would otherwise terminate the whole app. We exit only explicitly (tray Exit,
        # closing the main window, or restart_app).
        self.app.setQuitOnLastWindowClosed(False)

        ConfigManager.initialize()
        self.clearPrimary.connect(self._clear_primary_selection)
        self.modelNeeded.connect(self._offer_model_download)
        self._model_offer_open = False
        self._model_offer_after = None
        self._pending_model_offer = False
        self._pending_en_after_download = False
        self._return_lang = 'ru'
        self._prewarm_done = False
        self._prewarm_timer = None
        self._prewarm_watch_ticks = 0
        self.help_window = None
        self._apply_console_visibility()
        prebuild_sounds()           # preload + fade all cue melodies so the first play is instant

        self.settings_window = SettingsWindow()
        self.settings_window.settings_closed.connect(self.on_settings_closed)
        self.settings_window.settings_saved.connect(self.apply_settings)
        self.settings_window.key_recording_started.connect(self._pause_key_listener)
        self.settings_window.key_recording_finished.connect(self._resume_key_listener)

        if ConfigManager.config_file_exists():
            self.initialize_components()
        else:
            print('No valid configuration file found. Opening settings window...')
            self.settings_window.show()

        # The UI (tray / window) is ready now → close the PyInstaller boot splash. The
        # heavy transcription stack keeps loading in the background warm-up thread.
        self._close_splash()
        # Startup flow, never blocking launch:
        #   1) first run -> Справка (help guide) once;
        #   2) missing local model -> offer download;
        #   3) Windows clipboard history off -> one-time tip with a Settings link.
        self._pending_model_offer = self._local_mode() and not self._local_model_installed()
        if not bool(ConfigManager.get_config_value('misc', 'help_shown')):
            QTimer.singleShot(700, self._show_first_run_help)
        elif self._pending_model_offer:
            self._pending_model_offer = False
            QTimer.singleShot(1200, lambda: self._offer_model_download(
                self._needed_local_model_id(), after=self._maybe_offer_clipboard_history))
        else:
            QTimer.singleShot(1500, self._maybe_offer_clipboard_history)

    @staticmethod
    def _close_splash():
        """Close the PyInstaller native boot splash, if this is a frozen build that has one.
        Harmless no-op when running from source (pyi_splash only exists in the frozen exe)."""
        if '_PYI_SPLASH_IPC' not in os.environ:   # build without a splash (Linux) / from source
            return
        try:
            import pyi_splash
            pyi_splash.close()
        except Exception:
            pass

    def _warmup_heavy(self):
        """Import the lazily-deferred heavy deps NOW, in the background, so the first
        recording doesn't pay the import cost. In local mode also load the selected GGUF
        model and run one silent pass (GPU kernel warm-up). All errors swallowed — a
        warm-up failure must never crash startup; the first record would just retry."""
        try:
            ensure_recording_deps()
            ensure_transcription()
        except Exception:
            pass
        try:
            if self._local_mode() and self._local_model_installed():
                import local_models
                local_models.prewarm()
                self._prewarm_done = True
        except Exception:
            pass

    # ---------------- local model helpers ----------------
    def _arm_model_watch(self):
        """If the app starts before the model file is unpacked/downloaded, keep checking
        briefly and prewarm it automatically the moment it appears (so the first real
        dictation never pays the cold model/GPU-kernel cost)."""
        try:
            if not self._local_mode() or self._local_model_installed():
                return
            if self._prewarm_timer is None:
                self._prewarm_timer = QTimer(self)
                self._prewarm_timer.setInterval(2000)
                self._prewarm_timer.timeout.connect(self._watch_for_model)
            self._prewarm_watch_ticks = 90      # 3 minutes
            self._prewarm_timer.start()
        except Exception:
            pass

    def _watch_for_model(self):
        try:
            self._prewarm_watch_ticks -= 1
            if self._prewarm_watch_ticks <= 0 or not self._local_mode():
                if self._prewarm_timer is not None:
                    self._prewarm_timer.stop()
                return
            if not self._local_model_installed():
                return
            if self._prewarm_timer is not None:
                self._prewarm_timer.stop()
            if self._prewarm_done:
                return

            def work():
                try:
                    import local_models
                    local_models.prewarm()
                except Exception:
                    pass
                finally:
                    self._prewarm_done = True

            threading.Thread(target=work, daemon=True).start()
        except Exception:
            pass

    @staticmethod
    def _local_mode():
        try:
            return not bool(ConfigManager.get_config_value('model_options', 'use_api'))
        except Exception:
            return True

    def _needed_local_model_id(self):
        """Model required for the current output mode: EN -> Whisper turbo, RU -> selected."""
        try:
            import local_models
            if getattr(self, '_return_lang', 'ru') == 'en':
                return local_models.translation_model_id()
            return local_models.selected_model_id()
        except Exception:
            return ''

    def _local_model_installed(self, model_id=None):
        try:
            import local_models
            mid = model_id or self._needed_local_model_id()
            return bool(mid) and local_models.is_installed(mid)
        except Exception:
            return False

    # ---------------- Help guide (Справка) + first-run / clipboard tips ----------------
    def _show_first_run_help(self):
        try:
            ConfigManager.set_config_value(True, 'misc', 'help_shown')
            ConfigManager.save_config()
        except Exception:
            pass
        self.show_help()

    def show_help(self):
        """Open the Help window (tray → Справка, or first launch)."""
        try:
            if self.help_window is None:
                from ui.help_window import HelpWindow
                self.help_window = HelpWindow()
                self.help_window.closed.connect(self._on_help_closed)
            self.help_window.show_and_raise()
        except Exception as e:
            ConfigManager.console_print(f'[help] could not open guide: {e}')

    def _on_help_closed(self):
        if self._pending_model_offer:
            self._pending_model_offer = False
            if self._local_mode():
                mid = self._needed_local_model_id()
                QTimer.singleShot(350, lambda: self._offer_model_download(
                    mid, after=self._maybe_offer_clipboard_history))
                return
        QTimer.singleShot(350, self._maybe_offer_clipboard_history)

    def _maybe_offer_clipboard_history(self):
        """One-time Windows-style tip: enable clipboard history so all dictations
        remain available via Win+V (with a button that opens Windows Settings)."""
        try:
            if not sys.platform.startswith('win'):
                return
            if bool(ConfigManager.get_config_value('misc', 'clipboard_history_offered')):
                return
            import utils as _utils
            enabled = _utils.clipboard_history_enabled()
            if enabled is not False:
                if enabled is True:
                    ConfigManager.set_config_value(True, 'misc', 'clipboard_history_offered')
                    try:
                        ConfigManager.save_config()
                    except Exception:
                        pass
                return
            ConfigManager.set_config_value(True, 'misc', 'clipboard_history_offered')
            try:
                ConfigManager.save_config()
            except Exception:
                pass
            box = QMessageBox()
            box.setWindowTitle(f'{APP_NAME} — история буфера обмена')
            try:
                box.setWindowIcon(QIcon(os.path.join('assets', 'app-icon.png')))
            except Exception:
                pass
            box.setIcon(QMessageBox.Information)
            box.setText('Skyslamp сохраняет каждую диктовку в буфер обмена.\n'
                        'Включите историю буфера обмена Windows, чтобы все последние тексты '
                        'были под рукой (Win+V).')
            box.setInformativeText('Сейчас история выключена. Это включается в Параметры → '
                                   'Система → Буфер обмена → История буфера обмена.')
            btn_open = box.addButton('Открыть настройки Windows', QMessageBox.AcceptRole)
            box.addButton('Позже', QMessageBox.RejectRole)
            box.setDefaultButton(btn_open)
            box.exec()
            if box.clickedButton() is btn_open:
                _utils.open_clipboard_settings()
        except Exception as e:
            ConfigManager.console_print(f'[clipboard] offer failed: {e}')

    def _run_model_offer_after(self):
        cb = getattr(self, '_model_offer_after', None)
        self._model_offer_after = None
        if cb is not None:
            QTimer.singleShot(450, cb)

    def _offer_model_download(self, model_id=None, after=None):
        """Offer to download a missing local model (GUI thread).

        model_id=None -> the model needed for the current mode; ``after`` is an
        optional callback run once the dialog has been dismissed.
        """
        if getattr(self, '_model_offer_open', False):
            if after is not None:
                QTimer.singleShot(450, after)
            return
        self._model_offer_after = after
        try:
            import local_models
            mid = model_id or self._needed_local_model_id() or local_models.selected_model_id()
            info = local_models.get_model(mid)
        except Exception:
            self._run_model_offer_after()
            return
        if local_models.is_installed(mid):
            self._run_model_offer_after()
            return
        self._model_offer_open = True
        try:
            is_translate = (mid == local_models.translation_model_id())
            box = QMessageBox()
            box.setWindowTitle(f'{APP_NAME} — ' + ('перевод на английский' if is_translate else 'локальная модель'))
            try:
                box.setWindowIcon(QIcon(os.path.join('assets', 'app-icon.png')))
            except Exception:
                pass
            box.setIcon(QMessageBox.Question)
            if is_translate:
                box.setText(f'Для перевода на английский (режим EN) нужна локальная модель '
                            f'{info.name} (≈ {info.size_mb} МБ).')
                box.setInformativeText(
                    'Она может работать вместе с обычной моделью: в режиме RU используется '
                    'выбранная модель, в EN — эта. Скачать её сейчас?')
            else:
                box.setText(f'Для локальной диктовки нужна модель {info.name} (≈ {info.size_mb} МБ).')
                box.setInformativeText(
                    'Скачать её сейчас? Модель работает на этом компьютере; интернет нужен '
                    'только для загрузки. Позже её можно выбрать или сменить в Настройках → Модель.')
            btn_dl = box.addButton(f'Скачать {info.name}', QMessageBox.AcceptRole)
            btn_set = box.addButton('Открыть настройки', QMessageBox.ActionRole)
            box.addButton('Позже', QMessageBox.RejectRole)
            box.setDefaultButton(btn_dl)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_dl:
                if is_translate:
                    self._pending_en_after_download = True
                self.settings_window.show_and_raise()
                self.settings_window.open_model_tab_and_download(mid)
            elif clicked is btn_set:
                self.settings_window.show_and_raise()
                self.settings_window.open_model_tab()
        except Exception as e:
            ConfigManager.console_print(f'[local] model offer failed: {e}')
        finally:
            self._model_offer_open = False
            self._run_model_offer_after()

    def _apply_console_visibility(self):
        """Show or hide the log console to match misc.show_console — applied at
        startup AND live on Save (no restart needed). The .exe is built windowed, so
        we allocate a real console with AllocConsole and route stdout/stderr to it."""
        try:
            want = bool(ConfigManager.get_config_value('misc', 'show_console'))
            import ctypes
            kernel32 = ctypes.windll.kernel32
            has_console = kernel32.GetConsoleWindow() != 0
            if want and not has_console:
                kernel32.AllocConsole()
                import flowlog
                sys.stdout = flowlog.wrap(open('CONOUT$', 'w', buffering=1, encoding='utf-8', errors='replace'))
                sys.stderr = flowlog.wrap(open('CONOUT$', 'w', buffering=1, encoding='utf-8', errors='replace'))
                try:
                    kernel32.SetConsoleTitleW(f'{APP_NAME} — console / логи')
                except Exception:
                    pass
                print(f'=== {APP_NAME} console (show_console=on). Здесь видны логи. ===')
            elif not want and has_console:
                try:
                    import flowlog
                    sys.stdout = flowlog.wrap(open(os.devnull, 'w'))
                    sys.stderr = flowlog.wrap(open(os.devnull, 'w'))
                except Exception:
                    pass
                kernel32.FreeConsole()
        except Exception:
            pass

    def initialize_components(self):
        """
        Initialize the components of the application.
        """
        self.input_simulator = InputSimulator()

        self.key_listener = KeyListener()
        self.key_listener.add_callback("on_activate", self.on_activation)
        self.key_listener.add_callback("on_deactivate", self.on_deactivation)

        # Local GGUF models are loaded lazily by local_models (background warm-up below);
        # the API client is lazy too, so startup stays fast in either backend.
        self.result_thread = None
        # Threads abandoned mid-run (Cancel / resend / file-pick) are parked here until
        # they actually finish. Dropping the only Python reference to a still-running
        # QThread makes PySide6 destroy the underlying C++ QThread mid-run, which Qt
        # treats as fatal ('QThread: Destroyed while thread is still running') and ABORTS
        # the whole process. (Under PyQt5 the GC timing happened to hide this; PySide6
        # surfaces it — Cancel was killing the app.) Reaped on each thread's finished
        # signal in _abandon_thread.
        self._abandoned_threads = set()
        # Поточность: takes that finished RECORDING but are still transcribing in the
        # background, so the user can already dictate the next piece. seq -> ResultThread
        # (a strong ref — see the QThread note above). Insert order is enforced by
        # self._orderer; the status bar shows these as the thread-strip.
        self._transcribing = {}
        self._orderer = TakeOrderer()
        # While the file-picker dialog is open, finished background takes must NOT
        # typewrite — the paste would land in the DIALOG's filename field. They queue
        # here and flush right after the dialog closes.
        self._file_dialog_open = False
        self._deferred_inserts = []
        # Output language for dictation, flipped by the status-bar RU/EN switch:
        # 'ru' = transcribe the spoken language, 'en' = translate the speech to English.
        self._return_lang = ConfigManager.get_config_value('misc', 'return_language') or 'ru'
        self._last_unsent_dir = None   # folder of the most recent kept recording
        self._last_empty_balloon = 0.0  # monotonic ts of the last "nothing recognised" balloon (throttle)
        self._target_hwnd = None        # window that had focus when recording started (for resend paste)

        self.main_window = MainWindow()
        self.main_window.openSettings.connect(self.settings_window.show_and_raise)
        self.main_window.startListening.connect(self.key_listener.start)
        self.main_window.closeApp.connect(self.exit_app)

        if not ConfigManager.get_config_value('misc', 'hide_status_window'):
            self.status_window = StatusWindow()
            # Connect the persistent status-bar controls once (not per recording,
            # which would stack duplicate slots).
            self.status_window.closeSignal.connect(self.cancel_session)
            self.status_window.cancelSignal.connect(self.cancel_session)
            self.status_window.pauseSignal.connect(self.toggle_pause)
            self.status_window.resendSignal.connect(self.on_resend_last)
            self.status_window.pickFileSignal.connect(self.on_pick_file)
            self.status_window.langToggleSignal.connect(self.on_lang_toggle)
            self.status_window.langModelNeeded.connect(self._on_lang_model_needed)
            # Queued bridge into the GUI thread for the поточность strip/badge (see the
            # threadsChanged declaration for why this MUST NOT be a direct call).
            self.threadsChanged.connect(self.status_window.setThreads)

        self.create_tray_icon()
        self._show_startup_warnings()
        self._recover_unsent_on_startup()
        if ConfigManager.get_config_value('misc', 'start_minimized'):
            # Go straight to the tray and start listening immediately, without
            # showing the big Start/Settings window. The window is still reachable
            # from the tray menu ("Skyslamp Whisper").
            self.key_listener.start()
        else:
            self.main_window.show()

        # Now that the tray + key listener are up (app is usable), warm the heavy
        # lazily-deferred imports in the background so the first dictation is instant.
        threading.Thread(target=self._warmup_heavy, daemon=True).start()
        # Unpacking a fresh zip can finish after the .exe is already launched; in that
        # case the startup warm-up saw no model.  Watch for it and prewarm when ready.
        QTimer.singleShot(100, self._arm_model_watch)

    @staticmethod
    def _check_pyside_emit_leak():
        """Measure, not assume: does Signal.emit() of THIS PySide6 build leak a reference?
        PySide6 6.12.0 returns emit()'s result without holding a reference, so every emit
        drops one ref from None/True. Python 3.12+ makes those immortal (harmless); on the
        Linux build (Python 3.10) the app died with «Fatal Python error: none_dealloc» after
        a few thousand signals — the mic level meter alone emits ~30/s. requirements.txt pins
        PySide6 < 6.12; this guard makes an accidental upgrade visible at once instead of as
        random crashes. Returns a warning text or None."""
        if sys.version_info >= (3, 12):
            return None
        try:
            class _Probe(QObject):
                ping = Signal()
            probe = _Probe()
            before = (sys.getrefcount(None), sys.getrefcount(True), sys.getrefcount(False))
            for _ in range(300):
                probe.ping.emit()
            after = (sys.getrefcount(None), sys.getrefcount(True), sys.getrefcount(False))
            lost = max(b - a for b, a in zip(before, after))
        except Exception:
            return None
        if lost < 100:
            return None
        from PySide6 import __version__ as pyside_version
        return (f'Сборка собрана с PySide6 {pyside_version}, у которой каждый сигнал теряет ссылку '
                f'({lost} за 300 сигналов): программа будет падать через несколько минут записи. '
                'Нужна пересборка с PySide6 < 6.12 (см. requirements.txt).')

    def _show_startup_warnings(self):
        """Tell the user ONCE (console + tray balloon) when the hotkey listener had to settle
        for a backend that may not see global key presses — e.g. the X11 listener on a
        Wayland session, or no usable backend at all. A record key that silently never
        fires is the worst failure of a tray app (Linux 0.56: evdev picked with zero
        readable devices, nothing happened on any key)."""
        warnings = list(getattr(self.key_listener, 'warnings', None) or [])
        leak = self._check_pyside_emit_leak()
        if leak:
            warnings.append(leak)
            try:
                log_error('startup self-check', RuntimeError(leak))
            except Exception:
                pass
        for w in warnings:
            print(f'[startup] WARNING: {w}')
        if not warnings or not hasattr(self, 'tray_icon'):
            return
        try:
            self.tray_icon.showMessage(
                f'{APP_NAME} — кнопка записи',
                '\n'.join(warnings),
                QSystemTrayIcon.Warning, 15000)
        except Exception:
            pass

    def _recover_unsent_on_startup(self):
        """If a previous run hard-crashed mid-take, its journal .wav was never deleted and
        is sitting in the unsent folder. Tell the user once (so the audio isn't forgotten),
        then prune the folder to misc.unsent_keep — this is the SINGLE safe prune point (a
        per-write prune could delete a still-needed take)."""
        try:
            # Every take is now kept as a backup, so the folder always has recordings — no
            # "unsent recordings" alert here (it would cry wolf every launch). A genuine
            # send-FAILURE still alerts in real time via on_unsent_recording.
            self._last_unsent_dir = unsent_dir()
            kept = list_journals()
            if kept:
                ConfigManager.console_print(f'{len(kept)} backup recording(s) in {self._last_unsent_dir}')
            prune_journal()   # bound the rolling backup to misc.unsent_keep
        except Exception:
            pass

    def create_tray_icon(self):
        """
        Create the system tray icon and its context menu.
        """
        self.tray_icon = QSystemTrayIcon(QIcon(os.path.join('assets', 'app-icon.png')), self.app)

        tray_menu = QMenu()

        show_action = QAction(f'{APP_NAME} — главное окно', self.app)
        show_action.triggered.connect(self.main_window.show)
        tray_menu.addAction(show_action)

        settings_action = QAction('Настройки', self.app)
        settings_action.triggered.connect(self.settings_window.show_and_raise)
        tray_menu.addAction(settings_action)

        help_action = QAction('Справка', self.app)
        help_action.triggered.connect(self.show_help)
        tray_menu.addAction(help_action)

        # Local transcription history: click an item to put it back on the clipboard.
        self._history_menu = QMenu('История диктовок', tray_menu)
        self._history_menu.aboutToShow.connect(self._populate_history_menu)
        tray_menu.addMenu(self._history_menu)
        tray_menu.addSeparator()

        exit_action = QAction('Выход', self.app)
        exit_action.triggered.connect(self.exit_app)
        tray_menu.addAction(exit_action)

        self.tray_icon.setContextMenu(tray_menu)
        # Clicking an "unsent recording" balloon opens the folder so the user can find
        # the saved audio and re-dictate / keep it.
        self.tray_icon.messageClicked.connect(self._open_unsent_dir)
        self.tray_icon.show()

    def _populate_history_menu(self):
        """Rebuild the tray 'История диктовок' submenu from history.jsonl (newest first)."""
        menu = getattr(self, '_history_menu', None)
        if menu is None:
            return
        menu.clear()
        rows = history_store.recent(12)
        if not rows:
            empty = QAction('Пока пусто — надиктуйте что-нибудь', self.app)
            empty.setEnabled(False)
            menu.addAction(empty)
            return
        for row in rows:
            text = ' '.join(str(row.get('text', '')).split())
            if len(text) > 54:
                text = text[:53].rstrip() + '…'
            text = text.replace('&', '&&')      # QAction treats & as a mnemonic marker
            when = time.strftime('%d.%m %H:%M', time.localtime(float(row.get('ts', 0))))
            act = QAction(f'{when} — {text}', self.app)
            act.setToolTip('Нажмите, чтобы скопировать в буфер обмена')
            act.triggered.connect(lambda _checked=False, t=row.get('text', ''): self._copy_history_text(t))
            menu.addAction(act)
        menu.addSeparator()
        clear_act = QAction('Очистить историю', self.app)
        clear_act.triggered.connect(self._clear_history)
        menu.addAction(clear_act)

    def _copy_history_text(self, text):
        """Copy a history entry back to the clipboard (and tell the user)."""
        try:
            QApplication.clipboard().setText(text or '')
            if hasattr(self, 'tray_icon'):
                self.tray_icon.showMessage(APP_NAME, 'Скопировано в буфер обмена', QSystemTrayIcon.Information, 2500)
        except Exception as e:
            ConfigManager.console_print(f'[history] copy failed: {e}')

    def _clear_history(self):
        history_store.clear()
        try:
            if hasattr(self, 'tray_icon'):
                self.tray_icon.showMessage(APP_NAME, 'История диктовок очищена', QSystemTrayIcon.Information, 2500)
        except Exception:
            pass

    def cleanup(self):
        if self.key_listener:
            self.key_listener.stop()
        if self.input_simulator:
            self.input_simulator.cleanup()

    def _pause_key_listener(self):
        """Stop the global key listener while the KeyRecorderDialog is open."""
        listener = getattr(self, 'key_listener', None)
        if not listener:
            return
        print('[main] pausing key listener for recorder dialog')
        try:
            listener.stop()
        except Exception as e:
            print(f'[main] could not stop key listener: {e}')

    def _resume_key_listener(self):
        """Resume the global key listener after the KeyRecorderDialog closes.

        Also reloads activation keys from config so a freshly-recorded combo is
        picked up immediately (without waiting for a full app restart).
        """
        listener = getattr(self, 'key_listener', None)
        if not listener:
            return
        print('[main] resuming key listener')
        try:
            listener.update_activation_keys()
            listener.start()
        except Exception as e:
            print(f'[main] could not start key listener: {e}')

    def exit_app(self):
        """
        Exit the application.
        """
        self.cleanup()
        QApplication.quit()

    def restart_app(self):
        """Restart the application to apply the new settings."""
        self.cleanup()
        QApplication.quit()
        QProcess.startDetached(sys.executable, sys.argv)

    def apply_settings(self, needs_restart):
        """Apply settings after the user clicks Save.

        Most settings (model, language, prompt, proxy, temperature, activation key,
        recording options, post-processing) are read live on each use, so they take
        effect immediately without restarting the whole app. We only do a full restart
        when a setting that requires re-initialising a long-lived component changed
        (use_api, input method, input backend, status-window visibility) — see
        SettingsWindow.RESTART_REQUIRED_KEYS — or on first-run setup, when the runtime
        components don't exist yet.
        """
        # Show/hide the log console immediately to match the (just-saved) setting.
        self._apply_console_visibility()
        if needs_restart or not getattr(self, 'key_listener', None):
            self.restart_app()
            return
        # Live apply: only the global activation hotkey needs a nudge to re-read its
        # combination (load_activation_keys just swaps the key set, no thread restart);
        # everything else is re-read from config on next use.
        try:
            self.key_listener.update_activation_keys()
            print('[main] settings applied without restart')
            # A translation model was just downloaded after the user tried EN: turn EN on
            # now that Whisper large-v3-turbo is installed.
            if self._pending_en_after_download:
                import local_models
                if self._local_mode() and local_models.is_installed(local_models.translation_model_id()):
                    self._pending_en_after_download = False
                    self._apply_return_lang('en', prewarm=False)
                    if hasattr(self, 'status_window'):
                        self.status_window.set_output_lang('en')
            if hasattr(self, 'status_window'):
                try:
                    self.status_window.refresh_lang_button()
                except Exception:
                    pass
            # Re-read the local backend on the next take; if the model/backend changed,
            # warm the newly selected model in the background.
            def _rewarm_local():
                try:
                    import local_models
                    local_models.unload_all()
                    if self._local_mode() and self._local_model_installed():
                        local_models.prewarm()
                        self._prewarm_done = True
                except Exception:
                    pass
            threading.Thread(target=_rewarm_local, daemon=True).start()
        except Exception as e:
            print(f'[main] live-apply failed ({e}); restarting instead.')
            self.restart_app()

    def on_settings_closed(self):
        """
        If settings is closed without saving on first run, initialize the components with default values.
        """
        if not os.path.exists(os.path.join('src', 'config.yaml')):
            QMessageBox.information(
                self.settings_window,
                'Using Default Values',
                'Settings closed without saving. Default values are being used.'
            )
            self.initialize_components()

    def _middle_on_linux(self):
        if not sys.platform.startswith('linux'):
            return False
        key = str(ConfigManager.get_config_value('recording_options', 'activation_key') or '')
        return 'MOUSE_MIDDLE' in key.upper()

    def _clear_primary_selection(self):
        try:
            from PySide6.QtGui import QClipboard
            QApplication.clipboard().clear(QClipboard.Mode.Selection)
        except Exception:
            pass

    def on_activation(self):
        """
        Called when the activation key combination is pressed.

        Поточность: a press while the PREVIOUS take is still transcribing no longer gets
        swallowed — the transcriber is parked into the background pool and a NEW recording
        starts immediately. Results still insert in strict take order (TakeOrderer).
        """
        if self._middle_on_linux():
            self.clearPrimary.emit()
        rt = self.result_thread
        recording_mode = ConfigManager.get_config_value('recording_options', 'recording_mode')
        if rt and rt.isRunning():
            if recording_mode == 'continuous':
                self.stop_result_thread()
                return
            if rt.is_recording:
                if recording_mode in ('press_to_toggle', 'voice_activity_detection'):
                    self._signal_stopping()    # instant feedback before the actual stop
                    rt.stop_recording()
                    self._park_transcribing(rt)
                # hold_to_record: the press IS the hold — release stops it (on_deactivation).
                return
            # Recording already over (silence auto-stop) but recognition still running →
            # park it and start the next take right away.
            self._park_transcribing(rt)

        self.start_result_thread()

    def _signal_stopping(self):
        """Instant VISUAL feedback the moment the stop key is pressed (runs in the
        key-listener thread): flip the status bar to 'transcribing' right away, so the
        press is felt immediately. No sound here — the only cue left is the 'inserted'
        chime, which plays at the very end. The real recording-stop + API run a beat
        later in the ResultThread."""
        rt = getattr(self, 'result_thread', None)
        if rt is None:
            return
        rt.statusSignal.emit('transcribing')   # queued → status bar updates on the main thread

    def on_deactivation(self):
        """
        Called when the activation key combination is released.
        """
        if self._middle_on_linux():
            self.clearPrimary.emit()
        if ConfigManager.get_config_value('recording_options', 'recording_mode') == 'hold_to_record':
            rt = self.result_thread
            if rt and rt.isRunning():
                self._signal_stopping()        # instant feedback on key release
                rt.stop_recording()
                self._park_transcribing(rt)    # free the slot: next hold can start at once

    def _get_foreground(self):
        """HWND of the current foreground window (the user's target field), or None."""
        try:
            import ctypes
            return ctypes.windll.user32.GetForegroundWindow() or None
        except Exception:
            return None

    def _set_foreground(self, hwnd):
        """Restore focus to `hwnd` (Windows allows it because WE are the foreground process
        after the bar was clicked). Brief settle delay before the caller pastes."""
        if not hwnd:
            return
        try:
            import ctypes
            ctypes.windll.user32.SetForegroundWindow(hwnd)
            time.sleep(0.06)
        except Exception:
            pass

    def start_result_thread(self):
        """
        Start the result thread to record audio and transcribe it.
        """
        if self.result_thread and self.result_thread.isRunning():
            return
        # Local mode needs its model on disk before recording (RU: selected model,
        # EN: Whisper large-v3-turbo). If it is missing, don't waste the take: ask the
        # GUI thread to offer the download (settings opens with one click) and bail out.
        if self._local_mode():
            needed = self._needed_local_model_id()
            if needed and not self._local_model_installed(needed):
                self.modelNeeded.emit(needed)
                return

        # Safety: release the Settings mic-test meter's input stream before recording. If the
        # user left Settings→Звук open, that meter holds a second capture on the same device,
        # which on some drivers starves the recording stream (mic delivers silence → VAD sees
        # no speech → the take is near-empty). Stopping it here guarantees the recorder owns the
        # mic. (The settings window also stops it on hide/close; this is belt-and-suspenders.)
        sw = getattr(self, 'settings_window', None)
        if sw is not None:
            try:
                sw._stop_mic_monitor()
            except Exception:
                pass

        # Remember the window focused right now (the user's text field), BEFORE the status
        # bar appears — so a later 'resend last' click can paste back into it instead of
        # the status bar that stole focus.
        self._target_hwnd = self._get_foreground()

        rt = ResultThread()
        rt.mode = self._return_lang   # ru=transcribe / en=translate-to-English
        seq = self._orderer.start()
        rt.take_seq = seq
        recording_mode = ConfigManager.get_config_value('recording_options', 'recording_mode')
        if not ConfigManager.get_config_value('misc', 'hide_status_window'):
            # Status goes through a per-take filter: a finished background take must not
            # close/flip the bar under the take that is still recording. BOUND METHODS of
            # this main-thread QObject only (queued into the GUI thread); the take is
            # recovered via sender() in the slot. This connect() runs in the key-listener
            # thread — plain-callable receivers are avoided on principle here.
            rt.statusSignal.connect(self._on_take_status_signal)
            rt.levelSignal.connect(self.status_window.setLevel)
        if recording_mode == 'continuous':
            # Continuous mode keeps its own restart loop — no pipelining there.
            rt.resultSignal.connect(self.on_transcription_complete)
        else:
            rt.resultSignal.connect(self._on_take_result_signal)
        rt.unsentSignal.connect(self.on_unsent_recording)
        rt.emptySignal.connect(self.on_empty_result)
        # Reap on finish for EVERY take: fills the order-queue slot of a take that never
        # delivers a result (too short / mic failure / abandoned), so it can't dam the
        # queue, and drops it from the background pool.
        rt.finished.connect(self._on_take_finished)
        self.result_thread = rt
        rt.start()
        ConfigManager.console_print(f'[flow] take {seq}: recording started')
        self._update_threads_ui()

    def _take_of_sender(self):
        """Take seq of the ResultThread whose signal invoked the current slot. sender() is
        valid inside queued slots; the thread object is guaranteed alive because we hold a
        ref in result_thread / _transcribing / _abandoned_threads until it finishes."""
        return getattr(self.sender(), 'take_seq', 0)

    def _on_take_status_signal(self, status):
        self.on_take_status(self._take_of_sender(), status)

    def _on_take_result_signal(self, text):
        seq = self._take_of_sender()
        ConfigManager.console_print(f'[flow] take {seq}: result received ({len(text or "")} chars)')
        self.on_take_result(seq, text)

    def _on_take_finished(self):
        seq = self._take_of_sender()
        ConfigManager.console_print(f'[flow] take {seq}: thread finished')
        self._reap_take(seq)

    def _on_lang_model_needed(self):
        """EN was clicked in local mode without the translation model installed."""
        try:
            import local_models
            mid = local_models.translation_model_id()
        except Exception:
            mid = None
        self._offer_model_download(mid)

    def _apply_return_lang(self, lang, prewarm=True):
        """Persist the RU/EN output mode and apply it to the next/in-flight take."""
        self._return_lang = 'en' if lang == 'en' else 'ru'
        if self.result_thread is not None:
            self.result_thread.mode = self._return_lang   # in case a take is mid-recording
        ConfigManager.set_config_value(self._return_lang, 'misc', 'return_language')
        try:
            ConfigManager.save_config()
        except Exception:
            pass
        ConfigManager.console_print(f'Dictation output language: {self._return_lang}')
        if prewarm and self._local_mode():
            # Warm the model for the newly selected mode in the background
            # (RU -> selected model, EN -> Whisper large-v3-turbo).
            def work():
                try:
                    import local_models
                    local_models.prewarm()
                except Exception:
                    pass
            threading.Thread(target=work, daemon=True).start()

    def on_lang_toggle(self, lang):
        """RU/EN switch on the status bar changed the dictation OUTPUT language:
        'ru' = transcribe what you speak, 'en' = translate your speech to English.
        In local mode EN requires Whisper large-v3-turbo; the status bar only emits
        this signal when it is available (or the API backend is active)."""
        self._apply_return_lang(lang, prewarm=True)

    def stop_result_thread(self):
        """
        Stop the result thread.
        """
        if self.result_thread and self.result_thread.isRunning():
            self.result_thread.stop()

    def _abandon_thread(self, rt, save=False):
        """Abandon a running capture/transcription thread WITHOUT blocking, while keeping
        a reference alive until it truly finishes. This is the fix for 'Cancel closes the
        whole app': cancel_session used to do `self.result_thread = None` + abandon(), and
        under PySide6 dropping the last ref to a still-running QThread destroys the C++
        thread mid-run → Qt aborts the process. We park rt in a set and reap it on its
        finished signal (fires on the GUI thread once run() returns → safe to drop then)."""
        if rt is None:
            return
        self._abandoned_threads.add(rt)
        rt.finished.connect(lambda: self._abandoned_threads.discard(rt))
        try:
            rt.abandon(save=save)
        except Exception:
            pass

    # ---------------- поточность (pipelined takes) ----------------
    def _park_transcribing(self, rt):
        """The take finished RECORDING → move it to the background-transcription pool and
        free the recorder slot, so the very next press starts a new dictation while this
        one finishes over the network. The pool keeps a strong ref (a running QThread must
        never lose its last Python ref — PySide6 aborts the app)."""
        if rt is None:
            return
        if self.result_thread is rt:
            self.result_thread = None
        self._transcribing[getattr(rt, 'take_seq', 0)] = rt
        ConfigManager.console_print(f'[flow] take {getattr(rt, "take_seq", 0)}: parked (transcribing in background)')
        self._update_threads_ui()

    def _reap_take(self, seq):
        """A take's thread fully finished (with or without a result). Drop it from the
        background pool and fill its order-queue slot if it never delivered (too short,
        mic failure, abandoned) — a silent take must not dam the insert queue."""
        self._transcribing.pop(seq, None)
        self._insert_ready(self._orderer.skip(seq))
        # Renumber back to 1 ONLY when no sequenced thread is alive anywhere (recording,
        # background pool, or abandoned-but-still-finishing) — a late skip() from a thread
        # that outlived a renumber would collide with the NEW take numbers and eat a result.
        rec_active = bool(self.result_thread and self.result_thread.isRunning())
        self._orderer.maybe_reset(rec_active or bool(self._transcribing) or bool(self._abandoned_threads))
        self._update_threads_ui()
        # THE bar-closer. on_take_status suppresses every 'idle' that arrives while other
        # takes are still busy — so when the LAST take finishes, somebody must actually
        # close the bar, and that somebody is here (this slot runs queued on the GUI
        # thread). Without this the bar sat on 'Transcribing…' forever after a pipelined
        # session. warn/no_mic manage their own auto-close — leave them.
        if (not rec_active and not self._transcribing and not self._file_dialog_open
                and hasattr(self, 'status_window')):
            if self.status_window.state not in ('warn', 'no_mic'):
                self.status_window.updateStatus('idle')

    def on_take_status(self, seq, status):
        """Per-take status filter for the bar. Suppress a background take's trailing
        'idle' while other takes are still working (it would close the bar mid-session);
        after a background 'warn:' flash, put the bar back to 'recording' if a live
        recording is underway."""
        if not hasattr(self, 'status_window'):
            return
        if self._file_dialog_open:
            # The bar is deliberately closed while the native file dialog is up — touching
            # it now could re-show it and re-entangle it with the dialog. Statuses of
            # background takes are transient; the flow log keeps the trace.
            ConfigManager.console_print(f'[flow] take {seq}: status "{status}" suppressed (file dialog open)')
            return
        busy = bool(self._transcribing) or bool(self.result_thread and self.result_thread.isRunning())
        if status == 'idle' and busy:
            self._update_threads_ui()
            return
        self.status_window.updateStatus(status)
        if status.startswith('warn:'):
            def _back_to_recording():
                rt = self.result_thread
                if rt and rt.isRunning() and rt.is_recording:
                    self.status_window.updateStatus('recording')
            QTimer.singleShot(2500, _back_to_recording)

    def on_take_result(self, seq, text):
        """A take finished recognition → insert in STRICT take order (later takes wait for
        earlier ones, even if they recognised faster — otherwise the document scrambles)."""
        self._insert_ready(self._orderer.deliver(seq, text))
        self._update_threads_ui()

    def _insert_ready(self, texts):
        """Insert the texts the orderer released (in order); empty slots insert nothing.
        While the file picker is open the texts are deferred (see _deferred_inserts) —
        pasting into the dialog's filename field is not an insert, it's vandalism."""
        if not texts:
            return
        if self._file_dialog_open:
            self._deferred_inserts.extend(texts)
            ConfigManager.console_print(f'[flow] {len(texts)} result(s) deferred (file dialog open)')
            return
        for text in texts:
            if text and text.strip():
                t_ins = time.perf_counter()
                self.input_simulator.typewrite(text)
                ConfigManager.console_print(f'[timing] insert={1000 * (time.perf_counter() - t_ins):.0f}ms')
                history_store.add_entry(text, mode=getattr(self, '_return_lang', 'ru'), source='dictation')
                play_inserted()
            else:
                ConfigManager.console_print('Take produced no text — nothing inserted.')
        if texts:
            self.key_listener.start()   # idempotent; keeps the hotkey armed

    def _update_threads_ui(self):
        """Feed the status bar's thread-strip: the recording take (red) + every take still
        transcribing in the background (blue), in take order. Called from ANY thread (the
        key-listener thread included) — hence emit-only; the queued threadsChanged
        connection hops into the GUI thread."""
        if not hasattr(self, 'status_window'):
            return
        items = []
        rt = self.result_thread
        if rt and rt.isRunning() and rt.is_recording:
            items.append((getattr(rt, 'take_seq', 0), 'rec'))
        items += [(s, 'txn') for s in sorted(self._transcribing)]
        self.threadsChanged.emit(items)

    def cancel_session(self):
        """Cancel COMPLETELY (Cancel button or × on the status bar): fully reset every
        process and leave nothing remembered.

        The previous version called result_thread.stop() (which blocks on wait()); if the
        take was paused that could leave a half-dead thread whose isRunning() stayed true,
        so the NEXT press was read as 'stop the running take' → instant 'transcribing' +
        a frozen bar. Instead we: (1) forget the thread immediately so the next press is a
        fresh start; (2) disconnect its signals so a late result can't insert; (3) abandon()
        it (non-blocking — it discards in the background and releases the mic when its loop
        exits); (4) hard-close the status bar."""
        rt = self.result_thread
        self.result_thread = None
        # Cancel kills EVERYTHING: the live recording AND every take still transcribing in
        # the background — nothing from before this click may insert later.
        victims = ([rt] if rt is not None else []) + list(self._transcribing.values())
        self._transcribing.clear()
        self._orderer.drop_all()
        for v in victims:
            for sig in (v.resultSignal, v.statusSignal, v.unsentSignal, v.emptySignal):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            # Abandon WITHOUT dropping the ref outright — _abandon_thread keeps it alive
            # until the thread finishes (else PySide6 aborts the app; see the method docstring).
            self._abandon_thread(v)
        # No renumber here: victims are still finishing. Their _reap_take calls do the
        # reset once the last one is truly done (see the collision note in _reap_take).
        if hasattr(self, 'status_window'):
            self.threadsChanged.emit([])
        # Also drop a resend in flight (its result must not land after a cancel).
        rs = getattr(self, '_resend_thread', None)
        resend_active = bool(rs is not None and rs.isRunning())
        if resend_active:
            for sig in (rs.resultSignal, rs.statusSignal):
                try:
                    sig.disconnect()
                except Exception:
                    pass
        if victims or resend_active:
            play_sound('cancel')      # optional cue: an active session was cancelled
        if hasattr(self, 'status_window'):
            self.status_window.force_close()

    def toggle_pause(self):
        """Pause/resume the current recording from the status bar."""
        if not (self.result_thread and self.result_thread.isRunning()):
            return
        if self.result_thread.is_paused:
            self.result_thread.resume_recording()
            if hasattr(self, 'status_window'):
                self.status_window.updateStatus('recording')
        else:
            self.result_thread.pause_recording()
            if hasattr(self, 'status_window'):
                self.status_window.updateStatus('paused')
        play_sound('pause')          # optional cue: pause / resume

    def on_transcription_complete(self, result):
        """
        When the transcription is complete, type the result and start listening for the activation key again.
        """
        # Nothing recognised (silence / filtered hallucination): don't type, don't
        # clobber the clipboard with an empty string, and skip the "inserted" cue.
        if result and result.strip():
            t_ins = time.perf_counter()
            self.input_simulator.typewrite(result)
            ConfigManager.console_print(f'[timing] insert={1000 * (time.perf_counter() - t_ins):.0f}ms')
            history_store.add_entry(result, mode=getattr(self, '_return_lang', 'ru'), source='dictation')
            play_inserted()   # the single remaining sound: "text inserted" chime
        else:
            ConfigManager.console_print('Nothing recognised (empty result) — not inserting.')

        if ConfigManager.get_config_value('recording_options', 'recording_mode') == 'continuous':
            self.start_result_thread()
        else:
            self.key_listener.start()

    def on_unsent_recording(self, path):
        """A recording failed to send (network/proxy down) and was saved to disk. Tell
        the user via a tray balloon so the audio isn't silently lost — clicking the
        balloon opens the folder (see _open_unsent_dir)."""
        self._last_unsent_dir = os.path.dirname(path)
        ConfigManager.console_print(f'Unsent recording kept at: {path}')
        try:
            if hasattr(self, 'tray_icon'):
                self.tray_icon.showMessage(
                    APP_NAME,
                    'Запись не распознана (ошибка или нет связи). Сохранена в папку '
                    f'"{os.path.basename(self._last_unsent_dir)}" — нажмите, чтобы открыть. '
                    'Можно надиктовать заново.',
                    QSystemTrayIcon.Warning, 7000)
        except Exception:
            pass

    def on_empty_result(self, path):
        """The take was sent fine but recognition came back EMPTY (silence, or an
        over-eager hallucination filter). If there's a kept journal, tell the user with a
        neutral, THROTTLED balloon (a run of silent/filtered takes must not fire a balloon
        each time). Genuine silence isn't journaled, so path is empty and we stay quiet."""
        if path:
            self._last_unsent_dir = os.path.dirname(path)
        ConfigManager.console_print(f'Nothing recognised; audio kept at: {path or "(silence, not journaled)"}')
        if not path:
            return
        now = time.monotonic()
        if now - self._last_empty_balloon < 10:
            return
        self._last_empty_balloon = now
        play_sound('empty')          # optional cue: nothing recognised
        try:
            if hasattr(self, 'tray_icon'):
                self.tray_icon.showMessage(
                    APP_NAME,
                    'Ничего не распознано — аудио сохранено. Нажмите, чтобы открыть папку.',
                    QSystemTrayIcon.Information, 6000)
        except Exception:
            pass

    def _open_unsent_dir(self):
        """Open the folder with the saved unsent recordings (tray balloon clicked)."""
        folder = self._last_unsent_dir
        if not folder or not os.path.isdir(folder):
            return
        try:
            if hasattr(os, 'startfile'):
                os.startfile(folder)          # Windows
        except Exception as e:
            ConfigManager.console_print(f'Could not open unsent folder: {e}')

    def on_resend_last(self):
        """'resend last' on the status bar → re-recognise the most recent SAVED recording.
        No-op when there's nothing saved (the button is faint grey then anyway)."""
        journals = list_journals()
        if not journals:
            ConfigManager.console_print('resend last: nothing saved')
            return
        self._start_resend(journals[0])

    def on_pick_file(self):
        """Folder icon → pick ANY audio file (the dialog starts in the backups folder) and
        recognise it with the same Settings context/prompt. Lets the user re-run their own
        old recording, or someone else's, not just the last saved take."""
        # Discard any fresh recording started just to reach the button (release the mic
        # while the file dialog is open). CLEAR the ref after abandoning: a second folder
        # click must not re-abandon a dying thread (the 0.5 QThread lesson — poking a
        # thread whose last real owner is the abandoned-pool is asking for the abort).
        if self.result_thread and self.result_thread.isRunning():
            self._abandon_thread(self.result_thread)
            self.result_thread = None
        from PySide6.QtWidgets import QFileDialog
        start = unsent_dir() if os.path.isdir(unsent_dir()) else os.path.expanduser('~')
        # Close the bar BEFORE the native dialog opens. The Windows file dialog adopts the
        # active window (= the just-clicked bar) as its OWNER; when our bar-closer then
        # destroyed the owner mid-dialog, Windows posted WM_QUIT → the Qt loop exited →
        # the whole app "просто закрывалась" with NO crash record (confirmed: no WER entry,
        # no errors.log). Closing it first leaves the dialog ownerless and safe; the bar's
        # take is abandoned anyway. All bar updates stay frozen while the dialog is open.
        if hasattr(self, 'status_window'):
            self.status_window.force_close()
        ConfigManager.console_print('[flow] file picker opening')
        self._file_dialog_open = True
        try:
            path, _ = QFileDialog.getOpenFileName(
                None, 'Выберите аудиофайл для распознавания', start,
                'Аудио (*.wav *.mp3 *.m4a *.ogg *.oga *.opus *.flac *.webm *.mp4 *.aac);;Все файлы (*.*)')
        finally:
            self._file_dialog_open = False
        ConfigManager.console_print(f'[flow] file picker closed -> {path or "(cancelled)"}')
        # Background takes that finished while the dialog was up insert now, in order.
        deferred, self._deferred_inserts = self._deferred_inserts, []
        if deferred:
            self._insert_ready(deferred)
        if path:
            self._start_resend(path)

    def _start_resend(self, path):
        """Run `path` through recognition in a ResendThread and insert the result (shared
        by 'resend last' and the file picker)."""
        if getattr(self, '_resend_thread', None) and self._resend_thread.isRunning():
            return
        if self._local_mode():
            needed = self._needed_local_model_id()
            if needed and not self._local_model_installed(needed):
                self.modelNeeded.emit(needed)
                return
        if self.result_thread and self.result_thread.isRunning():
            # Abandon the in-progress take, but SAVE it if it has speech — a click on
            # resend/folder is often accidental (e.g. while dragging the bar), and the
            # current dictation must not be lost. It lands in unsent_recordings.
            self._abandon_thread(self.result_thread, save=True)
            self.result_thread = None
        ConfigManager.console_print(f'resend: {path}')
        self._resend_thread = ResendThread(path, getattr(self, '_return_lang', 'ru'))
        if hasattr(self, 'status_window'):
            self._resend_thread.statusSignal.connect(self.status_window.updateStatus)
        self._resend_thread.resultSignal.connect(self.on_resend_complete)
        self._resend_thread.start()

    def on_resend_complete(self, text, path):
        """A resend finished → insert the text (clipboard + active field) like a normal take
        and play the chime. The saved .wav is KEPT (0.26+ backs up every take): if the resend
        ALSO came back wrong/truncated — the very case 'resend' exists for — it can be resent
        again. The rolling backup is bounded by misc.unsent_keep at startup, not deleted here."""
        if text and text.strip():
            # The button/dialog moved focus to our window — put it back on the user's
            # field before pasting, so the text lands where they expect.
            self._set_foreground(self._target_hwnd)
            self.input_simulator.typewrite(text)
            history_store.add_entry(text, mode=getattr(self, '_return_lang', 'ru'), source='resend')
            play_inserted()
        else:
            ConfigManager.console_print('resend: produced no text (file kept)')
        if hasattr(self, 'status_window'):
            self.status_window.refresh_resend()

    def run(self):
        """
        Start the application.
        """
        sys.exit(self.app.exec())


if __name__ == '__main__':
    app = SkyslampWhisperApp()
    app.run()
