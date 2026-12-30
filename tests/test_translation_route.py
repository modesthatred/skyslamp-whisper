"""EN translation routes to Whisper large-v3-turbo locally, independent of the RU model."""
import numpy as np
import pytest


def test_active_model_id_routes_en_to_whisper(clean_config):
    import local_models
    from utils import ConfigManager
    ConfigManager.set_config_value('gigaam_v4', 'model_options', 'local', 'model')
    assert local_models.translation_model_id() == 'whisper_turbo'
    assert local_models.active_model_id('ru') == 'gigaam_v4'
    assert local_models.active_model_id('en') == 'whisper_turbo'
    ConfigManager.set_config_value('en', 'misc', 'return_language')
    assert local_models.active_model_id() == 'whisper_turbo'


def test_local_infer_en_uses_whisper_while_ru_uses_selected(clean_config, monkeypatch):
    import transcription
    from utils import ConfigManager
    ConfigManager.set_config_value('gigaam_v4', 'model_options', 'local', 'model')
    ConfigManager.set_config_value('клауд=Claude', 'model_options', 'common', 'glossary')
    captured = {}

    def fake(pcm, model_id=None, **kwargs):
        captured.clear()
        captured['model_id'] = model_id
        captured.update(kwargs)
        return 'ok'

    monkeypatch.setattr(transcription.local_models, 'transcribe_pcm', fake)
    pcm = np.zeros(16000, dtype=np.float32)
    assert transcription._local_infer(pcm, 'en') == 'ok'
    assert captured['model_id'] == 'whisper_turbo'
    assert captured['task'] == 'translate'
    assert 'Voice dictation' in captured['prompt']
    assert 'Claude' in captured['prompt']
    assert transcription._local_infer(pcm, 'ru') == 'ok'
    assert captured['model_id'] == 'gigaam_v4'
    assert captured['task'] == 'transcribe'


def test_new_config_defaults(clean_config):
    from utils import ConfigManager
    assert ConfigManager.get_config_value('misc', 'help_shown') is False
    assert ConfigManager.get_config_value('misc', 'clipboard_history_offered') is False


def test_clipboard_history_non_windows_is_unknown(monkeypatch):
    import utils
    monkeypatch.setattr(utils.sys, 'platform', 'linux')
    assert utils.clipboard_history_enabled() is None
    assert utils.open_clipboard_settings() is False
