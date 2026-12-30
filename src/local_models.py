"""Local speech-to-text models for Skyslamp Whisper.

The app runs GGUF speech models in-process through transcribe.cpp (the
``transcribe-cpp`` Python package, MIT).  Models are downloaded on demand from
Hugging Face into ``models/`` next to the app (or next to the executable in a
frozen build), verified by SHA-256, and loaded lazily on first use.

Public API used by the rest of the app:
    CATALOG / get_model() / list_models() / selected_model_id()
    is_installed() / model_path() / download_model() / delete_model()
    transcribe_pcm() / prewarm() / cancel_active() / unload_all()
    LocalModelError
"""
from __future__ import annotations

import hashlib
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

DEFAULT_MODEL_ID = 'gigaam_v4'
# The only local model family in the catalog that can translate to English.
TRANSLATION_MODEL_ID = 'whisper_turbo'
DOWNLOAD_CHUNK = 1024 * 1024
USER_AGENT = 'SkyslampWhisper/1.0 (+https://github.com/)'


@dataclass(frozen=True)
class LocalModel:
    id: str
    name: str
    file: str
    repo: str
    size: int
    sha256: str
    languages: tuple
    license: str
    lang_badge_ru: str
    lang_badge_en: str
    description_ru: str
    description_en: str
    recommended: bool = False
    supports_translate: bool = False
    # Rough working-set estimates for Q8_0 (weights + compute buffers).  On a GPU the
    # weights are copied into VRAM; on CPU they are memory-mapped (page cache/RAM).
    vram_mb: int = 512
    ram_mb: int = 512
    speed_gpu_ru: str = ''
    speed_gpu_en: str = ''
    speed_cpu_ru: str = ''
    speed_cpu_en: str = ''

    @property
    def url(self) -> str:
        return f'https://huggingface.co/{self.repo}/resolve/main/{self.file}'

    @property
    def size_mb(self) -> int:
        return round(self.size / 1_000_000)


# Order matters: the first model is the recommended default.
CATALOG: tuple[LocalModel, ...] = (
    LocalModel(
        id='gigaam_v4',
        name='GigaAM v4',
        file='gigaam-v4-e2e-rnnt-Q8_0.gguf',
        repo='handy-computer/gigaam-v4-e2e-rnnt-gguf',
        size=255_076_352,
        sha256='debd6179b9948beba5c60c0944285e577f732610dd50dee1233884e4b46e3e29',
        languages=('ru', 'en'),
        license='MIT',
        lang_badge_ru='RU · EN',
        lang_badge_en='RU · EN',
        description_ru='Рекомендуется. Новое поколение GigaAM: русская и английская речь, '
                       'пунктуация и заглавные буквы сразу из коробки.',
        description_en='Recommended. New generation of GigaAM: Russian and English speech, '
                       'punctuation and capitalisation out of the box.',
        recommended=True,
        vram_mb=512, ram_mb=512,
        speed_gpu_ru='очень быстро (~35×)', speed_gpu_en='very fast (~35×)',
        speed_cpu_ru='быстро (~25×)', speed_cpu_en='fast (~25×)',
    ),
    LocalModel(
        id='gigaam_v3',
        name='GigaAM v3',
        file='gigaam-v3-e2e-rnnt-Q8_0.gguf',
        repo='handy-computer/gigaam-v3-e2e-rnnt-gguf',
        size=273_724_832,
        sha256='78d63b47723b7f8d78c6113a6ef983b5a86e2a86f6c273e1f5cb6967b1c4467a',
        languages=('ru',),
        license='MIT',
        lang_badge_ru='RU',
        lang_badge_en='RU',
        description_ru='Та же модель, что выбрана в Hex: только русский язык, с пунктуацией.',
        description_en='The same model Hex uses: Russian only, with punctuation.',
        vram_mb=512, ram_mb=512,
        speed_gpu_ru='быстро (~15×)', speed_gpu_en='fast (~15×)',
        speed_cpu_ru='средне (~10×)', speed_cpu_en='moderate (~10×)',
    ),
    LocalModel(
        id='parakeet_v3',
        name='Parakeet v3',
        file='parakeet-tdt-0.6b-v3-Q8_0.gguf',
        repo='handy-computer/parakeet-tdt-0.6b-v3-gguf',
        size=739_508_576,
        sha256='5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7',
        languages=('bg', 'hr', 'cs', 'da', 'nl', 'en', 'et', 'fi', 'fr', 'de', 'el', 'hu',
                   'it', 'lv', 'lt', 'mt', 'pl', 'pt', 'ro', 'ru', 'sk', 'sl', 'es', 'sv', 'uk'),
        license='CC-BY-4.0',
        lang_badge_ru='25 языков',
        lang_badge_en='25 languages',
        description_ru='25 европейских языков, включая русский и английский; язык определяется сам.',
        description_en='25 European languages including Russian and English; detects the language itself.',
        vram_mb=1024, ram_mb=1024,
        speed_gpu_ru='быстро (~25×)', speed_gpu_en='fast (~25×)',
        speed_cpu_ru='средне (~12–15×)', speed_cpu_en='moderate (~12–15×)',
    ),
    LocalModel(
        id='qwen3_asr',
        name='Qwen3-ASR 0.6B',
        file='Qwen3-ASR-0.6B-Q8_0.gguf',
        repo='handy-computer/Qwen3-ASR-0.6B-gguf',
        size=850_423_456,
        sha256='f081b2d5e23bd669d92cc331d722a8a0681943b8e6f34b48996fd5c319b5acd8',
        languages=('zh', 'en', 'yue', 'ar', 'de', 'fr', 'es', 'pt', 'id', 'it', 'ko', 'ru',
                   'th', 'vi', 'ja', 'tr', 'hi', 'ms', 'nl', 'sv', 'da', 'fi', 'pl', 'cs',
                   'fil', 'fa', 'el', 'ro', 'hu', 'mk'),
        license='Apache-2.0',
        lang_badge_ru='30 языков',
        lang_badge_en='30 languages',
        description_ru='30 языков, включая русский и английский; понимает контекстную подсказку.',
        description_en='30 languages including Russian and English; understands a context prompt.',
        vram_mb=1536, ram_mb=1536,
        speed_gpu_ru='средне (~9–11×)', speed_gpu_en='moderate (~9–11×)',
        speed_cpu_ru='медленно (~5×)', speed_cpu_en='slow (~5×)',
    ),
    LocalModel(
        id='whisper_turbo',
        name='Whisper large-v3-turbo',
        file='whisper-large-v3-turbo-Q8_0.gguf',
        repo='handy-computer/whisper-large-v3-turbo-gguf',
        size=886_381_728,
        sha256='257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220',
        languages=('*',),
        license='MIT',
        lang_badge_ru='99 языков',
        lang_badge_en='99 languages',
        description_ru='99 языков. Единственная локальная модель, которая умеет переводить '
                       'речь на английский (режим EN на статус-баре).',
        description_en='99 languages. The only local model that can translate speech to English '
                       '(the EN mode on the status bar).',
        supports_translate=True,
        vram_mb=2048, ram_mb=2048,
        speed_gpu_ru='средне (~2,5–4×)', speed_gpu_en='moderate (~2.5–4×)',
        speed_cpu_ru='очень медленно (~1–2×)', speed_cpu_en='very slow (~1–2×)',
    ),
)

_BY_ID = {m.id: m for m in CATALOG}


class LocalModelError(RuntimeError):
    """A user-facing failure of the local transcription backend."""


class LocalModelNotInstalled(LocalModelError):
    """The selected local model is not downloaded yet."""


class LocalModelDownloadCancelled(Exception):
    """The user cancelled a model download."""


class LocalModelDownloadError(LocalModelError):
    """Downloading or verifying a model failed."""


def get_model(model_id: str) -> LocalModel:
    model = _BY_ID.get(model_id or '')
    if model is None:
        raise LocalModelError(f'Неизвестная локальная модель: {model_id!r}')
    return model


def list_models() -> tuple:
    return CATALOG


def selected_model_id() -> str:
    """The model selected in settings, falling back to the default."""
    try:
        from utils import ConfigManager
        value = ConfigManager.get_config_value('model_options', 'local', 'model')
        if value in _BY_ID:
            return value
    except Exception:
        pass
    return DEFAULT_MODEL_ID


def translation_model_id() -> str:
    """Local model used when the status-bar switch is EN (translate to English)."""
    return TRANSLATION_MODEL_ID


def active_model_id(mode: Optional[str] = None) -> str:
    """Local model for the current output mode: EN -> Whisper turbo, RU -> selected."""
    if mode is None:
        try:
            from utils import ConfigManager
            mode = ConfigManager.get_config_value('misc', 'return_language') or 'ru'
        except Exception:
            mode = 'ru'
    return TRANSLATION_MODEL_ID if mode == 'en' else selected_model_id()


def models_dir() -> str:
    """Directory that holds downloaded models.

    Frozen build: ``models/`` next to the .exe.  Source run: ``models/`` in the
    repository root.  ``SKYSLAMP_MODELS_DIR`` overrides both (handy for tests).
    """
    override = os.environ.get('SKYSLAMP_MODELS_DIR')
    if override:
        return os.path.abspath(override)
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    return os.path.join(base, 'models')


def model_path(model_id: str, dest_dir: Optional[str] = None) -> str:
    model = get_model(model_id)
    return os.path.join(dest_dir or models_dir(), model.file)


def is_installed(model_id: str, dest_dir: Optional[str] = None) -> bool:
    """Fast check: the file exists and has the expected byte size."""
    try:
        path = model_path(model_id, dest_dir)
        return os.path.isfile(path) and os.path.getsize(path) == get_model(model_id).size
    except Exception:
        return False


def installed_models() -> list:
    return [m.id for m in CATALOG if is_installed(m.id)]


def sha256_file(path: str, cancel: Optional[threading.Event] = None) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise LocalModelDownloadCancelled()
            chunk = f.read(DOWNLOAD_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_model(model_id: str, dest_dir: Optional[str] = None,
                 full: bool = True, cancel: Optional[threading.Event] = None) -> bool:
    """Check an installed model.  full=True recomputes SHA-256 (slow, ~1 s per 300 MB)."""
    model = get_model(model_id)
    path = model_path(model_id, dest_dir)
    if not os.path.isfile(path) or os.path.getsize(path) != model.size:
        return False
    if not full:
        return True
    return sha256_file(path, cancel).lower() == model.sha256.lower()


def normalize_proxy(proxy: Optional[str]) -> Optional[str]:
    proxy = (proxy or '').strip()
    if not proxy:
        return None
    if '://' not in proxy:
        proxy = 'http://' + proxy
    return proxy


def configured_proxy() -> Optional[str]:
    """Proxy for downloading models (and API calls): settings proxy, then env vars.

    Uses model_options.api.use_proxy / proxy so a user who needs a proxy for the
    cloud API can also download models through it.  Empty config -> direct.
    """
    try:
        from utils import ConfigManager
        api = ConfigManager.get_config_section('model_options').get('api', {}) or {}
        if api.get('use_proxy', True):
            proxy = normalize_proxy(api.get('proxy'))
            if proxy:
                return proxy
            for key in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy', 'ALL_PROXY', 'all_proxy'):
                if os.environ.get(key):
                    return normalize_proxy(os.environ[key])
    except Exception:
        pass
    return None


def _remove_quietly(path: str) -> None:
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def download_model(model_id: str, dest_dir: Optional[str] = None,
                   progress: Optional[Callable[[int, int, int], None]] = None,
                   cancel: Optional[threading.Event] = None,
                   proxy: Optional[str] = '__settings__') -> str:
    """Download (or reuse) one model, verify its SHA-256 and return its path.

    ``progress(percent, downloaded_bytes, total_bytes)`` is called from the
    calling thread.  Set ``cancel`` to abort; a partial file is removed.
    ``proxy='__settings__'`` means "use configured_proxy()", pass None for direct.
    """
    model = get_model(model_id)
    folder = dest_dir or models_dir()
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, model.file)
    if is_installed(model_id, folder):
        if progress:
            progress(100, model.size, model.size)
        return dest
    _remove_quietly(dest)           # wrong-size leftover is not usable
    part = dest + '.part'
    _remove_quietly(part)

    if proxy == '__settings__':
        proxy = configured_proxy()
    proxy = normalize_proxy(proxy)

    try:
        import httpx
    except Exception as exc:        # pragma: no cover - dependency is in requirements
        raise LocalModelDownloadError('Не установлен httpx — скачивание модели невозможно.') from exc

    client_kwargs = {
        'follow_redirects': True,
        'timeout': httpx.Timeout(60.0, connect=20.0),
        'headers': {'User-Agent': USER_AGENT},
    }
    if proxy:
        client_kwargs['proxy'] = proxy
        client_kwargs['trust_env'] = False
    else:
        client_kwargs['trust_env'] = False

    downloaded = 0
    try:
        with httpx.Client(**client_kwargs) as client:
            with client.stream('GET', model.url) as resp:
                if resp.status_code >= 400:
                    raise LocalModelDownloadError(
                        f'Сервер моделей ответил {resp.status_code}. Проверьте подключение к интернету '
                        f'(или включите прокси в настройках API).')
                length = resp.headers.get('content-length')
                total = int(length) if length and length.isdigit() else model.size
                if progress:
                    progress(0, 0, total)
                with open(part, 'wb') as f:
                    for chunk in resp.iter_bytes(DOWNLOAD_CHUNK):
                        if cancel is not None and cancel.is_set():
                            raise LocalModelDownloadCancelled()
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress:
                            total_for_pct = total or model.size
                            progress(min(99, int(100 * downloaded / max(1, total_for_pct))),
                                     downloaded, total_for_pct)
    except LocalModelDownloadCancelled:
        _remove_quietly(part)
        raise
    except LocalModelDownloadError:
        _remove_quietly(part)
        raise
    except Exception as exc:
        _remove_quietly(part)
        raise LocalModelDownloadError(f'Не удалось скачать модель: {exc}') from exc

    if downloaded != model.size:
        _remove_quietly(part)
        raise LocalModelDownloadError(
            f'Скачано {downloaded} байт вместо {model.size} — загрузка прервалась. Попробуйте ещё раз.')

    if progress:
        progress(100, model.size, model.size)
    digest = sha256_file(part, cancel)
    if digest.lower() != model.sha256.lower():
        _remove_quietly(part)
        raise LocalModelDownloadError(
            'Файл модели повреждён (контрольная сумма не совпала). Удалите его и скачайте заново.')
    os.replace(part, dest)
    return dest


def delete_model(model_id: str, dest_dir: Optional[str] = None) -> None:
    """Remove a downloaded model file (if any).  Unloads it first if it is idle."""
    get_model(model_id)
    path = model_path(model_id, dest_dir)
    with _runtime_lock:
        if _active_sessions:
            raise LocalModelError('Идёт распознавание — удалите модель после его завершения.')
        for key in [k for k in _loaded if k[0] == path]:
            _close_entry(key)
    _remove_quietly(path)
    _remove_quietly(path + '.part')


# ---------------------------------------------------------------------------
# Runtime (transcribe.cpp)
# ---------------------------------------------------------------------------
_runtime_lock = threading.RLock()
_loaded = {}          # (path, requested_backend) -> _LoadedModel
_active_sessions = set()
_logger: Optional[Callable[[str], None]] = None


def _log(msg: str) -> None:
    if _logger is not None:
        try:
            _logger(msg)
        except Exception:
            pass
        return
    try:
        from utils import ConfigManager
        ConfigManager.console_print(msg)
    except Exception:
        pass


def set_logger(logger: Optional[Callable[[str], None]]) -> None:
    """Override where local-model messages go (default: ConfigManager.console_print)."""
    global _logger
    _logger = logger


class _LoadedModel:
    __slots__ = ('model', 'key', 'name', 'backend_used', 'closed')

    def __init__(self, model, key, name, backend_used):
        self.model = model
        self.key = key
        self.name = name
        self.backend_used = backend_used
        self.closed = False


def _float32_pcm(pcm) -> 'object':
    import numpy as np
    arr = np.asarray(pcm, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    return np.ascontiguousarray(arr, dtype=np.float32)


def _load_runtime():
    try:
        import transcribe_cpp
        return transcribe_cpp
    except Exception as exc:
        raise LocalModelError(
            'Локальный движок transcribe.cpp не установлен. Выполните: pip install transcribe-cpp') from exc


def _close_entry(key) -> None:
    entry = _loaded.pop(key, None)
    if entry is None:
        return
    if entry.closed:
        return
    entry.closed = True
    try:
        entry.model.close()
    except Exception:
        pass


def unload_all() -> bool:
    """Close loaded models and free their memory/VRAM.

    If a transcription is in flight the models are left alone (returns False) so a
    queued session can never lose its model mid-run; the next idle load cleans up.
    """
    with _runtime_lock:
        if _active_sessions:
            return False
        for key in list(_loaded):
            _close_entry(key)
        return True


def _close_idle_others(keep_key) -> None:
    """Close models for other selections, but only when no session is in flight."""
    if _active_sessions:
        return
    for other in list(_loaded):
        if other != keep_key:
            _close_entry(other)


def _requested_backend() -> str:
    try:
        from utils import ConfigManager
        backend = (ConfigManager.get_config_value('model_options', 'local', 'backend') or 'auto').lower()
    except Exception:
        backend = 'auto'
    if backend not in ('auto', 'cpu', 'metal', 'vulkan', 'cpu_accel', 'cuda', 'rocm'):
        backend = 'auto'
    return backend


def _get_loaded(model_id: Optional[str] = None) -> _LoadedModel:
    tc = _load_runtime()
    mid = model_id or selected_model_id()
    info = get_model(mid)
    path = model_path(mid)
    if not is_installed(mid):
        raise LocalModelNotInstalled(
            f'Локальная модель {info.name} ещё не скачана. Откройте «Настройки → Модель» '
            f'и нажмите «Скачать» (≈ {info.size_mb} МБ).')
    backend = _requested_backend()
    key = (path, backend)
    with _runtime_lock:
        entry = _loaded.get(key)
        if entry is not None and not entry.closed:
            _close_idle_others(key)
            return entry
        # One model at a time keeps VRAM/RAM predictable when switching models.
        _close_idle_others(key)
        t0 = time.perf_counter()
        try:
            model = tc.Model(path, backend=backend)
            used = backend
        except Exception as first_exc:
            if backend == 'cpu':
                raise LocalModelError(
                    f'Не удалось загрузить модель {info.name}: {first_exc}') from first_exc
            # A GPU can be missing, its driver can fail, or its VRAM can be too small
            # for this model (e.g. a 1 GB card and Whisper). CPU always works because
            # weights are memory-mapped there, so fall back automatically.
            _log(f'[local] backend {backend} failed ({first_exc}); falling back to CPU')
            try:
                model = tc.Model(path, backend='cpu')
                used = 'cpu (fallback)'
            except Exception as second_exc:
                raise LocalModelError(
                    f'Не удалось загрузить модель {info.name}: {second_exc}') from second_exc
        entry = _LoadedModel(model, key, info.name, used)
        _loaded[key] = entry
        _close_idle_others(key)
        _log(f'[local] loaded {info.name} in {time.perf_counter() - t0:.2f}s '
             f'(backend={used}, device={getattr(model, "device", "?")})')
        return entry


def transcribe_pcm(pcm, model_id: Optional[str] = None, *, language: Optional[str] = None,
                   task: str = 'transcribe', prompt: Optional[str] = None,
                   vocabulary: Optional[list] = None) -> str:
    """Transcribe mono 16 kHz float32 PCM with the selected (or given) local model."""
    entry = _get_loaded(model_id)
    model = entry.model
    pcm = _float32_pcm(pcm)
    kwargs = {}
    if language:
        try:
            langs = tuple(model.capabilities.languages or ())
            if not langs or '*' in langs or language in langs:
                kwargs['language'] = language
        except Exception:
            pass
    if task and task != 'transcribe':
        kwargs['task'] = task
    if prompt:
        try:
            if model.supports('context_prompt') or model.supports('initial_prompt'):
                kwargs['prompt'] = prompt
        except Exception:
            pass
    if vocabulary:
        try:
            if model.supports('vocabulary'):
                kwargs['vocabulary'] = [str(t) for t in vocabulary if str(t).strip()]
        except Exception:
            pass

    session = None
    try:
        with model.session() as session:
            _active_sessions.add(session)
            try:
                result = session.run(pcm, **kwargs)
            finally:
                _active_sessions.discard(session)
        return (getattr(result, 'text', None) or '').strip()
    except Exception as exc:
        name = type(exc).__name__
        if name == 'Aborted':
            raise LocalModelError('Распознавание отменено.') from exc
        if name in ('OutputTruncated', 'OutputRepetition'):
            partial = getattr(getattr(exc, 'partial_result', None), 'text', None)
            if partial:
                return partial.strip()
        raise LocalModelError(f'Ошибка локального распознавания ({entry.name}): {exc}') from exc


def cancel_active() -> None:
    """Ask an in-flight local transcription to stop (called from another thread)."""
    for session in list(_active_sessions):
        try:
            session.cancel()
        except Exception:
            pass


def prewarm(model_id: Optional[str] = None) -> bool:
    """Load the selected model and run a tiny silent pass to compile GPU kernels.

    Best-effort: never raises; returns True if the model is ready.  Call from a
    background thread so app startup stays instant.
    """
    mid = model_id or active_model_id()
    if not is_installed(mid):
        return False
    try:
        import numpy as np
        t0 = time.perf_counter()
        entry = _get_loaded(mid)
        zero = np.zeros(16000, dtype=np.float32)
        with entry.model.session() as session:
            _active_sessions.add(session)
            try:
                session.run(zero)
            finally:
                _active_sessions.discard(session)
        _log(f'[local] prewarmed {entry.name} in {time.perf_counter() - t0:.2f}s')
        return True
    except Exception as exc:
        _log(f'[local] prewarm failed: {type(exc).__name__}: {exc}')
        return False


_hw_cache = None


def hardware_info() -> dict:
    """Detected compute devices (cached, never raises).

    Returns {'ok': bool, 'cpu': name, 'gpus': [{'name','kind','type','memory_mb'}]}.
    ``type`` is 'gpu' for discrete cards and 'igpu' for integrated GPUs whose memory
    is shared with system RAM (Intel UHD / AMD Radeon integrated).
    """
    global _hw_cache
    if _hw_cache is not None:
        return _hw_cache
    info = {'ok': False, 'cpu': '', 'gpus': []}
    try:
        tc = _load_runtime()
        for d in tc.backends():
            kind = str(getattr(d, 'kind', '') or '')
            dtype = str(getattr(d, 'device_type', '') or '').lower()
            name = str(getattr(d, 'description', None) or getattr(d, 'name', '?') or '?')
            mem_mb = int(getattr(d, 'memory_total', 0) or 0) // (1024 * 1024)
            if kind.lower() == 'cpu' or dtype == 'cpu':
                info['cpu'] = name
            else:
                info['gpus'].append({'name': name, 'kind': kind, 'type': dtype or 'gpu',
                                     'memory_mb': mem_mb})
        info['ok'] = True
    except Exception:
        pass
    _hw_cache = info
    return info


def runtime_status() -> str:
    """Short human-readable status of the local runtime (for diagnostics)."""
    try:
        import transcribe_cpp
        parts = [f'transcribe_cpp {getattr(transcribe_cpp, "__version__", "?")}']
        try:
            devices = transcribe_cpp.backends()
            if devices:
                parts.append(', '.join(f'{d.kind}:{d.description}' for d in devices[:3]))
        except Exception:
            pass
        return ' | '.join(parts)
    except Exception as exc:
        return f'local runtime unavailable: {exc}'
