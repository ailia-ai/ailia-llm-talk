"""Mode selector with scalable line icons, independent of installed emoji fonts."""
import io
import tkinter as tk
from PIL import Image, ImageDraw
from .modes import MODES
from .i18n import translate

CAPTIONS = {
    'voiceagent': '音声で会話', 'llm': 'テキストで会話', 'vlm': '画像について質問',
    'alm': '音声について質問', 'tooluse': 'エアコンを操作', 'speech2text': '音声を文字に',
}


def icon(mode, color):
    im = Image.new('RGBA', (96, 96))
    pen = ImageDraw.Draw(im)
    stroke = dict(fill=color, width=6)
    edge = dict(outline=color, width=6)
    if mode == 'voiceagent':
        pen.rounded_rectangle((33, 6, 63, 60), 15, **edge)
        pen.arc((19, 14, 77, 74), 0, 180, **stroke)
        pen.line((48, 74, 48, 90), **stroke)
    elif mode == 'llm':
        pen.rounded_rectangle((7, 13, 89, 71), 16, **edge)
        pen.line((24, 70, 24, 85, 44, 69), **stroke)
        for x in (28, 48, 68):
            pen.ellipse((x-4, 38, x+4, 46), fill=color)
    elif mode == 'vlm':
        pen.rounded_rectangle((6, 12, 90, 84), 12, **edge)
        pen.ellipse((23, 26, 35, 38), fill=color)
        pen.line((8, 69, 30, 51, 43, 63, 66, 40, 88, 64), **stroke)
    elif mode == 'alm':
        for i, h in enumerate((9, 24, 14, 40, 23, 31, 11)):
            x = 9 + 13*i
            pen.line((x, 48-h, x, 48+h), **stroke)
    elif mode == 'tooluse':
        for y, x in ((22, 33), (48, 67), (74, 44)):
            pen.line((7, y, 89, y), **stroke)
            pen.ellipse((x-10, y-10, x+10, y+10), fill=color)
    else:
        pen.rounded_rectangle((15, 5, 81, 91), 10, **edge)
        for y in (28, 48, 68):
            pen.line((30, y, 52 if y == 68 else 66, y), **stroke)
    buf = io.BytesIO()
    im.resize((30, 30), Image.Resampling.LANCZOS).save(buf, 'PNG')
    return tk.PhotoImage(data=buf.getvalue(), format='png')


def selector(parent, value, sync):
    grid = tk.Frame(parent, bg='#101013')
    grid.grid(row=2, column=0, columnspan=2, sticky='ew', pady=8)
    grid.columnconfigure((0, 1), weight=1, uniform='card')
    cards = {}
    for i, mode in enumerate(MODES):
        card = tk.Radiobutton(grid, variable=value, value=mode, command=sync,
                              indicatoron=False, compound='top', relief='flat', offrelief='flat',
                              font=('sans', -15, 'bold'), cursor='hand2', pady=10, padx=0,
                              bg='#212128', fg='#ececf3', selectcolor='#18374b',
                              activebackground='#254255', activeforeground='white',
                              highlightthickness=2, highlightcolor='white', bd=0)
        card.icons = [icon(mode, color) for color in ('#b6b9cc', '#96dfff')]
        card.grid(row=i//2, column=i%2, sticky='ew', padx=5, pady=5)
        cards[mode] = card
    return cards


def render(cards, selected, language):
    for mode, card in cards.items():
        active = mode == selected
        card.configure(image=card.icons[active], highlightbackground='#86d6ff' if active else '#212128',
                       text=MODES[mode] + '\n' + translate(CAPTIONS[mode], language))
