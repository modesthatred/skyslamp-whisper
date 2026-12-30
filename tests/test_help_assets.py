"""The visual Help guide must ship both annotated status-bar images."""
import os
import struct

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def test_help_guide_images_exist_and_are_landscape():
    for lang in ('ru', 'en'):
        p = os.path.join(ROOT, 'assets', 'help', f'statusbar-{lang}.png')
        assert os.path.isfile(p), p
        with open(p, 'rb') as f:
            head = f.read(24)
        assert head[:8] == b'\x89PNG\r\n\x1a\n'
        w, h = struct.unpack('>II', head[16:24])
        assert (w, h) == (1800, 1090)
        assert os.path.getsize(p) > 100_000
