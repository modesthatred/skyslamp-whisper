"""Groq quota tracking for Settings → Model («Лимиты Groq»).

- Requests per day: exact, from the server's x-ratelimit-limit/remaining/reset-requests response
  headers (the only quota the transcription endpoint reports in headers).
- Audio seconds per hour / per day: the server does not expose these, so they are counted here
  per upload — every recognition pass of every take is one upload — in rolling windows (an hour /
  a day back from now, not calendar periods, which is how Groq meters them).
- A 429 «Rate limit reached …» message from the server is remembered and shown as-is.
Free tier of whisper-large-v3 (October 2026): 20 requests/min, 2000 requests/day, 7200 audio
seconds/hour, 28800 audio seconds/day. The two audio limits are config values
(model_options.api.quota_audio_seconds_hour / _day) so a paid tier can be entered.
State persists in logs/usage.json, so the 24-hour window survives restarts. Never raises.
"""
import json
import os
import re
import threading
import time

DEFAULT_AUDIO_HOUR = 7200
DEFAULT_AUDIO_DAY = 28800

_lock = threading.Lock()
_state = {'uploads': [], 'requests': None, 'last_429': None}
_loaded = False
_PATH = os.path.join('logs', 'usage.json')

_DUR = re.compile(r'(\d+(?:\.\d+)?)\s*(ms|d|h|m|s)')
_UNIT = {'d': 86400.0, 'h': 3600.0, 'm': 60.0, 's': 1.0, 'ms': 0.001}
_429_NUMBERS = re.compile(r'Limit\s+(\d+),\s*Used\s+(\d+),\s*Requested\s+(\d+)', re.I)
_429_RETRY = re.compile(r'try again in\s+([\d.]+(?:ms|d|h|m|s)(?:[\d.]+(?:ms|d|h|m|s))*)', re.I)


def parse_duration(text):
    """Groq's reset format ('5m2.4s', '1h2m3s', '250ms', '2.5s') -> seconds; None if unparseable."""
    if not text:
        return None
    total, found = 0.0, False
    for num, unit in _DUR.findall(str(text)):
        found = True
        total += float(num) * _UNIT[unit]
    return total if found else None


def _load():
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        with open(_PATH, encoding='utf-8') as f:
            data = json.load(f)
        _state['uploads'] = [(float(t), float(s)) for t, s in data.get('uploads', [])]
        _state['requests'] = data.get('requests')
        _state['last_429'] = data.get('last_429')
    except Exception:
        pass
    _prune()


def _prune(now=None):
    cutoff = (now or time.time()) - 86400
    _state['uploads'] = [(t, s) for t, s in _state['uploads'] if t >= cutoff]


def _save():
    try:
        os.makedirs(os.path.dirname(_PATH) or '.', exist_ok=True)
        tmp = _PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'uploads': _state['uploads'], 'requests': _state['requests'],
                       'last_429': _state['last_429']}, f)
        os.replace(tmp, _PATH)
    except Exception:
        pass


def record_upload(audio_seconds, headers=None):
    """One upload went through: count its audio seconds and read the request-quota headers."""
    try:
        with _lock:
            _load()
            now = time.time()
            if audio_seconds and float(audio_seconds) > 0:
                _state['uploads'].append((now, float(audio_seconds)))
            if headers is not None:
                try:
                    h = {str(k).lower(): v for k, v in dict(headers).items()}
                except Exception:
                    h = {}
                lim, rem = h.get('x-ratelimit-limit-requests'), h.get('x-ratelimit-remaining-requests')
                if lim is not None and rem is not None:
                    try:
                        _state['requests'] = {
                            'limit': int(lim), 'remaining': int(rem),
                            'reset_seconds': parse_duration(h.get('x-ratelimit-reset-requests')),
                            'at': now,
                        }
                    except Exception:
                        pass
            _prune(now)
            _save()
    except Exception:
        pass


def record_rate_limited(message):
    """The server answered 429: remember what it said (which limit, numbers, retry-after)."""
    try:
        text = str(message or '')
        info = {'at': time.time(), 'message': text[:300]}
        m = _429_NUMBERS.search(text)
        if m:
            info.update(limit=int(m.group(1)), used=int(m.group(2)), requested=int(m.group(3)))
        low = text.lower()
        if 'per hour' in low or 'asph' in low:
            info['kind'] = 'audio_hour'
        elif 'per day' in low and 'audio' in low or 'aspd' in low:
            info['kind'] = 'audio_day'
        elif 'per day' in low or 'rpd' in low:
            info['kind'] = 'requests_day'
        elif 'per minute' in low or 'rpm' in low:
            info['kind'] = 'requests_minute'
        r = _429_RETRY.search(text)
        if r:
            info['retry_seconds'] = parse_duration(r.group(1))
        with _lock:
            _load()
            _state['last_429'] = info
            _save()
    except Exception:
        pass


def snapshot(limit_hour=DEFAULT_AUDIO_HOUR, limit_day=DEFAULT_AUDIO_DAY):
    """Current picture for the UI (all numbers in seconds)."""
    with _lock:
        _load()
        now = time.time()
        _prune(now)
        hour = [(t, s) for t, s in _state['uploads'] if t >= now - 3600]
        used_hour = sum(s for _, s in hour)
        used_day = sum(s for _, s in _state['uploads'])
        frees_hour = (min(t for t, _ in hour) + 3600 - now) if hour else 0.0
        frees_day = (min(t for t, _ in _state['uploads']) + 86400 - now) if _state['uploads'] else 0.0
        req = dict(_state['requests']) if _state['requests'] else None
        if req and req.get('reset_seconds') is not None:
            req['reset_in'] = max(0.0, float(req['reset_seconds']) - (now - float(req.get('at', now))))
        return {
            'audio_hour': {'used': used_hour, 'limit': float(limit_hour or 0), 'frees_in': max(0.0, frees_hour)},
            'audio_day': {'used': used_day, 'limit': float(limit_day or 0), 'frees_in': max(0.0, frees_day)},
            'requests': req,
            'last_429': _state['last_429'],
            'uploads_day': len(_state['uploads']),
        }
