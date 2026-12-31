"""Tk session screen. Only the UI thread touches Tk."""
import copy
import io
import math
import queue
from pathlib import Path
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from math import cos, sin, pi

from PIL import Image, ImageDraw

from .i18n import translate
from .session import Session
from .devices import devices
from .modes import MODES, SAMPLES
from .panel import Panel
from . import cards, theme as t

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
        self.language = 'ja'
        self.recognition = cfg.language if cfg.language_explicit else None
        self.root = tk.Tk(className='AiliaLLMTalk')
        icon = Path(__file__).resolve().parents[1] / 'images' / 'ailia.jpg'
        if icon.is_file():
            with Image.open(icon) as image:
                self.root.iconphoto(True, photo(image.convert('RGB')))
        self.root.title('ailia LLM Talk')
        self.root.geometry(f'620x{min(726, self.root.winfo_screenheight()-68)}')
        style = ttk.Style(self.root)
        style.theme_use('clam')
        t.configure_buttons(style)
        style.configure('Vertical.TScrollbar', background=t.HOVER, troughcolor=t.BG,
                        bordercolor=t.BG, lightcolor=t.HOVER, darkcolor=t.HOVER,
                        arrowcolor=t.MUTED, arrowsize=12)
        style.configure('TCombobox', padding=6, arrowsize=15, arrowcolor=t.MUTED,
                        bordercolor=t.HOVER, lightcolor=t.FIELD, darkcolor=t.FIELD)
        style.map('TCombobox', foreground=[('readonly', t.TEXT)],
                  fieldbackground=[('readonly', t.FIELD)], background=[('readonly', t.FIELD)],
                  selectbackground=[('readonly', t.FIELD)], selectforeground=[('readonly', t.TEXT)])
        self.root.option_add('*TCombobox*Listbox.selectBackground', t.SELECTED)
        self.root.option_add('*TCombobox*Listbox.selectForeground', t.ACCENT)
        self.root.option_add('*TCombobox*Listbox.font', t.CONTROL)
        self.root.option_add('*TCombobox*Listbox.background', t.FIELD)
        self.root.option_add('*TCombobox*Listbox.foreground', t.TEXT)
        self.root.minsize(420, 530)
        self.root.configure(bg='black')
        self.root.protocol('WM_DELETE_WINDOW', self.quit)
        self.root.bind('<Escape>', lambda _: self.end() if self.session else self.quit())
        self.root.bind('<F11>', lambda _: self.root.attributes('-fullscreen', not self.root.attributes('-fullscreen')))
        self.root.bind('<Unmap>', self.hidden)
        self.session = None
        self.quitting = False
        self.mtp = {'e2b': True, 'e4b': True, cfg.gemma: cfg.mtp}
        self.events = queue.SimpleQueue()
        self.worker = None
        self.setup()
        if cfg.start:
            self.start()
        self.tick_id = self.root.after(32, self.tick)
        self.root.bind('<Destroy>', self.stop_tick, add='+')

    def stop_tick(self, event):
        if event.widget is self.root:
            self.root.after_cancel(self.tick_id)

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
        outer = tk.Canvas(root, bg=t.BG, highlightthickness=0)
        scroll = ttk.Scrollbar(root, command=outer.yview)
        scroll.pack(side='right', fill='y')
        outer.configure(yscrollcommand=scroll.set)
        outer.pack(side='left', fill='both', expand=True)
        frame = tk.Frame(outer, bg=t.BG, padx=16, pady=14)
        area = outer.create_window(0, 0, anchor='nw', window=frame)
        def resize(event):
            outer.itemconfigure(area, width=event.width)
            # Keep the compact layout on small screens and allow more touch space on large screens.
            padding = min(23, max(5, (event.height - 600) // 10))
            for card in self.cards.values():
                card.configure(padding=(0, padding))
                card.caption.pack_configure(pady=(0, padding + 2))

        outer.bind('<Configure>', resize)
        frame.bind('<Configure>', lambda _: outer.configure(scrollregion=outer.bbox('all')))
        def scroll_settings(event):
            up = event.num == 4 or event.delta > 0
            outer.yview_scroll(-1 if up else 1, 'units')
            return 'break'

        wheel = ('<Button-4>', '<Button-5>') if root.tk.call('tk', 'windowingsystem') == 'x11' else ()
        for sequence in wheel:
            root.bind(sequence, scroll_settings)
        frame.columnconfigure(1, weight=1)
        self.captions = {}
        self.localized_menus = {}
        self.languages = {}
        switch = tk.Frame(frame, bg=t.FIELD, padx=2, pady=2)
        switch.grid(row=0, column=1, sticky='e', padx=6)
        for code, name in [('en', 'English'), ('ja', '日本語')]:
            btn = t.button(switch, text=name, command=lambda lang=code: self.set_language(lang))
            btn.pack(side='left')
            self.languages[code] = btn

        def label(text, i, font=t.CONTROL, color=t.TEXT, wide=False):
            widget = tk.Label(frame, text=text, bg=t.BG, fg=color, font=font,
                              anchor='w', justify='left', wraplength=470 if wide else 215)
            self.captions[widget] = text
            widget.grid(row=i, column=0, columnspan=2 if wide else 1, sticky='ew', pady=4, padx=5)

            return widget

        label('ailia LLM Talk', 0, t.TITLE)
        self.hint = label('', 1, t.CONTROL, t.ERROR, True)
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

        controls = tk.Frame(frame, bg=t.BG)
        controls.grid(row=5, column=0, columnspan=2, sticky='ew')
        self.audio_row = tk.Frame(controls, bg=t.BG)
        self.audio_row.pack(fill='x', pady=(6, 0))
        self.audio_row.columnconfigure((0, 1), weight=1, uniform='audio')
        self.routes = {}
        for col, (key, caption) in enumerate([('source', 'マイク'), ('sink', 'スピーカー')]):
            group = tk.Frame(self.audio_row, bg=t.BG)
            group.grid(row=0, column=col, sticky='ew', padx=5)
            title = tk.Label(group, bg=t.BG, fg=t.MUTED, font=t.CONTROL)
            title.pack(anchor='w', pady=(0, 3))
            self.captions[title] = caption
            menu = self.widgets[key] = ttk.Combobox(group, width=1, font=t.CONTROL, state='readonly',
                                                     postcommand=lambda k=key: self.refresh_audio(k))
            menu.pack(fill='x')
        self.details = t.button(controls, command=toggle)
        self.details.pack(fill='x', padx=5, pady=8)
        cameras = sorted(str(p) for p in Path('/dev').glob('video[0-9]*')) if sys.platform == 'linux' else ['0']
        if self.cfg.camera and self.cfg.camera not in cameras:
            cameras.append(self.cfg.camera)
        def backends(product):
            target = self.cfg.socs.get(product)
            return ['cpu', target[0]] if target else ['cpu']

        fields = [
                  ('whisper','音声認識モデル',['tiny','base','small','medium','large-v3','large-v3-turbo']),
                  ('speech','音声認識のバックエンド',backends('speech')),
                  ('language','音声認識の言語',['ja','auto','en']),
                  ('gemma','Gemma 4',['e2b','e4b']),
                  ('llm','テキスト生成のバックエンド',backends('llm')),
                  ('voice','GPT-SoVITS V2 Pro',backends('voice')),
                  ('camera','撮影に使うカメラ',['許可しない', *cameras])]
        for i, (key, caption, choices) in enumerate(fields, 6):
            label(caption, i)
            value = getattr(self.cfg, key) or choices[0]
            backend = key in ('speech', 'llm', 'voice')
            if backend and value not in choices:
                value = choices[-1]
            v = self.values[key] = tk.StringVar(value=value)
            menu = ttk.Combobox(frame, values=choices, font=t.CONTROL, textvariable=v, state='readonly')
            if backend:
                self.localized_menus[key] = (menu, choices, ['CPU', 'NPU'][:len(choices)])
                if len(choices) == 1:
                    menu.configure(state='disabled')
            elif key in ('camera', 'language'):
                names = ['日本語', '自動判定', '英語'] if key == 'language' else choices
                self.localized_menus[key] = (menu, choices, names)
            menu.grid(row=i, column=1, sticky='ew', pady=4, padx=6)
            self.widgets[key] = menu
            menu.bind('<<ComboboxSelected>>', self.sync)
        for i, (key, caption) in enumerate([('mtp','MTP（生成の高速化）'),('switching','QNN Graph Switching'),
                                            ('speak','応答を読み上げる'),('test','テスト：GPT-SoVITS 合成音声')], 13):
            v = self.values[key] = tk.BooleanVar(value=(self.cfg.mode == 'voiceagent' and bool(self.cfg.query)) if key=='test' else getattr(self.cfg, key))
            box = tk.Checkbutton(frame, text=caption, variable=v, command=self.sync, bg=t.BG,
                                 activebackground=t.BG, activeforeground=t.ACCENT, disabledforeground=t.DISABLED,
                                 highlightthickness=0, fg=t.TEXT, selectcolor=t.HOVER, font=t.CONTROL)
            box.grid(row=i, column=0, columnspan=2, sticky='w', pady=2)
            self.widgets[key] = box
            self.captions[box] = caption
        self.queries = tk.Text(frame, height=3, width=32, bg=t.FIELD, fg=t.TEXT,
                               insertbackground=t.TEXT, font=t.CONTROL, highlightthickness=0, relief='flat', padx=10, pady=9)
        self.queries.grid(row=17, column=0, columnspan=2, sticky='ew', pady=4)
        self.queries.insert('1.0', '\n'.join(self.cfg.query or []) if self.cfg.mode == 'voiceagent' and self.cfg.query else DEFAULT_QUERIES)
        self.current = self.cfg.gemma
        self.speak = self.cfg.speak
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
        self.voice_mode = tk.StringVar(value=self.cfg.voice_mode)
        self.source_label = label('入力', 3)
        source_row = tk.Frame(frame, bg=t.BG)
        source_row.grid(row=3, column=1, sticky='ew')
        for key, title in [('talk', 'Talk'), ('agent', 'Agent'), ('sample', 'サンプル'),
                           ('file', 'ファイル'), ('mic', 'マイク'), ('camera', 'カメラ')]:
            variable = self.voice_mode if key in ('talk', 'agent') else self.media
            radio = tk.Radiobutton(source_row, text=title, variable=variable, value=key,
                                   command=self.sync, bg=t.BG, fg=t.TEXT, selectcolor=t.HOVER,
                                   activebackground=t.BG, activeforeground=t.ACCENT, font=t.CONTROL)
            self.sources[key] = radio
            self.captions[radio] = title
        self.choose = t.button(frame, command=self.browse)
        self.choose.grid(row=4, column=0, columnspan=2, sticky='ew', padx=6)
        self.rows = {i: frame.grid_slaves(row=i) for i in range(3, 18) if i != 5}
        self.last_mode = self.cfg.mode
        self.start_button = t.button(frame, text='開始', command=self.start, role=t.PRIMARY,
                                     width=20, padding=(12, 12))
        self.start_button.grid(row=18, column=0, columnspan=2, pady=(10, 4))
        self.captions[self.start_button] = '開始'
        self.widgets['language'].bind('<<ComboboxSelected>>', self.select_recognition, add='+')
        # A closed combobox would otherwise change its selection before the page scrolls.
        for widget in self.widgets.values():
            if isinstance(widget, ttk.Combobox):
                for sequence in (*wheel, '<MouseWheel>'):
                    widget.bind(sequence, scroll_settings)
        self.set_language(self.language)

    def select_recognition(self, _):
        menu, choices, _ = self.localized_menus['language']
        self.recognition = choices[menu.current()]

    def refresh_audio(self, key):
        menu = self.widgets[key]
        current = self.routes[key][menu.current()] if key in self.routes else getattr(self.cfg, key)
        options = {None: translate('システム既定', self.language), **devices(key)}
        if current and current not in options and key not in self.routes:
            options[current] = current  # Preserve explicit command-line devices.
        self.routes[key] = list(options)
        names = list(options.values())
        menu.configure(values=[name if names.count(name) == 1 else f'{name} ({i})'
                               for i, name in enumerate(names)])
        menu.current(self.routes[key].index(current) if current in options else 0)

    def set_language(self, code):
        self.language = code
        for lang, button in self.languages.items():
            button.configure(style=t.CHOICE if lang == code else t.SECONDARY)
        for widget, text in self.captions.items():
            widget.configure(text=translate(text, code))
        for key in ('source', 'sink'):
            self.refresh_audio(key)
        # Preserve selection by index; display labels are not SDK parameter values.
        for menu, choices, names in self.localized_menus.values():
            selected = menu.current()
            menu.configure(values=[translate(name, code) for name in names])
            if selected >= 0:
                menu.current(selected)

        menu, choices, _ = self.localized_menus['language']
        language = self.recognition or ('auto' if code == 'en' else 'ja')
        menu.current(choices.index(language))
        self.sync()

    def mode(self):
        return self.selection.get()

    def browse(self):
        pattern = '*.jpg *.jpeg *.png *.webp' if self.mode() == 'vlm' else '*.wav'
        name = filedialog.askopenfilename(parent=self.root, filetypes=[('Media', pattern), ('All', '*')])
        if name:
            self.file, self.file_mode = name, self.mode()
            self.sync()

    def setting(self, key):
        if key in self.localized_menus:
            menu, choices, _ = self.localized_menus[key]
            if menu.current() >= 0:
                return choices[menu.current()]
        return self.values[key].get()

    def sync(self, *_):
        v = self.values
        self.mtp[self.current] = v['mtp'].get()
        self.current = v['gemma'].get()
        v['mtp'].set(self.mtp[self.current])
        box = self.widgets['speak']
        if str(box['state']) != 'disabled':
            self.speak = v['speak'].get()
        allowed = self.current != 'e4b' or self.setting('llm') != 'qnn'
        v['speak'].set(allowed and self.speak)
        box.configure(state='normal' if allowed else 'disabled')
        mode = self.mode()
        if mode != self.last_mode:
            self.media.set('mic' if mode == 'speech2text' else 'sample')
            self.setup_error = ''
            self.last_mode = mode
        if self.setup_error == 'カメラが許可されていません' and (
                self.media.get() != 'camera' or self.widgets['camera'].current() > 0):
            self.setup_error = ''
        if self.setup_error:
            self.hint.configure(text=translate(self.setup_error, self.language))
            self.hint.grid()
        else:
            self.hint.grid_remove()
        self.sources['mic'].configure(text=translate('マイク（最大15秒）' if mode == 'alm' else 'マイク',
                                                     self.language))
        mic = mode == 'voiceagent' or (mode in ('alm', 'speech2text') and self.media.get() == 'mic')
        speaker = mode in ('voiceagent', 'alm')
        for key, show in [('source', mic), ('sink', speaker)]:
            group = self.widgets[key].master
            if show:
                group.grid(column=1 if key == 'sink' and mic else 0, columnspan=1 if mic and speaker else 2)
            else:
                group.grid_remove()
        if mic or speaker:
            self.audio_row.pack(before=self.details, fill='x', pady=(6, 0))
        else:
            self.audio_row.pack_forget()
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
            visible.update((11, 15, 16, 17))
            if self.voice_mode.get() == 'agent':
                visible.add(12)
            backends.append('voice')
        if not v['test'].get():
            visible.discard(17)
        if not self.expanded:
            visible.clear()
        if mode == 'voiceagent' or mode in SAMPLES:
            visible.add(3)
            caption = '対話モード' if mode == 'voiceagent' else '入力'
            self.source_label.configure(text=translate(caption, self.language))
            options = ('talk', 'agent') if mode == 'voiceagent' else (
                'sample', 'file', 'camera' if mode == 'vlm' else 'mic')
            for key, radio in self.sources.items():
                if key in options:
                    radio.pack(side='left')
                else:
                    radio.pack_forget()
        if mode in SAMPLES:
            if mode == 'speech2text' and self.media.get() == 'sample':
                visible.discard(8)  # The sample is in English. Auto-detect it.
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
        has_qnn = any(self.setting(k) == 'qnn' for k in backends)
        if not has_qnn:
            self.widgets['switching'].grid_remove()
        self.queries.configure(state='normal' if v['test'].get() else 'disabled')

    def start(self):
        cfg = copy.copy(self.cfg)
        for key, routes in self.routes.items():
            setattr(cfg, key, routes[self.widgets[key].current()])
        for key in self.values:
            setattr(cfg, key, self.setting(key))
        cfg.mode = self.mode()
        cfg.voice_mode = self.voice_mode.get()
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
        camera_allowed = cfg.mode == 'vlm' or (cfg.mode == 'voiceagent' and cfg.voice_mode == 'agent')
        if cfg.camera == '許可しない' or not camera_allowed or cfg.input:
            cfg.camera = None
        if cfg.mode == 'vlm':
            if self.media.get() != 'camera':
                cfg.camera = None
            elif not cfg.camera:
                self.setup_error = 'カメラが許可されていません'
                self.sync()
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
            reset = t.button(c, text=translate('新しい会話', self.language),
                              command=self.restart)
            reset.place(x=20, rely=1, y=-56, anchor='w')
        self.shape = c.create_image(0, 0)
        self.status = c.create_text(0, 0, fill=t.STATUS, font=t.CONTROL)
        self.temp = c.create_text(0, 0, fill=t.MUTED, font=t.NOTE, anchor='nw')
        self.thumb = c.create_image(0, 0, anchor='ne')
        self.progress = c.create_text(0, 0, fill=t.MUTED, font=t.NOTE)
        self.transcript = tk.Text(c, bg='black', fg=t.TEXT, relief='flat', borderwidth=0,
                                  highlightthickness=0, wrap='char', font=t.BODY, spacing3=5,
                                  cursor='arrow', state='disabled')
        self.transcript.tag_configure('user', foreground=t.USER, font=t.BODY, spacing3=21)
        self.input = self.answer = ''
        self.rendered = ('', '')
        self.follow_answer = True
        gestures = ['<MouseWheel>', '<Prior>', '<Next>', '<Up>', '<Down>', '<Home>', '<End>', '<B1-Motion>']
        if c.tk.call('tk', 'windowingsystem') == 'x11':
            gestures.extend(('<Button-4>', '<Button-5>', '<B2-Motion>'))
        for sequence in gestures:
            self.transcript.bind(sequence, self.pause_follow)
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
        action = t.ACCENT if self.state == '音声待機中' else t.STOP
        for x, color in [(w-56, t.SURFACE), (w//2, action)]:
            if x == w//2 and self.state in ('準備中','テスト完了','終了中'):
                continue
            if x == w//2 and self.state == '音声待機中' and not self.ready:
                color = t.FIELD
            c.create_oval(x-32,y-32,x+32,y+32,fill=color,outline='',tags='button')
            if x != w//2:
                for a in (-9,9):
                    c.create_line(x-9,y+a,x+9,y-a,fill=t.TEXT,width=2,tags='button')
            elif self.state == '音声待機中':
                c.create_polygon(x-10,y-10,x+14,y,x-10,y+10,x-7,y+1,x+3,y,x-7,y-1,
                                 fill=t.INK if self.ready else t.DISABLED, tags='button')
            else:
                c.create_rectangle(x-8,y-8,x+8,y+8, fill=t.INK, tags='button')
        self.update_transcript()

    def pause_follow(self, event):
        if self.transcript.yview() != (0.0, 1.0):
            self.follow_answer = False

    def update_transcript(self):
        txt = self.transcript
        question, answer = self.rendered
        if self.rendered != (self.input, self.answer):
            txt.configure(state='normal')
            if question == self.input and self.answer.startswith(answer):
                # Append streamed tokens without disturbing the current viewport.
                txt.insert('end', self.answer[len(answer):], ())
            else:
                top = txt.index('@0,0')
                txt.delete('1.0', 'end')
                if self.input:
                    txt.insert('end', self.input + '\n', 'user')
                txt.insert('end', self.answer, ())
                if not self.follow_answer:
                    txt.yview(top)
            txt.configure(state='disabled')
            self.rendered = (self.input, self.answer)
        if self.follow_answer:
            txt.see('end')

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
                if k == 'reset' or (k == 'state' and v == '音声認識中'):
                    self.follow_answer = True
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
        self.tick_id = self.root.after(32, self.tick)
