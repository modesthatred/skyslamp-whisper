"""Config defaults, secret-scanning guards and local/API dispatch."""
import os
import sys

import numpy as np
import pytest


def test_defaults_are_local_first(clean_config):
    from utils import ConfigManager
    assert ConfigManager.get_config_value('model_options', 'use_api') is False
    assert ConfigManager.get_config_value('model_options', 'local', 'model') == 'gigaam_v4'
    assert ConfigManager.get_config_value('model_options', 'local', 'backend') == 'auto'
    assert ConfigManager.get_config_value('model_options', 'api', 'api_key') in (None, '')
    assert ConfigManager.get_config_value('model_options', 'api', 'proxy') in (None, '')


def test_api_key_file_is_owned_and_ignored_name(clean_config):
    from utils import (ConfigManager, api_key_file_path, read_api_key_file,
                       write_api_key_file)
    assert os.path.basename(api_key_file_path()) == 'API_KEY.txt'
    assert read_api_key_file() == ''
    nonce = 'X' * 30
    fake = 'gsk_' + nonce          # built at runtime so the repo scanner never sees a literal key
    assert write_api_key_file(fake) is True
    assert read_api_key_file() == fake
    assert write_api_key_file('') is True
    assert read_api_key_file() == ''
    # ConfigManager.initialize copies config.example.yaml into the runtime config.yaml.
    assert os.path.isfile('src/config.yaml')


def test_shipped_defaults_contain_no_private_values():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    cfg = open(os.path.join(root, 'src', 'config.example.yaml'), encoding='utf-8').read()
    assert 'use_api: false' in cfg
    assert 'model: gigaam_v4' in cfg
    assert "api_key: ''" in cfg
    assert '10808' not in cfg
    assert 'proxy: null' in cfg and 'base_url: https://api.groq.com/openai/v1' in cfg


def test_config_example_matches_schema_defaults_and_model_options():
    import yaml
    import local_models
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    schema = yaml.safe_load(open(os.path.join(root, 'src', 'config_schema.yaml'), encoding='utf-8'))
    example = yaml.safe_load(open(os.path.join(root, 'src', 'config.example.yaml'), encoding='utf-8'))

    def extract(item):
        if isinstance(item, dict):
            if 'value' in item:
                return item['value']
            return {k: extract(v) for k, v in item.items()}
        return item

    defaults = {cat: extract(node) for cat, node in schema.items()}
    assert defaults == example
    schema_ids = schema['model_options']['local']['model']['options']
    assert schema_ids == [m.id for m in local_models.CATALOG]


def test_secret_scanner_catches_generated_key_and_runtime_files(tmp_path, monkeypatch):
    scripts_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'scripts'))
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import check_secrets
    monkeypatch.setattr(check_secrets, 'ROOT', str(tmp_path))
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'ok.py').write_text('print("hello")\n', encoding='utf-8')
    findings, forbidden = check_secrets.scan(['src/ok.py'])
    assert findings == [] and forbidden == []

    # Build fake credentials at runtime: a literal in this file would be flagged by the scanner.
    fake_key = 'gsk_' + ('A' * 30)
    (tmp_path / 'leak.py').write_text(f'KEY = "{fake_key}"\n', encoding='utf-8')
    findings, forbidden = check_secrets.scan(['leak.py'])
    assert findings and 'Groq API key' in findings[0]
    assert forbidden == []

    (tmp_path / 'API_KEY.txt').write_text('x', encoding='utf-8')
    (tmp_path / 'src' / 'config.yaml').write_text('x', encoding='utf-8')
    findings, forbidden = check_secrets.scan(['API_KEY.txt', 'src/config.yaml'])
    assert 'API_KEY.txt' in forbidden and 'src/config.yaml' in forbidden


def test_local_dispatch_is_default(clean_config, monkeypatch):
    import transcription
    calls = []
    monkeypatch.setattr(transcription, 'transcribe_local',
                        lambda audio, mode='ru': calls.append(mode) or 'привет')
    monkeypatch.setattr(transcription, '_transcribe_best',
                        lambda *a, **k: pytest.fail('API path must not run in local mode'))
    out = transcription.transcribe(np.zeros(16000, dtype=np.int16), 'ru')
    assert calls == ['ru']
    assert out == 'привет '


def test_file_dispatch_local(clean_config, monkeypatch):
    import transcription
    monkeypatch.setattr(transcription, 'transcribe_local_file', lambda path, mode='ru': 'файл')
    assert transcription.transcribe_file('whatever.wav', 'ru') == 'файл '


def test_api_dispatch_when_enabled(clean_config, monkeypatch):
    import transcription
    from utils import ConfigManager
    ConfigManager.set_config_value(True, 'model_options', 'use_api')
    monkeypatch.setattr(transcription, '_transcribe_best', lambda source, fn: 'hello')
    monkeypatch.setattr(transcription, 'transcribe_local',
                        lambda *a, **k: pytest.fail('local path must not run in API mode'))
    assert transcription.transcribe(np.zeros(16000, dtype=np.int16), 'ru') == 'hello '


def test_classify_local_failures(clean_config):
    import transcription
    import local_models
    assert transcription.classify_failure(
        local_models.LocalModelNotInstalled('x')) == ('local', 'Модель не скачана — Настройки → Модель')
    msg = 'Модель GigaAM v4 не переводит на английский.'
    assert transcription.classify_failure(local_models.LocalModelError(msg))[0] == 'local'
    assert 'Whisper' in transcription.classify_failure(local_models.LocalModelError(msg))[1]
