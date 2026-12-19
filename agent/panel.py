"""Standalone input and transcript view. All Tk writes happen on the UI thread."""
import tkinter as tk
from .i18n import translate
from .modes import MODES, PROMPTS, media_path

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
        self.info.pack(fill='x', pady=10)
        if self.mode in ('vlm', 'alm', 'speech2text'):
            source = (cfg.camera if self.mode == 'vlm' and cfg.camera else
                      self.tr('マイク') if cfg.mic or (self.mode == 'speech2text' and not cfg.input)
                      else media_path(cfg).name)
            self.info.configure(text=source, compound='left', padx=8)
        elif self.mode == 'tooluse':
            self.info.configure(text=self.tr('エアコンの設定温度を変更できます。'))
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
            self.entry.insert(0, (cfg.query or [self.tr(PROMPTS[self.mode])])[0])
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
            self.busy = True
            session.requests.put(text)
        self.action.configure(state='disabled')

    def event(self, key, value):
        if key == 'state':
            self.status.configure(text=self.tr(value))
            self.busy = value != '入力待ち'
            label = {'録音中': '録音終了', '考え中': '停止', '入力待ち': '送信', '音声待機中': '送信'}.get(value)
            if value == 'テスト完了':
                self.action.pack_forget()
            else:
                self.action.configure(text=self.tr(label or '送信'),
                                      state='normal' if label and value != '音声待機中' else 'disabled')
            if not self.busy:
                self.entry.focus_set()
        elif key == 'ready':
            self.action.configure(state='normal')
        elif key == 'input':
            self.partial.configure(text=value[-40:])
        elif key == 'temperature':
            self.info.configure(text=f"{self.tr('エアコン')}   {value:g} °C")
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
