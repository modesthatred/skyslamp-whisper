import os
import shutil
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)


@pytest.fixture
def clean_config(tmp_path, monkeypatch):
    """Run with an isolated cwd + ConfigManager singleton initialized from defaults."""
    cfg_dir = tmp_path / 'src'
    cfg_dir.mkdir()
    shutil.copyfile(os.path.join(SRC, 'config_schema.yaml'), cfg_dir / 'config_schema.yaml')
    shutil.copyfile(os.path.join(SRC, 'config.example.yaml'), cfg_dir / 'config.example.yaml')
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('SKYSLAMP_MODELS_DIR', raising=False)
    import utils
    utils.ConfigManager._instance = None
    utils.ConfigManager.initialize()
    yield tmp_path
    utils.ConfigManager._instance = None
