"""Observación de RX serial. Nunca escribe bytes a los equipos."""
import sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent/'vendor'))
import threading
import time
from collections import deque
import serial
from serial.tools import list_ports


def enumerate_ports():
    return [dict(port=p.device, description=p.description, hwid=p.hwid)
            for p in sorted(list_ports.comports())]


class SerialReceiver:
    def __init__(self, port, baud=9600, bits=8, parity='N', stopbits=1, factory=None):
        self.port = port
        self.settings = dict(baudrate=baud, bytesize=bits, parity=parity, stopbits=stopbits)
        self.factory = factory or serial.Serial
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.data = dict(port=port, state='ABRIENDO', total=0, rate=0., last=None, error='', preview='', hex='')
        self.history = deque(maxlen=120)
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        handle = None
        total = period = 0
        last = None
        start = tick = time.monotonic()
        recent = bytearray()
        try:
            handle = self.factory(port=None, timeout=.1, write_timeout=.1, **self.settings)
            handle.dtr = False
            handle.rts = False
            handle.port = self.port
            handle.open()
            while not self.stop.is_set():
                block = handle.read(min(max(handle.in_waiting, 1), 4096))
                now = time.monotonic()
                if block:
                    last = now
                    total += len(block)
                    period += len(block)
                    recent.extend(block)
                    del recent[:-128]
                if now-tick >= .25:
                    rate = period/(now-tick)
                    state = 'RECIBIENDO' if last is not None and now-last<1 else 'SIN RX RECIENTE' if last is not None else 'ABIERTO · ESPERANDO RX'
                    with self.lock:
                        self.data.update(state=state,total=total,rate=rate,last=last,
                                         preview=''.join(chr(b) if 32<=b<127 else '.' for b in recent),hex=recent.hex(' ').upper())
                        self.history.append((now, rate))
                    tick, period = now, 0
        except Exception as exc:
            with self.lock:
                self.data.update(state='ERROR / NO DISPONIBLE',error=str(exc),rate=0.)
        finally:
            if handle is not None:
                try: handle.close()
                except Exception: pass
            with self.lock:
                if not self.data['error']:
                    self.data.update(state='OBSERVACIÓN DETENIDA',rate=0.,total=total,last=last)

    def snapshot(self):
        with self.lock:
            return dict(self.data)


class SerialManager:
    def __init__(self):
        self.receivers = {}

    def observe(self, port, **settings):
        old = self.receivers.get(port)
        if old and old.thread.is_alive():
            return
        if sum(r.thread.is_alive() for r in self.receivers.values())>=16:
            raise ValueError('Se admiten hasta 16 puertos observados simultáneamente.')
        r = SerialReceiver(port, **settings)
        self.receivers[port] = r
        r.thread.start()

    def stop_all(self):
        for r in self.receivers.values(): r.stop.set()

    def active(self):
        return any(r.thread.is_alive() for r in self.receivers.values())

    def snapshots(self):
        return {port:r.snapshot() for port,r in self.receivers.items()}
