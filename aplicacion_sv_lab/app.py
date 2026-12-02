"""SV Lab: interfaz estilo SCADA. No modifica los programas de la tesis.

La lógica (motor.py) es la misma de la versión 3.0; este archivo solo cambia la presentación.
"""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent/'vendor'))
import csv
import json
import os
import queue
import re
import subprocess
import threading
import time
from datetime import datetime
from collections import deque
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import customtkinter as ctk
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from motor import Motor, ROOT, V, catalogo
import tema as T
from com_panel import ComPanel

VERSION = '3.1'
PAGES = ['Monitor', 'Casos y pruebas', 'Historial', 'Puertos COM', 'Diagnóstico', 'Configuración']
MODES = ['Caso del dataset', 'Captura PCAPNG', 'Ethernet en vivo']
STAGES = ['Modelo', 'Adquisición', 'Ventana', 'LSTM', 'Decisión', 'Modbus', 'Registro']
CHANNELS = ['IA', 'IB', 'IC', 'VA', 'VB', 'VC']
# Estado de cada proceso → tipo de lámpara.
STATE_KIND = {
    'ERROR': 'error', 'SIN DATOS': 'error', 'SEÑAL INVÁLIDA': 'error',
    'ATRASO': 'warn', 'RECONSTRUYENDO': 'warn', 'AVISO': 'warn', 'SIN RESULTADO': 'warn',
    'LISTO': 'ok', 'LISTA': 'ok', 'RECIBIENDO': 'ok', 'PUBLICADA': 'ok', 'CONFIRMADA': 'ok', 'ACTIVO': 'ok',
    'ESCUCHANDO': 'ok', 'PROCESANDO': 'ok',
    'EN CURSO': 'busy', 'ABRIENDO': 'busy', 'ESPERANDO': 'busy', 'LLENANDO': 'busy',
}
# Tipo de resultado → (fondo, texto) del recuadro de clase publicada.
RESULT_STYLE = {
    'idle': (T.PANEL_ALT, T.MUTED), 'busy': (T.PANEL_ALT, T.TEXT), 'normal': (T.NORMAL, '#FFFFFF'),
    'event': (T.WARN, T.TEXT), 'invalid': (T.OFF, '#FFFFFF'), 'alarm': (T.ALARM, '#FFFFFF'),
}


class App:
    def __init__(self, root):
        self.root = root
        self.motor = None
        self.thread = None
        self.messages = queue.Queue()
        self.latest = None
        self.lock = threading.Lock()
        self.events = []
        self.last_draw = 0
        self.last_data = 0
        self.closing = False
        self.phase_data = {}
        self.diagnostics = deque(maxlen=1000)
        self.run_mode = None
        self.session_started = None
        self.last_frame = None
        self.last_invalid_seq = 0
        self.last_com_tick = 0
        self.last_phase_logged = {}
        self.trend = deque(maxlen=1200)
        self.class_names = ['CapBank', 'LoadTransfer', 'Recierre', 'IA', 'Regimen']
        self.regime_name = 'Regimen'
        self.rule_text = (f'Regla: ≥ {V.UMBRAL_EVENTO*100:.0f} % en {V.CONFIRMAR} inferencias seguidas · '
                          f'retención {V.RETENCION_S:g} s')
        self.warned_low = False
        self.selected_stage = None

        ctk.set_appearance_mode('light')
        root.title(f'SV Lab {VERSION} — Supervisión LSTM de Sampled Values')
        # Tamaño según la pantalla (en unidades lógicas: customtkinter aplica la escala de Windows).
        k = T.scale(root)
        sw, sh = root.winfo_screenwidth()/k, root.winfo_screenheight()/k
        root.geometry(f'{int(min(1440, sw-40))}x{int(min(900, sh-90))}')
        root.minsize(1100, 680)
        if sys.platform == 'win32':
            root.after(80, lambda: root.state('zoomed'))
        try:
            root.configure(fg_color=T.BG)
        except tk.TclError:
            root.configure(bg=T.BG)
        try:
            if (ROOT/'svlab.ico').exists():
                root.iconbitmap(str(ROOT/'svlab.ico'))
        except tk.TclError:
            pass
        T.style_ttk(root)

        # Variables de estado y configuración
        self.mode = tk.StringVar(value=MODES[0])
        self.file = tk.StringVar()
        self.case = tk.StringVar()
        self.interface = tk.StringVar(value=V.INTERFAZ)
        self.model = tk.StringVar(value=str(V.MODELO))
        self.ki, self.kv = tk.StringVar(value=str(V.K_I)), tk.StringVar(value=str(V.K_V))
        self.host, self.port = tk.StringVar(value='127.0.0.1'), tk.StringVar(value='502')
        self.modbus = tk.BooleanVar(value=False)
        self.freeze = tk.BooleanVar(value=False)
        self.repeat = tk.BooleanVar(value=False)
        self.config_vars = {'interface': self.interface, 'model': self.model, 'ki': self.ki, 'kv': self.kv,
                            'host': self.host, 'port': self.port}
        self.restore_settings()
        self.status = tk.StringVar(value='Listo · sin conexión al laboratorio')
        self.clock = tk.StringVar()
        self.result = tk.StringVar(value='Sin sesión')
        self.result_sub = tk.StringVar(value='—')
        self.detail = tk.StringVar(value='No hay una clasificación vigente.')
        self.source_label = tk.StringVar(value='Selecciona un caso en «Casos y pruebas» o abre una captura.')
        self.phase_detail = tk.StringVar(value='Pulsa un proceso de la cadena para ver su detalle.')
        self.elapsed = tk.StringVar(value='Sin estimación de inicio.')
        self.packet = tk.StringVar(value='SV: sin datos')
        self.resources = tk.StringVar(value='Comprueba modelo, dataset, dumpcap e interfaces de captura sin iniciar adquisición.')
        self.metrics = tk.StringVar()
        self.probs = tk.StringVar()

        self.build_header()
        self.build_statusbar()
        self.pages = {}
        holder = T.frame(root)
        holder.pack(fill='both', expand=True, padx=12, pady=(10, 8))
        holder.grid_rowconfigure(0, weight=1)
        holder.grid_columnconfigure(0, weight=1)
        for name in PAGES:
            page = T.frame(holder)
            page.grid(row=0, column=0, sticky='nsew')
            self.pages[name] = page
        self.build_monitor(self.pages['Monitor'])
        self.build_cases(self.pages['Casos y pruebas'])
        self.build_history(self.pages['Historial'])
        self.com_panel = ComPanel(self.pages['Puertos COM'], self.log_diagnostic)
        self.build_diagnostic(self.pages['Diagnóstico'])
        self.build_settings(self.pages['Configuración'])
        self.show('Monitor')

        root.protocol('WM_DELETE_WINDOW', self.close)
        threading.Thread(target=self.load_cases, daemon=True).start()
        root.after(100, self.poll)
        root.after(600, lambda: self.preflight(quiet=True))

    # ------------------------------------------------------------------ construcción
    def build_header(self):
        bar = ctk.CTkFrame(self.root, fg_color=T.BAR, corner_radius=0, height=52)
        bar.pack(fill='x')
        bar.pack_propagate(False)
        T.label(bar, 'SV LAB', 20, 'bold', T.ON_DARK).pack(side='left', padx=(16, 8))
        T.label(bar, 'SUPERVISIÓN LSTM · SAMPLED VALUES 9-2LE', 10, 'bold', T.ON_DARK_MUTED).pack(side='left', padx=(0, 18))
        self.nav = ctk.CTkSegmentedButton(
            bar, values=PAGES, command=self.show, height=32, corner_radius=3, border_width=2, font=T.font(12, 'bold'),
            fg_color='#3B4750', selected_color='#D9DEE2', selected_hover_color='#D9DEE2', unselected_color='#3B4750',
            unselected_hover_color='#4B5761', text_color=T.ON_DARK, dynamic_resizing=True)
        self.nav.pack(side='left')
        self.nav.set('Monitor')
        self._paint_nav('Monitor')
        ctk.CTkLabel(bar, textvariable=self.clock, font=T.font(12, mono=True), text_color=T.ON_DARK_MUTED).pack(side='right', padx=16)
        badge = ctk.CTkFrame(bar, fg_color='#3B4750', corner_radius=3)
        badge.pack(side='right', pady=10)
        self.live_lamp = T.Lamp(badge, 12)
        self.live_lamp.pack(side='left', padx=(10, 6), pady=8)
        self.live_badge = ctk.CTkLabel(badge, text='SIN ADQUISICIÓN', font=T.font(11, 'bold'), text_color=T.ON_DARK)
        self.live_badge.pack(side='left', padx=(0, 12))

    def _paint_nav(self, name):
        # El botón seleccionado es claro: su texto debe ser oscuro.
        try:
            for value, btn in self.nav._buttons_dict.items():
                btn.configure(text_color=T.TEXT if value == name else T.ON_DARK)
        except Exception:
            pass

    def build_statusbar(self):
        bar = ctk.CTkFrame(self.root, fg_color=T.BAR, corner_radius=0, height=30)
        bar.pack(fill='x', side='bottom')
        bar.pack_propagate(False)
        ctk.CTkLabel(bar, textvariable=self.status, font=T.font(11, 'bold'), text_color=T.ON_DARK, anchor='w').pack(side='left', padx=14)
        ctk.CTkLabel(bar, textvariable=self.packet, font=T.font(10, mono=True), text_color=T.ON_DARK_MUTED, anchor='e').pack(side='right', padx=14)

    def build_monitor(self, page):
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # Fila 0 · mandos
        bar = T.frame(page)
        bar.grid(row=0, column=0, columnspan=3, sticky='ew')
        T.label(bar, 'FUENTE', 10, 'bold', T.MUTED).pack(side='left', padx=(2, 8))
        self._mode_seg = ctk.CTkSegmentedButton(
            bar, values=MODES, variable=self.mode, height=32, corner_radius=3, border_width=2, font=T.font(12, 'bold'),
            fg_color=T.PANEL_ALT, selected_color=T.HEADER, selected_hover_color=T.HEADER, unselected_color=T.PANEL_ALT,
            unselected_hover_color='#C3C9CE', text_color=T.TEXT)
        self._mode_seg.pack(side='left')
        self.mode.trace_add('write', lambda *a: self._paint_mode())
        self._paint_mode()
        self.startbtn = T.button(bar, '▶  INICIAR', self.start, 'primary', 120)
        self.startbtn.pack(side='left', padx=(14, 6))
        self.stopbtn = T.button(bar, '■  DETENER', self.stop, 'stop', 120, state='disabled')
        self.stopbtn.pack(side='left')
        T.button(bar, 'Abrir captura…', self.choose_file, width=130).pack(side='left', padx=14)
        T.button(bar, 'Guardar gráfica…', self.export_plot, width=140).pack(side='right')
        T.switch(bar, 'Congelar gráfica', self.freeze).pack(side='right', padx=14)
        T.switch(bar, 'Repetir captura', self.repeat).pack(side='right', padx=(14, 0))
        ctk.CTkLabel(page, textvariable=self.source_label, font=T.font(11), text_color=T.MUTED, anchor='w',
                     justify='left').grid(row=1, column=0, columnspan=3, sticky='ew', padx=2, pady=(6, 6))

        # Fila 2 · cadena de procesamiento
        chain = T.Panel(page, 'Cadena de procesamiento', pad=8)
        chain.grid(row=2, column=0, columnspan=3, sticky='ew', pady=(0, 8))
        ctk.CTkLabel(chain.tools, textvariable=self.phase_detail, font=T.font(10), text_color=T.ON_DARK_MUTED,
                     anchor='e').pack(side='right')
        self.stage_boxes = {}
        for i, name in enumerate(STAGES):
            chain.body.grid_columnconfigure(i*2, weight=1, uniform='stage')
            box = ctk.CTkFrame(chain.body, fg_color=T.FIELD, border_color=T.BORDER, border_width=1, corner_radius=2, height=50)
            box.grid(row=0, column=i*2, sticky='ew')
            box.grid_propagate(False)
            box.grid_columnconfigure(1, weight=1)
            lamp = T.Lamp(box, 14)
            lamp.grid(row=0, column=0, rowspan=2, padx=(10, 8), pady=10)
            title = T.label(box, name.upper(), 11, 'bold', T.TEXT, anchor='w', height=16)
            title.grid(row=0, column=1, sticky='sw', pady=(7, 0))
            state = T.label(box, 'EN ESPERA', 10, color=T.MUTED, mono=True, anchor='w', height=14)
            state.grid(row=1, column=1, sticky='nw', pady=(0, 6))
            self.stage_boxes[name] = (box, lamp, state)
            for w in (box, title, state, lamp):
                w.bind('<Button-1>', lambda e, n=name: self.select_stage(n))
            if i < len(STAGES)-1:
                T.label(chain.body, '▸', 14, color=T.MUTED, width=18).grid(row=0, column=i*2+1)
        self.buffer_progress = ctk.CTkProgressBar(self.stage_boxes['Ventana'][0], height=4, corner_radius=0,
                                                  fg_color='#C3C9CE', progress_color=T.NORMAL)
        self.buffer_progress.place(relx=0, rely=1.0, relwidth=1.0, anchor='sw', x=1, y=-1)
        self.buffer_progress.set(0)

        # Fila 3 · izquierda: clase publicada y probabilidades
        left = T.frame(page, width=330)
        left.grid(row=3, column=0, sticky='nsw', padx=(0, 8))
        left.pack_propagate(False)
        pub = T.Panel(left, 'Clase publicada  →  RTAC')
        pub.pack(fill='x')
        self.result_box = ctk.CTkFrame(pub.body, fg_color=T.PANEL_ALT, border_color=T.BORDER, border_width=1, corner_radius=2)
        self.result_box.pack(fill='x')
        self.result_label = ctk.CTkLabel(self.result_box, textvariable=self.result, font=T.font(28, 'bold'),
                                         text_color=T.MUTED, wraplength=290)
        self.result_label.pack(pady=(14, 0), padx=8)
        self.result_sublabel = ctk.CTkLabel(self.result_box, textvariable=self.result_sub, font=T.font(11, mono=True),
                                            text_color=T.MUTED)
        self.result_sublabel.pack(pady=(0, 12))
        ctk.CTkLabel(pub.body, textvariable=self.detail, font=T.font(11), text_color=T.MUTED, wraplength=300,
                     justify='left', anchor='w').pack(fill='x', pady=(8, 0))

        probs = T.Panel(left, 'Probabilidades de la LSTM')
        probs.pack(fill='x', pady=8)
        self.prob_bars, self.prob_labels = [], []
        for name in self.class_names:
            row = T.frame(probs.body)
            row.pack(fill='x', pady=3)
            lab = T.label(row, name, 11, 'bold', T.TEXT, width=92, anchor='w')
            lab.pack(side='left')
            self.prob_labels.append(lab)
            val = tk.StringVar(value='—')
            ctk.CTkLabel(row, textvariable=val, font=T.font(11, mono=True), text_color=T.TEXT, width=58, anchor='e').pack(side='right')
            pb = ctk.CTkProgressBar(row, height=12, corner_radius=1, fg_color='#C3C9CE', progress_color=T.NORMAL)
            pb.pack(side='left', fill='x', expand=True, padx=6)
            pb.set(0)
            self.prob_bars.append((pb, val))

        ev = T.Panel(left, 'Eventos recientes', pad=8)
        ev.pack(fill='both', expand=True)
        ctk.CTkLabel(ev.body, textvariable=self.elapsed, font=T.font(11), text_color=T.MUTED, wraplength=300,
                     justify='left', anchor='w').pack(fill='x', pady=(0, 6))
        holder, self.recent = T.table(ev.body, [('hora', 'Hora', 82), ('clase', 'Publicada', 128), ('t', 't (s)', 70)], height=3)
        holder.pack(fill='both', expand=True)
        self.recent.tag_configure('event', background='#F3E3B5')

        # Fila 3 · centro: formas de onda
        plots = T.Panel(page, 'Formas de onda · última ventana (397 ms)', pad=6)
        plots.grid(row=3, column=1, sticky='nsew')
        self.channel_visible = []
        for name, color in zip(CHANNELS, T.PHASES*2):
            v = tk.BooleanVar(value=True)
            self.channel_visible.append(v)
            cb = T.check(plots.tools, name, v, self.toggle_channels, color)
            cb.configure(text_color=T.ON_DARK)
            cb.pack(side='left', padx=3)
        k = T.scale(page)
        self.fig = Figure(figsize=(8, 5), dpi=round(100*k), facecolor=T.PANEL)
        self.axes = self.fig.subplots(2, 1, sharex=True)
        self.lines = []
        for ax, unit, names in zip(self.axes, ['Corriente (A)', 'Tensión (kV)'], [CHANNELS[:3], CHANNELS[3:]]):
            ax.set_ylabel(unit, color=T.MUTED, fontsize=9)
            ax.grid(True, color='#B4BBC1', linewidth=.6)
            ax.set_facecolor(T.FIELD)
            ax.tick_params(colors=T.MUTED, labelsize=8)
            ax.axhline(0, color='#8B949C', linewidth=.8)
            for spine in ax.spines.values():
                spine.set_color(T.BORDER)
            self.lines.extend([ax.plot([], [], color=c, label=n, linewidth=1.2)[0] for c, n in zip(T.PHASES, names)])
        self.axes[-1].set_xlabel('Tiempo relativo al final de la ventana (ms)', color=T.MUTED, fontsize=9)
        self.fig.subplots_adjust(left=.09, right=.985, top=.975, bottom=.09, hspace=.08)
        self.canvas = FigureCanvasTkAgg(self.fig, master=plots.body)
        self.canvas.get_tk_widget().configure(highlightthickness=0, bg=T.PANEL)
        rms = T.frame(plots.body)
        rms.pack(side='bottom', fill='x', pady=(6, 0))
        self.canvas.get_tk_widget().pack(side='top', fill='both', expand=True)
        T.label(rms, 'RMS', 10, 'bold', T.MUTED, width=36).pack(side='left')
        self.rms_vars = []
        for name, color, unit in zip(CHANNELS, T.PHASES*2, ['A']*3+['kV']*3):
            cell = ctk.CTkFrame(rms, fg_color=T.FIELD, border_color=T.BORDER, border_width=1, corner_radius=2)
            cell.pack(side='left', fill='x', expand=True, padx=2)
            T.label(cell, name, 10, 'bold', color).pack(side='left', padx=(8, 4), pady=3)
            v = tk.StringVar(value='—')
            self.rms_vars.append(v)
            T.label(cell, unit, 10, color=T.MUTED).pack(side='right', padx=(2, 8))
            ctk.CTkLabel(cell, textvariable=v, font=T.font(12, 'bold', mono=True), text_color=T.TEXT, anchor='e').pack(side='right')
        self.rms_text = tk.StringVar()

        # Fila 3 · derecha: medidas
        right = T.Panel(page, 'Medidas', pad=8, width=232)
        right.grid(row=3, column=2, sticky='nse', padx=(8, 0))
        right.pack_propagate(False)
        self.metricvars, self.metriclabels = {}, {}
        for key, caption, unit in [('frequency', 'FRECUENCIA VA', 'Hz'), ('vpu', 'TENSIÓN PICO', 'pu'),
                                   ('calculation', 'CÁLCULO PRE + LSTM', 'ms'), ('latency', 'LLEGADA → PUBLICACIÓN', 'ms'),
                                   ('rate', 'MUESTRAS POR SEGUNDO', '1/s'), ('gaps', 'HUECOS / SALTADAS', ''),
                                   ('session', 'DURACIÓN DE LA SESIÓN', 'min:s')]:
            cell = ctk.CTkFrame(right.body, fg_color=T.FIELD, border_color=T.BORDER, border_width=1, corner_radius=2)
            cell.pack(fill='x', pady=(0, 6))
            T.label(cell, caption, 9, 'bold', T.MUTED, anchor='w', height=14).pack(fill='x', padx=10, pady=(6, 0))
            line = T.frame(cell)
            line.pack(fill='x', padx=10, pady=(0, 5))
            v = tk.StringVar(value='—')
            self.metricvars[key] = v
            lab = ctk.CTkLabel(line, textvariable=v, font=T.font(20, 'bold', mono=True), text_color=T.TEXT, anchor='w', height=26)
            lab.pack(side='left')
            self.metriclabels[key] = lab
            T.label(line, unit, 10, color=T.MUTED, height=26).pack(side='right', pady=(6, 0))

    def _paint_mode(self):
        try:
            for value, btn in self._mode_seg._buttons_dict.items():
                btn.configure(text_color='#FFFFFF' if value == self.mode.get() else T.TEXT)
        except Exception:
            pass

    def build_cases(self, page):
        top = T.Panel(page, 'Reproducir un caso del dataset')
        top.pack(fill='x')
        T.label(top.body, 'Reproduce 2 s de régimen sintético, la ventana real medida por la MU y 2 s de régimen. No ejecuta el Typhoon.',
                12, color=T.MUTED, anchor='w', justify='left').pack(fill='x')
        row = T.frame(top.body)
        row.pack(fill='x', pady=(10, 0))
        self.casebox = ttk.Combobox(row, textvariable=self.case, state='readonly', width=70, height=18)
        self.casebox.pack(side='left')
        T.button(row, '▶  REPRODUCIR EN EL MONITOR', self.play_case, 'primary', 250).pack(side='left', padx=12)
        T.button(row, 'Añadir al plan', lambda: self.plan.insert('end', self.case.get()) if self.case.get() else None,
                 width=130).pack(side='left')

        plan = T.Panel(page, 'Plan de ensayos HIL')
        plan.pack(fill='both', expand=True, pady=(10, 0))
        T.label(plan.body, 'Lista de casos para preparar la sesión de laboratorio. Se exporta como JSON; el control físico de la HIL no está integrado.',
                12, color=T.MUTED, anchor='w', justify='left').pack(fill='x')
        self.plan = tk.Listbox(plan.body, font=T.style_ttk(self.root), bg=T.FIELD, fg=T.TEXT, selectbackground='#B9CEDA',
                               selectforeground=T.TEXT, relief='flat', highlightthickness=1, highlightbackground=T.BORDER,
                               activestyle='none')
        self.plan.pack(fill='both', expand=True, pady=10)
        actions = T.frame(plan.body)
        actions.pack(fill='x')
        T.button(actions, 'Quitar seleccionado', self.remove_case, width=160).pack(side='left')
        T.button(actions, 'Importar plan…', self.import_plan, width=140).pack(side='left', padx=8)
        T.button(actions, 'Exportar plan…', self.export_plan, width=140).pack(side='left')

    def build_history(self, page):
        panel = T.Panel(page, 'Cambios de la clase publicada')
        panel.pack(fill='both', expand=True)
        T.label(panel.body, 'Cada fila es un cambio de la clase publicada con la regla de clasificador_vivo.py (confirmación + retención). '
                'El tiempo de señal cuenta muestras aceptadas. Inicio y retraso estimados son experimentales, no medidas sincronizadas con la HIL.',
                12, color=T.MUTED, anchor='w', justify='left', wraplength=1300).pack(fill='x')
        holder, self.table = T.table(panel.body, [('hora', 'Hora PC', 220), ('clase', 'Clase publicada', 170),
                                                  ('t', 'Detección (s)', 150), ('inicio', 'Inicio est. (s)', 150),
                                                  ('retraso_ms', 'Retraso est. (ms)', 160), ('modelo_ms', 'Modelo (ms)', 140)])
        holder.pack(fill='both', expand=True, pady=10)
        self.table.tag_configure('event', background='#F3E3B5')
        T.button(panel.body, 'Exportar historial CSV…', self.export_events, width=200).pack(anchor='w')

    def build_diagnostic(self, page):
        top = T.Panel(page, 'Recursos de la estación')
        top.pack(fill='x')
        row = T.frame(top.body)
        row.pack(fill='x')
        T.button(row, 'Comprobar recursos e interfaces', self.preflight, 'primary', 250).pack(side='left')
        T.button(row, 'Exportar diagnóstico…', self.export_diagnostics, width=180).pack(side='left', padx=8)
        ctk.CTkLabel(top.body, textvariable=self.resources, font=T.font(11, mono=True), text_color=T.TEXT, anchor='w',
                     justify='left', wraplength=1300).pack(fill='x', pady=(10, 0))
        log = T.Panel(page, 'Registro de transiciones (últimas 1000)')
        log.pack(fill='both', expand=True, pady=(10, 0))
        holder, self.diag_table = T.table(log.body, [('time', 'Hora PC', 170), ('process', 'Proceso', 130),
                                                     ('state', 'Estado', 170), ('detail', 'Detalle', 860)])
        holder.pack(fill='both', expand=True)
        self.diag_table.tag_configure('warn', foreground='#8A5F00')

    def build_settings(self, page):
        page.grid_columnconfigure(0, weight=1, uniform='cfg')
        page.grid_columnconfigure(1, weight=1, uniform='cfg')

        def field(parent, row, text, widget):
            T.label(parent, text, 12, color=T.TEXT, anchor='w').grid(row=row, column=0, sticky='w', pady=6, padx=(0, 12))
            widget.grid(row=row, column=1, sticky='ew', pady=6)
            parent.grid_columnconfigure(1, weight=1)

        cap = T.Panel(page, 'Captura en vivo')
        cap.grid(row=0, column=0, sticky='nsew', padx=(0, 5))
        # Lista llenada con «dumpcap -D»; también admite escribir el nombre.
        self.interface_box = ttk.Combobox(cap.body, textvariable=self.interface, values=[self.interface.get()])
        field(cap.body, 0, 'Adaptador de captura', self.interface_box)
        field(cap.body, 1, 'Escala K_I', T.entry(cap.body, self.ki))
        field(cap.body, 2, 'Escala K_V', T.entry(cap.body, self.kv))
        T.label(cap.body, 'Requiere dumpcap y Npcap, Wireshark cerrado y la MU conectada. La escala de corriente no afecta al modelo '
                '(normalización por ventana); la tensión pico debe quedar cerca de 1 pu.', 11, color=T.MUTED, anchor='w',
                justify='left', wraplength=560).grid(row=3, column=0, columnspan=2, sticky='w', pady=(8, 0))

        mb = T.Panel(page, 'Modbus TCP  →  RTAC')
        mb.grid(row=0, column=1, sticky='nsew', padx=(5, 0))
        field(mb.body, 0, 'Dirección local del servidor', T.entry(mb.body, self.host))
        field(mb.body, 1, 'Puerto', T.entry(mb.body, self.port))
        T.switch(mb.body, 'Publicar al RTAC (en reproducción pide confirmación)', self.modbus).grid(
            row=2, column=0, columnspan=2, sticky='w', pady=8)
        T.label(mb.body, '127.0.0.1 solo acepta conexiones desde este PC. Para el RTAC usa la IP local de la tarjeta correspondiente. '
                'No se cambia el firewall. Modbus se desactiva cada vez que se abre la aplicación.', 11, color=T.MUTED,
                anchor='w', justify='left', wraplength=560).grid(row=3, column=0, columnspan=2, sticky='w')

        mod = T.Panel(page, 'Modelo y reglas')
        mod.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(10, 0))
        field(mod.body, 0, 'Carpeta del modelo', T.entry(mod.body, self.model))
        T.label(mod.body, f'{self.rule_text}. Paso entre inferencias {V.PASO_MS:g} ms · sin SV tras {V.SV_TIMEOUT_MS:g} ms · '
                f'vigilante {V.VIGILANTE_S:g} s. Estos parámetros y la regla de publicación vienen de clasificador_vivo\\config_vivo.py, sin editar.',
                11, color=T.MUTED, anchor='w', justify='left', wraplength=1250).grid(row=1, column=0, columnspan=2, sticky='w', pady=(6, 0))
        actions = T.frame(page)
        actions.grid(row=2, column=0, columnspan=2, sticky='w', pady=12)
        T.button(actions, 'Guardar configuración', self.save_settings, 'primary', 200).pack(side='left')
        T.button(actions, 'Abrir carpeta de resultados', lambda: os.startfile(str(ROOT)), width=220).pack(side='left', padx=8)

    # ------------------------------------------------------------------ presentación
    def show(self, name):
        self.pages[name].tkraise()
        self.nav.set(name)
        self._paint_nav(name)

    def show_result(self, text, kind='idle', sub=None):
        self.result.set(text)
        if sub is not None:
            self.result_sub.set(sub)
        bg, fg = RESULT_STYLE[kind]
        self.result_box.configure(fg_color=bg)
        self.result_label.configure(text_color=fg)
        self.result_sublabel.configure(text_color=fg)

    def set_stage(self, name, state, kind):
        box, lamp, label = self.stage_boxes[name]
        lamp.set(kind)
        label.configure(text=state)

    def select_stage(self, name):
        self.selected_stage = name
        for n, (box, lamp, label) in self.stage_boxes.items():
            box.configure(border_color=T.TEXT if n == name else T.BORDER, border_width=2 if n == name else 1)
        self.phase_detail.set(name+': '+self.phase_data.get(name, {}).get('detail', 'pendiente de iniciar la sesión.'))

    def phase_selected(self, event=None):
        if self.selected_stage:
            self.select_stage(self.selected_stage)

    def toggle_channels(self):
        for line, v in zip(self.lines, self.channel_visible):
            line.set_visible(v.get())
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ configuración y diagnóstico
    def restore_settings(self):
        try:
            saved = json.loads((ROOT/'configuracion_app.json').read_text(encoding='utf-8'))
            for key, var in self.config_vars.items():
                if isinstance(saved.get(key), str):
                    var.set(saved[key])
        except (OSError, ValueError):
            pass

    def save_settings(self):
        try:
            target = ROOT/'configuracion_app.json'
            temp = target.with_suffix('.tmp')
            temp.write_text(json.dumps({k: v.get() for k, v in self.config_vars.items()}, indent=2, ensure_ascii=False), encoding='utf-8')
            temp.replace(target)
            self.status.set('Configuración guardada. Modbus permanece desactivado al abrir la aplicación.')
        except OSError as e:
            messagebox.showerror('Configuración', str(e))

    def log_diagnostic(self, process, state, detail):
        item = dict(hora=datetime.now().isoformat(timespec='seconds'), proceso=process, estado=state, detalle=detail)
        self.diagnostics.append(item)
        kind = STATE_KIND.get(state, 'idle')
        tag = ('error',) if 'ERROR' in state or kind == 'error' else ('warn',) if kind == 'warn' else ()
        self.diag_table.insert('', 'end', values=list(item.values()), tags=tag)
        children = self.diag_table.get_children()
        if len(children) > 1000:
            self.diag_table.delete(children[0])
        self.diag_table.see(self.diag_table.get_children()[-1])

    def apply_phase(self, d):
        name, state, detail = d['phase'], d['state'], d['detail']
        self.phase_data[name] = d
        if name == 'Adquisición' and state in ['ABRIENDO', 'ESPERANDO']:
            self.show_result('Abriendo fuente' if state == 'ABRIENDO' else 'Esperando primer bloque', 'busy', '—')
            self.detail.set(detail)
        elif name == 'Ventana' and state in ['LLENANDO', 'RECONSTRUYENDO']:
            self.show_result('Llenando ventana' if state == 'LLENANDO' else 'Reconstruyendo ventana', 'busy', '—')
            self.detail.set(detail)
        if name in self.stage_boxes:
            self.set_stage(name, state, STATE_KIND.get(state, 'idle'))
        if d.get('progress') is not None:
            self.buffer_progress.set(max(0., min(1., d['progress'])))
        if self.last_phase_logged.get(name) != state:
            # Los ciclos normales LISTA/PROCESANDO de la LSTM no llenan el diagnóstico.
            if name != 'LSTM' or state not in ['LISTA', 'PROCESANDO'] or name not in self.last_phase_logged:
                self.log_diagnostic(name, state, detail)
            self.last_phase_logged[name] = state
        if self.selected_stage == name:
            self.phase_detail.set(name+': '+detail)
        elif self.selected_stage is None and state in ['LLENANDO', 'RECONSTRUYENDO', 'SIN DATOS', 'ERROR', 'EN CURSO', 'ATRASO']:
            self.phase_detail.set(name+': '+detail)

    def preflight(self, quiet=False):
        if not quiet:
            self.resources.set('Comprobando recursos e interfaces…')
        model_path = self.model.get()

        def check():
            results = []
            for name, path in [('Modelo', Path(model_path)/'modelo.keras'), ('Normalización', Path(model_path)/'normalizacion.json'),
                               ('Dataset', V.DATASET_NPZ), ('dumpcap', V.DUMPCAP)]:
                results.append(name+(': disponible' if path.is_file() else ': NO ENCONTRADO'))
            if V.DUMPCAP.is_file():
                try:
                    p = subprocess.run([str(V.DUMPCAP), '-D'], capture_output=True, text=True, encoding='utf-8', errors='replace',
                                       timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    listing = p.stdout.strip() or p.stderr.strip()
                    names = [m.group(1) for m in re.finditer(r'^\d+\.\s+\S+\s+\((.+)\)\s*$', listing, re.M)]
                    results.append('Interfaces de captura:\n'+(listing or 'Ninguna'))
                    self.messages.put({'interfaces': names})
                except Exception as e:
                    results.append('No se pudieron consultar interfaces: '+str(e))
            self.messages.put({'resources': '\n'.join(results), 'quiet': quiet})
        threading.Thread(target=check, daemon=True).start()

    def export_diagnostics(self):
        path = filedialog.asksaveasfilename(defaultextension='.json', initialfile='diagnostico_sv_lab.json')
        if path:
            try:
                Path(path).write_text(json.dumps({'version': VERSION, 'recursos': self.resources.get(), 'transiciones': list(self.diagnostics),
                                                  'com': self.com_panel.manager.snapshots()}, ensure_ascii=False, indent=2), encoding='utf-8')
            except OSError as e:
                messagebox.showerror('Exportar diagnóstico', str(e))

    def export_plot(self):
        if self.last_frame is None:
            self.status.set('Primero adquiere o reproduce una ventana de señales.')
            return
        path = filedialog.asksaveasfilename(defaultextension='.png', initialfile='senales_sv.png', filetypes=[('Imagen PNG', '*.png')])
        if path:
            try:
                self.fig.savefig(path, dpi=180, facecolor=self.fig.get_facecolor())
            except OSError as e:
                messagebox.showerror('Exportar gráfica', str(e))

    # ------------------------------------------------------------------ plan y casos
    def import_plan(self):
        path = filedialog.askopenfilename(filetypes=[('Plan JSON', '*.json')])
        if not path:
            return
        try:
            plan = json.loads(Path(path).read_text(encoding='utf-8'))
            cases = plan['casos']
            if not isinstance(cases, list) or len(cases) > 1000 or not all(isinstance(c, str) and len(c) < 300 for c in cases):
                raise ValueError('Lista de casos no válida (máximo 1000).')
            self.plan.delete(0, 'end')
            for case in cases:
                self.plan.insert('end', case)
        except (OSError, ValueError, KeyError, TypeError) as e:
            messagebox.showerror('Importar plan', str(e))

    def remove_case(self):
        for i in reversed(self.plan.curselection()):
            self.plan.delete(i)

    def export_plan(self):
        p = filedialog.asksaveasfilename(defaultextension='.json', initialfile='plan_hil.json')
        if p:
            try:
                Path(p).write_text(json.dumps({'tipo': 'plan_no_ejecutado', 'casos': list(self.plan.get(0, 'end'))}, indent=2,
                                              ensure_ascii=False), encoding='utf-8')
            except OSError as e:
                messagebox.showerror('Exportar plan', str(e))

    def export_events(self):
        p = filedialog.asksaveasfilename(defaultextension='.csv', initialfile='eventos.csv')
        if p:
            try:
                with open(p, 'w', newline='', encoding='utf-8-sig') as f:
                    w = csv.DictWriter(f, fieldnames=['hora', 'clase', 't', 'inicio', 'retraso_ms', 'modelo_ms'])
                    w.writeheader()
                    w.writerows(self.events)
            except OSError as e:
                messagebox.showerror('Exportar historial', str(e))

    def load_cases(self):
        try:
            self.messages.put({'cases': catalogo()})
        except Exception as e:
            self.messages.put({'catalog_error': str(e)})

    def receive(self, data):
        if 'wave' in data:
            with self.lock:
                self.latest = data
        else:
            self.messages.put(data)

    def choose_file(self):
        name = filedialog.askopenfilename(filetypes=[('Captura SV PCAPNG', '*.pcapng')])
        if name:
            self.file.set(name)
            self.mode.set('Captura PCAPNG')
            self.source_label.set(name)

    def play_case(self):
        self.mode.set('Caso del dataset')
        self.show('Monitor')
        self.start()

    # ------------------------------------------------------------------ sesión
    def start(self):
        if self.thread and self.thread.is_alive():
            return
        mode = self.mode.get()
        if mode == 'Captura PCAPNG' and not Path(self.file.get()).is_file():
            messagebox.showinfo('Captura requerida', 'Abre un archivo PCAPNG.')
            return
        if mode == 'Caso del dataset' and not self.case.get():
            messagebox.showinfo('Caso requerido', 'Selecciona un caso en «Casos y pruebas».')
            return
        try:
            ki, kv = float(self.ki.get()), float(self.kv.get())
            if not np.isfinite([ki, kv]).all() or min(ki, kv) <= 0:
                raise ValueError()
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError()
        except ValueError:
            messagebox.showerror('Configuración', 'Las escalas deben ser positivas y el puerto debe estar entre 1 y 65535.')
            return
        model = self.model.get().strip().strip('"')
        if not model or not (Path(model)/'modelo.keras').is_file():
            default = str(V.MODELO)
            if (Path(default)/'modelo.keras').is_file():
                self.log_diagnostic('Configuración', 'AVISO', f"La carpeta del modelo {'estaba vacía' if not model else 'no tiene modelo.keras: '+model}. "
                                    f'Se restableció la de config_vivo.py: {default}')
                self.status.set('Carpeta del modelo restablecida a la de config_vivo.py')
                model = default
                self.model.set(default)
            else:
                messagebox.showerror('Modelo', f'No se encuentra modelo.keras en:\n{model or "(campo vacío)"}\n\nni en la carpeta de config_vivo.py:\n{default}\n\n'
                                     'Corrige «Carpeta del modelo» en Configuración.')
                return
        config = dict(mode=mode, file=self.file.get(), case=self.case.get(), interface=self.interface.get(), model=model,
                      ki=ki, kv=kv, modbus=self.modbus.get(), host=self.host.get(), port=port,
                      repeat=40 if self.repeat.get() and mode == 'Captura PCAPNG' else 1)
        if config['modbus'] and mode != 'Ethernet en vivo':
            if not messagebox.askyesno('Modbus', 'Vas a publicar por Modbus una REPRODUCCIÓN (no una captura en vivo).\n\n'
                                       'Sirve para la prueba del enlace con el RTAC (checklist, paso 6), pero el RTAC verá clases '
                                       'que no vienen de la MU.\n\n¿Continuar?'):
                return
        self.last_data = 0
        self.last_invalid_seq = 0
        self.run_mode = mode
        self.session_started = time.monotonic()
        self.trend.clear()
        self.last_phase_logged.clear()
        self.phase_data.clear()
        for name in STAGES:
            self.set_stage(name, 'EN ESPERA', 'idle')
        self.buffer_progress.set(0)
        self.last_frame = None
        self.warned_low = False
        for line in self.lines:
            line.set_data([], [])
        self.canvas.draw_idle()
        for v in self.metricvars.values():
            v.set('—')
        for v in self.rms_vars:
            v.set('—')
        for pb, val in self.prob_bars:
            pb.set(0)
            val.set('—')
        self.metriclabels['vpu'].configure(text_color=T.TEXT)
        self.elapsed.set('Pendiente de señales suficientes.')
        self.log_diagnostic('Sesión', 'INICIANDO', mode)
        with self.lock:
            self.latest = None
        self.motor = Motor(config, self.receive)
        self.thread = threading.Thread(target=self.motor.run, daemon=True)
        self.startbtn.configure(state='disabled')
        self.stopbtn.configure(state='normal')
        self.show_result('Cargando…', 'busy', '—')
        self.detail.set('Inicializando el modelo entrenado.')
        self.source_label.set(mode+' · '+(self.case.get() if mode == 'Caso del dataset' else self.file.get()+('  ·  en bucle (40 vueltas, ~4 min)' if config['repeat'] > 1 else '') if mode == 'Captura PCAPNG'
                                          else self.interface.get()+'  ·  Deja cada caso más de 2 s: el arranque de la señal se publica como Recierre durante ~1 s.'))
        self.thread.start()

    def stop(self):
        if self.motor:
            self.motor.stop.set()
        self.show_result('Deteniendo…', 'busy', '—')
        self.stopbtn.configure(state='disabled')
        self.detail.set('Cerrando fuente, invalidando Modbus y guardando registro.')

    def close(self):
        self.closing = True
        self.stop()
        self.com_panel.manager.stop_all()
        self.wait_close()

    def wait_close(self):
        if (self.thread and self.thread.is_alive()) or self.com_panel.manager.active():
            self.root.after(150, self.wait_close)
        else:
            self.root.destroy()

    # ------------------------------------------------------------------ lazo de la interfaz
    def poll(self):
        try:
            while True:
                d = self.messages.get_nowait()
                if 'phase' in d:
                    self.apply_phase(d)
                if 'resources' in d:
                    self.resources.set(d['resources'])
                    if not d.get('quiet'):
                        self.log_diagnostic('Recursos', 'COMPROBADO', d['resources'])
                if 'interfaces' in d:
                    self.interface_box['values'] = d['interfaces'] or [self.interface.get()]
                    if d['interfaces'] and self.interface.get() not in d['interfaces']:
                        self.log_diagnostic('Adaptador', 'AVISO', f"«{self.interface.get()}» no aparece en dumpcap. Disponibles: "
                                            f"{', '.join(d['interfaces'])}. Elige el adaptador en Configuración antes de capturar en vivo.")
                if 'classes' in d:
                    self.class_names = list(d['classes'])
                    self.regime_name = d.get('regime', self.regime_name)
                    for lab, name in zip(self.prob_labels, self.class_names):
                        lab.configure(text=name)
                if 'warning' in d:
                    self.status.set('AVISO · '+d['warning'])
                if 'cases' in d:
                    self.casebox['values'] = d['cases']
                    if d['cases']:
                        self.case.set(d['cases'][0])
                if 'catalog_error' in d:
                    self.status.set('Dataset no disponible: '+d['catalog_error'])
                if 'status' in d:
                    self.status.set(d['status'])
                if d.get('valid') is False:
                    self.last_invalid_seq = max(self.last_invalid_seq, d.get('seq', 0))
                    self.last_data = 0
                    status = d.get('status', 'Esperando datos')
                    title, kind = (('Cargando modelo', 'busy') if 'Cargando' in status else ('Esperando SV', 'invalid') if 'Sin SV' in status
                                   else ('Recuperando datos', 'invalid') if 'Reconstruyendo' in status else ('Señal inválida', 'alarm') if 'nula' in status
                                   else ('Procesamiento atrasado', 'invalid') if 'atrasad' in status else ('Sesión finalizada', 'idle') if d.get('done')
                                   else ('Error de sesión', 'alarm') if 'error' in d else ('En espera', 'idle'))
                    self.show_result(title, kind, '—')
                    self.detail.set(status)
                if 'event' in d:
                    e = d['event']
                    self.events.append(e)
                    if len(self.events) > 10000:
                        del self.events[:1000]
                    is_event = e['clase'] not in (self.regime_name, 'Sin resultado')
                    self.table.insert('', 'end', tags=('event',) if is_event else (),
                                      values=[e['hora'], e['clase']]+['—' if e[k] is None else f'{e[k]:.3f}' for k in ['t', 'inicio', 'retraso_ms', 'modelo_ms']])
                    self.recent.insert('', 0, tags=('event',) if is_event else (), values=[e['hora'][11:19], e['clase'], f"{e['t']:.2f}"])
                    if len(self.recent.get_children()) > 30:
                        self.recent.delete(self.recent.get_children()[-1])
                    if len(self.table.get_children()) > 5000:
                        self.table.delete(self.table.get_children()[0])
                if 'error' in d:
                    self.log_diagnostic('Motor', 'ERROR', d['error'])
                    self.detail.set(d['error'])
                if d.get('done'):
                    with self.lock:
                        self.latest = None
                    self.startbtn.configure(state='normal')
                    self.stopbtn.configure(state='disabled')
                    self.session_started = None
                    if d.get('failed'):
                        self.show_result('Error de sesión', 'alarm', '—')
                    for name in ['Adquisición', 'Ventana', 'LSTM', 'Decisión', 'Modbus']:
                        self.set_stage(name, 'DETENIDO', 'idle')
                    self.buffer_progress.set(0)
                    self.log_diagnostic('Sesión', 'ERROR' if d.get('failed') else 'FINALIZADA', d.get('status', ''))
                if 'log' in d:
                    self.logpath = d['log']
        except queue.Empty:
            pass
        with self.lock:
            d, self.latest = self.latest, None
        if d and d.get('seq', 1) > self.last_invalid_seq:
            self.show_frame(d)
        if self.last_data and time.monotonic()-self.last_data > .5:
            self.show_result('Esperando actualización', 'invalid', '—')
            self.detail.set('Más de 500 ms sin una inferencia reciente. Revisa la cadena de procesamiento.')
            self.last_data = 0
        now = time.monotonic()
        self.clock.set(datetime.now().strftime('%d/%m/%Y  %H:%M:%S'))
        active = self.thread is not None and self.thread.is_alive()
        if active and self.run_mode == 'Ethernet en vivo':
            text, kind = (('EN VIVO · SV RECIBIDOS', 'ok') if self.last_data and now-self.last_data < .5
                          else ('EN VIVO · INICIALIZANDO', 'busy') if self.phase_data.get('Modelo', {}).get('state') != 'LISTO'
                          else ('EN VIVO · ESPERANDO SV', 'warn'))
        elif active:
            text, kind = 'REPRODUCCIÓN', 'ok'
        else:
            text, kind = 'SIN ADQUISICIÓN', 'idle'
        self.live_badge.configure(text=text)
        self.live_lamp.set(kind)
        if self.session_started:
            seconds = int(now-self.session_started)
            self.metricvars['session'].set(f'{seconds//60:02d}:{seconds%60:02d}')
        if now-self.last_com_tick > .5:
            self.com_panel.tick()
            self.last_com_tick = now
        if not self.closing:
            self.root.after(100, self.poll)

    def show_frame(self, d):
        self.last_data = time.monotonic()
        self.last_frame = d
        self.status.set(d['status'])
        published = d.get('published', 0)
        name = d['confirmed']
        kind = 'invalid' if published < 0 else 'normal' if name == self.regime_name else 'event'
        sub = 'Modbus −1 · sin resultado' if published < 0 else f"Modbus {published} · {d.get('conf', 0)*100:.1f} %"
        self.show_result(name.upper(), kind, sub)
        low = '\n⚠ Tensión < 0,1 pu: sin señal. La clase publicada no es fiable.' if d.get('low_signal') else ''
        self.detail.set(f"Clase cruda: {d['raw_class']} ({d.get('raw_prob', 0)*100:.1f} %)\n{self.rule_text}{low}")
        if d.get('low_signal') and not self.warned_low:
            self.warned_low = True
            self.log_diagnostic('Señal', 'AVISO', 'Tensión pico < 0,1 pu: la MU envía ceros o no hay señal. El modelo responde una clase sin que sea un resultado válido.')
        self.metricvars['frequency'].set('—' if d['freq'] is None else f"{d['freq']:.2f}")
        self.metricvars['calculation'].set(f"{d['pre']+d['calc']:.1f}")
        self.metricvars['latency'].set(f"{d['age']:.1f}")
        self.metricvars['gaps'].set(f"{d['gaps']} / {d.get('skipped', 0)}")
        v_pu = d.get('v_pu')
        self.metricvars['vpu'].set('—' if v_pu is None else f'{v_pu:.2f}')
        if v_pu is not None:
            self.metriclabels['vpu'].configure(text_color=T.ALARM if v_pu < .1 else '#8A5F00' if not .5 < v_pu < 2 else T.TEXT)
        self.metriclabels['gaps'].configure(text_color='#8A5F00' if d['gaps'] or d.get('skipped') else T.TEXT)
        self.trend.append((self.last_data, d['samples']))
        older = next((p for p in reversed(self.trend) if self.last_data-p[0] >= 1), None)
        if older:
            self.metricvars['rate'].set(f"{(d['samples']-older[1])/(self.last_data-older[0]):,.0f}")
        if 'rms' in d:
            for i, (var, value) in enumerate(zip(self.rms_vars, d['rms'])):
                var.set(f'{value:,.1f}' if i < 3 else f'{value/1000:,.1f}')
        top = int(np.argmax(d['probs']))
        for i, ((bar, var), p) in enumerate(zip(self.prob_bars, d['probs'])):
            bar.set(max(0., min(1., p)))
            bar.configure(progress_color=T.NORMAL if i == top else '#7A8791')
            var.set(f'{p*100:.1f} %')
        self.elapsed.set('Sin estimación de inicio del último evento.' if d['onset'] is None else
                         f"Inicio estimado (heurística): t = {d['onset']:.3f} s · hace {d['t']-d['onset']:.3f} s de señal")
        s = d['summary']
        self.packet.set(f"svID {', '.join(str(v) for v in s['svids']) or 'dataset'} · APPID {', '.join(s['appids']) or '—'} · smpCnt {d['count']} · "
                        f"muestras {d['samples']} · perdidas {d.get('lost', 0)} · calidad≠0 {s['muestras_calidad_no_cero']} · publicaciones {d.get('n_pub', '—')}"
                        + ('' if d.get('modbus_requests') is None else f" · peticiones Modbus {d['modbus_requests']}"))
        if not self.freeze.get() and time.monotonic()-self.last_draw > .18:
            y = d['wave']
            t = (np.arange(len(y))*4-(len(y)-1)*4)/4.8
            for i, line in enumerate(self.lines):
                line.set_data(t, y[:, i] if i < 3 else y[:, i]/1000)
            for ax in self.axes:
                ax.relim(visible_only=True)
                ax.autoscale_view()
            self.canvas.draw_idle()
            self.last_draw = time.monotonic()


def main():
    try:
        root = ctk.CTk()
        App(root)
    except Exception:
        # Con pythonw no hay consola: el fallo de arranque se guarda y se muestra.
        import traceback
        text = traceback.format_exc()
        try:
            (ROOT/'error_arranque.log').write_text(text, encoding='utf-8')
        except OSError:
            pass
        try:
            messagebox.showerror('SV Lab no pudo abrir', text[-1500:]+'\n\nLa versión anterior está en la carpeta version_3.')
        except Exception:
            pass
        raise
    root.mainloop()


if __name__ == '__main__':
    main()
