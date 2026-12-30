#!/usr/bin/env python3
"""Generate the visual Help guide images (assets/help/statusbar-{ru,en}.png).

Captures the real dark PRO StatusWindow at 3x DPI and composes an infographic:
- the screenshot in the middle;
- TWO big feature cards with details (RU/EN live translation + Whisper model,
  pipelined dictation);
- all other controls as compact colored headers only (no boxes), connected to
  their buttons with simple lines (no endpoint circles).

Run on Windows (needs Segoe UI + desktop session for Qt):
    python scripts/make_help_guide.py
"""
from __future__ import annotations

import math
import os
import random
import sys
import time

os.environ['QT_SCALE_FACTOR'] = '3'

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'src')
OUT = os.path.join(ROOT, 'assets', 'help')
if SRC not in sys.path:
    sys.path.insert(0, SRC)


def _app_version():
    """Read APP_VERSION the same way the app does (shown on the guide badge)."""
    import re
    with open(os.path.join(SRC, 'utils.py'), encoding='utf-8') as f:
        m = re.search(r"^APP_VERSION\s*=\s*'([^']+)'", f.read(), re.M)
    return m.group(1) if m else '0.0.0'


APP_VERSION = _app_version()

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
F_BADGE = _font('seguisb.ttf', 20)
F_CTITLE = _font('segoeuib.ttf', 29)
F_CPILL = _font('seguisb.ttf', 16)
F_CBODY = _font('segoeui.ttf', 21)
F_SHORT = _font('segoeuib.ttf', 26)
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
        # Show the normal active EN state (Whisper installed) in the English guide.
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
    geom['strip'] = tuple(sw.strip.geometry().getRect())
    raw_path = os.path.join(OUT, f'_raw_{lang}.png')
    sw.grab().save(raw_path)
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


# ---------- 2. drawing helpers ----------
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


def line_to(draw, start, end, color, width=4, head=True, head_len=17):
    """Simple line from a header/card to a control; NO circle at the endpoint."""
    sx, sy = start; ex, ey = end
    if head:
        ang = math.atan2(ey - sy, ex - sx)
        # stop the shaft a little before the tip so the arrow stays crisp
        bx = ex - (head_len - 2) * math.cos(ang)
        by = ey - (head_len - 2) * math.sin(ang)
        draw.line([(sx, sy), (bx, by)], fill=color, width=width)
        pts = [(ex, ey),
               (ex + head_len * math.cos(ang + 2.62), ey + head_len * math.sin(ang + 2.62)),
               (ex + head_len * math.cos(ang - 2.62), ey + head_len * math.sin(ang - 2.62))]
        draw.polygon(pts, fill=color)
    else:
        draw.line([(sx, sy), (ex, ey)], fill=color, width=width)


def feature_card(draw, box, title, badge, paragraphs, color, anchor, target):
    """Large detail card with accent border, title, pill badge and wrapped text."""
    x, y, w, h = box
    draw.rounded_rectangle((x, y, x + w, y + h), radius=26, fill=(16, 24, 43, 246),
                           outline=tuple(color) + (210,), width=3)
    draw.text((x + 30, y + 20), title, font=F_CTITLE, fill=tuple(color) + (255,))
    if badge:
        bw = draw.textlength(badge, font=F_CPILL) + 30
        bx = x + w - bw - 22
        by = y + 22
        # opaque tinted fill (avoid alpha fills on RGBA: they turn solid on RGB save)
        tint = (max(14, int(color[0] * 0.20) + 4), max(16, int(color[1] * 0.20) + 4),
                max(22, int(color[2] * 0.20) + 8), 255)
        draw.rounded_rectangle((bx, by, bx + bw, by + 32), radius=16,
                               fill=tint, outline=tuple(color) + (230,), width=2)
        draw.text((bx + 15, by + 6), badge, font=F_CPILL, fill=tuple(color) + (255,))
    ty = y + 68
    for para in paragraphs:
        for ln in wrap(draw, para, F_CBODY, w - 64):
            draw.text((x + 32, ty), ln, font=F_CBODY, fill=(205, 215, 234, 255))
            ty += 28
        ty += 3
    line_to(draw, anchor, target, tuple(color) + (225,), width=5, head=True, head_len=20)


def short_label(draw, pos, text, color, target, leave=None):
    """Compact header only (no blob), with a simple line to its control."""
    x, y = pos
    draw.text((x + 1, y + 2), text, font=F_SHORT, fill=(5, 8, 18, 200))   # soft shadow
    draw.text((x, y), text, font=F_SHORT, fill=tuple(color) + (255,))
    w = draw.textlength(text, font=F_SHORT)
    cx = x + w / 2
    if leave == 'left':
        start = (x - 10, y + 18)
    elif leave == 'right' or (x < 300 and y < 380):
        # left column: leave from the right edge, heading down to the buttons
        start = (x + w + 10, y + 18)
    elif target[1] < y:
        # target is above: leave from the top edge so the line never cuts the text
        start = (cx, y - 8)
    else:
        start = (cx, y + 44)
    line_to(draw, start, target, tuple(color) + (190,), width=4, head=True, head_len=16)


def make_guide(lang, raw, geom, out_path):
    W, H = 1800, 1140
    img = Image.new('RGBA', (W, H), (8, 12, 24, 255))
    grad = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(H):
        t = y / (H - 1)
        gd.line((0, y, W, y), fill=(int(9 + 16 * t), int(13 + 23 * t), int(28 + 38 * t), 255))
    img = Image.alpha_composite(img, grad)
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-300, -300, 720, 520), fill=(255, 170, 70, 26))
    gd.ellipse((1270, -360, 2140, 430), fill=(110, 120, 255, 44))
    gd.ellipse((520, 690, 1320, 1360), fill=(50, 200, 220, 22))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(95)))
    draw = ImageDraw.Draw(img, 'RGBA')
    random.seed(7)
    for _ in range(90):
        sx, sy = random.randint(18, W - 18), random.randint(18, H - 18)
        r = random.choice([1, 1, 1, 2])
        draw.ellipse((sx, sy, sx + r, sy + r), fill=(220, 228, 255, random.randint(45, 130)))

    if lang == 'ru':
        title = 'Статус-бар Skyslamp Whisper'
        sub = 'Наведите курсор на кнопку — подсказка появится через 0,18 с. Клик выполняет действие.'
        badge = f'Справка · Skyslamp Whisper {APP_VERSION}'
        footer = [('Правый клик по значку в трее:', F_FOOTB, (255, 196, 107, 255)),
                  (' Настройки · Справка · История диктовок · Выход', F_FOOT, (160, 176, 210, 255))]
        ru_paras = [
            'RU — писать на языке, на котором говоришь (выбранной моделью). EN — переводить речь на английский прямо на ходу.',
            'Для EN нужна отдельная локальная модель Whisper large-v3-turbo (~886 МБ): скачайте её в Настройки → Модель или нажмите на подсвеченную кнопку EN.',
            'Обе модели могут быть установлены вместе: RU — GigaAM, EN — Whisper.',
        ]
        pipe_paras = [
            'Новая диктовка стартует, даже пока предыдущая ещё распознаётся — говорите без паузы.',
            '● 1 (красная) — пишется, ○ 2 (синяя) — уже распознаётся в фоне. Куски вставляются по порядку номеров.',
            'В простом виде (PRO выкл) вместо полосок — маленький значок ○ N.',
        ]
        pay = [
            ('ПЕРЕВОД НА ХОДУ', (255, 196, 107), 'lang_btn'),
            ('КАК ЭТО РАБОТАЕТ', (255, 143, 177), 'strip'),
        ]
        shorts = [
            ('PRO / простой вид', (61, 220, 151), 'pro_btn', (50, 168)),
            ('Звуки вкл / выкл', (94, 231, 255), 'sound_btn', (50, 236)),
            ('Тема бара', (179, 156, 255), 'theme_btn', (50, 322)),
            ('Папка — выбрать файл', (111, 168, 255), 'open_btn', (690, 398)),
            ('resend last — заново', (111, 168, 255), 'resend_btn', (1160, 398)),
            ('× закрыть', (255, 122, 122), 'close_btn', (1580, 398)),
            ('Уровень микрофона', (61, 220, 151), 'meter', (1000, 840)),
            ('Пауза / Отмена', (255, 196, 107), 'pause_btn', (1280, 905)),
        ]
        free_note = 'Все кнопки также подсказывают себя при наведении.'
    else:
        title = 'Skyslamp Whisper status bar'
        sub = 'Hover a button — its hint appears in 0.18 s. Click to perform the action.'
        badge = f'Help · Skyslamp Whisper {APP_VERSION}'
        footer = [('Right-click the tray icon:', F_FOOTB, (255, 196, 107, 255)),
                  (' Settings · Справка · History · Exit', F_FOOT, (160, 176, 210, 255))]
        ru_paras = [
            'RU — transcribe what you speak (with the selected model). EN — translate your speech to English on the fly.',
            'EN needs a separate local model, Whisper large-v3-turbo (~886 MB): download it in Settings → Model or click the highlighted EN button.',
            'Both models can stay installed together: RU uses GigaAM, EN uses Whisper.',
        ]
        pipe_paras = [
            'A new dictation starts even while the previous one is still transcribing — speak without pausing.',
            '● 1 (red) — recording, ○ 2 (blue) — transcribing in the background. Chunks are inserted in take order.',
            'In simple view (PRO off) a tiny ○ N badge replaces the strip.',
        ]
        pay = [
            ('LIVE TRANSLATION', (255, 196, 107), 'lang_btn'),
            ('HOW IT WORKS', (255, 143, 177), 'strip'),
        ]
        shorts = [
            ('PRO / simple view', (61, 220, 151), 'pro_btn', (50, 168)),
            ('Sound on / off', (94, 231, 255), 'sound_btn', (50, 236)),
            ('Bar theme', (179, 156, 255), 'theme_btn', (50, 322)),
            ('Folder — choose file', (111, 168, 255), 'open_btn', (700, 398)),
            ('resend last — again', (111, 168, 255), 'resend_btn', (1170, 398)),
            ('× close', (255, 122, 122), 'close_btn', (1600, 398)),
            ('Microphone level', (61, 220, 151), 'meter', (1000, 840)),
            ('Pause / Cancel', (255, 196, 107), 'pause_btn', (1280, 905)),
        ]
        free_note = 'Every control also explains itself on hover.'

    # header
    draw.text((56, 36), title, font=F_TITLE, fill=(243, 246, 255, 255))
    draw.text((60, 102), sub, font=F_SUB, fill=(155, 170, 206, 255))
    bw = draw.textlength(badge, font=F_BADGE) + 38
    draw.rounded_rectangle((W - 56 - bw, 46, W - 56, 90), radius=22, fill=(18, 27, 50, 230),
                           outline=(60, 82, 140, 200), width=2)
    draw.text((W - 56 - bw + 19, 55), badge, font=F_BADGE, fill=(170, 190, 240, 255))

    # status bar screenshot: logical 400x76 -> 1200x228 at (300, 485)
    OX, OY, SW = 300, 485, 1200
    SC = SW / 400.0
    raw_w, raw_h = raw.size
    disp_h = int(round(raw_h * SW / raw_w))
    shot = raw.resize((SW, disp_h), Image.Resampling.LANCZOS)
    draw.rounded_rectangle((OX - 16, OY - 16, OX + SW + 16, OY + disp_h + 16), radius=26,
                           fill=(11, 17, 33, 220), outline=(44, 64, 112, 200), width=2)
    img.alpha_composite(shot, (OX, OY))
    draw = ImageDraw.Draw(img, 'RGBA')

    def cxy(name, top=False):
        x, y, w, h = geom[name]
        if top:
            return (OX + (x + w / 2) * SC, OY + (y + 7) * SC)
        return (OX + (x + w / 2) * SC, OY + (y + h / 2) * SC)

    def strip_pt():
        x, y, w, h = geom['strip']
        return (OX + (x + 55) * SC, OY + (y + h / 2) * SC)

    # ---- two detailed feature cards ----
    # 1) RU / EN live translation (top, generous width)
    box_lang = (390, 136, 1020, 236)
    feature_card(draw, box_lang, ('RU / EN — язык результата' if lang == 'ru' else 'RU / EN — output language'),
                 pay[0][0], ru_paras, pay[0][1],
                 anchor=(box_lang[0] + 230, box_lang[1] + box_lang[3]), target=cxy(pay[0][2]))
    # 2) Pipelined dictation (bottom left, generous width)
    box_pipe = (36, 795, 860, 266)
    feature_card(draw, box_pipe, ('Потоки диктовок' if lang == 'ru' else 'Pipelined dictation'),
                 pay[1][0], pipe_paras, pay[1][1],
                 anchor=(box_pipe[0] + 520, box_pipe[1]), target=strip_pt())

    # ---- all remaining controls: compact headers only (no boxes) ----
    for text, color, target, (x, y) in shorts:
        # for the large Pause button aim at its top edge, not at the caption inside;
        # the mic-level header sits right of the card, so leave it from the left side
        short_label(draw, (x, y), text, color, cxy(target, top=(target == 'pause_btn')),
                    leave='left' if target == 'meter' else None)

    # subtle footnote in the free bottom-right area
    nw = draw.textlength(free_note, font=F_FOOT)
    draw.text((W - 46 - nw, 1032), free_note, font=F_FOOT, fill=(120, 136, 174, 255))

    # footer
    fw = sum(draw.textlength(s, font=f) for s, f, _ in footer)
    fx = (W - fw) / 2
    for s, f, c in footer:
        draw.text((fx, H - 48), s, font=f, fill=c)
        fx += draw.textlength(s, font=f)

    img.convert('RGB').save(out_path, optimize=True)
    print('wrote', out_path, img.size)


def main():
    os.makedirs(OUT, exist_ok=True)
    for lang in ('ru', 'en'):
        raw, geom = capture_status(lang)
        print(lang, 'raw status bar:', raw.size)
        make_guide(lang, raw, geom, os.path.join(OUT, f'statusbar-{lang}.png'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
