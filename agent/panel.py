"""Standalone input and transcript view. All Tk writes happen on the UI thread."""
import tkinter as tk
from tkinter import filedialog
from pathlib import Path
from .i18n import translate
from .modes import MODES, PROMPTS, media_path

EXAMPLES = {
    "llm": ("こんにちは！", "俳句を作って", "虹の仕組みを教えて"),
    "vlm": ("この画像には何が写っていますか？", "主な色は？", "背景を説明して"),
    "alm": (PROMPTS["alm"], "何語ですか？", "文字に起こして"),
    "tooluse": (PROMPTS["tooluse"], "冷房を24度にして", "26度に変更して"),
}

BG = '#101013'
FG = '#f5f5f6'
DIM = '#b8b8c1'
BLUE = '#9ddfff'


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
        tk.Button(top, text='‹  ' + self.tr('設定'), command=window.end, font=('sans', -14),
                  bg='#292930', fg=FG, relief='flat', padx=10, pady=6).pack(side='left')
        tk.Label(top, text=MODES[self.mode], font=('sans', -22, 'bold'), bg=BG,
                 fg=FG).pack(side='left', padx=12)
        self.status = tk.Label(top, text=self.tr('準備中'), font=('sans', -14), bg=BG, fg=BLUE)
        self.status.pack(side='right')
        self.info = tk.Label(root, bg=BG, fg=DIM, anchor='w', justify='left', font=('sans', -14))
        self.info.pack(fill='x', pady=6)
        self.info.configure(wraplength=270)
        self.warning = tk.Label(root, bg=BG, fg='#ffbbaa', wraplength=390)
        self.toolbar = tk.Frame(root, bg=BG)
        self.toolbar.pack(fill='x', pady=4)
        self.controls = []
        self.reset = None
        self.progress = tk.Label(top, bg=BG, fg=DIM, font=('sans', -12))
        self.progress.pack(side='right', padx=5)
        self.meter = tk.Canvas(root, height=30, bg=BG, highlightthickness=0)
        self.levels = []
        self.examples = tk.Frame(root, bg=BG)
        self.original = self.tr('デモ用エアコンの設定温度を変更できます。')
        self.capture = self.play = self.pause = None
        if self.mode != 'speech2text':
            self.reset = self.button('新しい会話', lambda: self.request(('reset', None)))
        if self.mode in ('vlm', 'alm') or (self.mode == 'speech2text' and cfg.input):
            self.button('ファイル変更', self.choose)
        if (self.mode == 'vlm' and cfg.camera) or (self.mode == 'alm' and cfg.mic):
            self.capture = self.button('撮影' if cfg.camera else '録音開始', lambda: self.request(('replace', None)))
        if self.mode == 'alm' and not cfg.mute:
            self.play = self.button('再生', lambda: self.request(('play', None)))
        if self.mode == 'speech2text':
            if not cfg.input:
                self.pause = self.button('一時停止', self.toggle_pause)
            self.button('保存', self.save, always=True)
            self.button('クリア', self.clear, always=True)
        self.copy_button = self.button('コピー', self.copy, always=True)
        if self.mode in ('vlm', 'alm', 'speech2text'):
            source = (cfg.camera if self.mode == 'vlm' and cfg.camera else
                      self.tr('マイク') if cfg.mic or (self.mode == 'speech2text' and not cfg.input)
                      else media_path(cfg).name)
            self.info.configure(text=source, compound='left', padx=8, wraplength=200)
        elif self.mode == 'tooluse':
            self.info.configure(text=self.original, wraplength=500)
            self.ac = tk.Canvas(root, height=92, bg=BG, highlightthickness=0)
            self.ac.pack(before=self.toolbar, fill='x')
            self.temperature = None
            self.ac.bind('<Configure>', lambda _: self.draw_ac())
        else:
            self.info.configure(text=f'Gemma 4 {cfg.gemma.upper()}  ·  {cfg.llm.upper()}')
        bottom = tk.Frame(root, bg=BG)
        bottom.pack(side='bottom', fill='x', pady=(12, 0))
        self.action = tk.Button(bottom, bg=FG, fg=BG, relief='flat', font=('sans', -15, 'bold'),
                                text=self.tr('送信'), command=self.submit, state='disabled', padx=14, pady=10)
        self.action.pack(side='right', padx=(10, 0))
        self.entry = None
        if self.mode != 'speech2text':
            self.entry = tk.Entry(bottom, bg='#28282f', fg=FG, insertbackground=FG,
                                  relief='flat', font=('sans', -17))
            self.entry.pack(fill='x', expand=True, ipady=11)
            self.entry.insert(0, (cfg.query or [self.tr(EXAMPLES[self.mode][0])])[0])
            self.examples.pack(side='bottom', fill='x')
            for caption, prompt in zip(('質問例', *EXAMPLES[self.mode][1:]), EXAMPLES[self.mode]):
                tk.Button(self.examples, text=self.tr(caption), bg='#23232b', fg=BLUE, relief='flat',
                          font=('sans', -13), pady=6, command=lambda p=prompt: self.fill(p)).pack(side='left', padx=3)
            self.entry.bind('<Return>', lambda _: self.submit() if not self.busy else None)
            self.entry.focus_set()
        else:
            self.partial = tk.Label(bottom, bg=BG, fg=DIM, anchor='w', font=('sans', -15))
            self.partial.pack(fill='x', expand=True)
        body = tk.Frame(root, bg=BG)
        body.pack(fill='both', expand=True)
        self.log = tk.Text(body, bg=BG, fg=FG, wrap='word', font=('sans', -18), bd=0,
                           highlightthickness=0, spacing3=6, state='disabled', width=1, height=1)
        bar = tk.Scrollbar(body, command=self.log.yview)
        bar.pack(side='right', fill='y')
        self.log.configure(yscrollcommand=bar.set)
        self.log.pack(fill='both', expand=True)
        self.log.tag_configure('user', foreground=BLUE, spacing1=16)
        self.log.tag_configure('tool', foreground=DIM, font=('monospace', -13))
        self.log.mark_set('reply', '1.0')
        self.log.mark_gravity('reply', 'left')

    def draw_ac(self):
        c = self.ac
        c.delete('all')
        x = c.winfo_width()//2
        c.create_rectangle(x-122, 6, x+122, 68, fill='#e1e7ef', outline='')
        c.create_rectangle(x-111, 54, x+111, 63, fill='#434c58', outline='')
        c.create_text(x-83, 30, text='ailia', font=('sans', -16, 'bold'), fill='#444e61')
        value = '–' if self.temperature is None else f'{self.temperature:g}'
        c.create_text(x+102, 30, anchor='e', text=value + ' °C', fill='#124466', font=('sans', -22))
        if self.temperature is not None:
            for dx in range(-80, 81, 20):
                c.create_line(x+dx, 73, x+dx, 87, fill=BLUE, arrow='last')

    def button(self, title, command, always=False):
        button = tk.Button(self.toolbar, text=self.tr(title), bg='#292930', fg=FG, relief='flat',
                           font=('sans', -13), padx=7, pady=8, command=command, highlightthickness=0)
        button.pack(side='left', padx=2)
        if not always:
            self.controls.append(button)
            button.configure(state='disabled')
        return button

    def fill(self, text):
        self.entry.delete(0, 'end')
        self.entry.insert(0, self.tr(text))
        self.entry.focus_set()

    def clear(self):
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')

    def copy(self):
        root = self.window.root
        text = self.log.get('1.0', 'end').strip()
        if text:
            root.clipboard_clear()
            root.clipboard_append(text)
            self.copy_button.configure(text=self.tr('コピー済み'))
            self.copy_button.after(1400, lambda: self.copy_button.configure(text=self.tr('コピー')))

    def save(self):
        name = filedialog.asksaveasfilename(parent=self.window.root, defaultextension='.txt')
        if name:
            try:
                Path(name).write_text(self.log.get('1.0', 'end-1c'), encoding='utf-8')
            except OSError as exc:
                self.event('warning', str(exc))

    def choose(self):
        pattern = '*.jpg *.jpeg *.png *.webp' if self.mode == 'vlm' else '*.wav'
        path = filedialog.askopenfilename(parent=self.window.root, filetypes=[('Media', pattern), ('All', '*')])
        if path:
            self.request(path if self.mode == 'speech2text' else ('replace', path))

    def toggle_pause(self):
        if self.window.state == '一時停止中':
            self.request('resume')
        else:
            self.pause.configure(state='disabled')
            self.window.session.paused.set()
            self.window.session.send.set()

    def request(self, item):
        self.warning.pack_forget()
        self.busy = True
        for button in self.controls + [self.action]:
            button.configure(state='disabled')
        self.window.session.requests.put(item)

    def submit(self):
        session = self.window.session
        if self.window.state in ('録音中', '音声待機中'):
            session.send.set()
        elif self.busy:
            session.interrupt()
        else:
            text = self.entry.get().strip()
            if not text:
                return
            self.entry.delete(0, 'end')
            self.request(text)
        self.action.configure(state='disabled')

    def event(self, key, value):
        if key == 'state':
            self.status.configure(text=self.tr('完了' if value == 'テスト完了' else value))
            ready = value in ('入力待ち', 'テスト完了', '入力準備', '音声待機中', '一時停止中')
            for button in self.controls:
                enabled = ready and (value != '入力準備' or button not in (self.play, self.reset))
                button.configure(state='normal' if enabled else 'disabled')
            if self.pause:
                self.pause.configure(text=self.tr('再開' if value == '一時停止中' else '一時停止'))
            if value == '考え中':
                self.progress.configure(text='')
            if value in ('録音中', '再生中', '音声待機中'):
                self.levels.clear()
                self.meter.pack(before=self.toolbar, fill='x')
            else:
                self.meter.pack_forget()
            self.busy = value != '入力待ち'
            label = {'再生中': '停止', '録音中': '録音終了', '考え中': '停止', '入力待ち': '送信', '音声待機中': '送信'}.get(value)
            if value in ('テスト完了', '入力準備', '一時停止中'):
                self.action.pack_forget()
            else:
                self.action.pack(side='right', before=self.entry if self.entry else self.partial, padx=(10, 0))
                self.action.configure(text=self.tr(label or '送信'),
                                      state='normal' if label and value != '音声待機中' else 'disabled')
            if not self.busy:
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
                self.meter.create_line(x, 15-height, x, 15+height, fill=BLUE, width=3)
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
            self.fill(EXAMPLES[self.mode][0])
            if self.mode == 'tooluse':
                self.temperature = None
                self.draw_ac()
        elif key == 'ready':
            self.action.configure(state='normal')
        elif key == 'input':
            self.partial.configure(text=value[-40:])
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
                self.partial.configure(text='')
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
