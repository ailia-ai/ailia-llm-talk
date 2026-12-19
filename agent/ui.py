"""Tk session screen. Only the UI thread touches Tk."""
import copy
import io
import math
import queue
from pathlib import Path
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from math import cos, sin, pi

from PIL import Image, ImageDraw

from .i18n import system_language, translate
from .session import Session
from .modes import MODES, SAMPLES
from .panel import Panel
from . import cards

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
        self.root.title('ailia LLM Talk')
        self.root.geometry(f'620x{min(726, self.root.winfo_screenheight()-68)}')
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('Vertical.TScrollbar', background='#35353c', troughcolor='#141419',
                        bordercolor='#141419', lightcolor='#35353c', darkcolor='#35353c',
                        arrowcolor='#b8b8bf', arrowsize=12)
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
        self.session = self.panel = None
        self.root.title('ailia LLM Talk')
        root = self.root
        outer = tk.Canvas(root, bg='#101013', highlightthickness=0)
        scroll = ttk.Scrollbar(root, command=outer.yview)
        scroll.pack(side='right', fill='y')
        outer.configure(yscrollcommand=scroll.set)
        outer.pack(side='left', fill='both', expand=True)
        frame = tk.Frame(outer, bg='#101013', padx=16, pady=14)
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

            return widget

        label('ailia LLM Talk', 0, 24)
        self.hint = label(error or '話しかけると応答します。約1秒間の無音で自動送信します。', 1, 13,
              '#ffafa9' if error else '#b8b8bf', True)
        self.values = {}
        self.widgets = {}
        self.setup_error = error
        self.selection = tk.StringVar(value=self.cfg.mode)
        self.cards = cards.selector(frame, self.selection, self.sync)
        self.expanded = False

        def toggle():
            self.expanded = not self.expanded
            self.sync()
            frame.update_idletasks()
            outer.yview_moveto(1 if self.expanded else 0)

        self.details = tk.Button(frame, command=toggle, highlightthickness=0, bg='#24242c', fg='white',
                                 relief='flat', pady=8, font=('sans', -14))
        self.details.grid(row=5, column=0, columnspan=2, sticky='ew', padx=5, pady=8)
        fields = [
                  ('whisper','音声認識モデル',['tiny','base','small','medium','large-v3','large-v3-turbo']),
                  ('speech','音声認識のバックエンド',['neuron','qnn']),
                  ('language','音声認識の言語',['ja','auto']),
                  ('gemma','Gemma 4',['e2b','e4b']),
                  ('llm','テキスト生成のバックエンド',['neuron','qnn']),
                  ('voice','GPT-SoVITS V2 Pro',['neuron','qnn']),
                  ('camera','撮影に使うカメラ',['許可しない', *sorted(str(p) for p in Path('/dev').glob('video[0-9]*'))])]
        for i, (key, caption, choices) in enumerate(fields, 6):
            label(caption, i, 14, '#d4d4d8')
            v = self.values[key] = tk.StringVar(value=getattr(self.cfg, key) or choices[0])
            menu = ttk.Combobox(frame, values=choices, textvariable=v, state='readonly')
            if key in ('camera', 'language'):
                names = ['日本語', '自動判定'] if key == 'language' else choices
                self.localized_menus[key] = (menu, choices, names)
            menu.grid(row=i, column=1, sticky='ew', pady=4, padx=6)
            self.widgets[key] = menu
            menu.bind('<<ComboboxSelected>>', self.sync)
        for i, (key, caption) in enumerate([('mtp','MTP（生成の高速化）'),('switching','QNN Graph Switching'),
                                            ('speak','応答を読み上げる'),('test','テスト：GPT-SoVITS 合成音声')], 13):
            v = self.values[key] = tk.BooleanVar(value=(self.cfg.mode == 'voiceagent' and bool(self.cfg.query)) if key=='test' else getattr(self.cfg, key))
            box = tk.Checkbutton(frame, text=caption, variable=v, command=self.sync, bg='#101013',
                                 activebackground='#101013', activeforeground='white',
                                 highlightthickness=0, fg='white', selectcolor='#35353c', font=('sans', -14))
            box.grid(row=i, column=0, columnspan=2, sticky='w', pady=2)
            self.widgets[key] = box
            self.captions[box] = caption
        self.queries = tk.Text(frame, height=3, width=32, bg='#252528', fg='white',
                               insertbackground='white', font=('sans', -14), highlightthickness=0, relief='flat', padx=10, pady=9)
        self.queries.grid(row=17, column=0, columnspan=2, sticky='ew', pady=4)
        self.queries.insert('1.0', '\n'.join(self.cfg.query or []) if self.cfg.mode == 'voiceagent' and self.cfg.query else DEFAULT_QUERIES)
        self.current = self.cfg.gemma
        self.speak = self.cfg.speak
        label('使えるツール', 18, 15, wide=True)
        label('「エアコンを20度にして」  サンプル内の設定変更\n「写真を撮影してください」  許可したカメラで撮影', 19, 13, '#b8b8bf', True)
        self.file = self.cfg.input
        if self.cfg.mode in SAMPLES and self.file == str(Path(self.cfg.assets) / SAMPLES[self.cfg.mode]):
            self.file = None
        self.file_mode = self.cfg.mode
        source = 'sample'
        if self.file:
            source = 'file'
        elif self.cfg.mode == 'vlm' and self.cfg.camera:
            source = 'camera'
        elif self.cfg.mic or (self.cfg.mode == 'speech2text' and not self.cfg.input):
            source = 'mic'
        self.media = tk.StringVar(value=source)
        self.sources = {}
        label('入力', 3, 14, '#d4d4d8')
        source_row = tk.Frame(frame, bg='#101013')
        source_row.grid(row=3, column=1, sticky='ew')
        for key, title in [('sample', 'サンプル'), ('file', 'ファイル'), ('mic', 'マイク'), ('camera', 'カメラ')]:
            radio = tk.Radiobutton(source_row, text=title, variable=self.media, value=key,
                                   command=self.sync, bg='#101013', fg='white', selectcolor='#35353c',
                                   activebackground='#101013', activeforeground='white', font=('sans', -13))
            radio.pack(side='left')
            self.sources[key] = radio
            self.captions[radio] = title
        self.choose = tk.Button(frame, command=self.browse, bg='#28282d', fg='white', relief='flat', pady=7)
        self.choose.grid(row=4, column=0, columnspan=2, sticky='ew', padx=6)
        self.rows = {i: frame.grid_slaves(row=i) for i in range(3, 20) if i != 5}
        self.last_mode = self.cfg.mode
        self.summary = tk.Label(root, font=('sans', -13), bg='#19191e', fg='#b9c4d6',
                                wraplength=380, pady=9)
        self.start_button = tk.Button(root, text='開始', command=self.start, font=('sans', -16, 'bold'),
                  bg='white', fg='black', relief='flat', pady=10)
        self.start_button.pack(before=scroll, side='bottom', fill='x')
        self.summary.pack(before=scroll, side='bottom', fill='x')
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

        self.sync()

    def mode(self):
        return self.selection.get()

    def browse(self):
        pattern = '*.jpg *.jpeg *.png *.webp' if self.mode() == 'vlm' else '*.wav'
        name = filedialog.askopenfilename(parent=self.root, filetypes=[('Media', pattern), ('All', '*')])
        if name:
            self.file, self.file_mode = name, self.mode()
            self.sync()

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
        mode = self.mode()
        if mode != self.last_mode:
            self.media.set('mic' if mode == 'speech2text' else 'sample')
            self.setup_error = ''
            self.hint.configure(fg='#b8b8bf')
            self.last_mode = mode
        hints = {
            'voiceagent': '話しかけると応答します。約1秒間の無音で自動送信します。',
            'llm': 'テキストで Gemma 4 と会話します。',
            'tooluse': 'デモ用エアコンの設定温度を変更できます。',
            'vlm': '画像を選ぶか、カメラで撮影して質問します。',
            'alm': '音声について質問します。マイクは最大15秒間録音します。',
            'speech2text': 'マイクまたは WAV ファイルの音声を文字にします。'}
        self.hint.configure(text=translate(self.setup_error or hints[mode], self.language))
        cards.render(self.cards, mode, self.language)
        self.details.configure(text=('−  ' if self.expanded else '+  ') + translate('詳細設定', self.language))
        visible = {14}
        backends = []
        if mode in ('voiceagent', 'speech2text'):
            visible.update((6, 7, 8))
            backends.append('speech')
        if mode != 'speech2text':
            visible.update((9, 10, 13))
            backends.append('llm')
        if mode == 'voiceagent':
            visible.update((11, 12, 15, 16, 17, 18, 19))
            backends.append('voice')
        if not v['test'].get():
            visible.discard(17)
        if not self.expanded:
            visible.clear()
        if mode in SAMPLES:
            visible.add(3)
            for key in ('camera', 'mic'):
                if (key == 'camera') == (mode == 'vlm'):
                    self.sources[key].pack(side='left')
                else:
                    self.sources[key].pack_forget()
            if mode == 'speech2text' and self.media.get() == 'sample':
                visible.discard(8)  # The Kotlin sample is in English. Auto-detect it.
            if self.media.get() == 'camera':
                visible.add(12)
            if self.media.get() == 'file':
                visible.add(4)
                name = Path(self.file).name if self.file and self.file_mode == mode else ''
                self.choose.configure(text=name or translate('ファイルを選択', self.language))
        for i, widgets in self.rows.items():
            for widget in widgets:
                if i in visible:
                    widget.grid()
                else:
                    widget.grid_remove()
        names = {'llm': 'Gemma 4 ' + self.current.upper(), 'voice': 'GPT-SoVITS',
                 'speech': 'Whisper ' + v['whisper'].get()}
        enabled = [key for key in backends if key != 'voice' or v['speak'].get() or v['test'].get()]
        backend_names = list(dict.fromkeys(v[key].get() for key in enabled))
        self.summary.configure(text='  ·  '.join(names[key] for key in enabled) +
                               '\n' + ' + '.join(backend_names).upper())
        has_qnn = any(v[k].get() == 'qnn' for k in backends)
        if not has_qnn:
            self.widgets['switching'].grid_remove()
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
        cfg.mode = self.mode()
        cfg.mic = cfg.mode == 'alm' and self.media.get() == 'mic'
        cfg.input = None
        if cfg.mode in SAMPLES:
            if self.media.get() == 'file':
                if not self.file or self.file_mode != cfg.mode:
                    self.browse()
                if not self.file or self.file_mode != cfg.mode:
                    return
                cfg.input = self.file
            elif cfg.mode == 'speech2text' and self.media.get() == 'sample':
                cfg.input = str(Path(cfg.assets) / SAMPLES[cfg.mode])
                cfg.language = 'auto'
        if cfg.camera == '許可しない' or cfg.mode not in ('voiceagent', 'vlm') or cfg.input:
            cfg.camera = None
        if cfg.mode == 'vlm':
            if self.media.get() != 'camera':
                cfg.camera = None
            elif not cfg.camera:
                self.hint.configure(text=translate('カメラが許可されていません', self.language))
                return
        cfg.test = cfg.mode == 'voiceagent' and cfg.test
        previous = self.cfg
        cfg.query = [s.strip() for s in self.queries.get('1.0', 'end').splitlines() if s.strip()] if cfg.test else []
        if cfg.test and not cfg.query:
            return self.setup('テスト音声を1行以上入力してください')
        if cfg.mode != 'voiceagent' and cfg.mode == previous.mode:
            cfg.query = previous.query
        self.cfg = cfg
        self.clear()
        for n in (4, 5):
            self.root.unbind(f'<Button-{n}>')
        self.state = '準備中'
        self.ready = False
        self.root.title('ailia  ·  ' + MODES[cfg.mode])
        if cfg.mode == 'voiceagent':
            self.voice_screen()
        else:
            self.panel = Panel(self)
        self.session = Session(cfg, lambda k, v: self.events.put((k, v)))
        self.worker = threading.Thread(target=self.run_session, name=MODES[cfg.mode])
        self.worker.start()

    def voice_screen(self):
        self.orb = Orb()
        self.canvas = c = tk.Canvas(self.root, bg='black', highlightthickness=0)
        c.pack(fill='both', expand=True)
        if not self.cfg.query:
            reset = tk.Button(c, text=translate('新しい会話', self.language), bg='#212128', fg='white',
                              relief='flat', pady=8, padx=10, command=self.restart)
            reset.place(x=20, rely=1, y=-56, anchor='w')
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

    def restart(self):
        if self.state not in ('準備中', '終了中', '中止中'):
            self.session.new_chat.set()
            self.session.cancel.set()
            self.state = '中止中'
            self.dirty = True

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
        self.session.requests.put(None)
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
            while not self.events.empty():
                k, v = self.events.get()
                if k == 'finished':
                    if self.session.closed.is_set() or v:
                        self.cleanup(v)
                        if self.quitting:
                            return
                    break
                if self.session.closed.is_set() or (k != 'reset' and self.state == '中止中' and
                        (k != 'state' or v not in ('音声待機中','テスト完了','テスト音声を合成中'))):
                    continue
                if self.panel:
                    if k == 'state':
                        self.state = v
                    if k == 'photo':
                        image = Image.open(io.BytesIO(v))
                        image.thumbnail((320, min(200, self.root.winfo_height()//4)))
                        self.thumbnail = v = photo(image)
                    self.panel.event(k, v)
                    continue
                c = self.canvas
                if k == 'reset':
                    self.input = self.answer = ''
                    c.itemconfigure(self.temp, text='')
                    c.itemconfigure(self.thumb, image='')
                    self.thumbnail = None
                elif k == 'levels':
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
            if self.session and not self.panel and hasattr(self, 'size'):
                c = self.canvas
                if self.dirty:
                    self.controls(c.winfo_width(), c.winfo_height())
                    self.dirty = False
                self.bitmap = photo(self.orb.frame(self.size, self.state not in ('音声待機中','発話中','テスト完了')))
                c.itemconfigure(self.shape, image=self.bitmap)
        self.root.after(32, self.tick)
