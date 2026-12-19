"""Shared visual roles for the Tk demo screens."""
BG = '#101013'
TEXT = '#f5f5f6'
MUTED = '#b8b8c1'
FIELD = '#1e1e26'
SURFACE = '#282830'
HOVER = '#393943'
DISABLED = '#858591'
ACCENT = '#86d6ff'
INK = '#0b1c26'
SELECTED = '#18374b'
SELECTED_HOVER = '#214961'
STOP = '#ffb297'
ERROR = '#ff919c'
STATUS = '#90dfc1'
USER = '#ccbcff'

TITLE = ('sans', -22, 'bold')
HEADING = ('sans', -16, 'bold')
BODY = ('sans', -18)
CONTROL = ('sans', -14)
NOTE = ('sans', -13)
CODE = ('monospace', -13)

# Solid accent is the next action. A tinted surface marks a persistent choice.
SECONDARY = dict(bg=SURFACE, fg=TEXT, activebackground=HOVER, activeforeground=TEXT, font=CONTROL)
PRIMARY = dict(bg=ACCENT, fg=INK, activebackground='#afe5ff', activeforeground=INK, font=HEADING)
INTERRUPT = dict(PRIMARY, bg=STOP, activebackground='#ffccb9')
CHOICE = dict(SECONDARY, bg=SELECTED, fg=ACCENT, activebackground=SELECTED_HOVER, activeforeground=ACCENT)
PRESET = dict(SECONDARY, fg=ACCENT, activeforeground=ACCENT)
UNAVAILABLE = dict(SECONDARY, bg=FIELD, disabledforeground=DISABLED)


def button(role=SECONDARY):
    return dict(role, relief='flat', bd=0, highlightthickness=1, highlightcolor=TEXT,
                highlightbackground=BG, cursor='hand2', padx=9, pady=9)


def set_button(widget, role, enabled=True):
    style = role if enabled else dict(UNAVAILABLE, font=role['font'])
    widget.configure(**style, state='normal' if enabled else 'disabled',
                     cursor='hand2' if enabled else 'arrow')
