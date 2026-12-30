import os

import history


def test_history_roundtrip_and_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('SKYSLAMP_HISTORY_FILE', raising=False)
    assert history.recent() == []
    assert history.add_entry('  первый раз  ', mode='ru', source='dictation') is True
    assert history.add_entry('   ') is False
    assert history.add_entry('second', mode='en', source='resend') is True
    rows = history.recent()
    assert [r['text'] for r in rows] == ['second', 'первый раз']
    assert rows[1]['mode'] == 'ru' and rows[0]['source'] == 'resend'
    assert os.path.isfile(tmp_path / 'history.jsonl')
    assert history.recent(1)[0]['text'] == 'second'


def test_history_ignores_corrupt_lines_and_caps(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(history, 'MAX_ENTRIES', 5)
    with open(tmp_path / 'history.jsonl', 'w', encoding='utf-8') as f:
        f.write('not json\n{"text": ""}\n{"text": "ok", "ts": 1}\n')
    assert [r['text'] for r in history.recent()] == ['ok']
    for i in range(8):
        assert history.add_entry(f'entry {i}')
    rows = history.recent(100)
    assert len(rows) == 5
    assert [r['text'] for r in rows] == ['entry 7', 'entry 6', 'entry 5', 'entry 4', 'entry 3']
    assert history.clear() is True
    assert history.recent() == []
    assert history.clear() is True


def test_history_env_override(tmp_path, monkeypatch):
    target = tmp_path / 'nested' / 'custom.jsonl'
    monkeypatch.setenv('SKYSLAMP_HISTORY_FILE', str(target))
    assert history.add_entry('через env') is True
    assert target.is_file()
    assert history.recent()[0]['text'] == 'через env'
