import time
import pyperclip
from pynput.keyboard import Controller as PynputController, Key

from utils import ConfigManager


class InputSimulator:
    """
    Type recognised text into the active window.

    This fork ships two methods: 'clipboard' (default/recommended — copy then Ctrl+V,
    fast and keyboard-layout-independent) and 'pynput' (per-character typing, the
    fallback). The Linux-only ydotool/dotool backends were removed as dead code.
    """

    def __init__(self):
        """Initialize the InputSimulator with the configured method."""
        self.input_method = ConfigManager.get_config_value('post_processing', 'input_method')
        self.keyboard = PynputController()

    def typewrite(self, text):
        """Insert `text` into the active window using the configured method."""
        if self.input_method == 'pynput':
            interval = ConfigManager.get_config_value('post_processing', 'writing_key_press_delay') or 0.005
            self._typewrite_pynput(text, interval)
        else:
            # 'clipboard' (and any unknown value) paste via Ctrl+V.
            self._typewrite_clipboard(text)

    def _typewrite_clipboard(self, text):
        """
        Paste text via the system clipboard:
          1. copy `text` to the clipboard
          2. emulate Ctrl+V via the Windows API (more reliable than pynput modifiers)
          3. leave the text on the clipboard (intentional — it can be re-pasted manually
             from clipboard history if focus was lost during insertion)
        """
        try:
            pyperclip.copy(text)
        except Exception as e:
            print(f"clipboard copy failed, falling back to pynput typing: {e}")
            self._typewrite_pynput(text, 0.005)
            return
        # Confirm the clipboard actually holds our text before pasting, but don't burn a
        # fixed 100-200ms doing it (the old code slept 0.1s blind, then maybe another
        # 0.1s). Poll in ~5ms steps and break the instant it matches — real propagation
        # is usually <15ms. The ~100ms ceiling is only a safety cap, never longer than
        # the old blind sleeps. Each read is guarded: a rival app momentarily holding the
        # single Win32 clipboard lock raises, so we just retry.
        for _ in range(20):                 # up to ~100ms
            try:
                if pyperclip.paste() == text:
                    break
            except Exception:
                pass
            time.sleep(0.005)
        self._send_ctrl_v()

    def _send_ctrl_v(self):
        """
        Press Ctrl+V via the Windows API (keybd_event). Falls back to pynput on non-Windows.
        """
        try:
            import ctypes
            VK_CONTROL = 0x11
            VK_V = 0x56
            KEYEVENTF_KEYUP = 0x0002
            user32 = ctypes.windll.user32
            user32.keybd_event(VK_CONTROL, 0, 0, 0)
            user32.keybd_event(VK_V, 0, 0, 0)
            # keybd_event is asynchronous: hold briefly so the target's message pump
            # consumes Ctrl-down + V-down before the key-ups. Too short a hold risks a
            # dropped/garbled paste (bare 'v', stuck Ctrl) on a loaded machine — 30ms is
            # the tested-safe minimum, so do NOT shorten it.
            time.sleep(0.03)
            user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
        except (AttributeError, OSError):
            # not Windows — use pynput fallback
            with self.keyboard.pressed(Key.ctrl):
                self.keyboard.press('v')
                self.keyboard.release('v')

    def _typewrite_pynput(self, text, interval):
        """
        Simulate typing character by character (fallback method).

        Args:
            text (str): The text to type.
            interval (float): The interval between keystrokes in seconds.
        """
        for char in text:
            self.keyboard.press(char)
            self.keyboard.release(char)
            time.sleep(interval)

    def cleanup(self):
        """No-op; kept for interface compatibility with main.cleanup()."""
        pass
