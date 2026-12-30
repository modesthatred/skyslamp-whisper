import os
import sys
import threading
from abc import ABC, abstractmethod
from enum import Enum, auto
from typing import Callable, Optional, Set

from utils import ConfigManager


class InputEvent(Enum):
    KEY_PRESS = auto()
    KEY_RELEASE = auto()
    MOUSE_PRESS = auto()
    MOUSE_RELEASE = auto()

class KeyCode(Enum):
    # Modifier keys
    CTRL_LEFT = auto()
    CTRL_RIGHT = auto()
    SHIFT_LEFT = auto()
    SHIFT_RIGHT = auto()
    ALT_LEFT = auto()
    ALT_RIGHT = auto()
    META_LEFT = auto()
    META_RIGHT = auto()

    # Function keys
    F1 = auto()
    F2 = auto()
    F3 = auto()
    F4 = auto()
    F5 = auto()
    F6 = auto()
    F7 = auto()
    F8 = auto()
    F9 = auto()
    F10 = auto()
    F11 = auto()
    F12 = auto()
    F13 = auto()
    F14 = auto()
    F15 = auto()
    F16 = auto()
    F17 = auto()
    F18 = auto()
    F19 = auto()
    F20 = auto()
    F21 = auto()
    F22 = auto()
    F23 = auto()
    F24 = auto()

    # Number keys
    ONE = auto()
    TWO = auto()
    THREE = auto()
    FOUR = auto()
    FIVE = auto()
    SIX = auto()
    SEVEN = auto()
    EIGHT = auto()
    NINE = auto()
    ZERO = auto()

    # Letter keys
    A = auto()
    B = auto()
    C = auto()
    D = auto()
    E = auto()
    F = auto()
    G = auto()
    H = auto()
    I = auto()
    J = auto()
    K = auto()
    L = auto()
    M = auto()
    N = auto()
    O = auto()
    P = auto()
    Q = auto()
    R = auto()
    S = auto()
    T = auto()
    U = auto()
    V = auto()
    W = auto()
    X = auto()
    Y = auto()
    Z = auto()

    # Special keys
    SPACE = auto()
    ENTER = auto()
    TAB = auto()
    BACKSPACE = auto()
    ESC = auto()
    INSERT = auto()
    DELETE = auto()
    HOME = auto()
    END = auto()
    PAGE_UP = auto()
    PAGE_DOWN = auto()
    CAPS_LOCK = auto()
    NUM_LOCK = auto()
    SCROLL_LOCK = auto()
    PAUSE = auto()
    PRINT_SCREEN = auto()

    # Arrow keys
    UP = auto()
    DOWN = auto()
    LEFT = auto()
    RIGHT = auto()

    # Numpad keys
    NUMPAD_0 = auto()
    NUMPAD_1 = auto()
    NUMPAD_2 = auto()
    NUMPAD_3 = auto()
    NUMPAD_4 = auto()
    NUMPAD_5 = auto()
    NUMPAD_6 = auto()
    NUMPAD_7 = auto()
    NUMPAD_8 = auto()
    NUMPAD_9 = auto()
    NUMPAD_ADD = auto()
    NUMPAD_SUBTRACT = auto()
    NUMPAD_MULTIPLY = auto()
    NUMPAD_DIVIDE = auto()
    NUMPAD_DECIMAL = auto()
    NUMPAD_ENTER = auto()

    # Additional special characters
    MINUS = auto()
    EQUALS = auto()
    LEFT_BRACKET = auto()
    RIGHT_BRACKET = auto()
    SEMICOLON = auto()
    QUOTE = auto()
    BACKQUOTE = auto()
    BACKSLASH = auto()
    COMMA = auto()
    PERIOD = auto()
    SLASH = auto()

    # Media keys
    MUTE = auto()
    VOLUME_DOWN = auto()
    VOLUME_UP = auto()
    PLAY_PAUSE = auto()
    NEXT_TRACK = auto()
    PREV_TRACK = auto()

    # Additional Media and Special Function Keys
    MEDIA_PLAY = auto()
    MEDIA_PAUSE = auto()
    MEDIA_PLAY_PAUSE = auto()
    MEDIA_STOP = auto()
    MEDIA_PREVIOUS = auto()
    MEDIA_NEXT = auto()
    MEDIA_REWIND = auto()
    MEDIA_FAST_FORWARD = auto()
    AUDIO_MUTE = auto()
    AUDIO_VOLUME_UP = auto()
    AUDIO_VOLUME_DOWN = auto()
    MEDIA_SELECT = auto()
    WWW = auto()
    MAIL = auto()
    CALCULATOR = auto()
    COMPUTER = auto()
    APP_SEARCH = auto()
    APP_HOME = auto()
    APP_BACK = auto()
    APP_FORWARD = auto()
    APP_STOP = auto()
    APP_REFRESH = auto()
    APP_BOOKMARKS = auto()
    BRIGHTNESS_DOWN = auto()
    BRIGHTNESS_UP = auto()
    DISPLAY_SWITCH = auto()
    KEYBOARD_ILLUMINATION_TOGGLE = auto()
    KEYBOARD_ILLUMINATION_DOWN = auto()
    KEYBOARD_ILLUMINATION_UP = auto()
    EJECT = auto()
    SLEEP = auto()
    WAKE = auto()
    EMOJI = auto()
    MENU = auto()
    CLEAR = auto()
    LOCK = auto()

    # Mouse Buttons
    MOUSE_LEFT = auto()
    MOUSE_RIGHT = auto()
    MOUSE_MIDDLE = auto()
    MOUSE_BACK = auto()
    MOUSE_FORWARD = auto()
    MOUSE_SIDE1 = auto()
    MOUSE_SIDE2 = auto()
    MOUSE_SIDE3 = auto()

# ---------------------------------------------------------------------------
# Linux helpers: session type and LAYOUT-INDEPENDENT key mapping
# ---------------------------------------------------------------------------

def is_linux() -> bool:
    return sys.platform.startswith('linux')


def is_wayland_session() -> bool:
    """True when the desktop session is Wayland. An X11 listener (pynput) only sees the keys
    that reach XWayland windows there, so a GLOBAL hotkey on Wayland needs the evdev backend
    (which in turn needs read access to /dev/input — group `input`)."""
    session = os.environ.get('XDG_SESSION_TYPE', '').strip().lower()
    if session == 'wayland':
        return True
    if session == 'x11':
        return False
    return bool(os.environ.get('WAYLAND_DISPLAY'))


# X keycode = Linux evdev code + 8 (Xorg evdev/libinput drivers and XWayland alike).
X11_KEYCODE_OFFSET = 8

# Linux input-event codes (kernel include/uapi/linux/input-event-codes.h) -> KeyCode.
# Used by the evdev backend and, via the raw X keycode, by the pynput backend on X11, so a
# hotkey is bound to the PHYSICAL key: it fires the same in the Russian and the Latin layout,
# with or without Shift held. Codes are stable kernel constants, kept here so the pynput path
# does not depend on the `evdev` module being importable.
LINUX_KEYCODE_MAP = {
    # Modifier keys
    29: KeyCode.CTRL_LEFT, 97: KeyCode.CTRL_RIGHT,
    42: KeyCode.SHIFT_LEFT, 54: KeyCode.SHIFT_RIGHT,
    56: KeyCode.ALT_LEFT, 100: KeyCode.ALT_RIGHT,
    125: KeyCode.META_LEFT, 126: KeyCode.META_RIGHT,
    # Function keys
    59: KeyCode.F1, 60: KeyCode.F2, 61: KeyCode.F3, 62: KeyCode.F4, 63: KeyCode.F5,
    64: KeyCode.F6, 65: KeyCode.F7, 66: KeyCode.F8, 67: KeyCode.F9, 68: KeyCode.F10,
    87: KeyCode.F11, 88: KeyCode.F12,
    183: KeyCode.F13, 184: KeyCode.F14, 185: KeyCode.F15, 186: KeyCode.F16, 187: KeyCode.F17,
    188: KeyCode.F18, 189: KeyCode.F19, 190: KeyCode.F20, 191: KeyCode.F21, 192: KeyCode.F22,
    193: KeyCode.F23, 194: KeyCode.F24,
    # Number row
    2: KeyCode.ONE, 3: KeyCode.TWO, 4: KeyCode.THREE, 5: KeyCode.FOUR, 6: KeyCode.FIVE,
    7: KeyCode.SIX, 8: KeyCode.SEVEN, 9: KeyCode.EIGHT, 10: KeyCode.NINE, 11: KeyCode.ZERO,
    # Letters (QWERTY positions)
    16: KeyCode.Q, 17: KeyCode.W, 18: KeyCode.E, 19: KeyCode.R, 20: KeyCode.T, 21: KeyCode.Y,
    22: KeyCode.U, 23: KeyCode.I, 24: KeyCode.O, 25: KeyCode.P,
    30: KeyCode.A, 31: KeyCode.S, 32: KeyCode.D, 33: KeyCode.F, 34: KeyCode.G, 35: KeyCode.H,
    36: KeyCode.J, 37: KeyCode.K, 38: KeyCode.L,
    44: KeyCode.Z, 45: KeyCode.X, 46: KeyCode.C, 47: KeyCode.V, 48: KeyCode.B, 49: KeyCode.N,
    50: KeyCode.M,
    # Special keys
    57: KeyCode.SPACE, 28: KeyCode.ENTER, 15: KeyCode.TAB, 14: KeyCode.BACKSPACE, 1: KeyCode.ESC,
    110: KeyCode.INSERT, 111: KeyCode.DELETE, 102: KeyCode.HOME, 107: KeyCode.END,
    104: KeyCode.PAGE_UP, 109: KeyCode.PAGE_DOWN, 58: KeyCode.CAPS_LOCK, 69: KeyCode.NUM_LOCK,
    70: KeyCode.SCROLL_LOCK, 119: KeyCode.PAUSE, 99: KeyCode.PRINT_SCREEN,
    # Arrow keys
    103: KeyCode.UP, 108: KeyCode.DOWN, 105: KeyCode.LEFT, 106: KeyCode.RIGHT,
    # Numpad
    82: KeyCode.NUMPAD_0, 79: KeyCode.NUMPAD_1, 80: KeyCode.NUMPAD_2, 81: KeyCode.NUMPAD_3,
    75: KeyCode.NUMPAD_4, 76: KeyCode.NUMPAD_5, 77: KeyCode.NUMPAD_6, 71: KeyCode.NUMPAD_7,
    72: KeyCode.NUMPAD_8, 73: KeyCode.NUMPAD_9,
    78: KeyCode.NUMPAD_ADD, 74: KeyCode.NUMPAD_SUBTRACT, 55: KeyCode.NUMPAD_MULTIPLY,
    98: KeyCode.NUMPAD_DIVIDE, 83: KeyCode.NUMPAD_DECIMAL, 96: KeyCode.NUMPAD_ENTER,
    # Punctuation
    12: KeyCode.MINUS, 13: KeyCode.EQUALS, 26: KeyCode.LEFT_BRACKET, 27: KeyCode.RIGHT_BRACKET,
    39: KeyCode.SEMICOLON, 40: KeyCode.QUOTE, 41: KeyCode.BACKQUOTE, 43: KeyCode.BACKSLASH,
    51: KeyCode.COMMA, 52: KeyCode.PERIOD, 53: KeyCode.SLASH,
    # Media and special function keys
    113: KeyCode.AUDIO_MUTE, 114: KeyCode.AUDIO_VOLUME_DOWN, 115: KeyCode.AUDIO_VOLUME_UP,
    164: KeyCode.MEDIA_PLAY_PAUSE, 128: KeyCode.APP_STOP, 165: KeyCode.MEDIA_PREVIOUS,
    163: KeyCode.MEDIA_NEXT, 168: KeyCode.MEDIA_REWIND, 208: KeyCode.MEDIA_FAST_FORWARD,
    226: KeyCode.MEDIA_SELECT, 150: KeyCode.WWW, 155: KeyCode.MAIL, 140: KeyCode.CALCULATOR,
    157: KeyCode.COMPUTER, 217: KeyCode.APP_SEARCH, 172: KeyCode.APP_HOME, 158: KeyCode.APP_BACK,
    159: KeyCode.APP_FORWARD, 173: KeyCode.APP_REFRESH, 156: KeyCode.APP_BOOKMARKS,
    224: KeyCode.BRIGHTNESS_DOWN, 225: KeyCode.BRIGHTNESS_UP, 0x1af: KeyCode.DISPLAY_SWITCH,
    228: KeyCode.KEYBOARD_ILLUMINATION_TOGGLE, 229: KeyCode.KEYBOARD_ILLUMINATION_DOWN,
    230: KeyCode.KEYBOARD_ILLUMINATION_UP, 161: KeyCode.EJECT, 142: KeyCode.SLEEP,
    143: KeyCode.WAKE, 127: KeyCode.EMOJI, 139: KeyCode.MENU, 0x163: KeyCode.CLEAR,
    152: KeyCode.LOCK,
    # Mouse buttons (BTN_LEFT .. BTN_TASK)
    0x110: KeyCode.MOUSE_LEFT, 0x111: KeyCode.MOUSE_RIGHT, 0x112: KeyCode.MOUSE_MIDDLE,
    0x113: KeyCode.MOUSE_BACK, 0x114: KeyCode.MOUSE_FORWARD, 0x115: KeyCode.MOUSE_SIDE1,
    0x116: KeyCode.MOUSE_SIDE2, 0x117: KeyCode.MOUSE_SIDE3,
}

# Russian ЙЦУКЕН -> the Latin key at the same position (used when a key arrives as a
# character of the Cyrillic layout and no physical keycode is known, e.g. on Windows).
CYRILLIC_TO_QWERTY = {
    'й': 'q', 'ц': 'w', 'у': 'e', 'к': 'r', 'е': 't', 'н': 'y', 'г': 'u', 'ш': 'i', 'щ': 'o',
    'з': 'p', 'х': '[', 'ъ': ']',
    'ф': 'a', 'ы': 's', 'в': 'd', 'а': 'f', 'п': 'g', 'р': 'h', 'о': 'j', 'л': 'k', 'д': 'l',
    'ж': ';', 'э': "'",
    'я': 'z', 'ч': 'x', 'с': 'c', 'м': 'v', 'и': 'b', 'т': 'n', 'ь': 'm', 'б': ',', 'ю': '.',
    'ё': '`',
}
# Shift-ed US symbols -> the key they live on.
US_SHIFTED_TO_BASE = {
    '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9',
    ')': '0', '_': '-', '+': '=', '{': '[', '}': ']', ':': ';', '"': "'", '~': '`', '|': '\\',
    '<': ',', '>': '.', '?': '/', '№': '3',
}
DIGIT_TOKENS = {
    '0': 'ZERO', '1': 'ONE', '2': 'TWO', '3': 'THREE', '4': 'FOUR',
    '5': 'FIVE', '6': 'SIX', '7': 'SEVEN', '8': 'EIGHT', '9': 'NINE',
}
PUNCT_TOKENS = {
    '-': 'MINUS', '=': 'EQUALS', '[': 'LEFT_BRACKET', ']': 'RIGHT_BRACKET',
    ';': 'SEMICOLON', "'": 'QUOTE', '`': 'BACKQUOTE', '\\': 'BACKSLASH',
    ',': 'COMMA', '.': 'PERIOD', '/': 'SLASH',
}
# X11 keypad keysyms (pynput reports them as vk when the key is not in its own tables).
X11_KEYPAD_KEYSYMS = {
    0xffb0: 'NUMPAD_0', 0xffb1: 'NUMPAD_1', 0xffb2: 'NUMPAD_2', 0xffb3: 'NUMPAD_3',
    0xffb4: 'NUMPAD_4', 0xffb5: 'NUMPAD_5', 0xffb6: 'NUMPAD_6', 0xffb7: 'NUMPAD_7',
    0xffb8: 'NUMPAD_8', 0xffb9: 'NUMPAD_9', 0xffab: 'NUMPAD_ADD', 0xffad: 'NUMPAD_SUBTRACT',
    0xffaa: 'NUMPAD_MULTIPLY', 0xffaf: 'NUMPAD_DIVIDE', 0xffae: 'NUMPAD_DECIMAL',
    0xffac: 'NUMPAD_DECIMAL', 0xff8d: 'NUMPAD_ENTER',
}


def pynput_key_to_token(key) -> Optional[str]:
    """Config token ('A', 'ONE', 'MINUS', 'NUMPAD_0', ...) for a pynput KeyCode that is not in
    the direct key map: an upper-case letter (Shift held), a letter of the Russian layout
    (mapped to the Latin key at the same position), a shifted US symbol, a keypad keysym.
    None if the key is unknown — it is then IGNORED, never mistaken for another key."""
    char = getattr(key, 'char', None)
    if char:
        ch = char.lower()
        ch = CYRILLIC_TO_QWERTY.get(ch, ch)
        ch = US_SHIFTED_TO_BASE.get(ch, ch)
        if len(ch) == 1 and 'a' <= ch <= 'z':
            return ch.upper()
        if ch in DIGIT_TOKENS:
            return DIGIT_TOKENS[ch]
        if ch in PUNCT_TOKENS:
            return PUNCT_TOKENS[ch]
    vk = getattr(key, 'vk', None)
    if isinstance(vk, int):
        if 0x41 <= vk <= 0x5A:          # Windows virtual key / X keysym 'A'..'Z'
            return chr(vk)
        if 0x61 <= vk <= 0x7A:          # X keysym 'a'..'z'
            return chr(vk).upper()
        if 0x30 <= vk <= 0x39:          # '0'..'9'
            return DIGIT_TOKENS[chr(vk)]
        if vk in X11_KEYPAD_KEYSYMS:
            return X11_KEYPAD_KEYSYMS[vk]
    return None


def make_x11_keyboard_listener(keyboard_module, on_press, on_release):
    """A pynput keyboard Listener that also exposes the raw X keycode of the event currently
    being delivered (`last_x_keycode`; minus X11_KEYCODE_OFFSET it is the Linux evdev code).
    With it the X11 path matches keys by PHYSICAL position through LINUX_KEYCODE_MAP, exactly
    like the evdev backend, so a hotkey works in every layout and with Shift held.
    Returns None when pynput's listener has no `_handle_message` hook (another pynput backend
    or a very old pynput) — the caller then uses the plain Listener plus the character-based
    fallback (pynput_key_to_token)."""
    base = keyboard_module.Listener
    if not callable(getattr(base, '_handle_message', None)):
        return None

    class _RawKeycodeListener(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.last_x_keycode = None

        def _handle_message(self, display, event, *rest):
            self.last_x_keycode = getattr(event, 'detail', None)
            try:
                return super()._handle_message(display, event, *rest)
            finally:
                self.last_x_keycode = None

    return _RawKeycodeListener(on_press=on_press, on_release=on_release)


class InputBackend(ABC):
    """
    Abstract base class for input backends.
    This class defines the interface that all input backends must implement.
    """

    @classmethod
    @abstractmethod
    def is_available(cls) -> bool:
        """
        Check if this input backend is available on the current system.

        Returns:
            bool: True if the backend is available, False otherwise.
        """
        pass

    @abstractmethod
    def start(self):
        """
        Start the input backend.
        This method should initialize any necessary resources and begin listening for input events.
        """
        pass

    @abstractmethod
    def stop(self):
        """
        Stop the input backend.
        This method should clean up any resources and stop listening for input events.
        """
        pass

    @abstractmethod
    def on_input_event(self, event: tuple[KeyCode, InputEvent]):
        """
        Handle an input event.
        This method is called when an input event is detected.

        :param event (Tuple[KeyCode, InputEvent]): A tuple containing the key code and the type of event.
        """
        pass

class KeyChord:
    """
    Represents a combination of keys that need to be pressed simultaneously.
    """

    def __init__(self, keys: Set[KeyCode | frozenset[KeyCode]]):
        """Initialize the KeyChord."""
        self.keys = keys
        self.pressed_keys: Set[KeyCode] = set()

    def update(self, key: KeyCode, event_type: InputEvent) -> bool:
        """Update the state of pressed keys and check if the chord is active."""
        if event_type == InputEvent.KEY_PRESS:
            self.pressed_keys.add(key)
        elif event_type == InputEvent.KEY_RELEASE:
            self.pressed_keys.discard(key)

        return self.is_active()

    def is_active(self) -> bool:
        """Check if all keys in the chord are currently pressed."""
        for key in self.keys:
            if isinstance(key, frozenset):
                if not any(k in self.pressed_keys for k in key):
                    return False
            elif key not in self.pressed_keys:
                return False
        return True

class KeyListener:
    """
    Manages input backends and listens for specific key combinations.
    """

    def __init__(self):
        """Initialize the KeyListener with backends and activation keys."""
        self.backends = []
        self.active_backend = None
        self.key_chord = None
        # Human-readable problems found while choosing a backend (e.g. "X11 listener on a
        # Wayland session"). main.py shows them once in a tray balloon — a hotkey that
        # silently never fires is the worst failure mode for a tray app.
        self.warnings = []
        self.callbacks = {
            "on_activate": [],
            "on_deactivate": []
        }
        self.load_activation_keys()
        self.initialize_backends()
        self.select_backend_from_config()

    def initialize_backends(self):
        """Initialize the input backends that are REALLY usable here.

        Order matters: evdev first (works on X11 and Wayland, layout-independent), pynput
        second. Linux: pynput depends on the `evdev` package, so `import evdev` always
        succeeds — the 0.56 build therefore picked evdev even when /dev/input was not
        readable (user not in group `input`), saw zero devices and never fired the hotkey.
        EvdevBackend.is_available() now checks for readable keyboard/mouse devices."""
        self.backends = []
        for backend_class in (EvdevBackend, PynputBackend):
            try:
                available = backend_class.is_available()
            except Exception as e:
                print(f'[KeyListener] {backend_class.__name__}: availability check failed: {e}')
                available = False
            if available:
                self.backends.append(backend_class())
        names = [b.name for b in self.backends]
        print(f'[KeyListener] usable backends: {", ".join(names) if names else "none"}')

    def select_backend_from_config(self):
        """Select the active backend based on configuration."""
        preferred_backend = ConfigManager.get_config_value('recording_options', 'input_backend')

        if preferred_backend == 'auto':
            self.select_active_backend()
        else:
            backend_map = {
                'evdev': EvdevBackend,
                'pynput': PynputBackend
            }

            if preferred_backend in backend_map:
                try:
                    self.set_active_backend(backend_map[preferred_backend])
                except ValueError:
                    print(f"Preferred backend '{preferred_backend}' is not available. Falling back to auto selection.")
                    if preferred_backend == 'evdev' and is_linux():
                        self.warnings.append(
                            'Бэкенд evdev недоступен: нет доступа к /dev/input (пользователь не в группе '
                            'input). Используется X11-слушатель (pynput).')
                    self.select_active_backend()
            else:
                print(f"Unknown backend '{preferred_backend}'. Falling back to auto selection.")
                self.select_active_backend()

    def select_active_backend(self):
        """Select the first usable backend as active (never raises: a tray app must come up
        even if the hotkey cannot be listened to — the user is told via self.warnings)."""
        if not self.backends:
            self.active_backend = None
            msg = ('Не найдено ни одной библиотеки для отслеживания клавиш — горячая клавиша '
                   'работать не будет.')
            print(f'[KeyListener] {msg}')
            self.warnings.append(msg)
            return
        self.active_backend = self.backends[0]
        self.active_backend.on_input_event = self.on_input_event
        self._note_backend_choice()

    @property
    def backend_name(self) -> Optional[str]:
        return self.active_backend.name if self.active_backend else None

    def _note_backend_choice(self):
        """Log the chosen backend; on Linux explain the known limitations of the fallback."""
        name = self.backend_name
        print(f'[KeyListener] active backend: {name}')
        if not is_linux() or name != 'pynput':
            return
        if is_wayland_session():
            self.warnings.append(
                'Сеанс Wayland: кнопка записи ловится через X11 и может не срабатывать, когда '
                'активно другое окно. Решение: добавить себя в группу input командой\n'
                '  sudo usermod -aG input $USER\n'
                'и войти в систему заново (программа начнёт слушать клавиши напрямую), либо на '
                'экране входа выбрать сеанс «… на Xorg».')
        else:
            print('[KeyListener] evdev: нет доступа к /dev/input (группа input) — слушаем клавиши через X11.')

    def set_active_backend(self, backend_class):
        """Set a specific backend as active."""
        new_backend = next((b for b in self.backends if isinstance(b, backend_class)), None)
        if new_backend:
            if self.active_backend:
                self.stop()
            self.active_backend = new_backend
            self.active_backend.on_input_event = self.on_input_event
            self.start()
        else:
            raise ValueError(f"Backend {backend_class.__name__} is not available")

    def update_backend(self):
        """Update the active backend based on current configuration."""
        self.select_backend_from_config()

    def start(self):
        """Start the active backend (no-op, with a console note, when there is none)."""
        if self.active_backend:
            self.active_backend.start()
        else:
            print('[KeyListener] start(): no input backend — the activation key is not being listened to')

    def stop(self):
        """Stop the active backend."""
        if self.active_backend:
            self.active_backend.stop()

    def load_activation_keys(self):
        """Load activation keys from configuration."""
        key_combination = ConfigManager.get_config_value('recording_options', 'activation_key')
        keys = self.parse_key_combination(key_combination)
        self.set_activation_keys(keys)

    def parse_key_combination(self, combination_string: str) -> Set[KeyCode | frozenset[KeyCode]]:
        """Parse a string representation of key combination into a set of KeyCodes."""
        keys = set()
        key_map = {
            'CTRL': frozenset({KeyCode.CTRL_LEFT, KeyCode.CTRL_RIGHT}),
            'SHIFT': frozenset({KeyCode.SHIFT_LEFT, KeyCode.SHIFT_RIGHT}),
            'ALT': frozenset({KeyCode.ALT_LEFT, KeyCode.ALT_RIGHT}),
            'META': frozenset({KeyCode.META_LEFT, KeyCode.META_RIGHT}),
        }

        for key in combination_string.upper().split('+'):
            key = key.strip()
            if key in key_map:
                keys.add(key_map[key])
            else:
                try:
                    keycode = KeyCode[key]
                    keys.add(keycode)
                except KeyError:
                    print(f"Unknown key: {key}")
        return keys

    def set_activation_keys(self, keys: Set[KeyCode]):
        """Set the activation keys for the KeyChord."""
        self.key_chord = KeyChord(keys)

    def on_input_event(self, event):
        """Handle input events and trigger callbacks if the key chord becomes active or inactive."""
        if not self.key_chord or not self.active_backend:
            return

        key, event_type = event

        was_active = self.key_chord.is_active()
        is_active = self.key_chord.update(key, event_type)

        if not was_active and is_active:
            self._trigger_callbacks("on_activate")
        elif was_active and not is_active:
            self._trigger_callbacks("on_deactivate")

    def add_callback(self, event: str, callback: Callable):
        """Add a callback function for a specific event."""
        if event in self.callbacks:
            self.callbacks[event].append(callback)

    def _trigger_callbacks(self, event: str):
        """Trigger all callbacks associated with a specific event."""
        for callback in self.callbacks.get(event, []):
            callback()

    def update_activation_keys(self):
        """Update activation keys from the current configuration."""
        self.load_activation_keys()

class EvdevBackend(InputBackend):
    """
    Backend for handling input events using the evdev library (Linux: reads /dev/input/event*
    directly — works on X11 and Wayland, needs read access to the devices, i.e. the user in
    group `input`).
    """

    name = 'evdev'
    RESCAN_INTERVAL = 2.0   # seconds between checks for newly plugged-in devices

    @classmethod
    def is_available(cls) -> bool:
        """evdev is usable only if the module imports AND at least one readable keyboard or
        mouse device exists. `import evdev` alone is not enough: pynput pulls evdev in on Linux,
        so it is always importable, while /dev/input is normally NOT readable (group `input`)."""
        try:
            import evdev
        except ImportError:
            return False
        try:
            devices = cls._usable_devices(evdev)
        except Exception as e:
            print(f'[EvdevBackend] device scan failed: {e}')
            return False
        if not devices:
            print('[EvdevBackend] no readable keyboard/mouse in /dev/input — backend not usable')
            return False
        return True

    @staticmethod
    def _usable_devices(evdev):
        """Paths of readable+writable /dev/input/event* nodes that are a keyboard or a mouse
        (have EV_KEY with letter/space keys or mouse buttons). Power buttons, lid switches and
        the like are skipped."""
        e = evdev.ecodes
        wanted = {e.KEY_SPACE, e.KEY_A, e.KEY_ENTER, e.BTN_LEFT, e.BTN_MIDDLE}
        found = []
        for path in evdev.list_devices():       # only nodes we can actually open
            try:
                dev = evdev.InputDevice(path)
            except OSError:
                continue
            try:
                keys = dev.capabilities().get(e.EV_KEY, [])
                if wanted.intersection(keys):
                    found.append(path)
            except Exception:
                pass
            finally:
                try:
                    dev.close()
                except Exception:
                    pass
        return found

    def __init__(self):
        """Initialize the EvdevBackend."""
        self.devices = []
        self.key_map = None
        self.evdev = None
        self.thread = None
        self.stop_event = None

    def start(self):
        """Start the evdev backend."""
        import evdev
        self.evdev = evdev
        self.key_map = self._create_key_map()
        self.devices = []
        for path in self._usable_devices(evdev):
            self._open_device(path)
        print(f'[EvdevBackend] listening on {len(self.devices)} device(s)')
        self.stop_event = threading.Event()
        self._start_listening()

    def _open_device(self, path):
        try:
            self.devices.append(self.evdev.InputDevice(path))
        except OSError as e:
            print(f'[EvdevBackend] cannot open {path}: {e}')

    def stop(self):
        """Stop the evdev backend and clean up resources."""
        if self.stop_event:
            self.stop_event.set()

        if self.thread:
            self.thread.join(timeout=1)  # Wait for up to 1 second
            if self.thread.is_alive():
                print("Thread did not terminate in time. Forcing exit.")
            self.thread = None

        # Close all devices
        for device in self.devices:
            try:
                device.close()
            except Exception:
                pass  # Ignore errors when closing devices
        self.devices = []

    def _start_listening(self):
        """Start the listening thread (daemon: it must never keep the process alive)."""
        self.thread = threading.Thread(target=self._listen_loop, name='evdev-listener', daemon=True)
        self.thread.start()

    def _listen_loop(self):
        """Main loop for listening to input events. Every RESCAN_INTERVAL seconds it also picks
        up devices plugged in after start (a mouse connected later must work too)."""
        import select
        import time
        next_scan = time.monotonic() + self.RESCAN_INTERVAL
        while not self.stop_event.is_set():
            try:
                # Wait for input events with a timeout of 0.1 seconds
                r, _, _ = select.select(self.devices, [], [], 0.1)
                for device in r:
                    self._read_device_events(device)
                if time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + self.RESCAN_INTERVAL
                    self._rescan_devices()
            except Exception as e:
                if self.stop_event.is_set():
                    break
                print(f"Unexpected error in _listen_loop: {e}")

    def _rescan_devices(self):
        """Open keyboard/mouse devices that appeared since the last scan (hot-plug)."""
        try:
            known = {d.path for d in self.devices}
            for path in self._usable_devices(self.evdev):
                if path not in known:
                    print(f'[EvdevBackend] new device: {path}')
                    self._open_device(path)
        except Exception as e:
            print(f'[EvdevBackend] rescan failed: {e}')

    def _read_device_events(self, device):
        """Read and process events from a single device."""
        try:
            for event in device.read():
                if event.type == self.evdev.ecodes.EV_KEY:
                    self._handle_input_event(event)
        except Exception as e:
            self._handle_device_error(device, e)

    def _handle_device_error(self, device, error):
        """Handle errors that occur when reading from a device."""
        import errno
        if isinstance(error, BlockingIOError) and error.errno == errno.EAGAIN:
            return  # Non-blocking IO is expected, just continue
        if isinstance(error, OSError) and (error.errno == errno.EBADF or error.errno == errno.ENODEV):
            print(f"Device {device.path} is no longer available. Removing it.")
            self.devices.remove(device)
        else:
            print(f"Unexpected error reading device: {error}")

    def _handle_input_event(self, event):
        """Process a single input event."""
        key_code, event_type = self._translate_key_event(event)
        if key_code is not None and event_type is not None:
            self.on_input_event((key_code, event_type))

    def _translate_key_event(self, event) -> tuple[KeyCode | None, InputEvent | None]:
        """Translate an evdev event to our internal representation."""
        key_event = self.evdev.categorize(event)
        if not isinstance(key_event, self.evdev.events.KeyEvent):
            return None, None

        key_code = self.key_map.get(key_event.scancode)
        if key_code is None:
            return None, None

        if key_event.keystate in [key_event.key_down, key_event.key_hold]:
            event_type = InputEvent.KEY_PRESS
        elif key_event.keystate == key_event.key_up:
            event_type = InputEvent.KEY_RELEASE
        else:
            return None, None

        return key_code, event_type

    def _create_key_map(self):
        """Mapping from evdev key codes to our internal KeyCode enum (shared table)."""
        return dict(LINUX_KEYCODE_MAP)

    def on_input_event(self, event):
        """
        Callback method to be overridden by the KeyListener.
        This method is called for each processed input event.
        """
        pass

class PynputBackend(InputBackend):
    """
    Input backend implementation using the pynput library (Windows hooks; X11 on Linux).
    """

    name = 'pynput'

    @classmethod
    def is_available(cls) -> bool:
        """Check if pynput library is available."""
        try:
            import pynput
            return True
        except ImportError:
            return False

    def __init__(self):
        """Initialize PynputBackend."""
        self.keyboard_listener = None
        self.mouse_listener = None
        self.keyboard = None
        self.mouse = None
        self.key_map = None
        self._running = False

    def start(self):
        """Start listening for keyboard and mouse events.

        Idempotent: if already running, this is a no-op. Calling start() twice
        without an explicit stop() between them used to create two listener
        objects feeding duplicate events into KeyChord and racing on_activate
        callbacks. Now we just early-return.
        """
        if self._running:
            print('[PynputBackend] start() ignored (already running)')
            return

        if self.keyboard is None or self.mouse is None:
            from pynput import keyboard, mouse
            self.keyboard = keyboard
            self.mouse = mouse
            self.key_map = self._create_key_map()

        self.keyboard_listener = None
        if is_linux():
            # X11: listener that also reports the raw keycode -> layout-independent matching.
            try:
                self.keyboard_listener = make_x11_keyboard_listener(
                    self.keyboard, self._on_keyboard_press, self._on_keyboard_release)
            except Exception as e:
                print(f'[PynputBackend] raw-keycode listener unavailable ({e}); using the plain one')
                self.keyboard_listener = None
        if self.keyboard_listener is None:
            self.keyboard_listener = self.keyboard.Listener(
                on_press=self._on_keyboard_press,
                on_release=self._on_keyboard_release
            )
        self.mouse_listener = self.mouse.Listener(
            on_click=self._on_mouse_click
        )
        self.keyboard_listener.start()
        self.mouse_listener.start()
        self._running = True
        print('[PynputBackend] started')

    def stop(self):
        """Stop listening for keyboard and mouse events.

        Joins listener threads with a short timeout so the Windows low-level
        hook is fully released before any subsequent start() registers a new
        one.
        """
        if not self._running:
            return
        if self.keyboard_listener:
            try:
                self.keyboard_listener.stop()
                self.keyboard_listener.join(timeout=0.5)
            except Exception as e:
                print(f'[PynputBackend] keyboard listener stop error: {e}')
            self.keyboard_listener = None
        if self.mouse_listener:
            try:
                self.mouse_listener.stop()
                self.mouse_listener.join(timeout=0.5)
            except Exception as e:
                print(f'[PynputBackend] mouse listener stop error: {e}')
            self.mouse_listener = None
        self._running = False
        print('[PynputBackend] stopped')

    def _keyboard_key_code(self, key) -> Optional[KeyCode]:
        """pynput key -> KeyCode. Order: raw X keycode (Linux: physical key, any layout) ->
        direct pynput map -> character/keysym normalisation. None = unknown key, IGNORED.
        (0.56 mapped every unknown key to SPACE, so e.g. Shift+Ф counted as Shift+Space.)"""
        raw = getattr(self.keyboard_listener, 'last_x_keycode', None)
        if raw is not None:
            key_code = LINUX_KEYCODE_MAP.get(raw - X11_KEYCODE_OFFSET)
            if key_code is not None:
                return key_code
        if key is None:
            return None
        key_code = self.key_map.get(key)
        if key_code is not None:
            return key_code
        token = pynput_key_to_token(key)
        if token:
            try:
                return KeyCode[token]
            except KeyError:
                pass
        return None

    def _handle_keyboard(self, key, is_press):
        key_code = self._keyboard_key_code(key)
        if key_code is None:
            return
        self.on_input_event((key_code, InputEvent.KEY_PRESS if is_press else InputEvent.KEY_RELEASE))

    def _on_keyboard_press(self, key):
        """Handle keyboard press events."""
        self._handle_keyboard(key, True)

    def _on_keyboard_release(self, key):
        """Handle keyboard release events."""
        self._handle_keyboard(key, False)

    def _on_mouse_click(self, x, y, button, pressed):
        """Handle mouse click events (unknown buttons are ignored)."""
        key_code = self.key_map.get(button)
        if key_code is None:
            return
        self.on_input_event((key_code, InputEvent.KEY_PRESS if pressed else InputEvent.KEY_RELEASE))

    def _create_key_map(self):
        """Create a mapping from pynput keys to our internal KeyCode enum."""
        key_map = {
            # Modifier keys
            self.keyboard.Key.ctrl_l: KeyCode.CTRL_LEFT,
            self.keyboard.Key.ctrl_r: KeyCode.CTRL_RIGHT,
            self.keyboard.Key.shift_l: KeyCode.SHIFT_LEFT,
            self.keyboard.Key.shift_r: KeyCode.SHIFT_RIGHT,
            self.keyboard.Key.alt_l: KeyCode.ALT_LEFT,
            self.keyboard.Key.alt_r: KeyCode.ALT_RIGHT,
            self.keyboard.Key.cmd_l: KeyCode.META_LEFT,
            self.keyboard.Key.cmd_r: KeyCode.META_RIGHT,

            # Function keys
            self.keyboard.Key.f1: KeyCode.F1,
            self.keyboard.Key.f2: KeyCode.F2,
            self.keyboard.Key.f3: KeyCode.F3,
            self.keyboard.Key.f4: KeyCode.F4,
            self.keyboard.Key.f5: KeyCode.F5,
            self.keyboard.Key.f6: KeyCode.F6,
            self.keyboard.Key.f7: KeyCode.F7,
            self.keyboard.Key.f8: KeyCode.F8,
            self.keyboard.Key.f9: KeyCode.F9,
            self.keyboard.Key.f10: KeyCode.F10,
            self.keyboard.Key.f11: KeyCode.F11,
            self.keyboard.Key.f12: KeyCode.F12,
            self.keyboard.Key.f13: KeyCode.F13,
            self.keyboard.Key.f14: KeyCode.F14,
            self.keyboard.Key.f15: KeyCode.F15,
            self.keyboard.Key.f16: KeyCode.F16,
            self.keyboard.Key.f17: KeyCode.F17,
            self.keyboard.Key.f18: KeyCode.F18,
            self.keyboard.Key.f19: KeyCode.F19,
            self.keyboard.Key.f20: KeyCode.F20,

            # Number keys
            self.keyboard.KeyCode.from_char('1'): KeyCode.ONE,
            self.keyboard.KeyCode.from_char('2'): KeyCode.TWO,
            self.keyboard.KeyCode.from_char('3'): KeyCode.THREE,
            self.keyboard.KeyCode.from_char('4'): KeyCode.FOUR,
            self.keyboard.KeyCode.from_char('5'): KeyCode.FIVE,
            self.keyboard.KeyCode.from_char('6'): KeyCode.SIX,
            self.keyboard.KeyCode.from_char('7'): KeyCode.SEVEN,
            self.keyboard.KeyCode.from_char('8'): KeyCode.EIGHT,
            self.keyboard.KeyCode.from_char('9'): KeyCode.NINE,
            self.keyboard.KeyCode.from_char('0'): KeyCode.ZERO,

            # Letter keys
            self.keyboard.KeyCode.from_char('a'): KeyCode.A,
            self.keyboard.KeyCode.from_char('b'): KeyCode.B,
            self.keyboard.KeyCode.from_char('c'): KeyCode.C,
            self.keyboard.KeyCode.from_char('d'): KeyCode.D,
            self.keyboard.KeyCode.from_char('e'): KeyCode.E,
            self.keyboard.KeyCode.from_char('f'): KeyCode.F,
            self.keyboard.KeyCode.from_char('g'): KeyCode.G,
            self.keyboard.KeyCode.from_char('h'): KeyCode.H,
            self.keyboard.KeyCode.from_char('i'): KeyCode.I,
            self.keyboard.KeyCode.from_char('j'): KeyCode.J,
            self.keyboard.KeyCode.from_char('k'): KeyCode.K,
            self.keyboard.KeyCode.from_char('l'): KeyCode.L,
            self.keyboard.KeyCode.from_char('m'): KeyCode.M,
            self.keyboard.KeyCode.from_char('n'): KeyCode.N,
            self.keyboard.KeyCode.from_char('o'): KeyCode.O,
            self.keyboard.KeyCode.from_char('p'): KeyCode.P,
            self.keyboard.KeyCode.from_char('q'): KeyCode.Q,
            self.keyboard.KeyCode.from_char('r'): KeyCode.R,
            self.keyboard.KeyCode.from_char('s'): KeyCode.S,
            self.keyboard.KeyCode.from_char('t'): KeyCode.T,
            self.keyboard.KeyCode.from_char('u'): KeyCode.U,
            self.keyboard.KeyCode.from_char('v'): KeyCode.V,
            self.keyboard.KeyCode.from_char('w'): KeyCode.W,
            self.keyboard.KeyCode.from_char('x'): KeyCode.X,
            self.keyboard.KeyCode.from_char('y'): KeyCode.Y,
            self.keyboard.KeyCode.from_char('z'): KeyCode.Z,

            # Special keys
            self.keyboard.Key.space: KeyCode.SPACE,
            self.keyboard.Key.enter: KeyCode.ENTER,
            self.keyboard.Key.tab: KeyCode.TAB,
            self.keyboard.Key.backspace: KeyCode.BACKSPACE,
            self.keyboard.Key.esc: KeyCode.ESC,
            self.keyboard.Key.insert: KeyCode.INSERT,
            self.keyboard.Key.delete: KeyCode.DELETE,
            self.keyboard.Key.home: KeyCode.HOME,
            self.keyboard.Key.end: KeyCode.END,
            self.keyboard.Key.page_up: KeyCode.PAGE_UP,
            self.keyboard.Key.page_down: KeyCode.PAGE_DOWN,
            self.keyboard.Key.caps_lock: KeyCode.CAPS_LOCK,
            self.keyboard.Key.num_lock: KeyCode.NUM_LOCK,
            self.keyboard.Key.scroll_lock: KeyCode.SCROLL_LOCK,
            self.keyboard.Key.pause: KeyCode.PAUSE,
            self.keyboard.Key.print_screen: KeyCode.PRINT_SCREEN,

            # Arrow keys
            self.keyboard.Key.up: KeyCode.UP,
            self.keyboard.Key.down: KeyCode.DOWN,
            self.keyboard.Key.left: KeyCode.LEFT,
            self.keyboard.Key.right: KeyCode.RIGHT,

            # Numpad keys
            self.keyboard.Key.num_lock: KeyCode.NUM_LOCK,
            self.keyboard.KeyCode.from_vk(96): KeyCode.NUMPAD_0,
            self.keyboard.KeyCode.from_vk(97): KeyCode.NUMPAD_1,
            self.keyboard.KeyCode.from_vk(98): KeyCode.NUMPAD_2,
            self.keyboard.KeyCode.from_vk(99): KeyCode.NUMPAD_3,
            self.keyboard.KeyCode.from_vk(100): KeyCode.NUMPAD_4,
            self.keyboard.KeyCode.from_vk(101): KeyCode.NUMPAD_5,
            self.keyboard.KeyCode.from_vk(102): KeyCode.NUMPAD_6,
            self.keyboard.KeyCode.from_vk(103): KeyCode.NUMPAD_7,
            self.keyboard.KeyCode.from_vk(104): KeyCode.NUMPAD_8,
            self.keyboard.KeyCode.from_vk(105): KeyCode.NUMPAD_9,
            self.keyboard.KeyCode.from_vk(107): KeyCode.NUMPAD_ADD,
            self.keyboard.KeyCode.from_vk(109): KeyCode.NUMPAD_SUBTRACT,
            self.keyboard.KeyCode.from_vk(106): KeyCode.NUMPAD_MULTIPLY,
            self.keyboard.KeyCode.from_vk(111): KeyCode.NUMPAD_DIVIDE,
            self.keyboard.KeyCode.from_vk(110): KeyCode.NUMPAD_DECIMAL,

            # Additional special characters
            self.keyboard.KeyCode.from_char('-'): KeyCode.MINUS,
            self.keyboard.KeyCode.from_char('='): KeyCode.EQUALS,
            self.keyboard.KeyCode.from_char('['): KeyCode.LEFT_BRACKET,
            self.keyboard.KeyCode.from_char(']'): KeyCode.RIGHT_BRACKET,
            self.keyboard.KeyCode.from_char(';'): KeyCode.SEMICOLON,
            self.keyboard.KeyCode.from_char("'"): KeyCode.QUOTE,
            self.keyboard.KeyCode.from_char('`'): KeyCode.BACKQUOTE,
            self.keyboard.KeyCode.from_char('\\'): KeyCode.BACKSLASH,
            self.keyboard.KeyCode.from_char(','): KeyCode.COMMA,
            self.keyboard.KeyCode.from_char('.'): KeyCode.PERIOD,
            self.keyboard.KeyCode.from_char('/'): KeyCode.SLASH,

            # Media keys
            self.keyboard.Key.media_volume_mute: KeyCode.AUDIO_MUTE,
            self.keyboard.Key.media_volume_down: KeyCode.AUDIO_VOLUME_DOWN,
            self.keyboard.Key.media_volume_up: KeyCode.AUDIO_VOLUME_UP,
            self.keyboard.Key.media_play_pause: KeyCode.MEDIA_PLAY_PAUSE,
            self.keyboard.Key.media_next: KeyCode.MEDIA_NEXT,
            self.keyboard.Key.media_previous: KeyCode.MEDIA_PREVIOUS,

            # Mouse buttons
            self.mouse.Button.left: KeyCode.MOUSE_LEFT,
            self.mouse.Button.right: KeyCode.MOUSE_RIGHT,
            self.mouse.Button.middle: KeyCode.MOUSE_MIDDLE,
        }
        # Side buttons: X11 names them button8/button9, Windows x1/x2 (absent on some platforms).
        for attr, code in (('button8', KeyCode.MOUSE_BACK), ('button9', KeyCode.MOUSE_FORWARD),
                           ('x1', KeyCode.MOUSE_BACK), ('x2', KeyCode.MOUSE_FORWARD)):
            button = getattr(self.mouse.Button, attr, None)
            if button is not None:
                key_map[button] = code
        return key_map

    def on_input_event(self, event):
        """
        Callback method to be set by the KeyListener.
        This method is called for each processed input event.
        """
        pass
