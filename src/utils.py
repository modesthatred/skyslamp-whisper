import yaml
import os
import sys
import threading

APP_NAME = 'Skyslamp Whisper'
# SemVer. Bump on every published change (patch = fixes, minor = features) and add a
# matching CHANGELOG section; each version gets its own git tag and GitHub release.
APP_VERSION = '1.1.1'   # shown in Settings, written to logs/flow.log at start


class ConfigManager:
    _instance = None

    def __init__(self):
        """Initialize the ConfigManager instance."""
        self.config = None
        self.schema = None

    @classmethod
    def initialize(cls, schema_path=None):
        """Initialize the ConfigManager with the given schema path."""
        if cls._instance is None:
            # A fresh clone has src/config.example.yaml but no src/config.yaml
            # (the runtime copy is git-ignored so local settings never get committed).
            try:
                if not os.path.isfile(os.path.join('src', 'config.yaml')):
                    example = os.path.join('src', 'config.example.yaml')
                    if os.path.isfile(example):
                        import shutil
                        shutil.copyfile(example, os.path.join('src', 'config.yaml'))
            except Exception:
                pass
            cls._instance = cls()
            cls._instance.schema = cls._instance.load_config_schema(schema_path)
            cls._instance.config = cls._instance.load_default_config()
            cls._instance.load_user_config()

    @classmethod
    def get_schema(cls):
        """Get the configuration schema."""
        if cls._instance is None:
            raise RuntimeError("ConfigManager not initialized")
        return cls._instance.schema

    @classmethod
    def get_config_section(cls, *keys):
        """Get a specific section of the configuration."""
        if cls._instance is None:
            raise RuntimeError("ConfigManager not initialized")

        section = cls._instance.config
        for key in keys:
            if isinstance(section, dict) and key in section:
                section = section[key]
            else:
                return {}
        return section

    @classmethod
    def get_config_value(cls, *keys):
        """Get a specific configuration value using nested keys."""
        if cls._instance is None:
            raise RuntimeError("ConfigManager not initialized")

        value = cls._instance.config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return None
        return value

    @classmethod
    def set_config_value(cls, value, *keys):
        """Set a specific configuration value using nested keys."""
        if cls._instance is None:
            raise RuntimeError("ConfigManager not initialized")

        config = cls._instance.config
        for key in keys[:-1]:
            if key not in config:
                config[key] = {}
            elif not isinstance(config[key], dict):
                config[key] = {}
            config = config[key]
        config[keys[-1]] = value

    @staticmethod
    def load_config_schema(schema_path=None):
        """Load the configuration schema from a YAML file."""
        if schema_path is None:
            if getattr(sys, 'frozen', False):
                # Packaged .exe (PyInstaller, onedir): config_schema.yaml sits in a
                # 'src' folder next to the executable.
                base_dir = os.path.join(os.path.dirname(sys.executable), 'src')
            else:
                base_dir = os.path.dirname(os.path.abspath(__file__))
            schema_path = os.path.join(base_dir, 'config_schema.yaml')

        with open(schema_path, 'r', encoding='utf-8') as file:
            schema = yaml.safe_load(file)
        return schema

    def load_default_config(self):
        """Load default configuration values from the schema."""
        def extract_value(item):
            if isinstance(item, dict):
                if 'value' in item:
                    return item['value']
                else:
                    return {k: extract_value(v) for k, v in item.items()}
            return item

        config = {}
        for category, settings in self.schema.items():
            config[category] = extract_value(settings)
        return config

    def load_user_config(self, config_path=os.path.join('src', 'config.yaml')):
        """Load user configuration and merge with default config."""
        def deep_update(source, overrides):
            for key, value in overrides.items():
                if isinstance(value, dict) and key in source:
                    deep_update(source[key], value)
                else:
                    source[key] = value

        if config_path and os.path.isfile(config_path):
            try:
                with open(config_path, 'r', encoding='utf-8') as file:
                    user_config = yaml.safe_load(file)
                    if isinstance(user_config, dict):
                        deep_update(self.config, user_config)
            except yaml.YAMLError:
                print("Error in configuration file. Using default configuration.")

    @classmethod
    def save_config(cls, config_path=os.path.join('src', 'config.yaml')):
        """Save the current configuration to a YAML file."""
        if cls._instance is None:
            raise RuntimeError("ConfigManager not initialized")
        with open(config_path, 'w', encoding='utf-8') as file:
            yaml.dump(cls._instance.config, file, default_flow_style=False,
                      allow_unicode=True, sort_keys=False)

    @classmethod
    def reload_config(cls):
        """
        Reload the configuration from the file.
        """
        if cls._instance is None:
            raise RuntimeError("ConfigManager not initialized")
        cls._instance.config = cls._instance.load_default_config()
        cls._instance.load_user_config()

    @classmethod
    def config_file_exists(cls):
        """Check if a valid config file exists."""
        config_path = os.path.join('src', 'config.yaml')
        return os.path.isfile(config_path)

    @classmethod
    def console_print(cls, message):
        """Print a message to the console if enabled in the configuration. The line goes to
        logs/flow.log in any case (flowlog tees the console; with the console off it is written
        to the file directly), so the flow of events is always on disk."""
        if cls._instance and cls._instance.config['misc']['print_to_terminal']:
            print(message)
        else:
            try:
                import flowlog
                flowlog.log_only(str(message))
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Optional cloud API key in a plain-text file at the program root (API_KEY.txt)
# ---------------------------------------------------------------------------
# Local models are the default and need no key. Users who opt into the cloud API
# can paste their key here or enter it in Settings -> API. Keeping it out of
# config.yaml means src/config.yaml stays safe to commit. API_KEY.txt is listed
# in .gitignore and must never be committed.
_API_KEY_FILENAME = 'API_KEY.txt'
_API_KEY_HEADER = (
    "# Skyslamp Whisper — optional cloud API key.\n"
    "# Local models (the default) do not need this file.\n"
    "# Groq keys start with gsk_, OpenAI keys with sk-.\n"
    "# Get a Groq key: https://console.groq.com/keys\n"
    "# Lines starting with # are ignored. Keep this file private.\n"
)


def api_key_file_path():
    """Absolute path to the plain-text key file in the PROGRAM ROOT (next to the .exe when
    frozen, else the project root). The obvious place a key lives, editable in Notepad."""
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.abspath('.')
    return os.path.join(base, _API_KEY_FILENAME)


def read_api_key_file():
    """The key from API_KEY.txt: the first non-empty line that isn't a '#' comment, trimmed.
    Returns '' if the file is missing/blank. utf-8-sig so a Notepad-saved BOM is tolerated.
    Never raises."""
    try:
        with open(api_key_file_path(), encoding='utf-8-sig') as f:
            for line in f:
                s = line.strip()
                if s and not s.startswith('#'):
                    return s
    except Exception:
        pass
    return ''


def write_api_key_file(key):
    """Write API_KEY.txt = the header comment + the key on its own line. Returns True on
    success. Never raises."""
    try:
        with open(api_key_file_path(), 'w', encoding='utf-8') as f:
            f.write(_API_KEY_HEADER)
            f.write((key or '').strip() + '\n')
        return True
    except Exception:
        return False


def resolve_api_key():
    """The cloud API key the app should use, by precedence: API_KEY.txt at the program
    root → config.yaml api_key (legacy) → GROQ_API_KEY / OPENAI_API_KEY env vars.
    Trimmed; '' when none is configured (fine: local models are the default)."""
    return (read_api_key_file()
            or (ConfigManager.get_config_value('model_options', 'api', 'api_key') or '')
            or os.getenv('GROQ_API_KEY')
            or os.getenv('OPENAI_API_KEY') or '').strip()


# ---------------------------------------------------------------------------
# Microphone choice (0.6.1)
# ---------------------------------------------------------------------------
# Linux. Devices named "<card>: ... (hw:0,0)", "sysdefault", "dsnoop", "front" ... are the RAW sound
# card, bypassing the sound server (PipeWire / PulseAudio — present on every current desktop). The
# server owns the card: opening it directly fails while any other program uses audio (Teams, a
# browser call, a video) and, when it does succeed, takes the card away from every other program.
# 0.6 offered nothing else (its bundled ALSA could not load PipeWire's plugin) — «программа не
# видит микрофон, хотя в браузере и Teams он работает». With a sound server present such devices
# are hidden from Settings and a saved one is replaced by the system default (= the mic Teams and
# the browser use). A ".monitor" source is the speaker output, not a microphone.
_RAW_CARD_RX = None


def _is_raw_card(name):
    global _RAW_CARD_RX
    import re
    if _RAW_CARD_RX is None:
        _RAW_CARD_RX = re.compile(
            r'\(hw:\d+(?:,\d+)?\)\s*$'
            r'|^(?:sysdefault|front|rear|center_lfe|side|surround\d*|iec958|spdif|hdmi|dmix|dsnoop|'
            r'usbstream|modem|phoneline|oss|a52|upmix|vdownmix|lavrate|samplerate|speexrate)\b',
            re.IGNORECASE)
    return bool(_RAW_CARD_RX.search(name or ''))


def _input_device_table():
    """[(name, host API name)] of every input-capable device PortAudio reports, de-duplicated."""
    import sounddevice as sd
    apis = [h.get('name', '') for h in sd.query_hostapis()]
    table, seen = [], set()
    for d in sd.query_devices():
        if d.get('max_input_channels', 0) > 0:
            name = (d.get('name') or '').strip()
            if name and name not in seen:
                seen.add(name)
                h = d.get('hostapi', -1)
                table.append((name, apis[h] if 0 <= h < len(apis) else ''))
    return table


def _sound_server(table):
    """True on Linux when a sound server (PipeWire / PulseAudio) is reachable through PortAudio."""
    if not sys.platform.startswith('linux'):
        return False
    return any(api == 'PulseAudio' or name in ('pipewire', 'pulse') for name, api in table)


def _hidden_reason(name, server):
    if not server:
        return None
    if _is_raw_card(name):
        return 'это звуковая карта напрямую, её держит звуковой сервер (PipeWire/PulseAudio)'
    if name.endswith('.monitor'):
        return 'это звук колонок, а не микрофон'
    return None


def describe_input_devices():
    """([(name, host API, why it is hidden from Settings or None)], sound server present?)"""
    table = _input_device_table()
    server = _sound_server(table)
    return [(n, api, _hidden_reason(n, server)) for n, api in table], server


def list_input_devices():
    """Names of the microphones offered in Settings (see the 0.6.1 note above). sounddevice accepts
    a device by name substring, so storing the name (not a fragile numeric index) survives
    reboots/re-enumeration."""
    try:
        devices, _server = describe_input_devices()
        return [name for name, _api, hidden in devices if not hidden]
    except Exception:
        return []


def resolve_input_device(configured):
    """The device to record from for the saved setting: (device or None = system default, note).
    `note` explains a substitution (the saved mic is the raw sound card on a PipeWire/PulseAudio
    system, or it is not connected now); None when the saved setting is used as is."""
    if configured is None or (isinstance(configured, str) and not configured.strip()):
        return None, None
    if isinstance(configured, int) or str(configured).strip().isdigit():
        return int(configured), None            # a numeric index is taken as is
    name = str(configured).strip()
    try:
        devices, _server = describe_input_devices()
    except Exception:
        return name, None                       # cannot enumerate: let the open attempt decide
    matches = ([d for d in devices if d[0] == name]
               or [d for d in devices if name.lower() in d[0].lower()])
    if any(not hidden for _n, _api, hidden in matches):
        return name, None
    if matches:
        return None, f'Микрофон «{name}»: {matches[0][2]}; запись идёт с системного микрофона по умолчанию.'
    return None, f'Микрофон «{name}» сейчас не найден; запись идёт с системного микрофона по умолчанию.'


def open_input_stream(configured, log=None, **stream_kwargs):
    """Open and start a sounddevice.InputStream on the saved microphone (see resolve_input_device);
    if that device cannot be opened (busy, unplugged, gone) fall back to the system default instead
    of failing the take. Returns (stream, device used: name/index, or None = system default).
    Raises only if the system default cannot be opened either."""
    import sounddevice as sd
    say = log or (lambda _msg: None)

    def _open(dev):
        stream = sd.InputStream(device=dev, **stream_kwargs)
        try:
            stream.start()
        except Exception:
            try:
                stream.close()
            except Exception:
                pass
            raise
        return stream

    device, note = resolve_input_device(configured)
    if note:
        say(note)
    if device is not None:
        try:
            return _open(device), device
        except Exception as e:
            say(f'Микрофон «{device}» не открылся ({e}); запись идёт с системного микрофона по умолчанию.')
    return _open(None), None


class MicMonitor:
    """Opens its OWN input stream on a chosen device and tracks the live peak level (0..1) so
    a Settings VU meter can prove the mic is actually picking up sound ("app says no sound
    but the mic works" confusion). Independent of the recording stream; safe to
    start/stop/restart repeatedly and from any thread. Never raises out of start()."""

    def __init__(self):
        self._stream = None
        self._level = 0.0
        self._lock = threading.Lock()
        self.device = None
        self.ok = False        # True once a stream is actually running

    def _callback(self, indata, frames, time_info, status):
        try:
            import numpy as np
            peak = float(np.abs(indata).max()) if indata.size else 0.0
        except Exception:
            peak = 0.0
        with self._lock:
            self._level = peak

    def start(self, device=None):
        """(Re)open the monitor on `device` (a name substring, index, or None=system default).
        Returns True if the stream opened. A missing/blocked device just returns False (the
        meter then reads 0, which itself tells the user the mic isn't delivering audio)."""
        self.stop()
        self.device = device
        try:
            # float32 in [-1,1] so the peak maps straight to a level; device default samplerate
            # (metering doesn't need 16 kHz). channels=1 — PortAudio downmixes multi-channel mics.
            # Same device rules as the recorder (open_input_stream), so the meter shows the mic the
            # dictation will actually use.
            self._stream, _used = open_input_stream(device, None, channels=1, dtype='float32',
                                                    callback=self._callback)
            self.ok = True
        except Exception:
            self._stream = None
            self.ok = False
            with self._lock:
                self._level = 0.0
        return self.ok

    def level(self):
        """Most recent block peak, 0..1 (0 if not running)."""
        with self._lock:
            return self._level

    def stop(self):
        s, self._stream, self.ok = self._stream, None, False
        with self._lock:
            self._level = 0.0
        if s is not None:
            try:
                s.abort()
            except Exception:
                pass
            try:
                s.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Sound cues (original Skyslamp melody fragments)
# ---------------------------------------------------------------------------
# Event -> file in assets/sounds/.  Every cue is optional:
#   sounds.enabled      master switch (the speaker button on the status bar)
#   sounds.volume       0..100
#   sounds.<event>      per-event on/off in Settings -> Sounds (with a preview button)
#   beep.wav is the optional "nothing recognised" cue (sounds.empty).
# Files are decoded + edge-faded once in memory, then played asynchronously through
# sounddevice.  Nothing blocks recording, recognition or insertion; failures are silent.
SOUND_FILES = {
    'start': 'start.wav',            # recording started
    'stop': 'stop.wav',              # recording stopped (before recognition)
    'transcribe': 'transcribe.wav',  # recognition started
    'finished': 'finished.wav',      # text inserted
    'pause': 'pause.wav',            # pause / resume
    'cancel': 'cancel.wav',          # session cancelled
    'empty': 'beep.wav',             # nothing recognised
}
SOUND_EVENTS = tuple(SOUND_FILES)
_sound_cache = {}                # event -> (float32 ndarray, samplerate) or (None, None)
_sound_lock = threading.Lock()


def _sound_dir():
    return os.path.abspath(os.path.join('assets', 'sounds'))


def _load_sound(event):
    """Load + edge-fade a cue once (cached).  Best-effort; returns (None, None) on error."""
    key = event
    with _sound_lock:
        if key in _sound_cache:
            return _sound_cache[key]
        try:
            filename = SOUND_FILES.get(event)
            if not filename:
                raise KeyError(event)
            import numpy as np
            import soundfile as sf
            path = os.path.join(_sound_dir(), filename)
            data, sr = sf.read(path, dtype='float32', always_2d=True)
            n = data.shape[0]
            if n:
                fi = min(int(sr * 0.006), n // 2)    # ~6 ms fade-in
                fo = min(int(sr * 0.030), n // 2)    # ~30 ms fade-out (kills the end click)
                if fi > 0:
                    data[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
                if fo > 0:
                    data[-fo:] *= np.linspace(1.0, 0.0, fo)[:, None]
                _sound_cache[key] = (data, sr)
            else:
                _sound_cache[key] = (None, None)
        except Exception:
            _sound_cache[key] = (None, None)
        return _sound_cache[key]


def prebuild_sounds():
    """Preload + fade every cue in a background thread so the first play is instant."""
    def work():
        for ev in SOUND_EVENTS:
            _load_sound(ev)
    threading.Thread(target=work, daemon=True).start()


def play_sound(event, force=False, volume=None):
    """Play a sound cue asynchronously.  Never blocks, never raises.

    force=True ignores the master/per-event switches and is used by the preview
    buttons in Settings (volume may then be passed explicitly from the slider).
    """
    try:
        if event not in SOUND_FILES:
            return
        if not force:
            if not ConfigManager.get_config_value('sounds', 'enabled'):
                return
            if not bool(ConfigManager.get_config_value('sounds', event)):
                return
        if volume is None:
            volume = ConfigManager.get_config_value('sounds', 'volume')
        try:
            vol = max(0.0, min(100.0, float(80 if volume is None else volume)))
        except (TypeError, ValueError):
            vol = 80.0
        if vol <= 0:
            return
        data, sr = _load_sound(event)
        if data is None:
            return
        import sounddevice as sd
        gain = vol / 100.0
        sd.play(data * gain if gain != 1.0 else data, sr)
    except Exception:
        pass


# Backwards-compatible aliases (older code/tests refer to the insert chime).
def prebuild_inserted_sound():
    prebuild_sounds()


def play_inserted():
    play_sound('finished')


# ---------------------------------------------------------------------------
# Windows clipboard history helpers (Settings → Misc / Help guide)
# ---------------------------------------------------------------------------
def clipboard_history_enabled():
    """True/False if Windows clipboard history is on/off, None when unknown/non-Windows.

    Reads HKCU\\Software\\Microsoft\\Clipboard\\EnableClipboardHistory (DWORD).  A
    missing key/value means the user has not enabled clipboard history.
    """
    if not sys.platform.startswith('win'):
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Clipboard') as key:
            value, _kind = winreg.QueryValueEx(key, 'EnableClipboardHistory')
            return bool(value)
    except FileNotFoundError:
        return False
    except Exception:
        return None


def open_clipboard_settings():
    """Open Windows Settings → System → Clipboard (ms-settings:clipboard)."""
    try:
        if sys.platform.startswith('win'):
            os.startfile('ms-settings:clipboard')
            return True
    except Exception:
        pass
    try:
        if sys.platform.startswith('win'):
            import subprocess
            subprocess.Popen(['cmd', '/c', 'start', '', 'ms-settings:clipboard'])
            return True
    except Exception:
        pass
    return False


_UNSENT_DIR = 'unsent_recordings'
_UNSENT_README = (
    "Здесь лежат резервные копии последних диктовок (.wav).\n"
    "Каждая запись сохраняется сюда перед распознаванием, чтобы ничего не потерялось.\n\n"
    "Что делать:\n"
    "  1. Кнопка «resend last» на статус-баре распознаёт последнюю запись заново.\n"
    "  2. Эти .wav можно открыть и прослушать в любом плеере.\n\n"
    "Хранятся только последние несколько записей (см. Настройки → Прочее → Бэкап записей).\n"
)


def _app_base_dir():
    """Folder the app runs from: next to the .exe when frozen, else the project cwd."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.abspath('.')


def _local_appdata_unsent():
    """Guaranteed-LOCAL backup folder under LOCALAPPDATA (never on a network share)."""
    base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
    return os.path.join(base, 'SkyslampWhisper', _UNSENT_DIR)


def unsent_dir():
    """Folder for the backup recordings. Normally right next to the app (visible beside the
    .exe on a local disk). BUT if the app is running from a UNC/network share (the VMware
    HGFS share, whose path starts with two backslashes), writing a .wav there can HANG on
    flaky share I/O and silently lose the take - so backups are redirected to a guaranteed-
    local LOCALAPPDATA folder. A dictation must never be lost to a stuck share write."""
    base = _app_base_dir()
    if base.startswith(chr(92) * 2) or base.startswith('//'):   # chr(92)=backslash; UNC = two of them
        return _local_appdata_unsent()
    return os.path.join(base, _UNSENT_DIR)


def _write_unsent_readme(folder):
    readme = os.path.join(folder, '_README.txt')
    if not os.path.isfile(readme):
        try:
            with open(readme, 'w', encoding='utf-8') as f:
                f.write(_UNSENT_README)
        except Exception:
            pass


# Serialises concurrent journal writes. With поточность (0.54) two takes' journal threads
# can overlap (a short take B ends while long take A is still flushing to disk); without a
# lock both could pick the same same-second filename in the check-then-write gap and one
# backup would silently clobber the other. The lock makes pick-name+write atomic.
_journal_write_lock = threading.Lock()


def save_journal_recording(audio_data, sample_rate):
    """Write the just-captured audio to `unsent_recordings/rec_<ts>.wav` as a safety
    journal BEFORE we try to transcribe it, so a later crash / empty result / send
    failure can never lose it. ALWAYS writes (retention is governed separately by
    prune_journal — never an on/off here) and does NOT prune (pruning on every write
    could delete an earlier, still-needed take; that happens only at startup). Returns
    the path, or None on a write failure. Never raises. Thread-safe: parallel takes
    (поточность) may journal concurrently."""
    try:
        if audio_data is None or len(audio_data) == 0:
            return None
        import time as _time
        import soundfile as sf
        folder = unsent_dir()
        os.makedirs(folder, exist_ok=True)
        _write_unsent_readme(folder)
        with _journal_write_lock:
            base = _time.strftime('rec_%Y-%m-%d_%H-%M-%S')
            path = os.path.join(folder, base + '.wav')
            n = 2
            while os.path.exists(path):   # avoid clobbering a same-second save
                path = os.path.join(folder, f'{base}_{n}.wav')
                n += 1
            sf.write(path, audio_data, sample_rate, format='WAV')
        ConfigManager.console_print(f'Journaled recording: {path}')
        return path
    except Exception as e:
        ConfigManager.console_print(f'Could not journal recording: {e}')
        return None


def list_journals():
    """Every saved .wav currently in the unsent_recordings folder (newest first)."""
    try:
        folder = unsent_dir()
        if not os.path.isdir(folder):
            return []
        wavs = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith('.wav')]
        wavs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return wavs
    except Exception:
        return []


def prune_journal(keep=None):
    """Keep only the newest `keep` saved recordings (default misc.unsent_keep, fallback 5).
    Called ONLY at startup — never as a side effect of a write — so a later take can't
    prune-delete an earlier still-needed one. keep<=0 clears the folder."""
    try:
        if keep is None:
            keep = ConfigManager.get_config_value('misc', 'unsent_keep')
            keep = 5 if keep is None else int(keep)
        wavs = list_journals()
        for old in (wavs if keep <= 0 else wavs[keep:]):
            try:
                os.remove(old)
            except Exception:
                pass
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Persistent, credential-SCRUBBED error log (so off-console crashes are diagnosable)
# ---------------------------------------------------------------------------
import re as _re
_SCRUB = [
    (_re.compile(r'(//)[^/@\s:]+:[^/@\s]+@'), r'\1***:***@'),            # proxy user:pass@host
    (_re.compile(r'sk-[A-Za-z0-9_\-]{6,}'), 'sk-***'),                    # OpenAI api keys
    (_re.compile(r'gsk_[A-Za-z0-9_\-]{6,}'), 'gsk_***'),                  # Groq api keys
    (_re.compile(r'(?i)(authorization["\']?\s*[:=]\s*["\']?)\S+'), r'\1***'),
]


def _scrub_secrets(s):
    try:
        for rx, repl in _SCRUB:
            s = rx.sub(repl, s)
    except Exception:
        pass
    return s


def log_error(prefix, exc):
    """Append a timestamped, credential-SCRUBBED traceback to logs/errors.log so a crash
    is diagnosable even with the console off. Size-capped (~1 MB). Never raises."""
    try:
        import time as _time
        import traceback as _tb
        folder = os.path.abspath('logs')
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, 'errors.log')
        try:
            if os.path.isfile(path) and os.path.getsize(path) > 1_000_000:
                os.remove(path)
        except Exception:
            pass
        body = ''.join(_tb.format_exception(type(exc), exc, exc.__traceback__))
        text = _scrub_secrets(f'{prefix}\n{body}')
        ts = _time.strftime('%Y-%m-%d %H:%M:%S')
        with open(path, 'a', encoding='utf-8', errors='replace') as f:
            f.write(f'\n===== {ts} =====\n{text}\n')
    except Exception:
        pass



