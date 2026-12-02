"""Motor de SV Lab.

Sigue el mismo lazo y las mismas reglas que clasificador_vivo/clasificador_vivo.py
(documento "Clasificador LSTM de Sampled Values", secciones del enlace en vivo):

  - Regla de publicación ORIGINAL (ReglaPublicacion, importada sin modificar):
    evento con probabilidad >= UMBRAL_EVENTO en CONFIRMAR inferencias seguidas,
    retenido RETENCION_S desde la última inferencia en que fue la clase cruda.
  - Vigencia: bit1 (SV recibiéndose) = 1 solo con trama reciente (< SV_TIMEOUT_MS)
    y 1904 muestras seguidas. Ventana incompleta o con hueco: no se clasifica, −1.
  - El latido solo avanza tras una inferencia completa. Se publica al cambiar la clase.
  - Un vigilante pone Estado = 0 si el lazo se queda quieto más de VIGILANTE_S.
  - Registro CSV con las mismas columnas que clasificador_vivo.py.

Los módulos originales se importan en solo lectura; todos los parámetros salen
de config_vivo.py.
"""
import os
import sys
sys.dont_write_bytecode = True
os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
from pathlib import Path
import csv
import queue
import re
import threading
import time
from datetime import datetime
import numpy as np

ROOT = Path(__file__).resolve().parent
# Dentro del repositorio usa clasificador_vivo/. Se puede cambiar sin editar el
# archivo con la variable de entorno VIVO_DIR.
_VIVO_REPO = ROOT.parent / 'clasificador_vivo'
ORIGINAL = Path(os.environ.get('VIVO_DIR', _VIVO_REPO if _VIVO_REPO.is_dir()
                               else r'C:\Users\jaime\Desktop\TESIS_IELE\code_vivo'))
sys.path.insert(0, str(ORIGINAL))
import config_vivo as V
import receptor_sv as R
from ventana import BuferVentana
from clasificador_vivo import ReglaPublicacion
import subprocess


def _dumpcap_admite(opcion, _cache={}):
    """True si el dumpcap instalado reconoce la opción (Wireshark 3.6 no trae --update-interval)."""
    if opcion not in _cache:
        try:
            ayuda = subprocess.run([str(V.DUMPCAP), '-h'], capture_output=True, text=True, timeout=10,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            _cache[opcion] = opcion in (ayuda.stdout + ayuda.stderr)
        except Exception:
            _cache[opcion] = False
    return _cache[opcion]


class FuenteVivoSV(R.FuenteVivo):
    """FuenteVivo original con dos ajustes de SV Lab: sin consola visible y sin
    --update-interval cuando el dumpcap instalado no lo admite (si no, dumpcap
    imprime la ayuda y no captura nada)."""

    def _producir(self):
        idx = R.indice_interfaz(self.interfaz, self.dumpcap)
        orden = [str(self.dumpcap), '-i', idx, '-f', V.FILTRO_BPF, '-q']
        if _dumpcap_admite('--update-interval'):
            orden += ['--update-interval', str(V.INTERVALO_DUMPCAP_MS)]
        orden += ['-w', '-']
        self.proceso = subprocess.Popen(orden, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            self._decodificar_flujo(self.proceso.stdout, con_ritmo=False)
        finally:
            self.estadisticas = dict(R.leer_pcapng.estadisticas)
            self._cerrar()
        if not self._parar.is_set():
            raise RuntimeError('dumpcap terminó solo: ' + self.stderr_dumpcap[-400:])

SIN = V.SIN_RESULTADO
NOMBRE_SIN = 'Sin resultado'
V_MIN_PU = 0.1          # por debajo se avisa "sin señal" (decisión 6 del documento: aún NO cambia lo publicado)
FUENTES = {'Ethernet en vivo': 'vivo', 'Captura PCAPNG': 'pcap', 'Caso del dataset': 'dataset'}


def catalogo():
    with np.load(V.DATASET_NPZ, allow_pickle=True) as d:
        return sorted(set(d['caso'].astype(str)))


def frecuencia(x, fs=4800):
    """Mediana de cruces ascendentes de VA; no sustituye un estimador validado."""
    y = np.asarray(x, float)
    y = y - np.mean(y)
    if not np.all(np.isfinite(y)) or np.ptp(y) < 1e-8:
        return None
    idx = np.flatnonzero((y[:-1] <= 0) & (y[1:] > 0))
    if len(idx) < 4:
        return None
    crosses = idx - y[idx] / (y[idx + 1] - y[idx])
    periods = np.diff(crosses)
    f = fs / np.median(periods)
    return float(f) if 40 < f < 80 else None


class DetectorInicio:
    """Heurística causal: diferencia de un ciclo a 60 Hz tras régimen confirmado.

    Marca cambios de forma, no conoce su causa. Se reinicia ante huecos.
    El instante es relativo a muestras aceptadas, no UTC de la MU.
    """
    def __init__(self):
        self.reset()

    def reset(self):
        self.previous = np.empty((0, 6))
        self.quiet = 0
        self.armed = False
        self.candidate = None
        self.score = 0.0

    def step(self, x, total, regime):
        combined = np.concatenate((self.previous, x))
        if len(combined) >= 160:
            a, b = combined[-80:], combined[-160:-80]
            scale = np.maximum(np.sqrt(np.mean(b*b, axis=0)), 1e-6)
            self.score = float(np.max(np.sqrt(np.mean((a-b)**2, axis=0))/scale))
            if regime and self.score < .08:
                self.quiet += len(x)
                if self.quiet >= 2400:
                    self.armed = True
            else:
                self.quiet = 0
            if self.armed and self.score > .2:
                self.candidate = max(0, (total - 80) / V.FS)
                self.armed = False
        self.previous = combined[-160:].copy()
        if self.candidate is not None and total/V.FS-self.candidate > 1.0:
            self.candidate = None


class _MapaNulo:
    def publicar(self, *a): pass
    def latido(self): pass
    def fijar_estado(self, *a): pass


# El modelo se carga una sola vez por carpeta (como en clasificador_vivo.py) y se
# reutiliza entre sesiones; si modelo.keras cambia en disco se vuelve a cargar.
_MODELOS = {}
_MODELOS_LOCK = threading.Lock()


def cargar_modelo(carpeta):
    from inferencia import Clasificador
    carpeta = Path(carpeta)
    archivo = carpeta / 'modelo.keras'
    clave = (str(carpeta), archivo.stat().st_mtime_ns if archivo.is_file() else None)
    with _MODELOS_LOCK:
        if clave in _MODELOS:
            return _MODELOS[clave], True
        modelo = Clasificador(carpeta)
        # Calentamiento de TODA la cadena (filtro, normalización y modelo) con una senoide de 60 Hz,
        # para que la primera inferencia real no acumule bloques en cola ni salte inferencias.
        n = np.arange(modelo.n_ventana)[:, None]/V.FS
        fase = np.array([0, -2*np.pi/3, 2*np.pi/3]*2)[None, :]
        modelo.clasificar((np.sin(2*np.pi*60*n+fase)*np.array([100.]*3+[1e5]*3)).astype(np.float32))
        _MODELOS.clear()
        _MODELOS[clave] = modelo
        return modelo, False


class Motor:
    def __init__(self, config, output):
        self.cfg, self.output = config, output
        self.stop = threading.Event()
        self.source = None
        self.srv = None
        self.mapa = _MapaNulo()
        self.touch = time.monotonic()
        self.events = []
        self.sequence = 0
        self.phase_times = {}
        self.notice_times = {}

    def phase(self, name, state, detail, progress=None, force=False):
        key = (name, state, detail if progress is None else '')
        now = time.monotonic()
        if not force and now-self.phase_times.get(key, 0) < .2:
            return
        self.phase_times[key] = now
        if len(self.phase_times) > 100:
            self.phase_times = {key: now}
        self.emit(phase=name, state=state, detail=detail, progress=progress)

    def emit(self, **data):
        self.sequence += 1
        data.update(seq=self.sequence, tick=time.monotonic())
        self.output(data)

    def notice(self, status, every=.3):
        """Aviso de resultado no vigente para la interfaz, sin inundar la cola."""
        now = time.monotonic()
        if now-self.notice_times.get(status, 0) >= every:
            self.notice_times[status] = now
            self.emit(status=status, valid=False)

    def watchdog(self):
        # Solo INVALIDA; nunca hace latir (igual que el vigilante original).
        while not self.stop.wait(.2):
            if time.monotonic()-self.touch > V.VIGILANTE_S:
                self.mapa.fijar_estado(False, False)

    def _fuente(self, mode, model):
        comun = dict(k_v=self.cfg.get('kv', V.K_V), k_i=self.cfg.get('ki', V.K_I))
        if mode == 'Ethernet en vivo':
            return FuenteVivoSV(interfaz=self.cfg['interface'], svid=V.SVID, **comun), self.cfg['interface']
        if mode == 'Captura PCAPNG':
            ruta = Path(self.cfg['file'])
            vueltas = int(self.cfg.get('repeat', 1)) or 1   # «Repetir captura»: la misma captura en bucle
            return R.FuentePcap([ruta]*vueltas, svid=V.SVID, velocidad=1.0, **comun), ruta.stem
        with np.load(V.DATASET_NPZ, allow_pickle=True) as d:
            idx = np.flatnonzero(d['caso'].astype(str) == self.cfg['case'])
            if not len(idx):
                raise ValueError('Caso no encontrado en el dataset')
            # 2 s de régimen, la ventana real de la MU y 2 s de régimen (documento, "Señal continua").
            signal, _ = R.senal_continua(d['X'][idx[0]], float(self.cfg.get('pre', 2.0)), float(self.cfg.get('post', 2.0)))
        return R.FuenteDataset([signal], velocidad=1.0, **comun), self.cfg['case']

    def run(self):
        cfg = self.cfg
        mode = cfg['mode']
        log = writer = None
        failure = ended = False
        try:
            # --- Modbus: el servidor arranca con Estado = 0 antes de cargar el modelo ---
            if cfg.get('modbus'):
                if str(V.MODBUS_DIR) not in sys.path:
                    sys.path.insert(0, str(V.MODBUS_DIR))
                from servidor_modbus_ia import ServidorModbusIA
                self.srv = ServidorModbusIA(host=cfg['host'], puerto=int(cfg['port']), unit_id=V.MODBUS_UNIT_ID, verbose=False)
                self.srv.iniciar()
                self.mapa = self.srv.mapa
                aviso = '' if mode == 'Ethernet en vivo' else ' · PUBLICANDO UNA REPRODUCCIÓN'
                self.phase('Modbus', 'ESCUCHANDO', f"Servidor {cfg['host']}:{cfg['port']} · Unit ID {V.MODBUS_UNIT_ID}{aviso}")
            else:
                self.phase('Modbus', 'DESACTIVADO', 'No se publican resultados al RTAC.')
            mapa = self.mapa
            mapa.fijar_estado(False, False)
            threading.Thread(target=self.watchdog, daemon=True).start()

            # --- Modelo (una sola carga por carpeta) ---
            self.phase('Modelo', 'EN CURSO', 'Leyendo pesos y normalización. La primera carga de TensorFlow puede tardar.')
            self.emit(status='Cargando modelo real…', valid=False)
            model, reused = cargar_modelo(cfg.get('model', V.MODELO))
            self.touch = time.monotonic()
            mapa.fijar_estado(True, False)
            self.phase('Modelo', 'LISTO', 'Modelo ya en memoria; se reutiliza.' if reused else 'Pesos cargados y primera inferencia de calentamiento completada.')
            self.emit(classes=list(model.clases), regime=model.clases[model.idx_regimen])
            if self.stop.is_set():
                return

            def nombre(k):
                return model.clases[k] if k >= 0 else NOMBRE_SIN

            # --- Fuente ---
            self.phase('Adquisición', 'ABRIENDO', 'Preparando '+mode)
            self.source, etiqueta = self._fuente(mode, model)
            source = self.source

            regla = ReglaPublicacion(model.idx_regimen, V.RETENCION_S, V.UMBRAL_EVENTO, V.CONFIRMAR)
            buf = BuferVentana(model.n_ventana, 6, V.FS)
            paso = max(1, int(round(V.PASO_MS*1e-3*V.FS)))
            onset = DetectorInicio()
            regla_txt = (f'Regla: ≥ {V.UMBRAL_EVENTO*100:.0f} % en {V.CONFIRMAR} inferencias seguidas · '
                         f'retención {V.RETENCION_S:g} s')
            st = dict(publicada=None, n_pub=0, t=0.0, calc=None)

            def publicar(clase, conf):
                if V.PUBLICAR == 'siempre' or clase != st['publicada']:
                    mapa.publicar(clase, conf*100.0)
                    st['n_pub'] += 1
                if clase != st['publicada']:
                    primera = st['publicada'] is None
                    st['publicada'] = clase
                    if not primera:
                        es_evento = clase >= 0 and clase != model.idx_regimen
                        start = onset.candidate if es_evento else None
                        event = dict(hora=datetime.now().isoformat(timespec='milliseconds'), clase=nombre(clase),
                                     t=st['t'], inicio=start,
                                     retraso_ms=None if start is None else (st['t']-start)*1000,
                                     modelo_ms=st['calc'] if clase >= 0 else None)
                        self.events.append(event)
                        if len(self.events) > 10000:
                            del self.events[:1000]
                        self.emit(event=event)

            def abrir_registro():
                logdir = ROOT/'registros'
                logdir.mkdir(exist_ok=True)
                limpio = re.sub(r'[^A-Za-z0-9_.-]+', '_', str(etiqueta))[:80]
                path = logdir/f"{datetime.now():%Y%m%d_%H%M%S}_{FUENTES.get(mode, 'fuente')}_{limpio}.csv"
                fh = path.open('w', newline='', encoding='utf-8-sig')
                w = csv.writer(fh)
                # Mismas columnas que clasificador_vivo.py, más el inicio estimado (heurística de la app).
                w.writerow(['hora_pc', 't_senal_s', 'muestra', 'smpCnt'] + [f'p_{c}' for c in model.clases]
                           + ['clase_cruda', 'clase_publicada', 'confianza_pct', 'ms_preprocesado', 'ms_modelo',
                              'ms_desde_llegada', 'v_pico_pu', 'huecos', 'inferencias_saltadas', 'inicio_estimado_s'])
                self.emit(log=str(path))
                self.phase('Registro', 'ACTIVO', path.name)
                return fh, w

            publicar(SIN, 0.0)
            desde = paso
            saltadas = n_inf = 0
            sv_ok = False
            t_ultimo = None
            avisado_escala = False
            last_event_start = None
            source.iniciar()
            t_inicio = time.monotonic()
            self.phase('Adquisición', 'ESPERANDO', 'Esperando el primer bloque SV de la fuente seleccionada.')
            self.phase('Registro', 'EN ESPERA', 'El CSV se crea con la primera inferencia.')

            while not self.stop.is_set():
                self.touch = time.monotonic()
                try:
                    block = source.cola.get(timeout=.02)
                except queue.Empty:
                    sin_sv = t_ultimo is None or (time.monotonic()-t_ultimo)*1e3 > V.SV_TIMEOUT_MS
                    if sin_sv and (sv_ok or st['publicada'] != SIN):
                        sv_ok = False
                        mapa.fijar_estado(True, False)        # bit1 = 0: no llegan SV
                        publicar(SIN, 0.0)
                        regla.reiniciar()
                        buf.validas = 0                       # al volver, la ventana se llena de nuevo
                        buf.ultimo_cnt = None
                        onset.reset()
                    if sin_sv and (t_ultimo is not None or time.monotonic()-t_inicio > 1.0):
                        self.notice('Sin SV recientes; resultado no válido')
                        self.phase('Adquisición', 'SIN DATOS', f'Sin tramas en {V.SV_TIMEOUT_MS:.0f} ms. Comprueba fuente, interfaz y svID.')
                        self.phase('Ventana', 'ESPERANDO', f'Se requieren {model.n_ventana} muestras seguidas nuevas.', 0)
                        self.phase('Decisión', 'SIN RESULTADO', 'Sin SV: se publica −1 y bit1 = 0.')
                    if source.error:
                        raise source.error
                    continue
                if block is None:                             # la fuente terminó (o murió)
                    if source.error:
                        raise source.error
                    ended = True
                    break
                cnt, x, arrival = block
                t_ultimo = time.monotonic()
                gaps = buf.agregar(cnt, x)
                if gaps:
                    regla.reiniciar()
                    onset.reset()
                    self.notice('Reconstruyendo ventana: hueco de smpCnt')
                    self.phase('Ventana', 'RECONSTRUYENDO', f'Hueco de smpCnt (total {buf.huecos}, {buf.perdidas} muestras perdidas): la ventana vuelve a llenarse.', buf.validas/model.n_ventana)
                desde += len(cnt)
                st['t'] = buf.total/V.FS
                if not source.tiempo_real or source.cola.qsize() <= V.ATRASO_MAX_BLOQUES:
                    self.phase('Adquisición', 'RECIBIENDO', f'{buf.total} muestras · cola {source.cola.qsize()} bloques')
                onset.step(x, buf.total, st['publicada'] == model.idx_regimen)
                if not buf.lista:                             # ventana incompleta o con hueco: no se clasifica
                    if sv_ok or st['publicada'] != SIN:
                        sv_ok = False
                        mapa.fijar_estado(True, False)
                        publicar(SIN, 0.0)
                        self.phase('Decisión', 'SIN RESULTADO', 'Ventana incompleta: se publica −1 y bit1 = 0.')
                    self.phase('Ventana', 'LLENANDO', f'{buf.validas} / {model.n_ventana} muestras consecutivas', buf.validas/model.n_ventana)
                    continue
                if desde < paso:
                    continue
                if source.tiempo_real and source.cola.qsize() > V.ATRASO_MAX_BLOQUES:
                    saltadas += 1                             # atrasado: primero se pone al día
                    self.phase('Adquisición', 'ATRASO', f'{source.cola.qsize()} bloques en cola: se salta la inferencia para ponerse al día ({saltadas} saltadas).')
                    continue
                desde = 0
                self.phase('Ventana', 'LISTA', f'{model.n_ventana} muestras · {model.n_ventana/V.FS*1000:.1f} ms', 1.)
                raw = buf.ultimas()
                self.phase('LSTM', 'PROCESANDO', 'Calibración → filtro/diezmado → normalización → inferencia')
                probs, pre, calc = model.clasificar(raw)
                if len(probs) != len(model.clases):
                    raise ValueError('La LSTM devolvió una cantidad de clases incorrecta.')
                self.phase('LSTM', 'LISTA', f'Preprocesado {pre:.1f} ms · modelo {calc:.1f} ms')
                if self.stop.is_set():
                    break
                t = buf.total/V.FS
                st['t'], st['calc'] = t, calc
                if not np.all(np.isfinite(probs)):
                    # Nunca se publica una clase a partir de probabilidades no finitas.
                    sv_ok = False
                    mapa.fijar_estado(True, False)
                    publicar(SIN, 0.0)
                    regla.reiniciar()
                    self.notice('Señal nula/no finita: sin clasificación válida')
                    self.phase('Decisión', 'SEÑAL INVÁLIDA', 'La LSTM devolvió probabilidades no finitas; se publica −1.')
                    continue
                k = int(np.argmax(probs))
                clase, conf = regla.paso(t, probs)
                es_evento = clase >= 0 and clase != model.idx_regimen
                if es_evento and clase != st['publicada']:
                    last_event_start = onset.candidate
                sv_ok = True
                mapa.fijar_estado(True, True)
                mapa.latido()                                 # prueba de vida: solo tras una inferencia completa
                publicar(clase, conf)
                n_inf += 1
                age = (time.monotonic()-arrival)*1e3          # desde la llegada del último bloque hasta publicar
                v_pu = model.tension_pico_pu(raw)
                if not avisado_escala and n_inf > 20 and not 0.5 < v_pu < 2.0 and v_pu > 0.05:
                    avisado_escala = True
                    texto = f'Tensión pico {v_pu:.2f} pu. Revisa K_V / CAL_MU_V: la escala no parece la del dataset.'
                    self.phase('Escala', 'AVISO', texto, force=True)
                    self.emit(warning=texto)
                self.phase('Decisión', 'PUBLICADA' if clase >= 0 else 'SIN RESULTADO',
                           f'Publicada: {nombre(clase)} ({conf*100:.1f} %) · cruda: {model.clases[k]} ({float(probs[k])*100:.1f} %). {regla_txt}')
                if log is None:
                    log, writer = abrir_registro()
                writer.writerow([datetime.now().isoformat(timespec='milliseconds'), f'{t:.4f}', buf.total, buf.ultimo_cnt]
                                + [f'{v:.6f}' for v in probs]
                                + [k, clase, f'{conf*100:.2f}', f'{pre:.2f}', f'{calc:.2f}', f'{age:.2f}',
                                   f'{v_pu:.3f}', buf.huecos, saltadas, '' if onset.candidate is None else f'{onset.candidate:.4f}'])
                log.flush()
                # Gráficas en unidades primarias corregidas, igual que el preprocesado.
                plotted = raw.copy()
                plotted[:, :3] /= model.cal_i
                plotted[:, 3:] /= model.cal_v
                self.emit(status='Adquiriendo' if mode == 'Ethernet en vivo' else 'Reproduciendo · no conectado al HIL', valid=True,
                          t=t, raw_class=model.clases[k], raw_prob=float(probs[k]), confirmed=nombre(clase), published=int(clase),
                          conf=float(conf), probs=probs.tolist(), pre=pre, calc=calc, age=age, wave=plotted[::4],
                          freq=frecuencia(plotted[:, 3]), samples=buf.total, gaps=buf.huecos, lost=buf.perdidas,
                          skipped=saltadas, count=int(cnt[-1]), summary=source.resumen(), onset=last_event_start,
                          queued=source.cola.qsize(), mode=mode, rms=np.sqrt(np.mean(plotted**2, axis=0)).tolist(),
                          v_pu=v_pu, low_signal=bool(v_pu < V_MIN_PU), n_pub=st['n_pub'],
                          modbus_requests=self.srv.peticiones_atendidas if self.srv else None)
        except Exception as exc:
            failure = True
            import traceback
            try:
                with (ROOT/'error_motor.log').open('a', encoding='utf-8') as fh:
                    fh.write(f'\n=== {datetime.now().isoformat(timespec="seconds")} · {mode} ===\n{traceback.format_exc()}')
                    if getattr(self.source, 'stderr_dumpcap', ''):
                        fh.write('--- salida completa de dumpcap ---\n'+self.source.stderr_dumpcap+'\n')
                        fh.write('--- orden ---\n'+' '.join([str(V.DUMPCAP), '-i', '<índice de '+str(cfg.get('interface'))+'>', '-f', repr(V.FILTRO_BPF), '-q',
                                                             '--update-interval', str(V.INTERVALO_DUMPCAP_MS), '-w', '-'])+'\n')
            except OSError:
                pass
            self.emit(error=str(exc), status='Error · sesión detenida', valid=False)
            self.phase('Sistema', 'ERROR', str(exc), force=True)
        finally:
            self.stop.set()
            try:
                self.mapa.publicar(SIN, 0.0)                  # salida limpia: −1 y Estado = 0
                self.mapa.fijar_estado(False, False)
            except Exception:
                pass
            if self.source:
                self.source.detener()
            if self.srv:
                time.sleep(.3)
                self.srv.detener()
            if log:
                log.close()
            self.phase('Registro', 'CERRADO', 'CSV guardado y cerrado.' if log else 'Sin inferencias: no se creó CSV.')
            self.emit(done=True, failed=failure, status='Fallo de sesión · consulta Diagnóstico' if failure else 'Reproducción completada · datos conservados como históricos' if ended else 'Sesión detenida por el operador', valid=False)
