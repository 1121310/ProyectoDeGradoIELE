"""Tema visual de SV Lab: estilo SCADA / HMI de alto desempeño.

Fondo gris neutro, paneles planos con cabecera, y color reservado para el estado:
azul acero = activo/normal, ámbar = aviso o evento, rojo = alarma, gris = inactivo.
"""
import tkinter as tk
from tkinter import ttk
import customtkinter as ctk

BG = '#C6CACE'          # fondo de planta
PANEL = '#E3E6E9'       # cuerpo de panel
PANEL_ALT = '#D3D8DC'   # relieve dentro de un panel
FIELD = '#F5F7F8'       # campos y tablas
BORDER = '#8B949C'
HEADER = '#4B5761'      # cabecera de panel
BAR = '#2B353D'         # barras superior e inferior
TEXT = '#1B252D'
MUTED = '#55616B'
ON_DARK = '#EEF2F5'
ON_DARK_MUTED = '#A7B2BB'
NORMAL = '#2C6C8C'      # activo / normal
BUSY = '#7FB0C8'        # transición (cargando, llenando)
OFF = '#9AA2A9'         # inactivo
WARN = '#E0A008'        # aviso / evento
ALARM = '#C22B2B'       # alarma
PHASES = ['#1B4F8A', '#2F7D5C', '#7B4FA3']   # fases A, B, C
FONT, MONO = 'Segoe UI', 'Consolas'
KIND = {'ok': NORMAL, 'busy': BUSY, 'warn': WARN, 'error': ALARM, 'idle': OFF}

_fonts = {}


def font(size=12, weight='normal', mono=False):
    key = (size, weight, mono)
    if key not in _fonts:
        _fonts[key] = ctk.CTkFont(family=MONO if mono else FONT, size=size, weight=weight)
    return _fonts[key]


def scale(widget):
    try:
        return float(ctk.ScalingTracker.get_widget_scaling(widget))
    except Exception:
        return 1.0


def frame(master, color='transparent', **kw):
    return ctk.CTkFrame(master, fg_color=color, corner_radius=0, **kw)


def label(master, text='', size=12, weight='normal', color=TEXT, mono=False, **kw):
    return ctk.CTkLabel(master, text=text, font=font(size, weight, mono), text_color=color, **kw)


def button(master, text, command, kind='secondary', width=120, **kw):
    styles = {
        'primary': dict(fg_color=NORMAL, hover_color='#245A75', text_color='#FFFFFF', border_width=0),
        'secondary': dict(fg_color=PANEL_ALT, hover_color='#C3C9CE', text_color=TEXT, border_width=1, border_color=BORDER),
        'stop': dict(fg_color=HEADER, hover_color='#3A444C', text_color='#FFFFFF', border_width=0),
    }[kind]
    return ctk.CTkButton(master, text=text, command=command, width=width, height=32, corner_radius=3,
                         font=font(12, 'bold'), text_color_disabled='#8A939B', **styles, **kw)


def entry(master, variable, width=220, **kw):
    return ctk.CTkEntry(master, textvariable=variable, width=width, height=30, corner_radius=3, border_width=1,
                        border_color=BORDER, fg_color=FIELD, text_color=TEXT, font=font(12, mono=True), **kw)


def switch(master, text, variable, **kw):
    return ctk.CTkSwitch(master, text=text, variable=variable, font=font(12), text_color=TEXT, progress_color=NORMAL,
                         fg_color=OFF, button_color='#FFFFFF', button_hover_color='#F0F0F0', **kw)


def check(master, text, variable, command=None, color=NORMAL, **kw):
    return ctk.CTkCheckBox(master, text=text, variable=variable, command=command, font=font(11, 'bold'), text_color=TEXT,
                           checkbox_width=16, checkbox_height=16, corner_radius=2, border_width=2, border_color=color,
                           fg_color=color, hover_color=color, width=20, **kw)


class Panel(ctk.CTkFrame):
    """Panel plano con cabecera oscura. El contenido va en `.body`; `.tools` queda a la derecha del título."""

    def __init__(self, master, title, pad=10, **kw):
        super().__init__(master, fg_color=PANEL, border_color=BORDER, border_width=1, corner_radius=2, **kw)
        head = ctk.CTkFrame(self, fg_color=HEADER, corner_radius=0, height=26)
        head.pack(fill='x', padx=1, pady=(1, 0))
        head.pack_propagate(False)
        self.title = label(head, title.upper(), 11, 'bold', ON_DARK)
        self.title.pack(side='left', padx=10)
        self.tools = frame(head)
        self.tools.pack(side='right', padx=6)
        self.body = frame(self)
        self.body.pack(fill='both', expand=True, padx=pad, pady=pad)


class Lamp(ctk.CTkFrame):
    """Indicador tipo lámpara."""

    def __init__(self, master, size=14, **kw):
        super().__init__(master, width=size, height=size, corner_radius=size//2, fg_color=OFF,
                         border_width=1, border_color='#4E5860', **kw)

    def set(self, kind):
        self.configure(fg_color=KIND.get(kind, kind))


def style_ttk(root):
    """Tablas y listas desplegables de ttk con el mismo aspecto."""
    k = scale(root)
    s = ttk.Style(root)
    s.theme_use('clam')
    base = (FONT, max(8, round(10*k)))
    s.configure('Treeview', background=FIELD, fieldbackground=FIELD, foreground=TEXT, rowheight=round(27*k),
                borderwidth=0, font=base)
    s.configure('Treeview.Heading', background=PANEL_ALT, foreground=TEXT, font=(FONT, max(8, round(9*k)), 'bold'),
                padding=round(6*k), relief='flat', borderwidth=1)
    s.map('Treeview', background=[('selected', '#B9CEDA')], foreground=[('selected', TEXT)])
    s.map('Treeview.Heading', background=[('active', PANEL_ALT)])
    s.configure('TCombobox', fieldbackground=FIELD, background=PANEL_ALT, foreground=TEXT, arrowcolor=TEXT,
                bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD, padding=round(5*k))
    s.map('TCombobox', fieldbackground=[('readonly', FIELD)], foreground=[('readonly', TEXT)],
          selectbackground=[('readonly', FIELD)], selectforeground=[('readonly', TEXT)])
    s.configure('Vertical.TScrollbar', background=PANEL_ALT, troughcolor=PANEL, bordercolor=PANEL, arrowcolor=TEXT)
    root.option_add('*TCombobox*Listbox.background', FIELD)
    root.option_add('*TCombobox*Listbox.foreground', TEXT)
    root.option_add('*TCombobox*Listbox.selectBackground', '#B9CEDA')
    root.option_add('*TCombobox*Listbox.selectForeground', TEXT)
    root.option_add('*TCombobox*Listbox.font', base)
    return base


def table(master, columns, height=None, **kw):
    """Treeview con barra de desplazamiento. columns: [(id, título, ancho)]."""
    k = scale(master)
    holder = frame(master)
    tree = ttk.Treeview(holder, columns=[c[0] for c in columns], show='headings', **({'height': height} if height else {}), **kw)
    for cid, title, width in columns:
        tree.heading(cid, text=title, anchor='w')
        tree.column(cid, width=round(width*k), minwidth=round(60*k), anchor='w')
    bar = ttk.Scrollbar(holder, orient='vertical', command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side='left', fill='both', expand=True)
    bar.pack(side='right', fill='y')
    tree.tag_configure('error', foreground=ALARM)
    tree.tag_configure('active', foreground=NORMAL)
    return holder, tree
