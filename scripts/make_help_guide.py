#!/usr/bin/env python3
"""Generate the visual Help guide images (assets/help/statusbar-{ru,en}.png).

It renders the real dark PRO StatusWindow at 2x DPI, then composes an infographic
around it: a night-sky canvas, the screenshot in the middle, and callout bubbles
with arrows pointing at every control.  Run on Windows (needs Segoe UI + a desktop
session for Qt).  The generated PNGs are committed, so CI/builds need not re-run it.

    python scripts/make_help_guide.py
"""
from __future__ import annotations

import os
import sys
import time

os.environ['QT_SCALE_FACTOR'] = '3'

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'src')
OUT = os.path.join(ROOT, 'assets', 'help')
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from PySide6.QtWidgets import QApplication


def _font(name, size):
    path = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', name)
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


F_TITLE = _font('segoeuib.ttf', 50)
F_SUB = _font('segoeui.ttf', 23)
F_BADGE = _font('seguisb.ttf', 21)
F_CTITLE = _font('segoeuib.ttf', 26)
F_CTITLE_SMALL = _font('segoeuib.ttf', 22)
F_CBODY = _font('segoeui.ttf', 20)
F_FOOT = _font('segoeui.ttf', 21)
F_FOOTB = _font('seguisb.ttf', 21)

# ---------- 1. capture the real status bar ----------
def capture_status(lang):
    os.chdir(ROOT)
    from utils import ConfigManager
    ConfigManager._instance = None
    ConfigManager.initialize()
    ConfigManager.set_config_value('dark', 'misc', 'theme')
    ConfigManager.set_config_value(True, 'misc', 'pro_interface')
    ConfigManager.set_config_value(lang, 'misc', 'ui_language')
    ConfigManager.set_config_value(lang, 'misc', 'return_language')
    ConfigManager.set_config_value(False, 'model_options', 'use_api')
    ConfigManager.set_config_value('gigaam_v4', 'model_options', 'local', 'model')
    import local_models
    orig_installed = local_models.is_installed
    if lang == 'en':
        local_models.is_installed = lambda mid, dest=None: True if mid == 'whisper_turbo' else orig_installed(mid, dest)
    app = QApplication.instance() or QApplication(sys.argv)
    from ui.status_window import StatusWindow
    sw = StatusWindow()
    sw.dark = True
    sw.pro = True
    sw._lang = lang
    sw._apply_height()
    sw._layout_grip()
    sw._restyle()
    sw.state = 'recording'
    sw._render_state()
    sw.setThreads([(1, 'rec'), (2, 'txn')])
    sw.meter.setLevel(0.82)
    sw.move(100, 100)
    sw.show()
    for _ in range(4):
        app.processEvents(); time.sleep(0.05)
    names = ['pro_btn', 'sound_btn', 'lang_btn', 'theme_btn', 'open_btn', 'resend_btn',
             'close_btn', 'pause_btn', 'cancel_btn', 'meter']
    geom = {n: tuple(getattr(sw, n).geometry().getRect()) for n in names}
    strip = sw.strip.geometry().getRect()
    geom['strip'] = tuple(strip)
    pm = sw.grab()
    raw_path = os.path.join(OUT, f'_raw_{lang}.png')
    pm.save(raw_path)
    sw.close(); sw.deleteLater()
    for _ in range(3):
        app.processEvents(); time.sleep(0.03)
    if lang == 'en':
        local_models.is_installed = orig_installed
    raw = Image.open(raw_path).convert('RGBA')
    raw.load()
    try:
        os.remove(raw_path)
    except Exception:
        pass
    return raw, geom


# ---------- 2. infographic ----------
def wrap(draw, text, font, max_w):
    words = text.split()
    lines, cur = [], ''
    for w in words:
        test = (cur + ' ' + w).strip()
        if draw.textlength(test, font=font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur); cur = w
    if cur:
        lines.append(cur)
    return lines


def arrow(draw, start, end, color, width=5):
    sx, sy = start; ex, ey = end
    draw.line([(sx, sy), (ex, ey)], fill=color, width=width)
    import math
    ang = math.atan2(ey - sy, ex - sx)
    hl = 18
    pts = [(ex, ey)]
    for da in (2.65, -2.65):
        pts.append((ex + hl * math.cos(ang + da), ey + hl * math.sin(ang + da)))
    draw.polygon(pts, fill=color)
    r = 7
    draw.ellipse((ex - r, ey - r, ex + r, ey + r), fill=color)


def callout(draw, box, title, lines, color, anchor_pt, targets, anchor='bottom'):
    x, y, w, h = box
    # card background + colored border + left accent bar
    draw.rounded_rectangle((x, y, x + w, y + h), radius=22, fill=(17, 25, 44, 245),
                           outline=tuple(color) + (200,), width=3)
    draw.rounded_rectangle((x + 4, y + 18, x + 12, y + h - 18), radius=4, fill=tuple(color) + (255,))
    tx = x + 28
    tf = F_CTITLE if draw.textlength(title, font=F_CTITLE) <= w - 46 else F_CTITLE_SMALL
    draw.text((tx, y + 16), title, font=tf, fill=tuple(color) + (255,))
    ty = y + 55
    for ln in lines:
        draw.text((tx, ty), ln, font=F_CBODY, fill=(203, 213, 232, 255))
        ty += 27
    for tgt in targets:
        arrow(draw, anchor_pt, tgt, tuple(color) + (230,), width=5, )


def make_guide(lang, raw, geom, out_path):
    W, H = 1800, 1090
    img = Image.new('RGBA', (W, H), (8, 12, 24, 255))
    # night gradient
    grad = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(H):
        t = y / (H - 1)
        col = (int(9 + 16 * t), int(13 + 23 * t), int(28 + 38 * t), 255)
        gd.line((0, y, W, y), fill=col)
    img = Image.alpha_composite(img, grad)
    # soft colorful glows
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-260, -260, 700, 520), fill=(255, 170, 70, 26))
    gd.ellipse((1280, -320, 2100, 420), fill=(110, 120, 255, 42))
    gd.ellipse((560, 660, 1340, 1320), fill=(50, 200, 220, 22))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img, 'RGBA')
    # tiny stars
    import random
    random.seed(7)
    for _ in range(90):
        sx, sy = random.randint(20, W - 20), random.randint(20, H - 20)
        r = random.choice([1, 1, 1, 2])
        a = random.randint(45, 130)
        draw.ellipse((sx, sy, sx + r, sy + r), fill=(220, 228, 255, a))

    if lang == 'ru':
        title = 'Статус-бар Skyslamp Whisper'
        sub = 'Наведите курсор на кнопку — подсказка появится через 0,18 с. Клик выполняет действие.'
        badge = 'Справка · Skyslamp Whisper 1.0.0'
        footer = [('Правый клик по значку в трее:', F_FOOTB, (255, 196, 107, 255)),
                  (' Настройки · Справка · История диктовок · Выход', F_FOOT, (160, 176, 210, 255))]
    else:
        title = 'Skyslamp Whisper status bar'
        sub = 'Hover a button — its hint appears in 0.18 s. Click to perform the action.'
        badge = 'Help · Skyslamp Whisper 1.0.0'
        footer = [('Right-click the tray icon:', F_FOOTB, (255, 196, 107, 255)),
                  (' Settings · Справка · History · Exit', F_FOOT, (160, 176, 210, 255))]
    draw.text((56, 38), title, font=F_TITLE, fill=(243, 246, 255, 255))
    draw.text((60, 104), sub, font=F_SUB, fill=(155, 170, 206, 255))
    # badge (top-right)
    bw = draw.textlength(badge, font=F_BADGE) + 38
    draw.rounded_rectangle((W - 56 - bw, 48, W - 56, 92), radius=22, fill=(18, 27, 50, 230),
                           outline=(60, 82, 140, 200), width=2)
    draw.text((W - 56 - bw + 19, 57), badge, font=F_BADGE, fill=(170, 190, 240, 255))

    # status bar screenshot: logical 400 wide -> 1200 px, placed at (300, 430)
    OX, OY, SW = 300, 430, 1200
    SC = SW / 400.0
    raw_w, raw_h = raw.size
    disp_h = int(round(raw_h * SW / raw_w))
    shot = raw.resize((SW, disp_h), Image.Resampling.LANCZOS)
    # backdrop behind the screenshot
    draw.rounded_rectangle((OX - 16, OY - 16, OX + SW + 16, OY + disp_h + 16), radius=26,
                           fill=(11, 17, 33, 220), outline=(44, 64, 112, 200), width=2)
    img.alpha_composite(shot, (OX, OY))
    draw = ImageDraw.Draw(img, 'RGBA')

    def cxy(name):
        x, y, w, h = geom[name]
        return (OX + (x + w / 2) * SC, OY + (y + h / 2) * SC)

    def strip_pt():
        # centre of the first take pill in the bottom strip
        x, y, w, h = geom['strip']
        return (OX + (x + 55) * SC, OY + (y + h / 2) * SC)

    if lang == 'ru':
        top = [
            ('PRO / простой вид', 'Зелёная точка — полный бар со всеми кнопками. Серая — простой вид: тема, ×, Пауза/Отмена.', (61, 220, 151), 'pro_btn'),
            ('Звуки вкл / выкл', 'Общий выключатель сигналов. Отдельные звуки и громкость — в Настройках → Звук.', (94, 231, 255), 'sound_btn'),
            ('RU / EN — язык', 'RU — писать как говоришь. EN — перевод на английский (API или Whisper large-v3-turbo).', (255, 196, 107), 'lang_btn'),
            ('Тема бара', 'Переключить светлую или тёмную тему статус-бара.', (179, 156, 255), 'theme_btn'),
        ]
        bottom = [
            ('Потоки диктовок', '● 1 — идёт запись, ○ 2 — уже распознаётся. Вставка по порядку номеров.', (255, 143, 177), [strip_pt()]),
            ('Уровень микрофона', 'Полоски двигаются, когда вас слышно. Стоят — проверьте микрофон в Настройках → Звук.', (61, 220, 151), [cxy('meter')]),
            ('Пауза / Отмена', 'Пауза — приостановить и продолжить. Отмена — сбросить запись и распознавание.', (255, 196, 107), [cxy('pause_btn')]),
            ('Папка · resend last', 'Папка — выбрать аудиофайл. resend last — распознать последнюю сохранённую запись заново.', (111, 168, 255), [cxy('open_btn'), cxy('resend_btn')]),
            ('Крестик ×', 'Закрыть статус-бар и отменить запись.', (255, 122, 122), [cxy('close_btn')]),
        ]
    else:
        top = [
            ('PRO / simple view', 'Green dot — full bar with all buttons. Grey — simple view: theme, ×, Pause/Cancel.', (61, 220, 151), 'pro_btn'),
            ('Sound on / off', 'Master switch for sound cues. Individual cues and volume: Settings → Sounds.', (94, 231, 255), 'sound_btn'),
            ('RU / EN — language', 'RU transcribes what you say. EN translates to English (API or Whisper large-v3-turbo).', (255, 196, 107), 'lang_btn'),
            ('Bar theme', 'Switch the status bar between light and dark.', (179, 156, 255), 'theme_btn'),
        ]
        bottom = [
            ('Pipelined takes', '● 1 — recording, ○ 2 — transcribing. Results are inserted in take order.', (255, 143, 177), [strip_pt()]),
            ('Microphone level', 'Bars move when you are heard. If flat, check the mic in Settings → Sounds.', (61, 220, 151), [cxy('meter')]),
            ('Pause / Cancel', 'Pause — hold and resume the take. Cancel — drop the recording and recognition.', (255, 196, 107), [cxy('pause_btn')]),
            ('Folder · resend last', 'Folder — choose an audio file. resend last — transcribe the latest saved recording again.', (111, 168, 255), [cxy('open_btn'), cxy('resend_btn')]),
            ('Close ×', 'Close the status bar and cancel the take.', (255, 122, 122), [cxy('close_btn')]),
        ]

    # top callouts: y=150..335, 4 boxes of width 405, gap 20, start x=60
    bw, gap = 405, 20
    bx = [60 + i * (bw + gap) for i in range(4)]
    for i, (t, body, col, target) in enumerate(top):
        wrapped = wrap(draw, body, F_CBODY, bw - 56)
        callout(draw, (bx[i], 148, bw, 190), t, wrapped[:4], col, (bx[i] + bw / 2, 148 + 190), [cxy(target)], anchor='bottom')

    # bottom callouts: y=785..995, 5 boxes width 334, gap 15, start x=20
    bw2, gap2 = 334, 15
    bx2 = [20 + i * (bw2 + gap2) for i in range(5)]
    for i, (t, body, col, targets) in enumerate(bottom):
        wrapped = wrap(draw, body, F_CBODY, bw2 - 56)
        callout(draw, (bx2[i], 785, bw2, 210), t, wrapped[:5], col, (bx2[i] + bw2 / 2, 785), targets, anchor='top')

    # footer
    fw = sum(draw.textlength(s, font=f) for s, f, _ in footer)
    fx = (W - fw) / 2
    for s, f, c in footer:
        draw.text((fx, H - 54), s, font=f, fill=c)
        fx += draw.textlength(s, font=f)

    img.convert('RGB').save(out_path, optimize=True)
    print('wrote', out_path, img.size)


def main():
    os.makedirs(OUT, exist_ok=True)
    for lang in ('ru', 'en'):
        raw, geom = capture_status(lang)
        print(lang, 'raw status bar:', raw.size, 'geom keys:', sorted(geom))
        make_guide(lang, raw, geom, os.path.join(OUT, f'statusbar-{lang}.png'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
