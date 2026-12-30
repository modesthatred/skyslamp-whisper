"""Persistent copy of everything the program prints — console lines, tracebacks, Qt warnings —
in logs/flow.log, so «программа вылетела» can be investigated from a file instead of needing
the program started from a terminal (0.57: catching its output took a pseudo-terminal).

- Every write to sys.stdout / sys.stderr still goes to the console (if there is one) AND to the
  log, each line prefixed with the time. ConfigManager.console_print writes to the log even when
  misc.print_to_terminal is off (see utils).
- Qt's own warnings (qWarning / qFatal text) are routed here via qInstallMessageHandler.
- Secrets (API keys, proxy credentials) are scrubbed with the same patterns as errors.log.
- Size-capped: beyond MAX_BYTES the file is rotated to flow.log.1 (one previous generation).
- Thread-safe; never raises into the caller — logging must not be able to break the app.
"""
import os
import sys
import threading
import time

MAX_BYTES = 2_000_000
_lock = threading.RLock()
_sink = None


class _Sink:
    def __init__(self, path):
        self.path = path
        self._fh = None
        self._at_line_start = True
        self._writes = 0
        self._open()

    def _open(self):
        self._fh = open(self.path, 'a', encoding='utf-8', errors='replace', buffering=1)

    def _rotate_if_needed(self):
        self._writes += 1
        if self._writes % 20:
            return
        try:
            if os.path.getsize(self.path) < MAX_BYTES:
                return
            self._fh.close()
            old = self.path + '.1'
            if os.path.exists(old):
                os.remove(old)
            os.replace(self.path, old)
        except Exception:
            pass
        try:
            self._open()
        except Exception:
            self._fh = None

    def write(self, text):
        if not text or self._fh is None:
            return
        try:
            from utils import _scrub_secrets
            text = _scrub_secrets(text)
        except Exception:
            pass
        with _lock:
            try:
                out = []
                for piece in text.splitlines(keepends=True):
                    if self._at_line_start:
                        out.append(time.strftime('%H:%M:%S') + ' ')
                    out.append(piece)
                    self._at_line_start = piece.endswith(('\n', '\r'))
                self._fh.write(''.join(out))
                self._rotate_if_needed()
            except Exception:
                pass


class _Tee:
    """File-like stream: writes go to the original stream (if any) and to the log sink."""

    def __init__(self, orig, sink):
        self._orig = orig
        self._sink = sink

    def write(self, s):
        if self._orig is not None:
            try:
                self._orig.write(s)
            except Exception:
                pass
        self._sink.write(s)
        return len(s)

    def flush(self):
        if self._orig is not None:
            try:
                self._orig.flush()
            except Exception:
                pass

    def isatty(self):
        try:
            return bool(self._orig is not None and self._orig.isatty())
        except Exception:
            return False

    def fileno(self):
        if self._orig is None:
            raise OSError('flowlog: no underlying console stream')
        return self._orig.fileno()

    def writable(self):
        return True

    @property
    def encoding(self):
        return getattr(self._orig, 'encoding', None) or 'utf-8'

    @property
    def errors(self):
        return getattr(self._orig, 'errors', None) or 'replace'

    def __getattr__(self, name):
        return getattr(self._orig, name)


def wrap(stream):
    """Wrap a (new) console stream so its output also lands in the log — used when the console
    stream is replaced at runtime (Windows AllocConsole / FreeConsole in main)."""
    if _sink is None or isinstance(stream, _Tee):
        return stream
    return _Tee(stream, _sink)


def log_only(text):
    """Write to the log file only (console_print with misc.print_to_terminal off)."""
    if _sink is not None:
        _sink.write(text if text.endswith('\n') else text + '\n')


def _install_qt_handler():
    try:
        from PySide6.QtCore import qInstallMessageHandler
    except Exception:
        return

    def handler(_mode, _context, message):
        try:
            sys.stderr.write(f'[Qt] {message}\n')
        except Exception:
            pass

    try:
        qInstallMessageHandler(handler)
    except Exception:
        pass


def install(logs_dir='logs', header=''):
    """Start logging (idempotent). Call once at startup, after chdir to the program folder."""
    global _sink
    if _sink is not None:
        return
    try:
        os.makedirs(logs_dir, exist_ok=True)
        _sink = _Sink(os.path.join(logs_dir, 'flow.log'))
    except Exception:
        _sink = None
        return
    sys.stdout = _Tee(sys.stdout, _sink)
    sys.stderr = _Tee(sys.stderr, _sink)
    _sink.write(f'\n===== start {time.strftime("%Y-%m-%d %H:%M:%S")} pid={os.getpid()} '
                f'{header} python={sys.version.split()[0]} platform={sys.platform} =====\n')
    _install_qt_handler()
