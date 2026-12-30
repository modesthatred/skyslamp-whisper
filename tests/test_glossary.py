"""Personal glossary: zero-latency spelling correction + prompt/vocabulary biasing."""
import numpy as np
import pytest


def test_glossary_parse_and_apply(clean_config):
    import transcription
    from utils import ConfigManager
    ConfigManager.set_config_value(
        'TypeScript, тайп скрипт=TypeScript, клауд=Claude, опенкод -> OpenCode, GigaAM, гигаам=GigaAM',
        'model_options', 'common', 'glossary')
    pairs = transcription.glossary_pairs()
    assert ('тайп скрипт', 'TypeScript') in pairs
    assert ('клауд', 'Claude') in pairs
    assert ('опенкод', 'OpenCode') in pairs
    assert ('GigaAM', 'GigaAM') in pairs
    terms = transcription.glossary_terms()
    assert terms.count('TypeScript') == 1
    assert terms == ['TypeScript', 'Claude', 'OpenCode', 'GigaAM']

    out = transcription.apply_glossary('нужен тайп   скрипт и КЛАУД, опенкод и typescript; гигаам')
    assert out == 'нужен TypeScript и Claude, OpenCode и TypeScript; GigaAM'
    # whole-word matching only: a word containing the term must stay untouched
    assert transcription.apply_glossary('клаудный сервис') == 'клаудный сервис'


def test_glossary_is_empty_by_default(clean_config):
    import transcription
    assert transcription.glossary_pairs() == []
    assert transcription.glossary_terms() == []
    assert transcription.apply_glossary('ничего не меняем') == 'ничего не меняем'


def test_build_prompt_and_postprocess_use_glossary(clean_config):
    import transcription
    from utils import ConfigManager
    ConfigManager.set_config_value('клауд=Claude, TypeScript', 'model_options', 'common', 'glossary')
    prompt = transcription._build_prompt('База')
    assert prompt.startswith('База\n') and 'Claude' in prompt and 'TypeScript' in prompt
    out = transcription.post_process_transcription('нужен клауд и typescript.')
    assert out == 'нужен Claude и TypeScript. '


def test_local_infer_passes_glossary_prompt_and_vocabulary(clean_config, monkeypatch):
    import transcription
    from utils import ConfigManager
    ConfigManager.set_config_value('parakeet_v3', 'model_options', 'local', 'model')
    ConfigManager.set_config_value('клауд=Claude, TypeScript', 'model_options', 'common', 'glossary')
    captured = {}

    def fake_transcribe_pcm(pcm, model_id=None, **kwargs):
        captured['model_id'] = model_id
        captured.update(kwargs)
        return 'ok'

    monkeypatch.setattr(transcription.local_models, 'transcribe_pcm', fake_transcribe_pcm)
    assert transcription._local_infer(np.zeros(16000, dtype=np.float32), 'ru') == 'ok'
    assert captured['model_id'] == 'parakeet_v3'
    assert captured['vocabulary'] == ['Claude', 'TypeScript']
    assert 'Claude' in captured['prompt'] and 'TypeScript' in captured['prompt']


def test_transcribe_pcm_biases_only_supporting_models(monkeypatch):
    import local_models
    calls = []
    entry = type('E', (), {})()
    entry.name = 'Fake'
    fake_model = type('M', (), {'capabilities': type('C', (), {'languages': ('ru', 'en')})()})()
    fake_model.supports = lambda feature: feature == 'vocabulary'
    calls_inner = []

    class S:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def run(self, pcm, **kw):
            calls_inner.append(kw)
            return type('R', (), {'text': 'ok'})()
    fake_model.session = lambda: S()
    entry.model = fake_model
    monkeypatch.setattr(local_models, '_get_loaded', lambda mid=None: entry)

    local_models.transcribe_pcm([0.0] * 16000, 'x', vocabulary=['Claude'], prompt='ignored')
    assert calls_inner[-1] == {'vocabulary': ['Claude']}
