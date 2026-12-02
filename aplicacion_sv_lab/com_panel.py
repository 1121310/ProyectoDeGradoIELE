"""Pestaña de puertos COM: observación de RX serial (diagnóstico independiente de los SV)."""
import csv
import time
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import customtkinter as ctk
import tema as T
from serial_monitor import SerialManager, enumerate_ports


class ComPanel:
    def __init__(self, parent, notify):
        self.parent, self.notify = parent, notify
        self.manager = SerialManager()
        self.ports = {}
        self.scan_result = None
        self.scanning = False
        self.last_scan = 0
        self.baud = tk.StringVar(value='9600')
        self.bits = tk.StringVar(value='8')
        self.parity = tk.StringVar(value='N')
        self.stopbits = tk.StringVar(value='1')
        self.message = tk.StringVar(value='Buscando puertos COM instalados…')

        top = T.Panel(parent, 'Puertos COM · recepción serial')
        top.pack(fill='both', expand=True)
        toolbar = T.frame(top.body)
        toolbar.pack(fill='x')
        for label, var, values, width in [('Baudios', self.baud, ['9600', '19200', '38400', '57600', '115200', '230400'], 9),
                                          ('Bits', self.bits, ['7', '8'], 3), ('Paridad', self.parity, ['N', 'E', 'O'], 3),
                                          ('Stop', self.stopbits, ['1', '2'], 3)]:
            T.label(toolbar, label.upper(), 10, 'bold', T.MUTED).pack(side='left', padx=(0, 6))
            ttk.Combobox(toolbar, textvariable=var, values=values, width=width, state='readonly').pack(side='left', padx=(0, 14))
        T.button(toolbar, 'Observar seleccionados', self.observe, 'primary', 190).pack(side='left', padx=4)
        T.button(toolbar, 'Detener RX', self.stop, 'stop', 110).pack(side='left', padx=4)
        T.button(toolbar, 'Exportar estado CSV…', self.export, width=170).pack(side='right')
        T.button(toolbar, 'Actualizar inventario', self.scan, width=170).pack(side='right', padx=8)
        ctk.CTkLabel(top.body, textvariable=self.message, font=T.font(11), text_color=T.MUTED, anchor='w').pack(fill='x', pady=(8, 4))
        holder, self.table = T.table(top.body, [('port', 'Puerto', 90), ('description', 'Dispositivo', 330),
                                                ('state', 'Estado de recepción', 240), ('total', 'Bytes RX', 120),
                                                ('rate', 'Bytes/s', 110), ('last', 'Último RX', 120)],
                                     height=9, selectmode='extended')
        holder.pack(fill='both', expand=True)
        self.table.bind('<<TreeviewSelect>>', lambda e: self.preview())

        low = T.Panel(parent, 'Últimos 128 bytes del puerto seleccionado')
        low.pack(fill='x', pady=(10, 0))
        self.content = tk.Text(low.body, height=5, wrap='word', bg=T.FIELD, fg=T.TEXT, insertbackground=T.TEXT,
                               font=(T.MONO, max(8, round(10*T.scale(parent)))), relief='flat', padx=10, pady=8,
                               highlightthickness=1, highlightbackground=T.BORDER, state='disabled')
        self.content.pack(fill='x')
        T.label(low.body, 'Observar abre y ocupa el puerto; no se envían comandos. Los Sampled Values entran por Ethernet: '
                'esta pestaña es un diagnóstico independiente.', 11, color=T.MUTED, anchor='w', justify='left').pack(fill='x', pady=(8, 0))
        self.scan()

    def scan(self):
        if self.scanning:
            return
        self.scanning = True

        def work():
            try:
                self.scan_result = (enumerate_ports(), None)
            except Exception as e:
                self.scan_result = ([], str(e))
        threading.Thread(target=work, daemon=True).start()

    def observe(self):
        selected = self.table.selection()
        if not selected:
            self.message.set('Selecciona al menos un puerto de la tabla.')
            return
        try:
            for port in selected:
                self.manager.observe(port, baud=int(self.baud.get()), bits=int(self.bits.get()), parity=self.parity.get(),
                                     stopbits=int(self.stopbits.get()))
                self.notify('COM', 'ABRIENDO', f'{port} · {self.baud.get()} {self.bits.get()}{self.parity.get()}{self.stopbits.get()}')
        except Exception as e:
            messagebox.showerror('Puerto COM', str(e))

    def stop(self):
        self.manager.stop_all()
        self.notify('COM', 'DETENIENDO', 'Se solicitó cerrar la observación serial.')

    def tick(self):
        now = time.monotonic()
        if self.scan_result is not None:
            ports, error = self.scan_result
            self.scan_result = None
            self.scanning = False
            self.last_scan = now
            self.ports = {p['port']: p for p in ports}
            if error:
                self.message.set('No se pudo enumerar: '+error)
            else:
                self.message.set(f'{len(ports)} puertos detectados. «Detectado» no implica recepción de datos. Inventario automático cada 3 s.'
                                 if ports else 'No se detectan puertos COM. Conecta un adaptador serial; el inventario se actualiza cada 3 s.')
        if now-self.last_scan > 3 and not self.scanning:
            self.scan()
        states = self.manager.snapshots()
        allports = sorted(set(self.ports) | set(states))
        for iid in self.table.get_children():
            if iid not in allports:
                self.table.delete(iid)
        for port in allports:
            s = states.get(port, {})
            text = s.get('state', 'DETECTADO · SIN OBSERVAR')
            if port not in self.ports:
                text = 'DESCONECTADO · '+text
            last = s.get('last')
            values = [port, self.ports.get(port, {}).get('description', 'No presente'), text, s.get('total', 0),
                      f"{s.get('rate', 0):.0f}", '—' if last is None else f'{now-last:.1f} s']
            tags = ('error',) if s.get('error') else ('active',) if text == 'RECIBIENDO' else ()
            if self.table.exists(port):
                self.table.item(port, values=values, tags=tags)
            else:
                self.table.insert('', 'end', iid=port, values=values, tags=tags)
        self.preview()

    def preview(self):
        selected = self.table.selection()
        if not selected:
            return
        port = selected[0]
        s = self.manager.snapshots().get(port, {})
        text = port+' · '+self.ports.get(port, {}).get('hwid', '')+'\n'
        text += s.get('error', '') or ('HEX  '+s.get('hex', '—')+'\nASCII  '+s.get('preview', '—'))
        if self.content.get('1.0', 'end-1c') != text:
            self.content.config(state='normal')
            self.content.delete('1.0', 'end')
            self.content.insert('1.0', text)
            self.content.config(state='disabled')

    def export(self):
        p = filedialog.asksaveasfilename(defaultextension='.csv', initialfile='estado_com.csv')
        if p:
            with open(p, 'w', newline='', encoding='utf-8-sig') as f:
                w = csv.writer(f)
                w.writerow(['Puerto', 'Dispositivo', 'Estado', 'Bytes_RX', 'Bytes_s', 'Ultimo_RX'])
                for iid in self.table.get_children():
                    w.writerow(self.table.item(iid, 'values'))
