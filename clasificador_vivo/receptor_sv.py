"""
receptor_sv.py — Receptor de Sampled Values IEC 61850-9-2LE con tres fuentes.

    FuenteVivo     dumpcap -i "Ethernet 4" -w -  → tubería → lector pcapng incremental
    FuentePcap     reproduce un .pcapng de Capturas_SV\\<Evento>\\
    FuenteDataset  señal continua construida con ventanas de dataset_total.npz

Las tres entregan lo mismo por `fuente.cola`: bloques (smpCnt, x, t_llegada) con
x de forma (n, 6) float32 en el orden IA IB IC VA VB VC y en LAS UNIDADES DEL .npz
(primarios según la MU, sin la corrección 0,300 / 3,372; esa la aplica inferencia.py
igual que datos_sv.cargar). Al terminar entregan None.

La decodificación es la de `leer_sv` de pipeline_hil.py (copiada, no importada, porque
ese archivo lee el .pcapng entero). De `procesar` NO se usa lo propio del bucle de la
HIL: la correlación con lo inyectado ni el recorte por repeticiones.
"""
from __future__ import annotations

import csv
import queue
import struct
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

import config_vivo as V


# ==========================================================================
# Decodificación de una trama 9-2LE
# ==========================================================================
def _tlv(b, j):
    t = b[j]; L = b[j + 1]; j += 2
    if L & 0x80:
        k = L & 0x7F; L = int.from_bytes(b[j:j + k], "big"); j += k
    return t, j, L


def decodificar(fr: bytes):
    """Trama Ethernet → (APPID, [(svID, smpCnt, valores[8], calidad[8]), ...]) o None si no es SV."""
    et, off = int.from_bytes(fr[12:14], "big"), 14
    if et == 0x8100:                                   # etiqueta VLAN
        et, off = int.from_bytes(fr[16:18], "big"), 18
    if et != 0x88BA:
        return None
    appid = int.from_bytes(fr[off:off + 2], "big")
    ap = fr[off + 8:]                                  # APPID, longitud, reservados: 8 bytes
    asdus = []
    _, j, L = _tlv(ap, 0); fin = j + L                 # savPdu (0x60)
    while j < fin:
        t, j2, L = _tlv(ap, j)
        if t == 0xA2:                                  # secuencia de ASDU
            k, k_fin = j2, j2 + L
            while k < k_fin:
                _, q, L3 = _tlv(ap, k); a_fin = q + L3
                sid = cnt = vals = cal = None
                while q < a_fin:
                    t4, q4, L4 = _tlv(ap, q); v = ap[q4:q4 + L4]
                    if t4 == 0x80: sid = v.decode("latin1")
                    elif t4 == 0x82: cnt = int.from_bytes(v, "big")
                    elif t4 == 0x87:
                        d = struct.unpack(">" + "iI" * (L4 // 8), v)
                        vals, cal = d[0::2], d[1::2]
                    q = q4 + L4
                if vals is not None and len(vals) >= 8 and cnt is not None:
                    asdus.append((sid, cnt, vals[:8], cal[:8]))
                k = a_fin
        j = j2 + L
    return appid, asdus


# ==========================================================================
# Lector pcapng incremental (sirve para un archivo y para la tubería de dumpcap)
# ==========================================================================
def leer_pcapng(flujo):
    """Genera las tramas (bytes) de un flujo pcapng a medida que llegan.

    Al final deja en `leer_pcapng.estadisticas` lo que informe dumpcap en el bloque
    de estadísticas de interfaz (recibidas / descartadas por el sistema).
    """
    le = "<"
    while True:
        cab = flujo.read(8)
        if len(cab) < 8:
            return
        if cab[:4] == b"\x0a\x0d\x0d\x0a":             # Section Header: fija el orden de bytes
            magia = flujo.read(4)
            le = "<" if magia == b"\x4d\x3c\x2b\x1a" else ">"
            blen = struct.unpack(le + "I", cab[4:8])[0]
            flujo.read(blen - 12)
            continue
        btype, blen = struct.unpack(le + "II", cab)
        if blen < 12:
            return
        cuerpo = flujo.read(blen - 8)
        if len(cuerpo) < blen - 8:
            return
        if btype == 6:                                 # Enhanced Packet Block
            caplen = struct.unpack_from(le + "I", cuerpo, 12)[0]
            yield cuerpo[20:20 + caplen]
        elif btype == 5:                               # Interface Statistics Block
            j, fin = 12, len(cuerpo) - 4
            while j + 4 <= fin:
                cod, lon = struct.unpack_from(le + "HH", cuerpo, j); j += 4
                if cod == 0:
                    break
                if cod in (4, 5) and lon == 8:
                    nombre = "recibidas" if cod == 4 else "descartadas"
                    leer_pcapng.estadisticas[nombre] = struct.unpack_from(le + "Q", cuerpo, j)[0]
                j += (lon + 3) & ~3


leer_pcapng.estadisticas = {}


# ==========================================================================
# Base común de las fuentes
# ==========================================================================
class Fuente:
    """Hilo que llena `cola` con bloques (smpCnt, x, t_llegada) y al final None."""

    def __init__(self, velocidad: float = 0.0, k_v: float = V.K_V, k_i: float = V.K_I,
                 bloque: int = V.BLOQUE):
        self.velocidad, self.bloque = velocidad, bloque
        self.k_v, self.k_i = k_v, k_i
        # velocidad 0 = sin esperas: la cola pequeña frena a la fuente (nada se pierde ni se salta)
        self.cola: queue.Queue = queue.Queue(maxsize=4 if velocidad == 0 else 0)
        self.tiempo_real = velocidad > 0
        self.cortada = threading.Event()     # prueba: simula que dejan de llegar SV
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._correr, daemon=True)
        self.tramas = self.asdus = self.otros_svid = self.errores = self.calidad_no_cero = 0
        self.appids, self.svids = set(), set()
        self.error = None

    def iniciar(self):
        self._hilo.start()
        return self

    def detener(self):
        self._parar.set()

    def _escala(self) -> np.ndarray:
        # Misma expresión que etapa_procesar: vals * ESC_SV * [k_i]*3 + [k_v]*3 (CAL = 1 en el .npz)
        return np.array([self.k_i / 1.0] * 3 + [self.k_v / 1.0] * 3)

    def _entregar(self, cnt, x):
        while self.cortada.is_set() and not self._parar.is_set():
            time.sleep(0.05)
        while not self._parar.is_set():
            try:
                self.cola.put((cnt, x, time.monotonic()), timeout=0.2)
                return
            except queue.Full:
                pass

    def _correr(self):
        try:
            self._producir()
        except Exception as e:                           # la fuente murió: el lazo principal lo ve
            self.error = e
        finally:
            try:
                self.cola.put(None, timeout=2)
            except queue.Full:
                pass

    def _producir(self):
        raise NotImplementedError

    def _ritmo(self, t0: float, muestras: int):
        """Espera para que `muestras` salgan al ritmo de la señal × velocidad."""
        if self.velocidad > 0:
            falta = t0 + muestras / V.FS / self.velocidad - time.monotonic()
            if falta > 0:
                time.sleep(falta)

    def resumen(self) -> dict:
        return dict(tramas=self.tramas, asdus=self.asdus, otros_svid=self.otros_svid,
                    errores_decodificacion=self.errores, muestras_calidad_no_cero=self.calidad_no_cero,
                    appids=sorted("0x%04X" % a for a in self.appids), svids=sorted(self.svids))


class _FuenteTramas(Fuente):
    """Fuente que decodifica tramas de un flujo pcapng (archivo o tubería)."""

    def __init__(self, svid: str = V.SVID, **kw):
        super().__init__(**kw)
        self.svid = svid or None

    def _decodificar_flujo(self, flujo, con_ritmo: bool):
        esc = self._escala()
        cnts, vals, t0, enviadas = [], [], time.monotonic(), 0
        for fr in leer_pcapng(flujo):
            if self._parar.is_set():
                break
            try:
                r = decodificar(fr)
            except Exception:
                self.errores += 1
                continue
            if r is None:
                continue
            self.tramas += 1
            self.appids.add(r[0])
            for sid, cnt, v, cal in r[1]:
                self.svids.add(sid)
                if self.svid is None:
                    self.svid = sid                    # se queda con el primer stream que llegue
                if sid != self.svid:
                    self.otros_svid += 1
                    continue
                self.asdus += 1
                if any(cal[i] for i in V.IDX_SV):
                    self.calidad_no_cero += 1
                cnts.append(cnt); vals.append(v)
            if len(cnts) >= self.bloque:
                x = (np.array(vals)[:, V.IDX_SV] * np.array(V.ESC_SV) * esc).astype(np.float32)
                if con_ritmo:
                    enviadas += len(cnts)
                    self._ritmo(t0, enviadas)
                self._entregar(np.array(cnts), x)
                cnts, vals = [], []
        if cnts:
            x = (np.array(vals)[:, V.IDX_SV] * np.array(V.ESC_SV) * esc).astype(np.float32)
            self._entregar(np.array(cnts), x)


# ==========================================================================
# Fuente 1: reproducción de .pcapng
# ==========================================================================
def escala_de_bitacora(caso: str, bitacora: Path = V.BITACORA):
    """(k_v, k_i) con los que se grabó un caso, o None si no está en la bitácora."""
    if not Path(bitacora).is_file():
        return None
    ult = None
    with open(bitacora, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["caso"] == caso and r["estado"] == "OK":
                ult = r
    if ult is None:
        return None
    return float(ult["escala_V"]) / 115000.0, float(ult["escala_I"]) / 512.0


class FuentePcap(_FuenteTramas):
    """Reproduce uno o varios .pcapng. La escala de cada caso se lee de bitacora_casos.csv."""

    def __init__(self, rutas, usar_bitacora: bool = True, **kw):
        super().__init__(**kw)
        self.rutas = [Path(r) for r in rutas]
        self.usar_bitacora = usar_bitacora
        self.escalas = {}

    def _producir(self):
        for ruta in self.rutas:
            if self.usar_bitacora:
                e = escala_de_bitacora(ruta.stem)
                if e:
                    self.k_v, self.k_i = e
            self.escalas[ruta.stem] = (self.k_v, self.k_i)
            with open(ruta, "rb") as fh:
                self._decodificar_flujo(fh, con_ritmo=True)


# ==========================================================================
# Fuente 2: captura en vivo con dumpcap
# ==========================================================================
def indice_interfaz(nombre: str, dumpcap: Path = V.DUMPCAP) -> str:
    """Número de la interfaz en `dumpcap -D` (igual que pipeline_hil.py)."""
    out = subprocess.run([str(dumpcap), "-D"], capture_output=True, text=True).stdout
    for linea in out.splitlines():
        if linea.strip().endswith(f"({nombre})"):
            return linea.split(".")[0].strip()
    raise RuntimeError(f"dumpcap no muestra la interfaz '{nombre}'. Salida de dumpcap -D:\n{out}")


class FuenteVivo(_FuenteTramas):
    """dumpcap escribe pcapng en su salida estándar y aquí se decodifica trama a trama."""

    def __init__(self, interfaz: str = V.INTERFAZ, dumpcap: Path = V.DUMPCAP, **kw):
        kw["velocidad"] = 1.0                           # tiempo real: cola sin límite
        super().__init__(**kw)
        self.interfaz, self.dumpcap = interfaz, Path(dumpcap)
        self.proceso = None
        self.estadisticas = {}
        self.stderr_dumpcap = ""

    def _producir(self):
        idx = indice_interfaz(self.interfaz, self.dumpcap)
        orden = [str(self.dumpcap), "-i", idx, "-f", V.FILTRO_BPF, "-q",
                 "--update-interval", str(V.INTERVALO_DUMPCAP_MS), "-w", "-"]
        self.proceso = subprocess.Popen(orden, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self._decodificar_flujo(self.proceso.stdout, con_ritmo=False)
        finally:
            self.estadisticas = dict(leer_pcapng.estadisticas)
            self._cerrar()
        if not self._parar.is_set():
            raise RuntimeError("dumpcap terminó solo: " + self.stderr_dumpcap[-400:])

    def _cerrar(self):
        if self.proceso and self.proceso.poll() is None:
            self.proceso.terminate()
        if self.proceso:
            try:
                self.stderr_dumpcap = self.proceso.stderr.read().decode("utf-8", "replace")
                self.proceso.wait(timeout=3)
            except Exception:
                pass

    def detener(self):
        super().detener()
        if self.proceso and self.proceso.poll() is None:
            self.proceso.terminate()                    # desbloquea la lectura de la tubería

    def resumen(self) -> dict:
        r = super().resumen()
        r["dumpcap"] = self.estadisticas
        r["dumpcap_stderr"] = self.stderr_dumpcap.strip()[-300:]
        return r


# ==========================================================================
# Fuente 3: señal continua a partir de ventanas del dataset (sin red)
# ==========================================================================
def senal_continua(ventana: np.ndarray, pre_s: float, post_s: float,
                   descarte: int = 16, ciclos: int = 160):
    """Régimen previo + ventana + régimen posterior, sin saltos.

    - Antes: se repiten en fase los 2 primeros ciclos útiles de la ventana (el mismo
      método con el que clasificador_sv fabricó la clase Regimen sintética).
    - Después: se repiten en fase los 2 últimos ciclos de la ventana (el punto de
      operación posterior al evento; el modelo NUNCA vio este régimen como clase Regimen).
    Devuelve (señal, índice donde empieza la ventana útil).
    """
    util = ventana[descarte:]
    n_pre, n_post = int(round(pre_s * V.FS)), int(round(post_s * V.FS))
    pre = util[np.arange(-n_pre, 0) % ciclos]
    post = util[len(util) - ciclos + (np.arange(n_post) % ciclos)]
    return np.concatenate([pre, util, post]).astype(np.float32), n_pre


class FuenteDataset(Fuente):
    """Entrega una o varias señales (n, 6) ya en unidades del .npz, con smpCnt sintético."""

    def __init__(self, senales, **kw):
        super().__init__(**kw)
        self.senales = senales

    def _producir(self):
        t0, enviadas, cnt0 = time.monotonic(), 0, 0
        for x in self.senales:
            for i in range(0, len(x), self.bloque):
                if self._parar.is_set():
                    return
                b = x[i:i + self.bloque]
                cnt = (cnt0 + np.arange(len(b))) % V.FS
                cnt0 = int((cnt0 + len(b)) % V.FS)
                enviadas += len(b)
                self.asdus += len(b)
                self._ritmo(t0, enviadas)
                self._entregar(cnt, np.ascontiguousarray(b, dtype=np.float32))
