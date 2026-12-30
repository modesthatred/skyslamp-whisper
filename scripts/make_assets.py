#!/usr/bin/env python3
"""Build runtime assets from assets/icon-source.png:

    assets/app-icon.png   256x256 RGBA (tray/window icon)
    assets/app.ico        multi-resolution Windows icon (16..256)
    assets/splash.png     460x250 startup splash

Requires Pillow (in requirements-dev.txt).  Run from the repo root or via build.ps1.
"""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ASSETS = os.path.join(ROOT, 'assets')
SOURCE = os.path.join(ASSETS, 'icon-source.png')


def _app_version():
    """Read APP_VERSION without importing the app (assets build must stay lightweight)."""
    import re
    with open(os.path.join(ROOT, 'src', 'utils.py'), encoding='utf-8') as f:
        m = re.search(r"^APP_VERSION\s*=\s*'([^']+)'", f.read(), re.M)
    return m.group(1) if m else '0.0.0'


def _font(names, size, bold=False):
    candidates = []
    if os.name == 'nt':
        windir = os.environ.get('WINDIR', r'C:\Windows')
        fdir = os.path.join(windir, 'Fonts')
        candidates += [os.path.join(fdir, n) for n in names]
    candidates += [
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/System/Library/Fonts/Supplemental/Arial Bold.ttf' if bold else
        '/System/Library/Fonts/Supplemental/Arial.ttf',
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _square_rgba(path: str, size: int) -> Image.Image:
    im = Image.open(path).convert('RGBA')
    w, h = im.size
    if w != h:
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        im = im.crop((left, top, left + side, top + side))
    return im.resize((size, size), Image.Resampling.LANCZOS)


def _rounded_mask(size: int, radius_ratio: float = 0.22) -> Image.Image:
    mask = Image.new('L', (size, size), 0)
    d = ImageDraw.Draw(mask)
    r = int(size * radius_ratio)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=r, fill=255)
    return mask


def build_icon(src_path: str):
    # app-icon.png: 256px with gently rounded corners for tray/window use.
    icon256 = _square_rgba(src_path, 256)
    mask = _rounded_mask(256, 0.22)
    r, g, b, a = icon256.split()
    from PIL import ImageChops
    icon256.putalpha(ImageChops.multiply(a, mask))
    icon256.save(os.path.join(ASSETS, 'app-icon.png'))

    # app.ico: multi-size, built from a crisp 1024 master so 16px stays readable.
    master = _square_rgba(src_path, 1024)
    mask1024 = _rounded_mask(1024, 0.22)
    r, g, b, a = master.split()
    master.putalpha(ImageChops.multiply(a, mask1024))
    ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (20, 20), (16, 16)]
    master.save(os.path.join(ASSETS, 'app.ico'), format='ICO', sizes=ico_sizes)


def build_splash(src_path: str):
    W, H = 460, 250
    img = Image.new('RGB', (W, H), '#0b1026')
    draw = ImageDraw.Draw(img)

    # vertical night-sky gradient
    for y in range(H):
        t = y / (H - 1)
        c0 = (11, 16, 38)
        c1 = (27, 38, 82)
        col = tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(3))
        draw.line((0, y, W, y), fill=col)

    # warm glow on the right side
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((250, -110, 560, 210), fill=(255, 176, 74, 42))
    gd.ellipse((300, -60, 520, 150), fill=(120, 160, 255, 28))
    glow = glow.filter(ImageFilter.GaussianBlur(45))
    img = Image.alpha_composite(img.convert('RGBA'), glow).convert('RGB')
    draw = ImageDraw.Draw(img)

    # icon (96px rounded card with subtle shadow)
    icon = _square_rgba(src_path, 96)
    m = _rounded_mask(96, 0.22)
    r, g, b, a = icon.split()
    from PIL import ImageChops
    icon.putalpha(ImageChops.multiply(a, m))
    shadow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((37, 77, 37 + 100, 77 + 100), radius=24, fill=(0, 0, 0, 130))
    img = Image.alpha_composite(img.convert('RGBA'), shadow.filter(ImageFilter.GaussianBlur(12))).convert('RGB')
    img.paste(icon, (40, 76), icon)
    draw = ImageDraw.Draw(img)

    # texts
    f_title = _font(['segoeuib.ttf', 'seguisb.ttf'], 27, bold=True)
    f_sub = _font(['segoeui.ttf'], 13)
    f_small = _font(['seguisb.ttf', 'segoeui.ttf'], 11, bold=True)
    draw.text((156, 86), 'Skyslamp Whisper', font=f_title, fill=(246, 248, 255))
    draw.text((157, 124), 'локальная диктовка · загрузка…', font=f_sub, fill=(168, 182, 218))

    # little waveform accent
    bars = [6, 14, 9, 22, 13, 28, 17, 10, 20, 8, 14, 6]
    x, base_y = 158, 188
    for i, h in enumerate(bars):
        c = (255, 196, 110) if i % 3 == 0 else (122, 170, 255)
        draw.rounded_rectangle((x + i * 9, base_y - h // 2, x + i * 9 + 4, base_y + h // 2), radius=2, fill=c)

    v = _app_version()
    tw = draw.textlength(v, font=f_small)
    draw.text((W - 20 - tw, 18), v, font=f_small, fill=(150, 164, 200))

    # thin inner border
    draw.rounded_rectangle((1, 1, W - 2, H - 2), radius=16, outline=(255, 255, 255, 28), width=1)
    img.save(os.path.join(ASSETS, 'splash.png'))


def main():
    src = SOURCE
    if len(sys.argv) > 1:
        src = sys.argv[1]
    if not os.path.isfile(src):
        print(f'Icon source not found: {src}')
        return 1
    os.makedirs(ASSETS, exist_ok=True)
    build_icon(src)
    build_splash(src)
    print('Wrote assets/app-icon.png, assets/app.ico, assets/splash.png')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
