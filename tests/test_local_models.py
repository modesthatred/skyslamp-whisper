"""Unit tests for local_models: catalog, download/verify, runtime mapping (no real model needed)."""
import hashlib
import http.server
import os
import socketserver
import threading
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import pytest

import local_models


def test_catalog_entries_are_complete_and_unique():
    ids = [m.id for m in local_models.CATALOG]
    assert len(ids) == len(set(ids))
    assert local_models.DEFAULT_MODEL_ID in ids
    default = local_models.get_model(local_models.DEFAULT_MODEL_ID)
    assert default.recommended and default.languages == ('ru', 'en')
    for m in local_models.CATALOG:
        assert m.file.endswith('.gguf')
        assert len(m.sha256) == 64 and all(c in '0123456789abcdef' for c in m.sha256)
        assert m.size > 100_000_000
        assert m.url == f'https://huggingface.co/{m.repo}/resolve/main/{m.file}'
        assert m.lang_badge_ru and m.lang_badge_en
        assert m.description_ru and m.description_en
    assert local_models.get_model('whisper_turbo').supports_translate
    assert not local_models.get_model('gigaam_v4').supports_translate
    # Every card shows memory + speed requirements.
    for m in local_models.CATALOG:
        assert m.vram_mb >= 512 and m.ram_mb >= 512
        assert all([m.speed_gpu_ru, m.speed_gpu_en, m.speed_cpu_ru, m.speed_cpu_en])
    assert local_models.get_model('gigaam_v4').vram_mb < local_models.get_model('whisper_turbo').vram_mb


def test_get_model_unknown():
    with pytest.raises(local_models.LocalModelError):
        local_models.get_model('nope')


def test_selected_model_defaults_and_configured(clean_config):
    assert local_models.selected_model_id() == 'gigaam_v4'
    from utils import ConfigManager
    ConfigManager.set_config_value('parakeet_v3', 'model_options', 'local', 'model')
    assert local_models.selected_model_id() == 'parakeet_v3'
    ConfigManager.set_config_value('bogus', 'model_options', 'local', 'model')
    assert local_models.selected_model_id() == 'gigaam_v4'


def test_is_installed_checks_exact_size(tmp_path):
    assert local_models.is_installed('nope') is False
    assert local_models.is_installed('gigaam_v4', tmp_path) is False
    # A wrong-sized file is not "installed".
    p = tmp_path / local_models.get_model('gigaam_v4').file
    p.write_bytes(b'x' * 10)
    assert local_models.is_installed('gigaam_v4', tmp_path) is False


def _fake_model(monkeypatch, data: bytes, model_id='testmodel'):
    m = local_models.LocalModel(
        id=model_id, name='Test', file='test.gguf', repo='example/test',
        size=len(data), sha256=hashlib.sha256(data).hexdigest(), languages=('ru',),
        license='MIT', lang_badge_ru='RU', lang_badge_en='RU',
        description_ru='d', description_en='d')
    monkeypatch.setitem(local_models._BY_ID, model_id, m)
    return m


class _Server:
    def __init__(self, payload: bytes):
        self.payload = payload
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', str(len(outer.payload)))
                self.end_headers()
                self.wfile.write(outer.payload)

            def log_message(self, *args):
                pass

        self.httpd = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return f'http://127.0.0.1:{self.port}/test.gguf'

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_download_model_success_progress_and_sha(clean_config, monkeypatch, tmp_path):
    data = os.urandom(2 * 1024 * 1024 + 123)
    model = _fake_model(monkeypatch, data)
    seen = []
    with _Server(data) as url:
        with patch.object(local_models.LocalModel, 'url', new_callable=PropertyMock, return_value=url):
            path = local_models.download_model(
                model.id, dest_dir=str(tmp_path), proxy=None,
                progress=lambda p, d, t: seen.append((p, d, t)))
    assert os.path.isfile(path)
    assert open(path, 'rb').read() == data
    assert not os.path.exists(path + '.part')
    assert seen and seen[-1] == (100, len(data), len(data))
    assert local_models.is_installed(model.id, str(tmp_path))


def test_download_model_bad_sha_removes_file(clean_config, monkeypatch, tmp_path):
    data = b'a' * 1000
    model = _fake_model(monkeypatch, data)
    model2 = local_models.LocalModel(**{**model.__dict__, 'sha256': '0' * 64})
    monkeypatch.setitem(local_models._BY_ID, model.id, model2)
    with _Server(data) as url:
        with patch.object(local_models.LocalModel, 'url', new_callable=PropertyMock, return_value=url):
            with pytest.raises(local_models.LocalModelDownloadError):
                local_models.download_model(model.id, dest_dir=str(tmp_path), proxy=None)
    assert not os.path.exists(os.path.join(str(tmp_path), 'test.gguf'))
    assert not os.path.exists(os.path.join(str(tmp_path), 'test.gguf.part'))


def test_download_model_cancel_removes_partial(clean_config, monkeypatch, tmp_path):
    data = os.urandom(1024 * 1024)
    model = _fake_model(monkeypatch, data)
    cancel = threading.Event()
    cancel.set()
    with _Server(data) as url:
        with patch.object(local_models.LocalModel, 'url', new_callable=PropertyMock, return_value=url):
            with pytest.raises(local_models.LocalModelDownloadCancelled):
                local_models.download_model(model.id, dest_dir=str(tmp_path), proxy=None, cancel=cancel)
    assert not os.path.exists(os.path.join(str(tmp_path), 'test.gguf.part'))


class _FakeSession:
    def __init__(self, calls, result_text='ok'):
        self.calls = calls
        self.result_text = result_text
        self.cancelled = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cancel(self):
        self.cancelled = True

    def run(self, pcm, **kwargs):
        self.calls.append((pcm, kwargs))
        return SimpleNamespace(text=self.result_text)


class _FakeModel:
    def __init__(self, calls, supports=(), result_text='ok', error=None):
        self.calls = calls
        self._supports = set(supports)
        self.capabilities = SimpleNamespace(languages=('ru', 'en'), supports_translate=True)
        self._result_text = result_text
        self._error = error

    def supports(self, feature):
        return feature in self._supports

    def session(self):
        s = _FakeSession(self.calls, self._result_text)
        if self._error is not None:
            def fail(*a, **k):
                raise self._error
            s.run = fail
        return s


def _entry(calls, **kw):
    model = _FakeModel(calls, **kw)
    return SimpleNamespace(model=model, name='Fake', closed=False)


def test_transcribe_pcm_passes_supported_options(monkeypatch):
    calls = []
    monkeypatch.setattr(local_models, '_get_loaded', lambda mid=None: _entry(calls, supports=('context_prompt',), result_text='  привет  '))
    out = local_models.transcribe_pcm([0.0] * 16000, 'gigaam_v4', language='ru', task='translate', prompt='ctx')
    assert out == 'привет'
    pcm, kwargs = calls[0]
    assert pcm.dtype.name == 'float32' and pcm.flags['C_CONTIGUOUS']
    assert kwargs == {'language': 'ru', 'task': 'translate', 'prompt': 'ctx'}


def test_transcribe_pcm_drops_unsupported_prompt_and_language(monkeypatch):
    calls = []
    entry = _entry(calls, supports=(), result_text='ok')

    class GigaCap:
        languages = ('ru',)

    entry.model.capabilities = GigaCap()
    monkeypatch.setattr(local_models, '_get_loaded', lambda mid=None: entry)
    local_models.transcribe_pcm([0.0] * 16000, 'gigaam_v4', language='de', prompt='ignored')
    assert calls[0][1] == {}


def test_transcribe_pcm_wraps_errors(monkeypatch):
    calls = []
    monkeypatch.setattr(local_models, '_get_loaded', lambda mid=None: _entry(calls, error=RuntimeError('boom')))
    with pytest.raises(local_models.LocalModelError) as ei:
        local_models.transcribe_pcm([0.0] * 16000, 'gigaam_v4')
    assert 'Fake' in str(ei.value) and 'boom' in str(ei.value)


def test_get_loaded_falls_back_to_cpu_when_gpu_fails(clean_config, monkeypatch):
    calls = []

    class FakeModel:
        device = 'fake-device'

        def __init__(self, path, backend='auto'):
            calls.append(backend)
            if backend != 'cpu':
                raise RuntimeError('out of VRAM')

        def close(self):
            pass

    class FakeTC:
        @staticmethod
        def Model(path, backend='auto'):
            return FakeModel(path, backend)

    monkeypatch.setattr(local_models, '_load_runtime', lambda: FakeTC)
    monkeypatch.setattr(local_models, 'is_installed', lambda mid, dest=None: True)
    monkeypatch.setattr(local_models, 'model_path', lambda mid, dest=None: 'fake.gguf')
    local_models.unload_all()
    try:
        entry = local_models._get_loaded('gigaam_v4')
        assert entry.backend_used == 'cpu (fallback)'
        assert calls == ['auto', 'cpu']
    finally:
        local_models.unload_all()


def test_hardware_info_classifies_igpu_and_gpu(monkeypatch):
    import types as _types

    class FakeTC:
        @staticmethod
        def backends():
            return [
                _types.SimpleNamespace(kind='vulkan', device_type='igpu', description='Intel UHD', memory_total=32 * 1024 ** 3),
                _types.SimpleNamespace(kind='vulkan', device_type='gpu', description='RTX 3050', memory_total=4 * 1024 ** 3),
                _types.SimpleNamespace(kind='cpu', device_type='cpu', description='Fake CPU', memory_total=16 * 1024 ** 3),
            ]

    monkeypatch.setattr(local_models, '_load_runtime', lambda: FakeTC)
    monkeypatch.setattr(local_models, '_hw_cache', None)
    info = local_models.hardware_info()
    assert info['ok'] is True and info['cpu'] == 'Fake CPU'
    assert [g['type'] for g in info['gpus']] == ['igpu', 'gpu']
    assert info['gpus'][1]['memory_mb'] == 4096


def test_cancel_active_calls_session_cancel(monkeypatch):
    class S:
        def __init__(self):
            self.cancelled = False
        def cancel(self):
            self.cancelled = True
    s = S()
    local_models._active_sessions.add(s)
    try:
        local_models.cancel_active()
    finally:
        local_models._active_sessions.discard(s)
    assert s.cancelled
