import io
import os
import re
import time
import threading
import numpy as np
import soundfile as sf
import httpx
from speech_api import SpeechClient, APITimeoutError

from utils import ConfigManager, resolve_api_key
import local_models
from local_models import LocalModelError, LocalModelNotInstalled


# --- 0.56: provider-agnostic helpers (Groq by default, OpenAI still works) ----------------
class MissingKeyError(Exception):
    """No API key configured - shown to the user as a hint instead of a crash."""


# --- Personal glossary (anglicisms / names / terms) --------------------------------
def glossary_pairs():
    """Parse model_options.common.glossary into [(heard, preferred), ...].

    Comma/semicolon/newline separated.  ``TypeScript`` means "keep this spelling"
    (case-fixing); ``клауд=Claude`` or ``клауд->Claude`` means "replace what the
    model heard with the preferred spelling".  Order is preserved; duplicates drop.
    """
    raw = ConfigManager.get_config_value('model_options', 'common', 'glossary') or ''
    pairs, seen = [], set()
    for part in re.split(r'[,;\n]+', str(raw)):
        part = part.strip()
        if not part:
            continue
        if '=' in part:
            heard, want = part.split('=', 1)
        elif '->' in part:
            heard, want = part.split('->', 1)
        else:
            heard = want = part
        heard, want = heard.strip(), want.strip()
        if not heard or not want:
            continue
        key = (heard.casefold(), want)
        if key not in seen:
            seen.add(key)
            pairs.append((heard, want))
    return pairs


def glossary_terms():
    """Unique preferred spellings (for prompts / vocabulary biasing), in order."""
    terms = []
    for _heard, want in glossary_pairs():
        if want not in terms:
            terms.append(want)
    return terms


def apply_glossary(text):
    """Instant deterministic spelling correction (microseconds, no model/network).

    Longer phrases are replaced first; matching is case-insensitive on whole words
    only, so a glossary term never cuts into a longer word.  Works identically for
    local and API transcriptions.
    """
    if not text:
        return text
    pairs = sorted(glossary_pairs(), key=lambda p: (-len(p[0].split()), -len(p[0])))
    for heard, want in pairs:
        words = [re.escape(w) for w in heard.split()]
        if not words:
            continue
        rx = re.compile(r'(?<!\w)' + r'\s+'.join(words) + r'(?!\w)', re.IGNORECASE)
        try:
            text = rx.sub(lambda _m, w=want: w, text)
        except Exception:
            pass
    return text


# --- Local backend (transcribe.cpp / GGUF models) --------------------------------
def use_local_backend():
    """True when dictation should run on-device (the default).

    ``model_options.use_api`` is the single switch: False/absent = local,
    True = cloud API (Groq / OpenAI / any OpenAI-compatible server).
    """
    return not bool(ConfigManager.get_config_value('model_options', 'use_api'))


def _resample_16k(audio, sample_rate):
    """Return mono float32 PCM at 16 kHz (transcribe.cpp's native rate)."""
    pcm = np.asarray(audio, dtype=np.float32)
    if pcm.ndim > 1:
        pcm = pcm.mean(axis=1)
    sr = int(sample_rate or 16000)
    if sr != 16000 and len(pcm):
        n = max(1, int(round(len(pcm) * 16000.0 / sr)))
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n),
                        np.arange(len(pcm)), pcm).astype(np.float32)
    return np.ascontiguousarray(pcm, dtype=np.float32)


def _decode_file_16k(file_path):
    """Decode an audio file (wav/flac/ogg/mp3 supported by libsndfile) to mono 16 kHz float32."""
    try:
        data, sr = sf.read(file_path, dtype='float32', always_2d=True)
    except Exception as exc:
        raise LocalModelError(
            f'Не удалось прочитать аудиофайл «{os.path.basename(file_path)}». '
            f'Локальный режим понимает WAV, FLAC, OGG и MP3.') from exc
    return _resample_16k(data.mean(axis=1), sr)


def _local_infer(pcm, mode='ru'):
    """Run the selected local model on 16 kHz float32 PCM, applying prompt/translate rules."""
    if mode == 'en':
        # EN is a separate route: regardless of which model is selected for normal
        # dictation (e.g. GigaAM v4), translation uses the local Whisper turbo model
        # if it is installed.  Both models can stay downloaded side by side.
        model_id = local_models.translation_model_id()
        info = local_models.get_model(model_id)
        if not info.supports_translate:
            raise LocalModelError(
                f'Модель {info.name} не переводит на английский. Выберите Whisper large-v3-turbo '
                f'или включите API в настройках.')
    else:
        model_id = local_models.selected_model_id()
        info = local_models.get_model(model_id)
    common = ConfigManager.get_config_section('model_options').get('common', {}) or {}
    task = 'translate' if mode == 'en' else 'transcribe'
    # transcribe_pcm passes prompt only to model families that support it
    # (Whisper/Qwen3) and vocabulary to families that support biasing (Parakeet);
    # GigaAM ignores both — its output is fixed by the glossary correction later.
    base_prompt = common.get('initial_prompt_en') if mode == 'en' else common.get('initial_prompt')
    prompt = _build_prompt(base_prompt)
    return local_models.transcribe_pcm(pcm, model_id, task=task, prompt=prompt or None,
                                       vocabulary=glossary_terms() or None)


def transcribe_local(audio_data, mode='ru'):
    """Transcribe a recorded buffer (int16 or float32) with the local model."""
    sr = ConfigManager.get_config_section('recording_options').get('sample_rate') or 16000
    audio = np.asarray(audio_data)
    if np.issubdtype(audio.dtype, np.integer):
        pcm = audio.astype(np.float32) / 32768.0
    else:
        pcm = audio.astype(np.float32)
    pcm = _resample_16k(pcm, sr)
    return _local_infer(pcm, mode)


def transcribe_local_file(file_path, mode='ru'):
    """Decode an audio file and transcribe it with the local model."""
    return _local_infer(_decode_file_16k(file_path), mode)


def _uses_temperature(model):
    """Whisper-family models (whisper-1 at OpenAI, whisper-large-v3[-turbo] at Groq) accept
    `temperature`; the gpt-4o-(mini-)transcribe models reject it."""
    return str(model or '').lower().startswith('whisper')


def _translate_model():
    """Model for the EN (translate-to-English) mode. Explicit model_options.api.translate_model
    wins; otherwise: OpenAI -> whisper-1, any other server (Groq) -> whisper-large-v3
    (whisper-large-v3-turbo cannot translate)."""
    api = ConfigManager.get_config_section('model_options')['api']
    explicit = (api.get('translate_model') or '').strip()
    if explicit:
        return explicit
    base = (api.get('base_url') or '').lower()
    return 'whisper-1' if 'openai.com' in base else 'whisper-large-v3'


def _chunk_seconds():
    """Longest piece (seconds) sent in one request. Servers cap one upload (Groq free tier and
    OpenAI: 25 MB). 16 kHz mono 16-bit WAV is ~1.9 MB/min, so 600 s (~19 MB) stays under the
    cap with margin. Override with model_options.api.chunk_seconds."""
    v = ConfigManager.get_config_section('model_options')['api'].get('chunk_seconds')
    try:
        return max(30, int(v)) if v else 600
    except (TypeError, ValueError):
        return 600


def _max_upload_bytes():
    v = ConfigManager.get_config_section('model_options')['api'].get('max_upload_mb')
    try:
        mb = float(v) if v else 24.0
    except (TypeError, ValueError):
        mb = 24.0
    return int(mb * 1024 * 1024)


def _split_audio(audio_data, sample_rate):
    n = int(_chunk_seconds() * sample_rate)
    if len(audio_data) <= int(n * 1.05):
        return None
    return [audio_data[i:i + n] for i in range(0, len(audio_data), n)]


def _join_parts(parts):
    return ' '.join(t.strip() for t in parts if t and t.strip())

# Whisper hallucinates subtitle/credit lines on near-silence or noise (its training
# data was full of subtitled video). These are distinctive phrases that almost never
# occur in real dictation, so we drop any sentence containing one. Fast: a handful of
# precompiled regexes run over a short string.
# Unambiguous subtitle/credit signatures — these never occur in real dictation, so
# a sentence containing one is dropped wherever it appears.
_CREDIT_TIGHT = [re.compile(p, re.IGNORECASE) for p in (
    r'редактор\w*\s+субтитр',
    r'субтитр\w*\s+(?:и\s+\w+\s+)?(?:сделал\w*|делал\w*|создал\w*|создавал\w*|подготов\w*|'
    r'предоставл\w*|выполн\w*|редактор\w*|редактир\w*|перев[её]л\w*|перевод\w*|озвуч\w*|'
    r'автор\w*|работал\w*)',
    r'спасибо\s+за\s+субтитр',                 # "Спасибо за субтитры (Алексею Дубровскому …)"
    r'над\s+субтитрами\s+работал',
    r'корректор\s+[А-ЯA-Z]\.',
    r'dimatorzok',
    r'amara\.org',
    r'subtitl\w*\s+by\b',
    r'\bsubs?\s+by\b',
    r'transcri\w+\s+by\b',
)]
# Stock outro phrases that CAN occur in ordinary speech, so we must NOT nuke them mid-thought.
# They are Whisper hallucinations when they form a trailing sentence at the END of the take
# (the trailing-silence tail) — so we peel them off the tail only. A mid-speech occurrence, or
# "спасибо за просмотр документа" / "создай субтитры" (real words remain), survives.
_OUTRO = [re.compile(p, re.IGNORECASE) for p in (
    r'продолжени\w*\s+следует',
    r'спасибо\s+за\s+просмотр',
    r'спасибо\s+за\s+внимание',
    r'подписывайтесь',
    r'подпишитесь',
    r'подписаться',
    r'ставьте\s+лайк\w*',
    r'до\s+нов\w+\s+встреч\w*',
    r'до\s+скор\w+\s+встреч\w*',
    r'всем\s+пока',
    r'thanks?\s+for\s+watching',
    r'please\s+subscribe',
    r"don'?t\s+forget\s+to\s+subscribe",
    r'(?:like\s+and\s+)?subscribe\s+to\s+(?:the|our|my)\s+channel',
    r'see\s+you\s+(?:next\s+time|later|soon)',
    r'hit\s+the\s+bell',
)]
# Filler that legitimately clings to an outro ("подписывайтесь НА КАНАЛ", "ставьте ЛАЙК и …") —
# a trailing sentence counts as a pure outro when nothing but these + the outro phrase itself
# is left after the phrase is removed.
_OUTRO_FILLER = set((
    'на наш нашем наши мой мою свой канал каналы и а ну же да это лайк лайки лайкните '
    'колокольчик уведомления чтобы не пропустить новые новых свежие видео ролик ролики '
    'выпуск выпуски всем пожалуйста to a and please like subscribe channel bell our the my new'
).split())


def _is_pure_outro(seg):
    """True if the segment is nothing but stock outro phrase(s) plus filler — so a trailing
    "Подписывайтесь на канал." / "Спасибо за просмотр." is caught, while "Спасибо за просмотр
    документа." (the real word "документа" remains) is not."""
    matched = False
    rest = seg
    for r in _OUTRO:
        if r.search(rest):
            matched = True
            rest = r.sub(' ', rest)
    if not matched:
        return False
    return all(w in _OUTRO_FILLER for w in re.findall(r'\w+', rest.lower()))


def _strip_hallucinations(text):
    """Drop subtitle/credit hallucinations while keeping real dictation. Two tiers:
    (1) unambiguous credits (the "субтитры сделал …" / "спасибо за субтитры …" family, DimaTorzok,
        Amara.org, English "subtitles by …") — removed sentence-by-sentence WHEREVER they appear;
    (2) stock outros ("спасибо за просмотр", "подписывайтесь", …) — peeled off the TAIL of the
        take (a trailing standalone outro is the classic trailing-silence hallucination), which
        also empties an output that is nothing but outros. Mid-speech outros are left alone."""
    if not text:
        return text
    segments = re.split(r'(?<=[.!?\n])\s+', text)
    kept = [s for s in segments if not any(r.search(s) for r in _CREDIT_TIGHT)]
    while kept and _is_pure_outro(kept[-1]):
        kept.pop()
    return ' '.join(kept).strip()


# Whisper's stock outputs for (near-)silence — the model was trained on subtitled video and
# "finishes" an empty clip with an outro or credits. Two tiers (see looks_like_silence_hallucination):
# _STOCK_ALWAYS: an answer that is NOTHING BUT one of these is junk on any take — nobody dictates
#   «Thank you for watching!» or «Продолжение следует» and stops.
# _STOCK_QUIET: junk only when the take was quiet (next to no speech in the audio): a plain
#   «Thank you.», «Bye», «Subtitles …» — on a loud take these may be real (EN mode: «спасибо» →
#   «Thank you.»), so they stay.
_STOCK_ALWAYS = [re.compile(p, re.IGNORECASE) for p in (
    r'^thank\s+you(?:\s+(?:so|very)\s+much)?\s+for\s+watching(?:\s+and\s+.*)?$',
    r'^thanks(?:\s+(?:a\s+lot|so\s+much))?\s+for\s+watching(?:\s+and\s+.*)?$',
    r'^see\s+you\s+(?:next\s+time|in\s+the\s+next\s+(?:video|one|episode))(?:\s+and\s+.*)?$',
    r'^(?:subtitles?|subs|captions?)\s+by\b.*',
    r'^(?:спасибо\s+за\s+(?:просмотр|внимание)|продолжение\s+следует|всем\s+пока|до\s+новых\s+встреч)\b.*',
    r'^(?:субтитры?\s+(?:сделал|создал|подготовил|делал)|редактор\s+субтитров|корректор)\b.*',
    r'^(?:подписывайтесь|подпишитесь|ставьте\s+лайк)\b.*',
)]
_STOCK_QUIET = [re.compile(p, re.IGNORECASE) for p in (
    r'^thank\s+you(?:\s+(?:so|very)\s+much)?(?:\s+and\s+.*)?$',
    r'^thanks(?:\s+(?:a\s+lot|so\s+much))?$',
    r'^(?:see\s+you(?:\s+(?:later|soon))?|good\s*bye|bye\s*bye|have\s+a\s+(?:nice|good|great)\s+day)$',
    r'^(?:subtitles?|subs|transcri\w+|captions?)\b.*',
    r'^(?:спасибо|до\s+свидания|пока|субтитры?)\b.*',
)]


def looks_like_silence_hallucination(text, quiet=True):
    """Is this whole answer junk rather than dictation?
    - any take: the ENTIRE answer is a stock outro / credits line (_STOCK_ALWAYS);
    - quiet take (`quiet=True`: next to no speech in the audio, see ResultThread._quiet_take):
      also a plain thank-you / bye (_STOCK_QUIET) or any scrap of at most three words
      («You», «Um,», «Thank you.»).
    A loud take keeps its short answers — a real «да», «ок» or «Thank you.» is dictation."""
    core = re.sub(r'[\W_]+', ' ', (text or '').lower()).strip()
    if not core:
        return True
    if any(r.match(core) for r in _STOCK_ALWAYS):
        return True
    if not quiet:
        return False
    if len(core.split()) <= 3:
        return True
    return any(r.match(core) for r in _STOCK_QUIET)


def _shares_long_prompt_run(text, prompt, min_run=40):
    """True if `text` contains a long VERBATIM run copied from the prompt — the signature
    of a prompt echo that was lightly REFORMATTED (gpt-4o-transcribe does this: word-set
    overlap drops below the 0.85 gate, but long contiguous chunks of the prompt survive
    intact and got INSERTED (the original bug report: the prompt text arrived instead of
    the spoken words).
    Real dictation ABOUT the prompt's topics reuses its words but never reproduces 40+
    consecutive characters of it verbatim."""
    import difflib
    a = re.sub(r'\s+', ' ', text.lower()).strip()
    b = re.sub(r'\s+', ' ', prompt.lower()).strip()
    if not a or len(b) < 24:
        return False
    need = min(min_run, max(24, len(b) // 2))   # short prompts: half of them; floor 24
    m = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b))
    return m.size >= need


def _looks_like_prompt_echo(text, prompt):
    """True when the text is (almost) entirely built from the initial_prompt's own
    words — Whisper sometimes regurgitates a reshuffled chunk of the prompt on
    near-silent audio (e.g. "Используется правильная пунктуация ... в русской речи").
    Two detectors, OR'd: (1) a long verbatim run copied from the prompt (catches the
    gpt-4o reformatted echo); (2) word-set overlap >= 0.85 with a length floor, so a
    short real phrase that happens to use prompt words is kept."""
    if not prompt or not text:
        return False
    if _shares_long_prompt_run(text, prompt):
        return True
    tw = re.findall(r'\w+', text.lower())
    if len(tw) < 6:
        return False
    pw = set(re.findall(r'\w+', prompt.lower()))
    if not pw:
        return False
    return sum(1 for w in tw if w in pw) / len(tw) >= 0.85


def _is_prompt_echo(text, prompt):
    """True when the RAW model output is just the initial_prompt regurgitated — possibly a
    middle chunk of it, reordered, or looped back-to-back several times — rather than a
    transcription of the speech. Collapses an A-A-A loop to one copy first, then applies the
    same prefix / word-set tests the post-process echo guard uses. Used to decide whether to
    retry the take WITHOUT the prompt (which recovers the real speech)."""
    if not prompt or not text:
        return False
    collapsed = _collapse_repeats(text.strip())
    norm = collapsed.lower().strip(' .,!?:;—-')
    # The two tests are intentionally OR'd — they catch DIFFERENT echo modes. Do NOT
    # AND them: a proven real bug echoed a MIDDLE sentence of the prompt, which is NOT
    # a prefix, so the prefix test is False and only the word-set test fires.
    # AND-combining would miss it.
    if norm and len(norm) >= 12 and prompt.lower().startswith(norm):
        return True                              # the prompt's START echoed in a loop
    return _looks_like_prompt_echo(collapsed, prompt)   # a middle/reshuffled chunk echoed


def _collapse_repeats(text):
    """Collapse a fully-repeated phrase to a single copy. On degenerate audio Whisper
    can loop a short phrase or echo the prompt many times back-to-back
    ("X X X X ..."); this reduces it to one "X"."""
    words = text.split()
    n = len(words)
    if n < 12:        # only long loops; short emphatic repeats ("да да да") survive
        return text
    for u in range(1, n // 3 + 1):       # unit must repeat at least 3 times
        if n % u == 0:
            unit = words[:u]
            if all(words[i * u:(i + 1) * u] == unit for i in range(n // u)):
                return ' '.join(unit)
    return text


# ---------------------------------------------------------------------------
# Persistent, connection-pooled OpenAI client  (latency: avoid per-call handshake)
# ---------------------------------------------------------------------------
# Building a fresh OpenAI() for every transcription means an empty connection pool,
# so each request pays a full DNS+TCP+TLS+proxy-CONNECT handshake. Through the proxy
# that is the single biggest controllable client-side cost (hundreds of ms to ~1s).
# We cache ONE client + its httpx.Client (long keep-alive) and reuse it: back-to-back
# dictations and the record-start pre-warm reuse a hot tunnel. The cache is keyed on
# the connection-relevant settings (key / base_url / proxy / use_proxy) and rebuilt
# only when one actually changes, so a live Settings edit to the proxy still takes
# effect without restarting the app.
_client_lock = threading.Lock()
_cached_client = None
_cached_http = None
_cached_key = None
_aborting = threading.Event()   # set by abort_inflight() so _create_with_retry fails fast on a user cancel

# Proxy from the environment as it was when the program started (before we touch
# HTTP(S)_PROXY below). Used when the Proxy field is empty but 'Use proxy' is on.
_ENV_PROXY = next((os.environ.get(v) for v in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy', 'ALL_PROXY', 'all_proxy') if os.environ.get(v)), '')


def _proxy_settings():
    """(use_proxy, proxy_url) as currently configured; proxy normalised with a scheme."""
    api = ConfigManager.get_config_section('model_options')['api']
    use_proxy = api.get('use_proxy', True)
    proxy = (api.get('proxy') or '').strip()
    if not proxy and use_proxy:
        proxy = (_ENV_PROXY or '').strip()
    if proxy and '://' not in proxy:
        proxy = 'http://' + proxy
    return bool(use_proxy), proxy


def _request_timeout():
    """Read timeout (seconds) for ONE API request - bounds how long a transcription can hang
    on a stalled proxy before it FAILS (so the take is journaled and the user told to resend)
    instead of freezing forever. Generous enough for whisper-1 to process a long dictation
    server-side. misc.request_timeout, default 10, clamped 5..600 (editable in Settings)."""
    try:
        t = float(ConfigManager.get_config_value('misc', 'request_timeout') or 10)
    except Exception:
        t = 10.0
    return max(5.0, min(t, 600.0))


def _get_client():
    """Return the cached OpenAI client, rebuilding it only when a connection-relevant
    config value changed. Thread-safe (the cue worker / QThread / pre-warm thread may
    all reach here)."""
    global _cached_client, _cached_http, _cached_key
    model_options = ConfigManager.get_config_section('model_options')
    # The key lives in API_KEY.txt at the program root (file → config → env; see
    # utils.resolve_api_key). Read each call so a Notepad edit takes effect without a
    # rebuild; the cache key below includes it, so a changed key just rebuilds the client.
    api_key = resolve_api_key()
    if not api_key:
        raise MissingKeyError('no API key')
    base_url = model_options['api'].get('base_url') or 'https://api.groq.com/openai/v1'
    use_proxy, proxy = _proxy_settings()

    # Keep the env-var proxy mechanism too — it is the historical fallback and is
    # harmless (the explicit client below is authoritative).
    if use_proxy and proxy:
        os.environ['HTTPS_PROXY'] = proxy
        os.environ['HTTP_PROXY'] = proxy
    else:
        os.environ.pop('HTTPS_PROXY', None)
        os.environ.pop('HTTP_PROXY', None)

    read_timeout = _request_timeout()
    key = (api_key, base_url, use_proxy, proxy, read_timeout)
    with _client_lock:
        if key != _cached_key or _cached_client is None:
            # Tear the old client down so we don't leak sockets in the resident app.
            if _cached_http is not None:
                try:
                    _cached_http.close()
                except Exception:
                    pass
            proxy_arg = proxy if (use_proxy and proxy) else None
            # IMPORTANT: pass proxy= explicitly. A *custom transport* would make httpx
            # IGNORE HTTP(S)_PROXY and connect directly — fatal in a blocked region.
            # keepalive_expiry=300 so a long dictation never reaps the pooled socket
            # mid-take.
            # Generous read timeout (matches the OpenAI SDK's own default) so a long
            # dictation is never cut off; roomier connect timeout than the SDK's 5s for
            # a cold proxy. Because we pass our own http_client, ITS timeout could shadow
            # the SDK default, so set it explicitly here.
            _cached_http = httpx.Client(
                proxy=proxy_arg,
                trust_env=False,   # proxy_arg above is the single source of truth
                limits=httpx.Limits(keepalive_expiry=300, max_keepalive_connections=8),
                timeout=httpx.Timeout(read_timeout, connect=5.0),
            )
            # max_retries=0: the SDK otherwise retries a timeout 2x INTERNALLY (default
            # DEFAULT_MAX_RETRIES=2) before raising, which would TRIPLE our request_timeout
            # bound (~3x120s) and defeat the fast-fail. Our _create_with_retry already does the
            # retrying we want for genuinely transient (non-timeout) errors.
            _cached_client = SpeechClient(api_key=api_key, base_url=base_url, http_client=_cached_http)
            _cached_key = key
            _aborting.clear()   # a freshly built client supersedes any aborted one
        return _cached_client


def abort_inflight():
    """Cancel any in-flight API request by tearing down the pooled HTTP client: the blocked
    create() call(s) raise at once. Lets a user who clicks the folder/cancel button while a
    transcription is stuck (dead/stalled proxy) get the UI back immediately instead of waiting
    out the request timeout. The client is rebuilt lazily on the next call."""
    global _cached_client, _cached_http, _cached_key
    if use_local_backend():
        local_models.cancel_active()
        return
    _aborting.set()
    with _client_lock:
        http = _cached_http
        _cached_http = None
        _cached_client = None
        _cached_key = None
    if http is not None:
        try:
            http.close()
        except Exception:
            pass


def prewarm_connection():
    """Warm up the transcription backend in a daemon thread while the user speaks.

    Local mode: load the GGUF model and run a tiny silent pass so the first real
    dictation does not pay model-load / GPU-kernel-compile latency. API mode: open
    (and pool) the TLS+proxy tunnel to the API host. ALL errors are swallowed — a
    slow/down backend must NEVER block recording; we just lose the warm-up benefit.
    """
    if use_local_backend():
        try:
            local_models.prewarm()
        except Exception:
            pass
        return
    try:
        _get_client()
        http = _cached_http
        base_url = (ConfigManager.get_config_value('model_options', 'api', 'base_url')
                    or 'https://api.openai.com/v1')
        if http is not None:
            # A cheap GET establishes the tunnel + a pooled keep-alive connection. The
            # response (likely 401/404) is irrelevant — we only want the socket warm.
            http.get(base_url, timeout=httpx.Timeout(15.0, connect=15.0))
    except Exception:
        pass


def _is_timeout_error(e):
    """True if e is a request TIMEOUT (connect or read) from httpx or the OpenAI SDK - the
    signature of a dead/stalled link, where retrying only multiplies the wait."""
    return isinstance(e, (httpx.TimeoutException, APITimeoutError))


def classify_failure(e):
    """Map a failed-transcription exception to (category, ru_message) for the status bar:
    'proxy' (can't reach / tunnel the local proxy), 'api' (proxy OK but the server did
    not answer), 'local' (local model problem), or 'other'. Heuristic, but matches the
    real failure modes (proxy down vs API slow / region-blocked)."""
    use_proxy, _ = _proxy_settings()
    chain = [e]
    cause = getattr(e, '__cause__', None)
    if isinstance(cause, BaseException):
        chain.append(cause)
    def hits(types):
        return any(isinstance(x, types) for x in chain)
    if hits((LocalModelNotInstalled,)):
        return ('local', 'Модель не скачана — Настройки → Модель')
    if hits((LocalModelError,)):
        msg = str(e)
        if 'не переводит' in msg:
            return ('local', 'EN: нужна Whisper turbo или API')
        if 'не установлен' in msg:
            return ('local', 'Локальный движок не установлен')
        if 'Не удалось прочитать' in msg:
            return ('local', 'Формат файла не поддерживается')
        if 'Не удалось загрузить' in msg:
            return ('local', 'Модель не загрузилась (см. лог)')
        return ('local', 'Ошибка локальной модели')
    if hits((MissingKeyError,)):
        return ('key', 'Нет ключа API — вставьте ключ Groq в Настройках')
    if hits((httpx.ProxyError,)):
        return ('proxy', 'Прокси не отвечает')
    if hits((httpx.ConnectError, httpx.ConnectTimeout)):
        # With the proxy ON the first hop is the local proxy - a connect failure is
        # almost always it being down/unreachable; without a proxy it is the API host.
        return ('proxy', 'Прокси не отвечает') if use_proxy else ('api', 'API не отвечает')
    if hits((httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout, httpx.TimeoutException, APITimeoutError)):
        return ('api', 'API не отвечает')
    try:
        from speech_api import APIStatusError, APIConnectionError
        if isinstance(e, APIStatusError) and getattr(e, 'status_code', None) == 401:
            return ('key', 'Ключ API не подошёл — проверьте ключ в Настройках')
        if isinstance(e, APIStatusError) and getattr(e, 'status_code', None) == 429:
            return ('api', 'Лимит запросов сервера — подождите минуту')
        if isinstance(e, APIStatusError) and getattr(e, 'status_code', None) == 413:
            return ('api', 'Запись слишком большая для сервера')
        if isinstance(e, APIStatusError):
            return ('api', ('API: ошибка %s' % getattr(e, 'status_code', '')).strip())
        if isinstance(e, APIConnectionError):
            return ('proxy', 'Прокси не отвечает') if use_proxy else ('api', 'API не отвечает')
    except Exception:
        pass
    return ('other', 'Ошибка связи')


def _create_with_retry(create_fn, params, make_file, label):
    """Call create_fn(**params) up to 3×, (re)building params['file'] via make_file() on each
    attempt (a BytesIO must be rewound / a fresh stream supplied per try). The proxy
    occasionally returns a transient error for one request while the next succeeds, and a rare
    stale pooled socket fails the first POST — without a retry that would silently lose a whole
    recording. Returns the model text; raises the last error after 3 failures.

    Shared by every API path (transcribe / translate, buffer / file) so the retry + timing
    logic lives in ONE place instead of four near-identical copies."""
    last_err = None
    for attempt in range(3):
        try:
            params['file'] = make_file()
            t_net = time.perf_counter()
            response = create_fn(**params)
            ConfigManager.console_print(
                f'[timing] {label} api={1000 * (time.perf_counter() - t_net):.0f}ms')
            return response.text
        except Exception as e:
            last_err = e
            ConfigManager.console_print(f'{label} attempt {attempt + 1}/3 failed: {e}')
            # A TIMEOUT (dead/stalled link) or a user ABORT (abort_inflight() closed the
            # client) is not worth retrying - it would just sleep against a dead/closed client.
            # Fail fast so the take is journaled and the user told to resend; other transient
            # errors (a stale pooled socket, a one-off 5xx) still get the retry.
            if _is_timeout_error(e) or _aborting.is_set():
                raise
            if attempt < 2:
                time.sleep(0.6)
    raise last_err


def _build_prompt(initial_prompt):
    """The prompt sent to a prompt-capable model: the user's initial_prompt plus the
    preferred spellings from the personal glossary (if any).

    We do NOT inject a 'speaker will now speak in <lang>' directive. Whisper treats
    the prompt as preceding context and historically echoed such a directive in a loop.
    The spoken language is auto-detected; forcing a wrong language caused broken
    RU/EN-mashup output in earlier versions."""
    base = (initial_prompt or '').strip()
    terms = glossary_terms()
    if terms:
        hint = 'Preferred spellings: ' + ', '.join(terms) + '.'
        return (base + '\n' + hint).strip() if base else hint
    return base


def transcribe_api(audio_data, use_prompt=True):
    """
    Transcribe an audio buffer using the OpenAI API (cached, connection-pooled client).

    use_prompt=False omits the initial_prompt — used by the echo-guard retry when the model
    regurgitated the prompt instead of transcribing (see _transcribe_best).
    """
    model_options = ConfigManager.get_config_section('model_options')
    client = _get_client()

    sample_rate = ConfigManager.get_config_section('recording_options').get('sample_rate') or 16000
    pieces = _split_audio(audio_data, sample_rate)
    if pieces:
        ConfigManager.console_print(f'[0.56] long take -> {len(pieces)} pieces of <= {_chunk_seconds()} s')
        return _join_parts(transcribe_api(p, use_prompt) for p in pieces)

    # Encode for upload. WAV (raw PCM) is the proven default. FLAC is an opt-in,
    # lossless alternative (~half the bytes) for an upload-bound link — the server
    # decodes it natively and whisper-1 / gpt-4o-(mini-)transcribe all accept it.
    # Switch with model_options.api.upload_format (wav|flac).
    upload_format = (model_options['api'].get('upload_format') or 'wav').lower()
    t_enc = time.perf_counter()
    byte_io = io.BytesIO()
    if upload_format == 'flac' and 'FLAC' in sf.available_formats():
        sf.write(byte_io, audio_data, sample_rate, format='FLAC')
        upload_name, upload_mime = 'audio.flac', 'audio/flac'
    else:
        sf.write(byte_io, audio_data, sample_rate, format='WAV')
        upload_name, upload_mime = 'audio.wav', 'audio/wav'
    byte_io.seek(0)
    encode_ms = 1000 * (time.perf_counter() - t_enc)
    audio_bytes = byte_io.getbuffer().nbytes
    ConfigManager.console_print(
        f'[timing] upload={audio_bytes / 1024:.0f}KB ({upload_format}) encode={encode_ms:.0f}ms')

    model = model_options['api']['model']

    # Build request params. We DELIBERATELY send NO `language` param: Whisper auto-detects
    # the spoken language. Forcing one that doesn't match the speech (the user had
    # Settings→Язык on English while dictating in Russian) makes whisper-1 emit a broken
    # half-translated RU/EN mash — the proven cause of the 0.26 "garbage" reports. To get
    # English OUT, use the EN status-bar mode (the translations endpoint), not this hint.
    # temperature is only supported by whisper-1 — the gpt-4o-(mini-)transcribe models reject
    # it, so we omit it for them.
    params = {'model': model}
    if use_prompt:
        final_prompt = _build_prompt(model_options['common'].get('initial_prompt'))
        if final_prompt:
            params['prompt'] = final_prompt
    if _uses_temperature(model):
        temperature = model_options['common'].get('temperature')
        if temperature is not None:
            params['temperature'] = temperature

    params['audio_seconds'] = len(audio_data) / float(sample_rate)   # for the quota counter only

    # The seek(0) inside make_file is load-bearing: soundfile leaves the BytesIO at the end
    # of the written data, so without rewinding each attempt we would upload an empty file.
    def make_file():
        byte_io.seek(0)
        return (upload_name, byte_io, upload_mime)
    return _create_with_retry(client.audio.transcriptions.create, params, make_file, 'transcribe')


def _collapse_unit(tokens, u, min_reps, norm):
    """One left-to-right pass: collapse every run of the SAME u-word unit repeated >=min_reps
    times in a row down to a single copy (keeping the original punctuation/case of that copy).
    Units are compared via norm() so 'вот,' == 'вот.' == 'Вот'."""
    out, i, n = [], 0, len(tokens)
    while i < n:
        if i + u * min_reps <= n:
            unit = [norm(t) for t in tokens[i:i + u]]
            if '' not in unit:
                reps, j = 1, i + u
                while j + u <= n and [norm(t) for t in tokens[j:j + u]] == unit:
                    reps += 1
                    j += u
                if reps >= min_reps:
                    out.extend(tokens[i:i + u])      # keep ONE copy of the unit
                    i = j
                    continue
        out.append(tokens[i])
        i += 1
    return out


def _collapse_runaway(text):
    """Trim a runaway repetition loop that whisper-1 sticks onto OTHERWISE-GOOD text: it gets
    stuck on a short filler and repeats it (proven on a real take that ended "...да, вот, вот,
    вот," x180). Unlike _collapse_repeats (which only fires when the WHOLE output is one
    repeated unit), this collapses such a run wherever it appears - a single word repeated >=4x
    (so an emphatic "да да да" triple survives) or a 2-/3-word phrase repeated >=3x, each down
    to one copy. Real content before/after the loop is untouched."""
    toks = text.split()
    if len(toks) < 6:
        return text

    def norm(w):
        return w.strip(' .,!?:;—-…"\'«»()').lower()

    # Thresholds set HIGH on purpose. The real whisper-1 runaway was "вот" ×180, whereas a person
    # emphasising/counting realistically repeats a word up to ~4-5× or a short phrase ~3×. So only
    # a clearly machine-sized run is collapsed; genuine emphatic/enumerated speech survives
    # ("раз раз раз раз проверка", "ну давай, ну давай, ну давай", a repeated digit in a code).
    toks = _collapse_unit(toks, 1, 6, norm)   # single-word loop, >=6 in a row
    toks = _collapse_unit(toks, 2, 5, norm)   # 2-word phrase loop, >=5 (spares emphatic "ну давай" ×4)
    toks = _collapse_unit(toks, 3, 5, norm)   # 3-word phrase loop, >=5
    # Longer WHOLE-PHRASE loops (4..10 words). whisper-1 also sticks on a short sentence and
    # repeats it verbatim — the real bug was "мы будем в этом копошиться" ×50, a 5-word unit that
    # slipped past the 1/2/3-word passes above AND, being the longest output, WON the best-of
    # scoring as the "fullest" pass, so the loop was the one inserted. A human essentially never
    # repeats a 4+word phrase 3× verbatim, so >=3 is safe (short emphatic runs stay on the 1/2/3
    # passes with their higher thresholds). _collapse_unit no-ops when the unit can't fit 3×.
    for u in range(4, 11):
        toks = _collapse_unit(toks, u, 3, norm)
    return ' '.join(toks)


# Everything a RU/EN dictation can legitimately contain: Latin (incl. extended), Cyrillic,
# digits, common punctuation/quotes/dashes, №, €, ™. gpt-4o-transcribe is heavily
# multilingual and occasionally drops a stray foreign-script token into Russian text (a
# real take came back with Hindi 'और' in place of 'и') — anything outside this whitelist
# is noise for this app and gets stripped.
_ALLOWED_GLYPHS = re.compile(
    r'[^\t\n\r\u0020-\u007e\u00a0-\u024f\u0400-\u04ff\u2010-\u2027\u2030-\u205e\u20ac\u2116\u2122]')


def _strip_foreign_glyphs(text):
    """Remove stray foreign-script characters (Devanagari/CJK/Arabic/…) that the
    multilingual model sometimes injects into Russian dictation, then tidy the spacing
    the removal leaves behind."""
    if not text:
        return text
    cleaned = _ALLOWED_GLYPHS.sub('', text)
    if cleaned != text:
        cleaned = re.sub(r' {2,}', ' ', cleaned)
        cleaned = re.sub(r' +([.,!?:;)\]])', r'\1', cleaned)
    return cleaned


def post_process_transcription(transcription):
    """
    Apply post-processing to the transcription.

    The trailing behaviour is driven by post_processing.trailing (a single choice):
      none                  -> nothing added
      space                 -> a trailing space (keeps dictation inline) [default]
      period                -> ensure the phrase ends with a full stop
      period_newline        -> full stop + newline (next phrase on a new line)
      period_double_newline -> full stop + blank line (chat-style separation)
    """
    transcription = transcription.strip()
    transcription = _strip_foreign_glyphs(transcription)
    transcription = _strip_hallucinations(transcription)
    transcription = _collapse_repeats(transcription)
    # Echo verdict uses pre_runaway (below) — judged BEFORE the runaway-collapse so that trimming a
    # real-word loop can't raise the prompt-overlap ratio and turn a kept take into a false echo.
    pre_runaway = transcription
    transcription = _collapse_runaway(transcription)

    # Drop a prompt echo: degenerate/near-silent audio can make the model emit a
    # fragment of the initial_prompt instead of real speech.
    prompt = _build_prompt(ConfigManager.get_config_value('model_options', 'common', 'initial_prompt'))
    if prompt and transcription:
        norm = pre_runaway.lower().strip(' .,!?:;—-')
        # Drop a prompt echo: either it starts like the prompt (classic loop) or it is
        # mostly built from the prompt's own words (reshuffled/partial echo).
        if (norm and len(norm) >= 12 and prompt.lower().startswith(norm)) \
                or _looks_like_prompt_echo(pre_runaway, prompt):
            transcription = ''

    # Personal glossary: deterministic instant spell correction (zero latency, works
    # for every backend including GigaAM, which does not accept prompts).
    transcription = apply_glossary(transcription)

    # Empty, or punctuation/whitespace-only (whisper-1 emits bare "." / "... ?!" on near-silence) ->
    # insert nothing rather than stray punctuation. This is the single final gate before insertion.
    if not transcription or not re.search(r'\w', transcription):
        return ''
    post = ConfigManager.get_config_section('post_processing')

    if post.get('remove_capitalization'):
        transcription = transcription.lower()

    trailing = post.get('trailing') or 'space'
    if trailing in ('period', 'period_newline', 'period_double_newline'):
        if transcription and transcription[-1] not in '.!?…':
            transcription += '.'
    suffix = {
        'none': '',
        'space': ' ',
        'period': '',
        'period_newline': '\n',
        'period_double_newline': '\n\n',
    }.get(trailing, ' ')
    transcription += suffix

    return transcription


def _run_passes(thunks):
    """Run several transcription thunks CONCURRENTLY (the pooled httpx client is thread-safe).
    Returns (results, last_error): results[i] is the i-th thunk's text or None if it raised;
    last_error is the most recent exception, so the caller can re-raise the REAL failure when
    every pass died instead of issuing another network call."""
    import concurrent.futures as cf
    results = [None] * len(thunks)
    last_err = None
    with cf.ThreadPoolExecutor(max_workers=max(1, len(thunks))) as ex:
        futs = [ex.submit(t) for t in thunks]
        for i, f in enumerate(futs):
            try:
                results[i] = f.result()
            except Exception as e:
                last_err = e
                ConfigManager.console_print(f'[best-of] pass {i + 1}/{len(thunks)} failed: {e}')
    return results, last_err


def _passes_count():
    """How many parallel API transcription passes to run (misc.transcribe_passes, default 2,
    clamped 1..6). More passes = more chances to dodge a runaway loop / a dropped opening /
    a one-off truncation, at a proportional API cost. Local mode ignores this (single pass)."""
    try:
        n = int(ConfigManager.get_config_value('misc', 'transcribe_passes') or 2)
    except Exception:
        n = 2
    return max(1, min(n, 6))


def _score_sample(raw, used_prompt, prompt):
    """Quality score for ONE transcription sample, or None to DISQUALIFY it (a prompt echo, or
    empty after cleaning). Higher = better: rewards more real content, penalises a sample that
    contained a runaway repetition loop, and mildly prefers the primed (with-prompt) version so
    anglicism spelling / capitalisation win on near-ties. Returns (score, cleaned_text)."""
    if not isinstance(raw, str):
        return None
    # Echo is judged on the RAW model output (BEFORE the runaway-collapse, which would remove
    # non-prompt words and could inflate the prompt-overlap ratio into a FALSE echo).
    if prompt and _is_prompt_echo(raw, prompt):
        return None
    cleaned = _collapse_runaway(raw)
    text = _strip_hallucinations(cleaned).strip()
    if not text or not re.search(r'\w', text):   # empty, or punctuation/whitespace only -> no content
        return None
    n = len(text)
    looped = len(cleaned) < 0.85 * max(1, len(raw))
    score = float(n)
    if looped:
        score -= 0.10 * n            # a pass we had to de-loop is less trustworthy
    if used_prompt:
        score += 25                  # mild primed preference (the validated +25 ABSOLUTE margin —
                                     # constant, so a materially fuller no-prompt pass always wins)
    # Punctuation bonus: on long takes the punctuated pass writes
    # digits/compact forms ("в 9:30", "25 карточек") while an unpunctuated pass spells everything
    # out — 40+ chars longer with ZERO extra content — and used to win on raw length, so whole
    # dictations came back without punctuation. 4 pts per mark, capped at 80: beats the spell-out
    # gap (~40-50 chars on a long take), but a pass with genuinely more content (+100 chars of
    # real words) still wins. Counted on the de-looped text so a "вот, вот, вот…" runaway can't
    # farm the bonus; '-' is excluded (hyphenated words aren't punctuation).
    punct = len(re.findall(r'[.,!?:;…—]', text))
    score += min(4.0 * punct, 80.0)
    # Return the RAW text (NOT cleaned): post_process_transcription is the SINGLE place that runs
    # _collapse_runaway, so its pre_runaway echo-check sees genuinely pre-collapse text and can't
    # wrongly empty a prompt-heavy take whose loop was collapsed upstream.
    return (score, raw)


def _pick_best_sample(samples, prompt):
    """From several (raw_text_or_None, used_prompt) samples of the SAME audio, return the best
    FINAL text: collapse runaway loops, drop echoes / empties, then take the highest _score_sample.
    If EVERY sample is disqualified (all echo/empty — e.g. genuine silence), fall back to the
    longest cleaned raw and let post-processing finalise it (usually to '')."""
    scored = [s for s in (_score_sample(raw, up, prompt) for raw, up in samples) if s is not None]
    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1]
    raws = [r for r, _ in samples if isinstance(r, str)]
    return max(raws, key=len) if raws else ''


def _transcribe_best(source, transcribe_fn):
    """Best-of-N transcription for the SPOKEN-language path (live take OR a file). Runs several
    passes CONCURRENTLY — half primed with the initial_prompt, half without — and keeps the
    cleanest/fullest result (see _pick_best_sample). This ONE mechanism dodges the whole family of
    whisper-1 glitches at once: a dropped opening (the prompt suppressed it -> a no-prompt pass
    has it), a runaway repetition loop (another pass didn't loop, and loops are de-scored), a
    prompt echo (disqualified), a one-off truncation (the fuller pass wins). With NO prompt
    configured all passes are identical no-prompt samples (still useful: whisper-1's server-side
    nondeterminism means one may dodge a loop the others hit). Raises the real captured error only
    if EVERY pass failed, so result_thread journals the take + fires the 'unsent' balloon."""
    prompt = _build_prompt(ConfigManager.get_config_value('model_options', 'common', 'initial_prompt'))
    k = _passes_count()
    if not prompt or k == 1:
        # No prompt to compare against, OR the user asked for a single pass: ONE call (prefer the
        # primed one when a prompt exists). Honours the documented "1 = single pass".
        up = bool(prompt)
        thunks = [lambda: transcribe_fn(use_prompt=up)]
        flags = [up]
    else:
        n_with = max(1, k // 2)
        n_without = max(1, k - n_with)
        thunks = ([lambda: transcribe_fn(use_prompt=True) for _ in range(n_with)]
                  + [lambda: transcribe_fn(use_prompt=False) for _ in range(n_without)])
        flags = [True] * n_with + [False] * n_without
    results, last_err = _run_passes(thunks)
    if all(r is None for r in results):
        # Every pass failed (proxy/network down). Re-raise the REAL error — no extra serial call —
        # so the take is journaled and the 'unsent' (send-failure) balloon fires.
        raise last_err if last_err is not None else RuntimeError('all transcription passes failed')
    raw = _pick_best_sample(list(zip(results, flags)), prompt)
    # A real failure occurred AND nothing usable came back -> treat it as a send-failure (tell the
    # user to resend) rather than a benign 'nothing recognised' take.
    if last_err is not None and not (raw and raw.strip()):
        raise last_err
    ok = sum(1 for r in results if isinstance(r, str))
    ConfigManager.console_print(f'[best-of-{len(thunks)}] {ok}/{len(thunks)} ok -> {len(raw)} raw chars')
    return raw


def _translate_api(audio_data):
    """EN mode: TRANSLATE the speech to English via the OpenAI translations endpoint.
    Whisper translation only ever targets English (there is no 'translate to <X>'), so this
    turns Russian (or any) speech into English text. No `language` param (the endpoint
    auto-detects the source); primed by initial_prompt_en (English) for brand spelling etc.
    Only whisper-1 supports translations, so we force it even if a gpt-4o model is selected."""
    model_options = ConfigManager.get_config_section('model_options')
    client = _get_client()
    sample_rate = ConfigManager.get_config_section('recording_options').get('sample_rate') or 16000
    pieces = _split_audio(audio_data, sample_rate)
    if pieces:
        return _join_parts(_translate_api(p) for p in pieces)
    byte_io = io.BytesIO()
    sf.write(byte_io, audio_data, sample_rate, format='WAV')
    byte_io.seek(0)

    params = {'model': _translate_model()}
    en_prompt = _build_prompt(model_options['common'].get('initial_prompt_en'))
    if en_prompt:
        params['prompt'] = en_prompt
    temperature = model_options['common'].get('temperature')
    if temperature is not None:
        params['temperature'] = temperature
    params['audio_seconds'] = len(audio_data) / float(sample_rate)   # for the quota counter only

    def make_file():
        byte_io.seek(0)
        return ('audio.wav', byte_io, 'audio/wav')
    return _create_with_retry(client.audio.translations.create, params, make_file, 'translate')


def transcribe(audio_data, mode='ru'):
    """
    Turn an audio buffer into text via the OpenAI API and post-process the result.

    mode='ru' (default): transcribe in the SPOKEN language via the best-of-N guard (with- and
    no-prompt in parallel, keep the fuller one — see _pick_best_sample). This stops whisper-1 from
    dropping the opening when the prompt overlaps the speech.
    mode='en': TRANSLATE the speech to English (translations endpoint + EN prompt).

    Backend: model_options.use_api=False (default) runs on-device via
    local_models (transcribe.cpp GGUF model, single pass); True uses the API
    with the best-of-N guard.
    """
    if audio_data is None:
        return ''

    if use_local_backend():
        t0 = time.perf_counter()
        raw = transcribe_local(audio_data, mode)
        ConfigManager.console_print(
            f'Raw local transcription ({"EN" if mode == "en" else "RU"}): {raw!r} '
            f'[{time.perf_counter() - t0:.2f}s]')
        return post_process_transcription(raw)

    if mode == 'en':
        raw = _translate_api(audio_data)
        ConfigManager.console_print(f'Raw translation (EN): {raw!r}')
        return post_process_transcription(raw)

    raw = _transcribe_best(audio_data, lambda use_prompt=True: transcribe_api(audio_data, use_prompt))
    ConfigManager.console_print(f'Raw transcription (chosen): {raw!r}')

    t_post = time.perf_counter()
    out = post_process_transcription(raw)
    ConfigManager.console_print(f'[timing] post={1000 * (time.perf_counter() - t_post):.0f}ms')
    return out


def transcribe_path(file_path, use_prompt=True):
    """Transcribe an audio FILE by uploading it AS-IS (any format the OpenAI API accepts:
    wav / mp3 / m4a / ogg / flac / webm …). Used by 'resend last' and the file picker, so
    it isn't limited to what soundfile can decode locally. Reuses the cached client, the
    same params (model / language / prompt / temperature) and the 3x retry. Returns the
    raw model text; raises on failure-after-retries.

    use_prompt=False omits the initial_prompt — used by the echo-guard retry (see
    _transcribe_best)."""
    model_options = ConfigManager.get_config_section('model_options')
    client = _get_client()
    name = os.path.basename(file_path) or 'audio.wav'
    if os.path.getsize(file_path) > _max_upload_bytes():
        return _transcribe_big_file(file_path, use_prompt)
    with open(file_path, 'rb') as f:
        raw = f.read()

    model = model_options['api']['model']
    params = {'model': model}
    # No `language` param — auto-detect the spoken language (see transcribe_api for why
    # forcing a mismatched language produced the broken RU/EN output).
    if use_prompt:
        prompt = _build_prompt(model_options['common'].get('initial_prompt'))
        if prompt:
            params['prompt'] = prompt
    if _uses_temperature(model):
        temperature = model_options['common'].get('temperature')
        if temperature is not None:
            params['temperature'] = temperature

    # API sniffs the format from name+bytes; a fresh BytesIO per attempt.
    return _create_with_retry(
        client.audio.transcriptions.create, params,
        lambda: (name, io.BytesIO(raw)), f'resend-file({len(raw) // 1024}KB {name})')


def _decode_file(file_path):
    """Decode an audio file to mono float32 at the recording sample rate (to split a file that
    is bigger than the server's upload cap)."""
    data, sr = sf.read(file_path, dtype='float32', always_2d=True)
    data = data.mean(axis=1)
    target = ConfigManager.get_config_section('recording_options').get('sample_rate') or 16000
    if sr != target and len(data):
        idx = np.linspace(0, len(data) - 1, int(len(data) * target / sr))
        data = np.interp(idx, np.arange(len(data)), data).astype('float32')
    return data


def _transcribe_big_file(file_path, use_prompt=True):
    """A file over the upload cap: decode it and send it in pieces (see _chunk_seconds)."""
    ConfigManager.console_print(f'[0.56] file over upload cap -> decode + split: {file_path}')
    return transcribe_api(_decode_file(file_path), use_prompt)


def _translate_path(file_path):
    """EN mode for a FILE: upload it to the translations endpoint → English text. Mirrors
    transcribe_path but translates (whisper-1 only); primed by initial_prompt_en."""
    model_options = ConfigManager.get_config_section('model_options')
    client = _get_client()
    name = os.path.basename(file_path) or 'audio.wav'
    if os.path.getsize(file_path) > _max_upload_bytes():
        return _translate_api(_decode_file(file_path))
    with open(file_path, 'rb') as f:
        raw = f.read()
    params = {'model': _translate_model()}
    en_prompt = _build_prompt(model_options['common'].get('initial_prompt_en'))
    if en_prompt:
        params['prompt'] = en_prompt
    temperature = model_options['common'].get('temperature')
    if temperature is not None:
        params['temperature'] = temperature
    return _create_with_retry(
        client.audio.translations.create, params,
        lambda: (name, io.BytesIO(raw)), 'translate-file')


def transcribe_file(file_path, mode='ru'):
    """transcribe_path/_translate_path + the same post-processing as a live take →
    ready-to-insert text. mode='en' TRANSLATES the file to English; mode='ru' uses the same
    best-of-N guard as a live take (so a resend can't lose the opening either)."""
    if use_local_backend():
        t0 = time.perf_counter()
        raw = transcribe_local_file(file_path, mode)
        ConfigManager.console_print(
            f'Raw local transcription (file, {"EN" if mode == "en" else "RU"}): {raw!r} '
            f'[{time.perf_counter() - t0:.2f}s]')
        return post_process_transcription(raw)
    if mode == 'en':
        raw = _translate_path(file_path)
        ConfigManager.console_print(f'Raw translation (file, EN): {raw!r}')
        return post_process_transcription(raw)
    raw = _transcribe_best(file_path, lambda use_prompt=True: transcribe_path(file_path, use_prompt))
    ConfigManager.console_print(f'Raw transcription (file, chosen): {raw!r}')
    return post_process_transcription(raw)
