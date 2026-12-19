"""Tk session screen. Only the UI thread touches Tk."""
import copy
import io
import math
import queue
from pathlib import Path
import threading
import time
import tkinter as tk
from tkinter import ttk
from math import cos, sin, pi

from PIL import Image, ImageDraw

from .i18n import system_language, translate
from .session import Session

DEFAULT_QUERIES = 'こんにちは。自己紹介をしてください。\n一足す一はいくつですか。'


def photo(image):
    out = io.BytesIO()
    image.save(out, 'PPM')
    return tk.PhotoImage(data=out.getvalue(), format='PPM')


class Orb:
    def __init__(self):
        self.phase = self.energy = self.target = 0.
        self.last = self.audio = self.start = time.monotonic()
        self.levels = [0.] * 12

    def feed(self, rms):
        self.audio = time.monotonic()
        volume = math.sqrt(sum(v * v for v in rms) / len(rms))
        self.target = min(1., 2.2 * math.sqrt(max(0., volume - .008)))
        self.levels = [.4 * old + .6 * min(1., v * 6) for old, v in zip(self.levels, rms)]

    def frame(self, size, busy):
        now = time.monotonic()
        dt = min(.1, now - self.last)
        self.last = now
        if now - self.audio > .12:
            self.target = 0
        self.energy += (self.target - self.energy) * (1 - math.exp(-dt / (.045 if self.target > self.energy else .2)))
        e = self.energy
        t = now - self.start
        self.phase += dt * ((.7 if busy else .35) + 5.5 * e)
        p = self.phase
        # Supersample just the orb; the transcript and buttons stay native.
        img = Image.new('L', (size * 2, size * 2))
        radius = size * .6 * (1 + .32*e + .004*sin(.7*t) + .016*e*sin(2.1*p))
        cx = size + radius * (.005 + .010*e) * sin(.9*p)
        cy = size + radius * (.007 + .012*e) * sin(1.1*p)
        sx = 1 + .006*sin(.6*t) + .065*e*sin(2.2*p)
        sy = 1 - .006*sin(.6*t) + .060*e*cos(1.9*p)
        pts = []
        for i in range(144):
            a = i * pi / 72
            j, k = divmod(i, 12)
            band = self.levels[j] + (self.levels[(j+1) % 12] - self.levels[j]) * k / 12
            r = radius * (1 + .007*sin(3*a+p) + .004*cos(5*a-.85*p)
                          + (.007 if busy else .003)*sin(2*a-1.2*p)
                          + e*(.075*sin(3*a+2.5*p) + .025*cos(5*a-3.1*p) + .020*band))
            pts.append((cx + r*sx*cos(a), cy + r*sy*sin(a)))
        ImageDraw.Draw(img).polygon(pts, fill=255)
        return img.resize((size, size), Image.Resampling.LANCZOS)


class Window:
    def __init__(self, cfg):
        self.cfg = cfg
        self.language = system_language()
        self.root = tk.Tk()
        self.root.title('ailia  ·  Voice Agent')
        self.root.geometry(f'600x{min(782, self.root.winfo_screenheight()-68)}')
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TCombobox', padding=6, arrowsize=15, arrowcolor='#d0d0d4',
                        bordercolor='#35353a', lightcolor='#28282d', darkcolor='#28282d')
        style.map('TCombobox', foreground=[('readonly', 'white')],
                  fieldbackground=[('readonly', '#25252b')], background=[('readonly', '#25252b')],
                  selectbackground=[('readonly', '#25252b')], selectforeground=[('readonly', 'white')])
        self.root.option_add('*TCombobox*Listbox.background', '#25252b')
        self.root.option_add('*TCombobox*Listbox.foreground', 'white')
        self.root.minsize(420, 530)
        self.root.configure(bg='black')
        self.root.protocol('WM_DELETE_WINDOW', self.quit)
        self.root.bind('<Escape>', lambda _: self.end() if self.session else self.quit())
        self.root.bind('<F11>', lambda _: self.root.attributes('-fullscreen', not self.root.attributes('-fullscreen')))
        self.root.bind('<Unmap>', self.hidden)
        self.session = None
        self.quitting = False
        self.mtp = {'e2b': True, 'e4b': False, cfg.gemma: cfg.mtp}
        self.events = queue.SimpleQueue()
        self.worker = None
        self.setup()
        if cfg.start:
            self.start()
        self.root.after(32, self.tick)

    def run(self):
        self.root.mainloop()

    def hidden(self, event):
        if event.widget is self.root and self.session:
            self.end()

    def clear(self):
        for child in self.root.winfo_children():
            child.destroy()

    def setup(self, error=''):
        self.clear()
        self.session = None
        root = self.root
        outer = tk.Canvas(root, bg='#101013', highlightthickness=0)
        outer.pack(fill='both', expand=True)
        frame = tk.Frame(outer, bg='#101013', padx=28, pady=20)
        area = outer.create_window(0, 0, anchor='nw', window=frame)
        outer.bind('<Configure>', lambda ev: outer.itemconfigure(area, width=ev.width))
        frame.bind('<Configure>', lambda _: outer.configure(scrollregion=outer.bbox('all')))
        for num, step in [(4, -1), (5, 1)]:
            root.bind(f'<Button-{num}>', lambda _, s=step: outer.yview_scroll(s, 'units'))
        frame.columnconfigure(1, weight=1)
        self.captions = {}
        self.localized_menus = {}
        self.languages = {}
        switch = tk.Frame(frame, bg='#28282d', padx=2, pady=2)
        switch.grid(row=0, column=1, sticky='e', padx=6)
        for code, name in [('en', 'English'), ('ja', '日本語')]:
            btn = tk.Button(switch, text=name, command=lambda lang=code: self.set_language(lang),
                            font=('sans', -13), relief='flat', bd=0, highlightthickness=0,
                            padx=12, pady=6, cursor='hand2')
            btn.pack(side='left')
            self.languages[code] = btn

        def label(text, i, size=12, color='white', wide=False):
            widget = tk.Label(frame, text=text, bg='#101013', fg=color, font=('sans', -size),
                              anchor='w', justify='left', wraplength=470 if wide else 215)
            self.captions[widget] = text
            widget.grid(row=i, column=0, columnspan=2 if wide else 1, sticky='ew', pady=4, padx=5)

        label('Voice Agent', 0, 27)
        label(error or '話しかけると応答します。約1秒間の無音で自動送信します。', 1, 13,
              '#ffafa9' if error else '#b8b8bf', True)
        self.values = {}
        self.widgets = {}
        fields = [('whisper','音声認識モデル',['medium','large-v3','large-v3-turbo']),
                  ('speech','音声認識のバックエンド',['neuron','qnn']),
                  ('language','音声認識の言語',['ja','auto']),
                  ('gemma','Gemma 4',['e2b','e4b']),
                  ('llm','テキスト生成のバックエンド',['neuron','qnn']),
                  ('voice','GPT-SoVITS V2 Pro',['neuron','qnn']),
                  ('camera','撮影に使うカメラ',['許可しない', *sorted(str(p) for p in Path('/dev').glob('video[0-9]*'))])]
        for i, (key, caption, choices) in enumerate(fields, 2):
            label(caption, i, 14, '#d4d4d8')
            v = self.values[key] = tk.StringVar(value=getattr(self.cfg, key) or choices[0])
            menu = ttk.Combobox(frame, values=choices, textvariable=v, state='readonly')
            if key in ('camera', 'language'):
                names = ['日本語', '自動判定'] if key == 'language' else choices
                self.localized_menus[key] = (menu, choices, names)
            menu.grid(row=i, column=1, sticky='ew', pady=4, padx=6)
            menu.bind('<<ComboboxSelected>>', self.sync)
        for i, (key, caption) in enumerate([('mtp','MTP（生成の高速化）'),('switching','QNN Graph Switching'),
                                            ('speak','応答を読み上げる'),('test','テスト：GPT-SoVITS 合成音声')], 9):
            v = self.values[key] = tk.BooleanVar(value=bool(self.cfg.query) if key=='test' else getattr(self.cfg, key))
            box = tk.Checkbutton(frame, text=caption, variable=v, command=self.sync, bg='#101013',
                                 activebackground='#101013', activeforeground='white',
                                 highlightthickness=0, fg='white', selectcolor='#35353c', font=('sans', -14))
            box.grid(row=i, column=0, columnspan=2, sticky='w', pady=2)
            self.widgets[key] = box
            self.captions[box] = caption
        self.queries = tk.Text(frame, height=3, width=32, bg='#252528', fg='white',
                               insertbackground='white', font=('sans', -14), highlightthickness=0, relief='flat', padx=10, pady=9)
        self.queries.grid(row=13, column=0, columnspan=2, sticky='ew', pady=4)
        self.queries.insert('1.0', '\n'.join(self.cfg.query or []) or DEFAULT_QUERIES)
        self.current = self.cfg.gemma
        self.speak = self.cfg.speak
        self.sync()
        label('使えるツール', 14, 15, wide=True)
        label('「エアコンを20度にして」  サンプル内の設定変更\n「写真を撮影してください」  許可したカメラで撮影', 15, 13, '#b8b8bf', True)
        self.start_button = tk.Button(root, text='開始', command=self.start, font=('sans', -16, 'bold'),
                  bg='white', fg='black', relief='flat', pady=10)
        self.start_button.pack(before=outer, side='bottom', fill='x')
        self.captions[self.start_button] = '開始'
        self.set_language(self.language)

    def set_language(self, code):
        self.language = code
        for lang, button in self.languages.items():
            button.configure(bg='white' if lang == code else '#28282d',
                             fg='black' if lang == code else '#d4d4d8')
        for widget, text in self.captions.items():
            widget.configure(text=translate(text, code))
        # Preserve selection by index; display labels are not SDK parameter values.
        for menu, choices, names in self.localized_menus.values():
            selected = menu.current()
            menu.configure(values=[translate(name, code) for name in names])
            if selected >= 0:
                menu.current(selected)

    def sync(self, *_):
        v = self.values
        self.mtp[self.current] = v['mtp'].get()
        self.current = v['gemma'].get()
        v['mtp'].set(self.mtp[self.current])
        box = self.widgets['speak']
        if str(box['state']) != 'disabled':
            self.speak = v['speak'].get()
        allowed = self.current != 'e4b' or v['llm'].get() == 'neuron'
        v['speak'].set(allowed and self.speak)
        box.configure(state='normal' if allowed else 'disabled')
        has_qnn = any(v[k].get() == 'qnn' for k in ('voice', 'llm', 'speech'))
        self.widgets['switching'].configure(state='normal' if has_qnn else 'disabled')
        self.queries.configure(state='normal' if v['test'].get() else 'disabled')

    def start(self):
        cfg = copy.copy(self.cfg)
        for key, v in self.values.items():
            value = v.get()
            if key in self.localized_menus:
                menu, choices, _ = self.localized_menus[key]
                if menu.current() >= 0:
                    value = choices[menu.current()]
            setattr(cfg, key, value)
        if cfg.camera == '許可しない':
            cfg.camera = None
        cfg.query = [s.strip() for s in self.queries.get('1.0', 'end').splitlines() if s.strip()] if cfg.test else []
        if cfg.test and not cfg.query:
            return self.setup('テスト音声を1行以上入力してください')
        self.cfg = cfg
        self.clear()
        for n in (4, 5):
            self.root.unbind(f'<Button-{n}>')
        self.state = '準備中'
        self.ready = False
        self.orb = Orb()
        self.canvas = c = tk.Canvas(self.root, bg='black', highlightthickness=0)
        c.pack(fill='both', expand=True)
        self.shape = c.create_image(0, 0)
        self.status = c.create_text(0, 0, fill='#d4d4d8', font=('sans', -17))
        self.temp = c.create_text(0, 0, fill='white', font=('sans', -15), anchor='nw')
        self.thumb = c.create_image(0, 0, anchor='ne')
        self.progress = c.create_text(0, 0, fill='#a1a1aa', font=('sans', -14))
        self.transcript = tk.Text(c, bg='black', fg='#f5f5f5', relief='flat', borderwidth=0,
                                  highlightthickness=0, wrap='char', font=('sans', -22), spacing3=5,
                                  cursor='arrow', state='disabled')
        self.transcript.tag_configure('user', foreground='#a1a1aa', font=('sans', -17), spacing3=21)
        self.input = self.answer = ''
        self.dirty = True
        c.bind('<Configure>', self.layout)
        c.bind('<Button-1>', self.click)
        self.session = Session(cfg, lambda k, v: self.events.put((k, v)))
        self.worker = threading.Thread(target=self.run_session, name='VoiceAgent')
        self.worker.start()

    def run_session(self):
        error = ''
        try:
            self.session.run()
        except Exception as exc:
            if not self.session.closed.is_set():
                error = str(exc)
        if error:
            self.session.closed.set()
        self.events.put(('finished', error))

    def layout(self, event):
        w, h = event.width, event.height
        c = self.canvas
        self.size = max(10, int(min(w - 48, h * .44)))
        c.coords(self.shape, w/2, h*.27+18)
        c.coords(self.status, w/2, 32)
        c.coords(self.temp, 22, 20)
        c.coords(self.thumb, w-22, 52)
        c.coords(self.progress, w/2, h*.49+10)
        self.transcript.place(x=max(24, (w-780)//2), y=int(h*.51)+16,
                              width=min(w-48, 780), height=max(20, int(h*.49)-128))
        self.dirty = True

    def controls(self, w, h):
        c = self.canvas
        c.delete('button')
        c.itemconfigure(self.status, text=translate(self.state, self.language))
        y = h-56
        for x, color in [(w-56, '#222222'), (w//2, 'white')]:
            if x == w//2 and self.state in ('準備中','テスト完了','終了中'):
                continue
            if x == w//2 and self.state == '音声待機中' and not self.ready:
                color = '#555555'
            c.create_oval(x-32,y-32,x+32,y+32,fill=color,outline='',tags='button')
            if x != w//2:
                for a in (-9,9):
                    c.create_line(x-9,y+a,x+9,y-a,fill='white',width=2,tags='button')
            elif self.state == '音声待機中':
                c.create_polygon(x-10,y-10,x+14,y,x-10,y+10,x-7,y+1,x+3,y,x-7,y-1,tags='button')
            else:
                c.create_rectangle(x-8,y-8,x+8,y+8, fill='black', tags='button')
        txt = self.transcript
        txt.configure(state='normal')
        txt.delete('1.0','end')
        if self.input:
            txt.insert('end', self.input+'\n', 'user')
        txt.insert('end', self.answer)
        txt.see('end')
        txt.configure(state='disabled')

    def click(self, e):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if abs(e.y-h+56) > 32:
            return
        if abs(e.x-w+56) <= 32:
            self.end()
        elif abs(e.x-w//2) <= 32:
            if self.state == '音声待機中':
                if self.ready:
                    self.session.send.set()
            elif self.state not in ('準備中','テスト完了','終了中'):
                self.session.interrupt()
                self.state = '中止中'
                self.dirty = True

    def end(self):
        if not self.session:
            return
        self.session.closed.set()
        self.state = '終了中'
        self.dirty = True
        if not self.worker.is_alive() and self.events.empty():
            self.cleanup()

    def cleanup(self, error=''):
        self.thumbnail = None
        self.input = self.answer = ''
        if self.quitting:
            self.root.destroy()
        else:
            self.setup(error)

    def quit(self):
        self.quitting = True
        if self.session:
            self.end()
        else:
            self.root.destroy()

    def tick(self):
        if self.session:
            c = self.canvas
            while not self.events.empty():
                k, v = self.events.get()
                if k == 'finished':
                    if self.session.closed.is_set() or v:
                        self.cleanup(v)
                        if self.quitting:
                            return
                    break
                if self.session.closed.is_set() or (self.state == '中止中' and
                        (k != 'state' or v not in ('音声待機中','テスト完了','テスト音声を合成中'))):
                    continue
                if k == 'levels':
                    self.orb.feed(v)
                    continue
                if k == 'state':
                    self.ready = False
                    self.state = v
                elif k == 'temperature':
                    c.itemconfigure(self.temp, text=f"{translate('エアコン', self.language)} {v:g}°C")
                elif k == 'progress':
                    c.itemconfigure(self.progress, text=v)
                elif k == 'photo':
                    image = Image.open(io.BytesIO(v))
                    image.thumbnail((88, 88))
                    self.thumbnail = photo(image)
                    c.itemconfigure(self.thumb, image=self.thumbnail)
                else:
                    setattr(self, k, v)
                self.dirty = True
            if self.session and hasattr(self, 'size'):
                if self.dirty:
                    self.controls(c.winfo_width(), c.winfo_height())
                    self.dirty = False
                self.bitmap = photo(self.orb.frame(self.size, self.state not in ('音声待機中','発話中','テスト完了')))
                c.itemconfigure(self.shape, image=self.bitmap)
        self.root.after(32, self.tick)
