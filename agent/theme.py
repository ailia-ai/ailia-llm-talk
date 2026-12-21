"""Shared visual roles for the Tk demo screens."""
from tkinter import ttk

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
SECONDARY = 'Secondary.TButton'
PRIMARY = 'Primary.TButton'
INTERRUPT = 'Interrupt.TButton'
CHOICE = 'Choice.TButton'
PRESET = 'Preset.TButton'
CARD = 'Card.TButton'


def configure_buttons(style):
    # Aqua draws classic Tk buttons with a native background even with bg set.
    # Use the same clam elements for push buttons and indicatorless mode cards.
    for name, bg, fg, hover, font in [
        (SECONDARY, SURFACE, TEXT, HOVER, CONTROL),
        (PRIMARY, ACCENT, INK, '#afe5ff', HEADING),
        (INTERRUPT, STOP, INK, '#ffccb9', HEADING),
        (CHOICE, SELECTED, ACCENT, SELECTED_HOVER, CONTROL),
        (PRESET, SURFACE, ACCENT, HOVER, CONTROL),
        (CARD, SURFACE, TEXT, HOVER, HEADING),
    ]:
        style.configure(name, font=font, width=0, padding=8, relief='flat',
                        background=bg, foreground=fg, focuscolor=fg)
        colors = [('disabled', FIELD)]
        if name == CARD:
            colors += [('selected', 'pressed', SELECTED_HOVER),
                       ('selected', 'active', SELECTED_HOVER), ('selected', SELECTED)]
        colors += [('pressed', hover), ('active', hover), ('!disabled', bg)]
        style.map(name, background=colors, lightcolor=colors, darkcolor=colors,
                  bordercolor=[('!disabled', ACCENT)] if name == CHOICE else colors,
                  foreground=[('disabled', DISABLED), ('!disabled', fg)])


def button(parent, role=SECONDARY, **kwargs):
    return ttk.Button(parent, style=role, cursor='hand2', **kwargs)


def set_button(widget, role, enabled=True):
    widget.configure(style=role, state='normal' if enabled else 'disabled',
                     cursor='hand2' if enabled else 'arrow')
