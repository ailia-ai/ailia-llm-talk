"""Standalone input and transcript view. All Tk writes happen on the UI thread."""
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from pathlib import Path
from .i18n import translate
from .modes import MODES, media_path
from .presets import presets
from . import theme as t
from .theme import BG, TEXT as FG, MUTED as DIM


class Panel:
    def __init__(self, window):
        self.window = window
        cfg = window.cfg
        self.mode = cfg.mode
        self.busy = True
        self.tr = lambda s: translate(s, window.language)
        root = tk.Frame(window.root, bg=BG, padx=20, pady=18)
        root.pack(expand=True, fill='both')
        top = tk.Frame(root, bg=BG)
        top.pack(fill='x')
        t.button(top, text='‹  ' + self.tr('設定'), command=window.end).pack(side='left')
        tk.Label(top, text=MODES[self.mode], font=t.TITLE, bg=BG,
                 fg=FG).pack(side='left', padx=12)
        self.status = tk.Label(top, text=self.tr('準備中'), font=t.CONTROL, bg=BG, fg=t.STATUS)
        self.status.pack(side='right')
        self.info = tk.Label(root, bg=BG, fg=DIM, anchor='w', justify='left', font=t.NOTE)
        self.info.pack(fill='x', pady=6)
        self.info.configure(wraplength=270)
        self.warning = tk.Label(root, bg=BG, fg=t.ERROR, font=t.CONTROL, wraplength=390)
        self.toolbar = tk.Frame(root, bg=BG)
        self.toolbar.pack(fill='x', pady=4)
        self.controls = []
        self.reset = None
        self.progress = tk.Label(top, bg=BG, fg=DIM, font=t.NOTE)
        self.progress.pack(side='right', padx=5)
        self.meter = tk.Canvas(root, height=30, bg=BG, highlightthickness=0)
        self.levels = []
        self.examples = tk.Frame(root, bg=BG)
        self.audio_path = cfg.input if self.mode == 'speech2text' else None
        self.capture = self.play = None
        if self.mode != 'speech2text':
            self.reset = self.button('新しい会話', lambda: self.request(('reset', None)))
        if self.mode in ('vlm', 'alm') or (self.mode == 'speech2text' and cfg.input):
            self.button('ファイル変更', self.choose)
        if (self.mode == 'vlm' and cfg.camera) or (self.mode == 'alm' and cfg.mic):
            self.capture = self.button('撮影' if cfg.camera else '録音開始', lambda: self.request(('replace', None)))
        if self.mode == 'alm' and not cfg.mute:
            self.play = self.button('再生', lambda: self.request(('play', None)))
        if self.mode == 'speech2text':
            self.button('保存', self.save, always=True)
            self.button('クリア', self.clear, always=True)
        self.copy_button = self.button('コピー', self.copy, always=True)
        if self.mode in ('vlm', 'alm', 'speech2text'):
            source = (cfg.camera if self.mode == 'vlm' and cfg.camera else
                      self.tr('マイク') if cfg.mic or (self.mode == 'speech2text' and not cfg.input)
                      else media_path(cfg).name)
            self.info.configure(text=source, compound='left', padx=8, wraplength=200)
        elif self.mode == 'tooluse':
            self.info.pack_forget()
            self.ac = tk.Canvas(root, height=92, bg=BG, highlightthickness=0)
            self.ac.pack(before=self.toolbar, fill='x')
            self.temperature = None
            self.ac.bind('<Configure>', lambda _: self.draw_ac())
        else:
            self.info.configure(text=f'Gemma 4 {cfg.gemma.upper()}  ·  {cfg.llm.upper()}')
        bottom = tk.Frame(root, bg=BG)
        bottom.pack(side='bottom', fill='x', pady=(12, 0))
        title = '開始' if self.mode == 'speech2text' else '送信'
        self.action = t.button(bottom, text=self.tr(title), command=self.submit, role=t.PRIMARY)
        t.set_button(self.action, t.PRIMARY, False)
        self.action.pack(side='right', padx=(10, 0))
        self.presets = []
        self.entry = None
        if self.mode != 'speech2text':
            self.draft = tk.StringVar(master=bottom)
            self.entry = tk.Entry(bottom, textvariable=self.draft, bg=t.FIELD, fg=FG, insertbackground=FG,
                                  relief='flat', font=t.BODY)
            self.entry.pack(fill='x', expand=True, ipady=11)
            options = list(presets(self.mode, window.language))
            if cfg.query:
                self.entry.insert(0, cfg.query[0])
            self.examples.pack(side='bottom', fill='x')
            self.examples.columnconfigure((0, 1), weight=1, uniform='preset')
            for index, (caption, prompt) in enumerate(options):
                button = t.button(self.examples, text=caption + '  →',
                                   command=lambda p=prompt: self.run_preset(p), role=t.PRESET)
                button.grid(row=index//2, column=index%2, sticky='ew', padx=2, pady=2)
                t.set_button(button, t.PRESET, False)
                self.presets.append(button)
            self.draft.trace_add('write', self.update_send)
            self.entry.bind('<Return>', lambda _: self.submit() if not self.busy else None)
            self.entry.focus_set()
        body = tk.Frame(root, bg=BG)
        body.pack(fill='both', expand=True)
        self.log = tk.Text(body, bg=BG, fg=FG, wrap='word', font=t.BODY, bd=0,
                           highlightthickness=0, spacing3=6, state='disabled', width=1, height=1)
        bar = ttk.Scrollbar(body, command=self.log.yview)
        bar.pack(side='right', fill='y')
        self.log.configure(yscrollcommand=bar.set)
        self.log.pack(fill='both', expand=True)
        self.log.tag_configure('intermediate', foreground=DIM)
        self.log.tag_configure('user', foreground=t.USER, spacing1=16)
        self.log.tag_configure('tool', foreground=DIM, font=t.CODE)
        self.log.mark_set('reply', '1.0')
        self.log.mark_gravity('reply', 'left')

    def draw_ac(self):
        c = self.ac
        c.delete('all')
        x = c.winfo_width()//2
        c.create_rectangle(x-122, 6, x+122, 68, fill='#e1e7ef', outline='')
        c.create_rectangle(x-111, 54, x+111, 63, fill='#434c58', outline='')
        c.create_text(x-83, 30, text='ailia', font=t.HEADING, fill='#444e61')
        value = '–' if self.temperature is None else f'{self.temperature:g}'
        c.create_text(x+102, 30, anchor='e', text=value + ' °C', fill='#124466', font=('sans', -22))
        if self.temperature is not None:
            for dx in range(-80, 81, 20):
                c.create_line(x+dx, 73, x+dx, 87, fill=t.STATUS, arrow='last')

    def button(self, title, command, always=False):
        button = t.button(self.toolbar, text=self.tr(title), command=command)
        button.pack(side='left', padx=2)
        if not always:
            self.controls.append(button)
            t.set_button(button, t.SECONDARY, False)
        return button

    def update_send(self, *_):
        if not self.busy:
            t.set_button(self.action, t.PRIMARY, bool(self.draft.get().strip()))

    def run_preset(self, prompt):
        if self.busy:
            return
        self.request(prompt)

    def clear(self):
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')

    def copy(self):
        root = self.window.root
        text = self.log.get('1.0', 'reply' if self.mode == 'speech2text' else 'end').strip()
        if text:
            root.clipboard_clear()
            root.clipboard_append(text)
            self.copy_button.configure(text=self.tr('コピー済み'))
            self.copy_button.after(1400, lambda: self.copy_button.configure(text=self.tr('コピー')))

    def save(self):
        name = filedialog.asksaveasfilename(parent=self.window.root, defaultextension='.txt')
        if name:
            try:
                Path(name).write_text(self.log.get('1.0', 'reply' if self.mode == 'speech2text' else 'end-1c'), encoding='utf-8')
            except OSError as exc:
                self.event('warning', str(exc))

    def choose(self):
        pattern = '*.jpg *.jpeg *.png *.webp' if self.mode == 'vlm' else '*.wav'
        path = filedialog.askopenfilename(parent=self.window.root, filetypes=[('Media', pattern), ('All', '*')])
        if not path:
            return
        if self.mode == 'speech2text':
            self.audio_path = path
            self.info.configure(text=Path(path).name)
            self.warning.pack_forget()
        else:
            self.request(('replace', path))

    def request(self, item):
        self.warning.pack_forget()
        self.busy = True
        for button in self.controls + self.presets:
            t.set_button(button, t.SECONDARY, False)
        t.set_button(self.action, t.PRIMARY, False)
        self.window.session.requests.put(item)

    def submit(self):
        session = self.window.session
        if self.mode == 'speech2text' and self.window.state == '入力待ち':
            self.request(self.audio_path or 'start')
            return
        if self.window.state == '録音中':
            session.send.set()
            if self.mode == 'speech2text':
                self.status.configure(text=self.tr('音声認識中'))
        elif self.busy:
            session.interrupt()
        else:
            text = self.entry.get().strip()
            if not text:
                return
            self.entry.delete(0, 'end')
            self.request(text)
        t.set_button(self.action, t.PRIMARY, False)

    def event(self, key, value):
        if key == 'state':
            self.status.configure(text=self.tr('完了' if value == 'テスト完了' else value))
            ready = value in ('入力待ち', 'テスト完了', '入力準備')
            for button in self.controls:
                enabled = ready and (value != '入力準備' or button not in (self.play, self.reset))
                role = t.PRIMARY if value == '入力準備' and button == self.capture else t.SECONDARY
                t.set_button(button, role, enabled)
            for button in self.presets:
                t.set_button(button, t.PRESET, value == '入力待ち')
            if value == '考え中':
                self.progress.configure(text='')
            if value in ('録音中', '再生中'):
                self.levels.clear()
                self.meter.pack(before=self.toolbar, fill='x')
            else:
                self.meter.pack_forget()
            if self.mode == 'speech2text':
                recording = value == '録音中'
                self.action.configure(text=self.tr('停止' if recording else '開始'))
                t.set_button(self.action, t.INTERRUPT if recording else t.PRIMARY,
                             recording or value == '入力待ち')
                return
            self.busy = value != '入力待ち'
            label = {'再生中': '停止', '録音中': '録音終了', '考え中': '停止', '入力待ち': '送信'}.get(value)
            if value in ('テスト完了', '入力準備'):
                self.action.pack_forget()
            else:
                self.action.pack(side='right', before=self.entry, padx=(10, 0))
                self.action.configure(text=self.tr(label or '送信'))
                role = t.INTERRUPT if label in ('停止', '録音終了') else t.PRIMARY
                t.set_button(self.action, role, bool(label))
            if not self.busy:
                self.update_send()
                self.entry.focus_set()
        elif key == 'ttft':
            self.progress.configure(text=f'TTFT {value*1000:.0f} ms')
        elif key == 'progress':
            self.progress.configure(text=value)
        elif key == 'levels':
            self.levels.append(min(14, int(max(value) * 110) + 1))
            width = self.meter.winfo_width()
            self.levels = self.levels[-max(1, width//5):]
            self.meter.delete('all')
            for i, height in enumerate(reversed(self.levels)):
                x = width - i*5 - 3
                self.meter.create_line(x, 15-height, x, 15+height, fill=t.STATUS, width=3)
        elif key == 'remaining':
            self.status.configure(text=f"{self.tr('録音中')}  {max(0, value):.1f} s")
        elif key == 'source':
            if self.capture:
                self.capture.configure(text=self.tr('再撮影' if self.mode == 'vlm' else '再録音'))
            self.info.configure(text=self.tr(value))
        elif key == 'warning':
            self.warning.configure(text=self.tr(value))
            self.warning.pack(before=self.toolbar)
        elif key == 'reset':
            self.clear()
            self.progress.configure(text='')
            self.entry.delete(0, 'end')
            if self.mode == 'tooluse':
                self.temperature = None
                self.draw_ac()
        elif key == 'input':
            self.log.configure(state='normal')
            self.log.delete('reply', 'end-1c')
            if value.strip():
                self.log.insert('end', value.strip() + '…', 'intermediate')
            self.log.see('end')
            self.log.configure(state='disabled')
        elif key == 'temperature':
            self.temperature = value
            self.draw_ac()
        elif key == 'photo':
            self.info.configure(image=value)
        elif key in ('question', 'answer', 'transcript', 'tool', 'turn_done'):
            log = self.log
            log.configure(state='normal')
            if key == 'question':
                log.insert('end', value + '\n', 'user')
            elif key == 'transcript':
                self.log.delete('reply', 'end-1c')
                log.insert('end', (value or self.tr('音声が検出されませんでした')) + '\n')
            elif key == 'turn_done':
                log.insert('end', '\n')
            else:
                log.delete('reply', 'end-1c')
                if key == 'tool':
                    log.insert('end', value + '\n', 'tool')
                else:
                    log.insert('end', value)
            if key != 'answer':
                log.mark_set('reply', 'end-1c')
            log.see('end')
            log.configure(state='disabled')
