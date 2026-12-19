"""Mode selector with scalable line icons, independent of installed emoji fonts."""
import io
import tkinter as tk
from PIL import Image, ImageDraw
from .modes import MODES
from . import theme as t
from .i18n import translate

CAPTIONS = {
    'voiceagent': '音声で会話', 'llm': 'テキストで会話', 'vlm': '画像について質問',
    'alm': '音声について質問', 'tooluse': 'エアコンを操作', 'speech2text': '音声認識',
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
    grid = tk.Frame(parent, bg=t.BG)
    grid.grid(row=2, column=0, columnspan=2, sticky='ew', pady=8)
    grid.columnconfigure((0, 1), weight=1, uniform='card')
    cards = {}
    for i, mode in enumerate(MODES):
        tile = tk.Frame(grid, highlightthickness=2)
        tile.grid(row=i//2, column=i%2, sticky='ew', padx=5, pady=5)
        card = tk.Radiobutton(tile, variable=value, value=mode, command=sync,
                              indicatoron=False, compound='top', relief='flat', offrelief='flat',
                              font=t.HEADING, cursor='hand2', pady=5, padx=0, text=MODES[mode],
                              selectcolor=t.SELECTED, highlightthickness=1,
                              highlightcolor=t.TEXT, bd=0)
        card.icons = [icon(mode, color) for color in (t.MUTED, t.ACCENT)]
        card.pack(fill='x')
        card.caption = tk.Label(tile, font=t.NOTE, cursor='hand2')
        card.caption.pack(fill='x', pady=(0, 7))
        for part in (tile, card.caption):
            part.bind('<Button-1>', lambda _, button=card: button.invoke())
        cards[mode] = card
    return cards


def render(cards, selected, language):
    for mode, card in cards.items():
        active = mode == selected
        bg = t.SELECTED if active else t.SURFACE
        card.master.configure(bg=bg, highlightbackground=t.ACCENT if active else bg)
        card.configure(image=card.icons[active], bg=bg, fg=t.TEXT, highlightbackground=bg,
                       activebackground=t.SELECTED_HOVER if active else t.HOVER, activeforeground=t.TEXT)
        card.caption.configure(text=translate(CAPTIONS[mode], language), bg=bg,
                               fg=t.ACCENT if active else t.MUTED)
