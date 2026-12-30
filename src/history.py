"""Local dictation history (newest last in history.jsonl, next to the app).

Every successfully inserted transcription is appended as one JSON line.  The file
is capped (last MAX_ENTRIES entries) and is git-ignored.  The tray menu's
"История диктовок" submenu shows the newest entries and copies a clicked one back
to the clipboard.  No network, no telemetry: purely a local convenience file.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

MAX_ENTRIES = 200
_lock = threading.Lock()


def history_file() -> str:
    override = os.environ.get('SKYSLAMP_HISTORY_FILE')
    if override:
        return os.path.abspath(override)
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.abspath('.')
    return os.path.join(base, 'history.jsonl')


def add_entry(text: str, mode: str = 'ru', source: str = 'dictation') -> bool:
    """Append a non-empty transcription.  Never raises; returns True on success."""
    clean = (text or '').strip()
    if not clean:
        return False
    entry = {'ts': time.time(), 'text': clean, 'mode': mode, 'source': source}
    try:
        path = history_file()
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with _lock:
            rows = _read_rows(path)
            rows.append(entry)
            if len(rows) > MAX_ENTRIES:
                rows = rows[-MAX_ENTRIES:]
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False) + '\n')
            os.replace(tmp, path)
        return True
    except Exception:
        return False


def _read_rows(path: str) -> list:
    rows = []
    try:
        if not os.path.isfile(path):
            return rows
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if isinstance(row, dict) and isinstance(row.get('text'), str) and row['text'].strip():
                    rows.append(row)
    except Exception:
        pass
    return rows


def recent(limit: int = 15) -> list:
    """Newest first: [{ts, text, mode, source}, ...] (up to ``limit``)."""
    rows = _read_rows(history_file())
    rows.reverse()
    return rows[:max(0, int(limit))]


def clear() -> bool:
    """Delete the history file.  Never raises."""
    try:
        with _lock:
            path = history_file()
            if os.path.exists(path):
                os.remove(path)
        return True
    except Exception:
        return False
