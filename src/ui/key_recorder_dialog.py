"""Modal dialog that records a key/mouse combination by listening to actual input.

Workflow:
  1. Show dialog. Listeners start after a short delay so the click that opened
     the dialog and any global KeyListener teardown finishes first.
  2. User presses and holds the desired keys/mouse buttons.
  3. After HOLD_MS of stable state with at least one key held, the combo is
     committed and the dialog closes with `accept()`.
  4. `result_string` holds the config-format string (e.g. 'CTRL+SPACE',
     'MOUSE_MIDDLE', 'F9').

The caller is responsible for stopping the global KeyListener before opening
this dialog (and restarting it on close) so the activation key isn't triggered
while recording.
"""
import sys
import os

from PySide6.QtCore import Qt, QTimer, Signal, QElapsedTimer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QPushButton, QHBoxLayout, QSizePolicy
)

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))


HOLD_MS = 1000           # how long the combo must stay stable before we accept it
LISTENER_DELAY_MS = 250  # delay between dialog open and listener start (avoids catching the click that opened the dialog)

# Modifier KeyCodes collapse into the combined config tokens the parser understands.
_MODIFIER_TOKENS = {
    'CTRL_LEFT': 'CTRL', 'CTRL_RIGHT': 'CTRL', 'SHIFT_LEFT': 'SHIFT', 'SHIFT_RIGHT': 'SHIFT',
    'ALT_LEFT': 'ALT', 'ALT_RIGHT': 'ALT', 'META_LEFT': 'META', 'META_RIGHT': 'META',
}


def _x11_keycode_to_token(x_keycode):
    """Linux/X11: raw X keycode -> config token via the shared physical-key table, so the
    recorded combo is the PHYSICAL key (same result in the Russian and the Latin layout) and
    matches what the global listener (key_listener.PynputBackend) sees. None if unknown."""
    if x_keycode is None:
        return None
    try:
        from key_listener import LINUX_KEYCODE_MAP, X11_KEYCODE_OFFSET
    except ImportError:
        return None
    code = LINUX_KEYCODE_MAP.get(x_keycode - X11_KEYCODE_OFFSET)
    if code is None:
        return None
    return _MODIFIER_TOKENS.get(code.name, code.name)


def _pynput_to_config_token(key, x_keycode=None):
    """Convert a pynput keyboard.Key/KeyCode or mouse.Button to a config-string token.

    Returns one of: 'CTRL', 'SHIFT', 'ALT', 'META', or a KeyCode enum name like
    'SPACE'/'F9'/'MOUSE_MIDDLE'/'A'/'ONE'/etc. Returns None if the key is unsupported.

    Modifier keys collapse left/right into a single CTRL/SHIFT/ALT/META token,
    matching the parser in key_listener.parse_key_combination.

    `x_keycode` (Linux/X11 only) is the raw keycode of the event; when known it wins, so
    letters are recorded by physical position regardless of the active keyboard layout.
    """
    from pynput import keyboard, mouse

    token = _x11_keycode_to_token(x_keycode)
    if token is not None:
        return token

    # Modifiers — collapse L/R
    mod_map = {
        keyboard.Key.ctrl_l: 'CTRL', keyboard.Key.ctrl_r: 'CTRL', keyboard.Key.ctrl: 'CTRL',
        keyboard.Key.shift_l: 'SHIFT', keyboard.Key.shift_r: 'SHIFT', keyboard.Key.shift: 'SHIFT',
        keyboard.Key.alt_l: 'ALT', keyboard.Key.alt_r: 'ALT', keyboard.Key.alt: 'ALT',
        keyboard.Key.alt_gr: 'ALT',
        keyboard.Key.cmd_l: 'META', keyboard.Key.cmd_r: 'META', keyboard.Key.cmd: 'META',
    }
    if key in mod_map:
        return mod_map[key]

    # Named special keys → KeyCode enum name
    special_map = {
        keyboard.Key.space: 'SPACE',
        keyboard.Key.enter: 'ENTER',
        keyboard.Key.tab: 'TAB',
        keyboard.Key.backspace: 'BACKSPACE',
        keyboard.Key.esc: 'ESC',
        keyboard.Key.insert: 'INSERT',
        keyboard.Key.delete: 'DELETE',
        keyboard.Key.home: 'HOME',
        keyboard.Key.end: 'END',
        keyboard.Key.page_up: 'PAGE_UP',
        keyboard.Key.page_down: 'PAGE_DOWN',
        keyboard.Key.caps_lock: 'CAPS_LOCK',
        keyboard.Key.num_lock: 'NUM_LOCK',
        keyboard.Key.scroll_lock: 'SCROLL_LOCK',
        keyboard.Key.pause: 'PAUSE',
        keyboard.Key.print_screen: 'PRINT_SCREEN',
        keyboard.Key.up: 'UP',
        keyboard.Key.down: 'DOWN',
        keyboard.Key.left: 'LEFT',
        keyboard.Key.right: 'RIGHT',
        keyboard.Key.menu: 'MENU',
    }
    if key in special_map:
        return special_map[key]

    # F1..F24
    for n in range(1, 25):
        fkey = getattr(keyboard.Key, f'f{n}', None)
        if fkey is not None and key == fkey:
            return f'F{n}'

    # Mouse buttons
    mouse_map = {
        mouse.Button.left: 'MOUSE_LEFT',
        mouse.Button.right: 'MOUSE_RIGHT',
        mouse.Button.middle: 'MOUSE_MIDDLE',
    }
    if key in mouse_map:
        return mouse_map[key]
    # pynput exposes mouse.Button.button8/button9/x1/x2 on some platforms — handle defensively
    for attr_name, token in [
        ('button8', 'MOUSE_BACK'), ('button9', 'MOUSE_FORWARD'),
        ('x1', 'MOUSE_BACK'), ('x2', 'MOUSE_FORWARD'),
    ]:
        b = getattr(mouse.Button, attr_name, None)
        if b is not None and key == b:
            return token

    # Character keys → letter/digit/etc.
    if isinstance(key, keyboard.KeyCode):
        ch = getattr(key, 'char', None)
        if ch:
            ch = ch.lower()
            if 'a' <= ch <= 'z':
                return ch.upper()
            digit_names = {
                '0': 'ZERO', '1': 'ONE', '2': 'TWO', '3': 'THREE', '4': 'FOUR',
                '5': 'FIVE', '6': 'SIX', '7': 'SEVEN', '8': 'EIGHT', '9': 'NINE',
            }
            if ch in digit_names:
                return digit_names[ch]
            punct_names = {
                '-': 'MINUS', '=': 'EQUALS', '[': 'LEFT_BRACKET', ']': 'RIGHT_BRACKET',
                ';': 'SEMICOLON', "'": 'QUOTE', '`': 'BACKQUOTE', '\\': 'BACKSLASH',
                ',': 'COMMA', '.': 'PERIOD', '/': 'SLASH',
            }
            if ch in punct_names:
                return punct_names[ch]
        # Cyrillic layout (char 'ф' etc.), upper-case char with Shift held, shifted US
        # symbols, X11 keypad keysyms, Windows vk codes without a char — one shared
        # normaliser with the global listener, so what is recorded is what will fire.
        try:
            from key_listener import pynput_key_to_token
            return pynput_key_to_token(key)
        except ImportError:
            return None

    return None


def _combo_to_string(tokens):
    """Sort tokens with modifiers first, return 'CTRL+SHIFT+R' style string."""
    if not tokens:
        return ''
    mod_order = {'CTRL': 0, 'SHIFT': 1, 'ALT': 2, 'META': 3}
    mods = sorted([t for t in tokens if t in mod_order], key=lambda t: mod_order[t])
    others = sorted([t for t in tokens if t not in mod_order])
    return '+'.join(mods + others)


class KeyRecorderDialog(QDialog):
    """Modal dialog that captures the user's pressed combo via pynput listeners."""

    # Emitted from pynput background thread → handled in main Qt thread.
    _event_signal = Signal(object, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Record activation key')
        self.setModal(True)
        self.setMinimumWidth(460)

        self.result_string = None
        self._pressed_raw = {}            # identity of each held key/button -> its config token
        self._current_tokens = set()      # collapsed tokens currently held (synced from _pressed_raw)
        self._listeners_started = False

        self._kb_listener = None
        self._mouse_listener = None

        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._on_hold_complete)

        # Periodic UI tick to show countdown
        self._countdown_tick = QTimer(self)
        self._countdown_tick.timeout.connect(self._update_countdown)
        self._hold_started_at = QElapsedTimer()

        self._build_ui()
        self._event_signal.connect(self._on_event_main_thread)

        # Start listeners after a short delay so the click that opened the dialog
        # (and any concurrent KeyListener teardown) doesn't leak into the recorder.
        QTimer.singleShot(LISTENER_DELAY_MS, self._start_listeners)

    def _build_ui(self):
        layout = QVBoxLayout(self)

        self.title_label = QLabel(
            'Press and hold the key combination or mouse button you want to use.'
        )
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.hint_label = QLabel(
            f'Hold steady for {HOLD_MS // 1000} second to confirm. Release to retry.'
        )
        self.hint_label.setStyleSheet('color: gray;')
        layout.addWidget(self.hint_label)

        self.current_label = QLabel('(initialising listeners...)')
        self.current_label.setAlignment(Qt.AlignCenter)
        self.current_label.setStyleSheet(
            'font-size: 18pt; font-weight: bold; padding: 16px; '
            'background-color: #f0f0f0; border: 1px solid #ccc;'
        )
        self.current_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout.addWidget(self.current_label)

        self.countdown_label = QLabel(' ')
        self.countdown_label.setAlignment(Qt.AlignCenter)
        self.countdown_label.setStyleSheet('color: #3070b0; min-height: 22px;')
        layout.addWidget(self.countdown_label)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self.cancel_button = QPushButton('Cancel')
        self.cancel_button.clicked.connect(self.reject)
        button_row.addWidget(self.cancel_button)
        layout.addLayout(button_row)

    def _start_listeners(self):
        if self._listeners_started:
            return
        try:
            from pynput import keyboard, mouse
        except ImportError as e:
            self.current_label.setText(f'pynput not available: {e}')
            print(f'[KeyRecorder] pynput unavailable: {e}')
            return

        def _raw_keycode():
            # Linux/X11: raw keycode of the event being delivered (see key_listener), else None.
            return getattr(self._kb_listener, 'last_x_keycode', None)
        def on_kb_press(key):
            self._event_signal.emit(('kb', key, _raw_keycode()), True)
        def on_kb_release(key):
            self._event_signal.emit(('kb', key, _raw_keycode()), False)
        def on_mouse_click(x, y, button, pressed):
            self._event_signal.emit(('mouse', button, None), pressed)

        self._kb_listener = None
        if sys.platform.startswith('linux'):
            try:
                from key_listener import make_x11_keyboard_listener
                self._kb_listener = make_x11_keyboard_listener(keyboard, on_kb_press, on_kb_release)
            except Exception as e:
                print(f'[KeyRecorder] raw-keycode listener unavailable ({e}); using the plain one')
                self._kb_listener = None
        if self._kb_listener is None:
            self._kb_listener = keyboard.Listener(on_press=on_kb_press, on_release=on_kb_release)
        self._mouse_listener = mouse.Listener(on_click=on_mouse_click)
        self._kb_listener.start()
        self._mouse_listener.start()
        self._listeners_started = True
        self.current_label.setText('(waiting for input...)')
        print('[KeyRecorder] listeners started')

    def _stop_listeners(self):
        if self._kb_listener:
            try:
                self._kb_listener.stop()
            except Exception:
                pass
            self._kb_listener = None
        if self._mouse_listener:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None
        self._listeners_started = False

    def _on_event_main_thread(self, source_key, is_press):
        # source_key is ('kb', pynput_key, x_keycode_or_None) or ('mouse', pynput_button, None)
        source, raw, x_keycode = source_key
        token = _pynput_to_config_token(raw, x_keycode)
        if token is None:
            return
        # Identity of the physical key: the raw X keycode when known (a letter must stay the
        # same key when Shift changes its character), otherwise the pynput object itself.
        ident = (source, x_keycode) if x_keycode is not None else (source, raw)

        # Detect actual change in the held set (this filters Windows auto-repeat
        # which fires KEY_PRESS continuously while a key is held).
        before = frozenset(self._pressed_raw)
        if is_press:
            self._pressed_raw[ident] = token
        else:
            self._pressed_raw.pop(ident, None)
        after = frozenset(self._pressed_raw)

        if before == after:
            # No state change (auto-repeat press, or release of a key that
            # wasn't in the set). Do NOT restart the hold timer.
            return

        # Recompute collapsed tokens from the held set
        new_tokens = set(self._pressed_raw.values())
        old_tokens = self._current_tokens
        self._current_tokens = new_tokens

        if new_tokens == old_tokens:
            # Tokens didn't change (e.g., CTRL_LEFT released but CTRL_RIGHT still held).
            return

        self._refresh_display()

        if self._current_tokens:
            self._hold_timer.start(HOLD_MS)
            self._hold_started_at.restart()
            self._countdown_tick.start(50)
            print(f'[KeyRecorder] combo changed → {_combo_to_string(self._current_tokens)} (timer restarted)')
        else:
            self._hold_timer.stop()
            self._countdown_tick.stop()
            self.countdown_label.setText(' ')
            print('[KeyRecorder] all keys released (timer stopped)')

    def _refresh_display(self):
        if not self._current_tokens:
            self.current_label.setText('(waiting for input...)')
            return
        s = _combo_to_string(self._current_tokens)
        # Show with spaces around '+' for readability
        self.current_label.setText(s.replace('+', ' + '))

    def _update_countdown(self):
        if not self._current_tokens:
            self.countdown_label.setText(' ')
            return
        elapsed = self._hold_started_at.elapsed()
        remaining = max(0, HOLD_MS - elapsed)
        self.countdown_label.setText(f'Hold... {remaining / 1000:.1f}s')

    def _on_hold_complete(self):
        if not self._current_tokens:
            return
        self.result_string = _combo_to_string(self._current_tokens)
        print(f'[KeyRecorder] CAPTURED: {self.result_string}')
        self._countdown_tick.stop()
        self._stop_listeners()
        self.accept()

    def reject(self):
        print('[KeyRecorder] cancelled')
        self._countdown_tick.stop()
        self._stop_listeners()
        super().reject()

    def closeEvent(self, event):
        self._countdown_tick.stop()
        self._stop_listeners()
        super().closeEvent(event)

    def keyPressEvent(self, event):
        # Don't let Qt handle ESC for cancel — user might want ESC as the activation key.
        # Cancel only via the explicit Cancel button.
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)
