"""Sound cue engine: all original Skyslamp sounds are present and every cue is optional."""
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SOUNDS = os.path.join(ROOT, 'assets', 'sounds')


@pytest.fixture
def cue_env(clean_config, monkeypatch):
    import utils
    utils._sound_cache.clear()
    monkeypatch.setattr(utils, '_sound_dir', lambda: SOUNDS)
    played = []

    class FakeSD:
        @staticmethod
        def play(data, sr):
            played.append((data.copy(), sr))

    monkeypatch.setitem(sys.modules, 'sounddevice', FakeSD)
    yield utils, played
    utils._sound_cache.clear()


def test_all_cue_files_present_and_loadable(cue_env):
    utils, _ = cue_env
    expected = {'start', 'stop', 'transcribe', 'finished', 'pause', 'cancel', 'empty'}
    assert set(utils.SOUND_FILES) == expected
    for ev, filename in utils.SOUND_FILES.items():
        path = os.path.join(SOUNDS, filename)
        assert os.path.isfile(path), filename
        data, sr = utils._load_sound(ev)
        assert data is not None and len(data) > 0 and sr >= 16000
    # Original melody masters are kept alongside the app cues for future use.
    masters = os.listdir(os.path.join(SOUNDS, 'masters'))
    assert any('start' in m.lower() for m in masters)
    assert any('soul' in m.lower() or 'finished' in m.lower() for m in masters)


def test_sound_cue_defaults(clean_config):
    from utils import ConfigManager
    assert ConfigManager.get_config_value('sounds', 'enabled') is True
    assert ConfigManager.get_config_value('sounds', 'start') is True
    assert ConfigManager.get_config_value('sounds', 'finished') is True
    assert ConfigManager.get_config_value('sounds', 'cancel') is True
    # Recognition-start cue is off by default: on short phrases the insertion cue
    # arrives before the 1 s transcribe melody finishes.
    assert ConfigManager.get_config_value('sounds', 'transcribe') is False
    assert ConfigManager.get_config_value('sounds', 'stop') is False
    assert ConfigManager.get_config_value('sounds', 'pause') is False
    assert ConfigManager.get_config_value('sounds', 'empty') is False


def test_master_switch_and_per_event_toggles(cue_env):
    utils, played = cue_env
    from utils import ConfigManager
    ConfigManager.set_config_value(False, 'sounds', 'enabled')
    utils.play_sound('start')
    assert played == []
    ConfigManager.set_config_value(True, 'sounds', 'enabled')
    ConfigManager.set_config_value(False, 'sounds', 'start')
    utils.play_sound('start')
    assert played == []
    ConfigManager.set_config_value(True, 'sounds', 'start')
    utils.play_sound('start')
    assert len(played) == 1
    assert played[0][1] >= 16000


def test_force_preview_ignores_switches_and_uses_volume(cue_env):
    utils, played = cue_env
    from utils import ConfigManager
    ConfigManager.set_config_value(False, 'sounds', 'enabled')
    ConfigManager.set_config_value(False, 'sounds', 'finished')
    utils.play_sound('finished', force=True, volume=50)
    assert len(played) == 1
    data50, _sr = played[0]
    utils.play_sound('finished', force=True, volume=100)
    data100, _sr = played[1]
    assert float(abs(data100).max()) == pytest.approx(float(abs(data50).max()) * 2, rel=1e-3)
    # volume 0 / unknown event never plays
    utils.play_sound('finished', force=True, volume=0)
    utils.play_sound('nope', force=True)
    assert len(played) == 2


def test_play_inserted_and_prebuild_aliases(cue_env):
    utils, played = cue_env
    utils.prebuild_sounds()
    # prebuild is a daemon thread; wait briefly for cache entries
    import time
    for _ in range(100):
        if len(utils._sound_cache) >= len(utils.SOUND_FILES):
            break
        time.sleep(0.01)
    assert len(utils._sound_cache) == len(utils.SOUND_FILES)
    utils.play_inserted()
    assert len(played) == 1
