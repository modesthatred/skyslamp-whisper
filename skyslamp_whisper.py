"""
Entry point for Skyslamp Whisper (source run and PyInstaller onedir build).

Unlike run.py (which launches src/main.py as a subprocess for the venv setup),
this runs the app in-process so it works inside a frozen executable.

When frozen, we cd into the exe's own folder so the existing relative paths
('assets/...', 'src/config.yaml', 'models/...') resolve next to the exe, and
config.yaml stays writable (the Settings window saves to it). assets/, src/
and the downloaded models/ ship next to SkyslampWhisper.exe.
"""
import os
import sys

if getattr(sys, 'frozen', False):
    app_dir = os.path.dirname(sys.executable)
    os.chdir(app_dir)
    sys.path.insert(0, os.path.join(app_dir, 'src'))
else:
    here = os.path.dirname(os.path.abspath(__file__))
    os.chdir(here)
    sys.path.insert(0, os.path.join(here, 'src'))

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


# Route any otherwise-uncaught exception (main thread OR a background thread) to a
# persistent, credential-scrubbed log file, so the cause of a crash is diagnosable even
# when the console is off (the default). QThread.run already has its own try/except that
# calls log_error; this is the safety net for everything else.
def _install_crash_logging():
    import threading

    def _log(prefix, exc):
        try:
            from utils import log_error
            log_error(prefix, exc)
        except Exception:
            pass

    _prev = sys.excepthook

    def _sys_hook(exc_type, exc, tb):
        _log('uncaught (main thread)', exc)
        _prev(exc_type, exc, tb)

    sys.excepthook = _sys_hook
    try:
        def _thread_hook(args):
            _log(f'uncaught (thread {getattr(args.thread, "name", "?")})', args.exc_value)
        threading.excepthook = _thread_hook
    except Exception:
        pass


_install_crash_logging()

# Everything printed from here on also lands in logs/flow.log (see src/flowlog.py), so a
# crash report can be read from a file instead of needing a terminal.
try:
    import flowlog
    from utils import APP_VERSION
    flowlog.install(header=f'Skyslamp Whisper {APP_VERSION}')
except Exception:
    pass


def _check_connection():
    """`SkyslampWhisper --check`: verify the active backend.

    Local mode (default): check that the selected model is downloaded, load it and run a
    short silent warm-up pass, printing the runtime and device. API mode: one short request
    to the speech server with the current key/proxy settings. Exit code 0 on success."""
    import io
    import time
    import numpy as np
    import soundfile as sf
    from utils import ConfigManager
    ConfigManager.initialize()
    import transcription
    if transcription.use_local_backend():
        import local_models
        mid = local_models.selected_model_id()
        info = local_models.get_model(mid)
        if not local_models.is_installed(mid):
            print(f'Локальная модель {info.name} не скачана. Ожидается: {local_models.model_path(mid)}')
            print('Откройте Настройки → Модель и нажмите «Скачать» (или запустите приложение — оно предложит загрузку).')
            return 1
        print(f'Локальный движок: {local_models.runtime_status()}')
        print(f'Модель: {info.name} ({info.size_mb} МБ), файл: {local_models.model_path(mid)}')
        t0 = time.time()
        ok = local_models.prewarm(mid)
        if not ok:
            print('Модель не загрузилась — подробности в logs/flow.log.')
            return 1
        print(f'Модель загружена и прогрета за {time.time() - t0:.1f} с. Локальный режим готов.')
        return 0
    use, px = transcription._proxy_settings()
    print('Прокси:', px if (use and px) else 'не задан (прямое подключение)')
    buf = io.BytesIO()
    sf.write(buf, np.zeros(16000, dtype='float32'), 16000, format='WAV')
    t0 = time.time()
    try:
        client = transcription._get_client()
        model = ConfigManager.get_config_value('model_options', 'api', 'model') or 'whisper-large-v3'
        client.audio.transcriptions.create(model=model, file=('check.wav', buf.getvalue(), 'audio/wav'))
        print(f'Связь с сервером распознавания есть, ключ принят, ответ за {time.time() - t0:.1f} с.')
        return 0
    except Exception as e:
        print('Связи с сервером нет:', type(e).__name__, str(e)[:300])
        return 1


def _mic_check():
    """`SkyslampWhisper --mic` (Linux: ./run.sh --mic): which audio library the program uses, which
    microphones it sees, which one it records from, and a 2-second test recording with its
    loudness — for «программа не видит микрофон» / «пишет тишину». Uses the same open_input_stream
    as a real take. Exit code 0 if sound was captured. Output also goes to logs/flow.log."""
    import time
    import numpy as np
    from utils import ConfigManager, describe_input_devices, open_input_stream
    ConfigManager.initialize()
    import sounddevice as sd
    lib = ''
    try:
        with open('/proc/self/maps') as f:
            lib = next((l.split()[-1] for l in f if 'libportaudio' in l and '/' in l), '')
    except Exception:
        pass
    print('Библиотека звука:', sd.get_portaudio_version()[1], ('- ' + lib) if lib else '')
    try:
        devices, server = describe_input_devices()
    except Exception as e:
        print('Список устройств не получен:', e)
        return 1
    if sys.platform.startswith('linux'):
        print('Звуковой сервер (PipeWire/PulseAudio):', 'есть' if server else 'не найден')
    try:
        default_in = sd.query_devices(kind='input')['name']
    except Exception as e:
        default_in = f'нет ({e})'
    print('Системный микрофон по умолчанию:', default_in)
    print('Микрофоны:')
    for name, api, hidden in devices:
        print(f'  {name}  [{api}]' + (f'  - скрыт в Настройках: {hidden}' if hidden else ''))
    if not devices:
        print('  (ни одного)')
    configured = ConfigManager.get_config_value('recording_options', 'sound_device')
    print('В Настройках выбран:', configured or 'по умолчанию (системный)')
    rate = int(ConfigManager.get_config_value('recording_options', 'sample_rate') or 16000)
    chunks = []

    def _cb(indata, _frames, _time_info, _status):
        chunks.append(indata[:, 0].copy())

    try:
        stream, used = open_input_stream(configured, print, samplerate=rate, channels=1,
                                         dtype='int16', blocksize=int(rate * 0.03), callback=_cb)
    except Exception as e:
        print('Микрофон не открывается:', e)
        return 1
    print('Пишу 2 секунды с:', used if used is not None else f'системного по умолчанию ({default_in})',
          '- скажите что-нибудь в микрофон.')
    time.sleep(2.0)
    try:
        stream.abort()
        stream.close()
    except Exception:
        pass
    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)
    if not audio.size:
        print('Звук не пришёл (0 сэмплов).')
        return 1
    peak = float(np.abs(audio.astype(np.int32)).max()) / 32768.0
    db = 20.0 * float(np.log10(peak)) if peak > 0 else -120.0
    print(f'Записано {audio.size / rate:.1f} с, пик {db:.1f} dBFS.')
    if db < -70.0:
        print('Почти полная тишина. Если вы говорили во время проверки: микрофон выключен или без звука '
              '(в настройках звука системы, а в виртуальной машине - ещё и в её настройках) или выбран не тот.')
        return 1
    print('Микрофон пишет.')
    return 0


if '--check' in sys.argv:
    sys.exit(_check_connection())

if '--mic' in sys.argv:
    sys.exit(_mic_check())

from main import SkyslampWhisperApp

if __name__ == '__main__':
    app = SkyslampWhisperApp()
    app.run()
