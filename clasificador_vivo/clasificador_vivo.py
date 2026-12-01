#!/usr/bin/env python3
"""
clasificador_vivo.py — Lazo principal: fuente SV → búfer → LSTM → regla → Modbus.

    python clasificador_vivo.py --fuente dataset --puerto 5020
    python clasificador_vivo.py --fuente pcap --pcap <archivo.pcapng> --puerto 5020
    python clasificador_vivo.py --fuente vivo            (pide confirmación; usa "Ethernet 4")

Ctrl+C termina de forma limpia: publica −1, pone Estado = 0, cierra dumpcap y el servidor.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

import config_vivo as V
import receptor_sv as R
from ventana import BuferVentana


# ==========================================================================
# Regla de publicación (umbral + retención)
# ==========================================================================
class ReglaPublicacion:
    """Convierte las probabilidades de cada inferencia en la clase que ve el RTAC.

    Clase cruda = la de mayor probabilidad. "Evento firme" = clase 0–3 con probabilidad ≥ umbral.
    1. CONFIRMACIÓN: un evento se publica cuando sale firme en `confirmar` inferencias seguidas.
       Una inferencia suelta de otra clase (pasa al entrar y salir el evento de la ventana) no se publica.
    2. RETENCIÓN: el evento publicado se mantiene hasta que pasen `retencion` segundos desde la
       última inferencia en que fue la clase cruda. Mientras tanto se ignoran las demás clases
       (un segundo evento distinto en ese intervalo NO se vería).
    3. Sin evento retenido: Regimen si la clase cruda es Regimen; −1 si es un evento por debajo
       del umbral; y si es un evento firme aún sin confirmar, se deja lo último publicado.
    El tiempo es el de la señal (muestras / 4800), así la reproducción acelerada da lo mismo.
    """

    def __init__(self, idx_regimen: int, retencion_s: float, umbral: float, confirmar: int = 1):
        self.reg, self.retencion, self.umbral = idx_regimen, retencion_s, umbral
        self.confirmar = max(1, int(confirmar))
        self.reiniciar()

    def reiniciar(self):
        self.evento, self.t_evento, self.conf_evento = None, -1e9, 0.0
        self.candidato, self.racha = None, 0
        self.base = (V.SIN_RESULTADO, 0.0)            # lo último publicado que no era un evento

    def paso(self, t: float, p: np.ndarray):
        k = int(np.argmax(p)); conf = float(p[k])
        firme = k != self.reg and conf >= self.umbral
        if firme:
            self.racha = self.racha + 1 if k == self.candidato else 1
            self.candidato = k
        else:
            self.candidato, self.racha = None, 0
        if self.evento is not None:
            if firme and k == self.evento:
                self.t_evento, self.conf_evento = t, max(self.conf_evento, conf)
                return self.evento, self.conf_evento
            if t - self.t_evento < self.retencion:
                return self.evento, self.conf_evento
            self.evento = None
        if firme and self.racha >= self.confirmar:
            self.evento, self.t_evento, self.conf_evento = k, t, conf
            return k, conf
        if k == self.reg:
            self.base = (k, conf)
        elif not firme:
            self.base = (V.SIN_RESULTADO, 0.0)
        return self.base


# ==========================================================================
# Salida Modbus (o nada, en pruebas)
# ==========================================================================
class _MapaNulo:
    def publicar(self, *a): pass
    def latido(self): pass
    def fijar_estado(self, *a): pass


def abrir_modbus(a):
    if a.sin_modbus:
        return None, _MapaNulo()
    if str(V.MODBUS_DIR) not in sys.path:
        sys.path.insert(0, str(V.MODBUS_DIR))
    from servidor_modbus_ia import ServidorModbusIA
    srv = ServidorModbusIA(host=a.host, puerto=a.puerto, unit_id=a.unit_id)
    srv.iniciar()
    return srv, srv.mapa


# ==========================================================================
# Fuentes
# ==========================================================================
def casos_por_defecto(carpeta_modelo: Path, D, datos) -> list:
    """Un caso de la partición de prueba por cada clase de evento."""
    part, vistos = {}, []
    with open(Path(carpeta_modelo) / "particiones.csv", encoding="utf-8") as fh:
        for f in csv.DictReader(fh):
            if f["particion"] == "prueba" and f["clase"] in ("CapBank", "LoadTransfer", "Recierre", "IA") \
                    and f["clase"] not in part:
                part[f["clase"]] = f["caso"]
    return list(part.values())


def crear_fuente(a, clasif):
    comun = dict(k_v=a.k_v, k_i=a.k_i)
    if a.fuente == "vivo":
        return R.FuenteVivo(interfaz=a.interfaz, svid=a.svid, **comun)
    if a.fuente == "pcap":
        if not a.pcap:
            sys.exit("--fuente pcap necesita --pcap <archivo.pcapng>")
        return R.FuentePcap(a.pcap, svid=a.svid, velocidad=a.velocidad, **comun)
    d = np.load(V.DATASET_NPZ, allow_pickle=True)         # unidades del .npz, sin calibrar
    casos, X = d["caso"].astype(str), d["X"]
    elegidos = a.casos or casos_por_defecto(a.modelo, clasif.D, d)
    senales = []
    for c in elegidos:
        idx = np.where(casos == c)[0]
        if not len(idx):
            sys.exit(f"El caso {c} no está en {V.DATASET_NPZ}")
        senales.append(R.senal_continua(X[idx[0]], a.pre, a.post)[0])
    print("Fuente dataset:", ", ".join(elegidos))
    return R.FuenteDataset(senales, velocidad=a.velocidad, **comun)


# ==========================================================================
# Lazo principal
# ==========================================================================
def ejecutar(a, fuente=None, clasif=None, congelar: threading.Event | None = None,
             silencioso: bool = False) -> dict:
    """Corre el clasificador hasta que la fuente termine o llegue Ctrl+C. Devuelve un resumen.

    `fuente`, `clasif` y `congelar` permiten que las pruebas inyecten sus propios objetos.
    """
    from inferencia import Clasificador
    di = (lambda *x: None) if silencioso else (lambda *x: print(*x, flush=True))

    srv, mapa = abrir_modbus(a)
    mapa.fijar_estado(False, False)
    modelo_ok = False
    filas, fh, w = [], None, None
    resumen = {}
    vivo = threading.Event(); toque = [time.monotonic()]; fin_vigilante = threading.Event()

    def vigilante():                                     # solo INVALIDA; nunca hace latir
        while not fin_vigilante.wait(0.2):
            if time.monotonic() - toque[0] > V.VIGILANTE_S:
                mapa.fijar_estado(False, False)

    threading.Thread(target=vigilante, daemon=True).start()
    try:
        if clasif is None:
            di(f"Cargando el modelo de {a.modelo} ...")
            clasif = Clasificador(a.modelo, a.cal_v, a.cal_i)
        modelo_ok = True
        mapa.fijar_estado(True, False)
        if fuente is None:
            fuente = crear_fuente(a, clasif)
        regla = ReglaPublicacion(clasif.idx_regimen, a.retencion, a.umbral, a.confirmar)
        buf = BuferVentana(clasif.n_ventana, 6, V.FS)
        paso_m = max(1, int(round(a.paso_ms * 1e-3 * V.FS)))

        ruta_csv = a.registro
        if ruta_csv is None:
            V.REGISTROS.mkdir(exist_ok=True)
            ruta_csv = V.REGISTROS / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{a.fuente}.csv"
        fh = open(ruta_csv, "w", newline="", encoding="utf-8")
        w = csv.writer(fh)
        w.writerow(["hora_pc", "t_senal_s", "muestra", "smpCnt"] + [f"p_{c}" for c in clasif.clases]
                   + ["clase_cruda", "clase_publicada", "confianza_pct", "ms_preprocesado", "ms_modelo",
                      "ms_desde_llegada", "v_pico_pu", "huecos", "inferencias_saltadas"])

        publicada, desde_ultima, saltadas, n_inf, n_pub = None, paso_m, 0, 0, 0
        sv_ok, t_ultimo_sv, t_inicio = False, None, time.monotonic()
        avisado_escala = False

        def publicar(clase, conf):
            nonlocal publicada, n_pub
            if a.publicar == "siempre" or clase != publicada:
                mapa.publicar(clase, conf * 100.0)
                n_pub += 1
            publicada = clase

        publicar(V.SIN_RESULTADO, 0.0)
        fuente.iniciar()
        di(f"Fuente '{a.fuente}' en marcha. Paso {paso_m} muestras ({paso_m / V.FS * 1e3:.0f} ms), "
           f"retención {a.retencion:g} s, umbral {a.umbral:g}, confirmación {a.confirmar}. Ctrl+C para salir.")

        while True:
            toque[0] = time.monotonic()
            if a.cortar_fuente_tras and toque[0] - t_inicio >= a.cortar_fuente_tras:
                fuente.cortada.set()
            if (congelar is not None and congelar.is_set()) or \
                    (a.congelar_tras and toque[0] - t_inicio >= a.congelar_tras):
                di("PRUEBA: inferencia CONGELADA (el latido se detiene; TCP sigue activo)")
                while congelar is None or congelar.is_set():
                    time.sleep(0.2)                       # simula un cuelgue: no se toca nada
                continue
            try:
                bloque = fuente.cola.get(timeout=0.02)
            except queue.Empty:
                sin_sv = t_ultimo_sv is None or (time.monotonic() - t_ultimo_sv) * 1e3 > a.sv_timeout_ms
                if sin_sv and (sv_ok or publicada != V.SIN_RESULTADO):
                    sv_ok = False
                    mapa.fijar_estado(True, False)        # bit1 = 0: no llegan SV
                    publicar(V.SIN_RESULTADO, 0.0)
                    regla.reiniciar()
                    buf.validas = 0                       # al volver, la ventana se llena de nuevo
                    buf.ultimo_cnt = None
                    di("Sin SV: bit1 = 0 y clase −1")
                continue
            if bloque is None:                            # la fuente terminó (o murió)
                if fuente.error:
                    di("ERROR en la fuente:", fuente.error)
                break
            cnt, x, t_llegada = bloque
            t_ultimo_sv = time.monotonic()
            if buf.agregar(cnt, x):
                regla.reiniciar()
                di(f"Hueco de smpCnt (total {buf.huecos}, {buf.perdidas} muestras perdidas): ventana reiniciada")
            desde_ultima += len(cnt)
            if not buf.lista:                             # ventana incompleta o con hueco: no se clasifica
                if sv_ok or publicada != V.SIN_RESULTADO:
                    sv_ok = False
                    mapa.fijar_estado(True, False)
                    publicar(V.SIN_RESULTADO, 0.0)
                continue
            if desde_ultima < paso_m:
                continue
            if fuente.tiempo_real and fuente.cola.qsize() > V.ATRASO_MAX_BLOQUES:
                saltadas += 1                             # atrasado: primero se pone al día
                continue
            desde_ultima = 0

            ventana = buf.ultimas()
            p, ms_pre, ms_mod = clasif.clasificar(ventana)
            t_senal = buf.total / V.FS
            clase, conf = regla.paso(t_senal, p)
            sv_ok = True
            mapa.fijar_estado(True, True)
            mapa.latido()                                 # prueba de vida: solo tras una inferencia completa
            publicar(clase, conf)
            n_inf += 1
            v_pu = clasif.tension_pico_pu(ventana)
            if not avisado_escala and n_inf > 20 and not 0.5 < v_pu < 2.0 and v_pu > 0.05:
                avisado_escala = True
                di(f"AVISO: tensión pico {v_pu:.2f} pu. Revisa K_V / CAL_MU_V: la escala no parece la del dataset.")
            fila = [dt.datetime.now().isoformat(timespec="milliseconds"), f"{t_senal:.4f}", buf.total,
                    buf.ultimo_cnt] + [f"{v:.6f}" for v in p] + [int(np.argmax(p)), clase, f"{conf * 100:.2f}",
                    f"{ms_pre:.2f}", f"{ms_mod:.2f}", f"{(time.monotonic() - t_llegada) * 1e3:.2f}",
                    f"{v_pu:.3f}", buf.huecos, saltadas]
            w.writerow(fila)
            filas.append((buf.total, p, int(np.argmax(p)), clase, conf, ms_pre, ms_mod))
            if not silencioso and (n_inf % max(1, int(1000 / a.paso_ms)) == 0):
                nombre = clasif.clases[clase] if clase >= 0 else "sin resultado"
                di(f"t={t_senal:8.2f} s  {nombre:<13s} {conf * 100:6.2f} %  "
                   f"modelo {ms_mod:.1f} ms  huecos {buf.huecos}  saltadas {saltadas}")
        resumen = dict(inferencias=n_inf, publicaciones=n_pub, muestras=buf.total, huecos=buf.huecos,
                       muestras_perdidas=buf.perdidas, inferencias_saltadas=saltadas, registro=str(ruta_csv))
    except KeyboardInterrupt:
        di("\nDetenido con Ctrl+C.")
    except Exception as e:
        modelo_ok = False                                 # fallo del modelo o del lazo: bit0 = 0
        di("ERROR:", repr(e))
        resumen["error"] = repr(e)
        raise
    finally:
        fin_vigilante.set()
        try:
            mapa.publicar(V.SIN_RESULTADO, 0.0)
            mapa.fijar_estado(False, False)
        except Exception:
            pass
        if fuente is not None:
            fuente.detener()
            time.sleep(0.3)
            resumen["fuente"] = fuente.resumen()
        if fh:
            fh.close()
        if srv:
            srv.detener()
        resumen["filas"] = filas
        if not silencioso:
            print("Resumen:", json.dumps({k: v for k, v in resumen.items() if k != "filas"},
                                         ensure_ascii=False, default=str), flush=True)
    return resumen


def main() -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    a = V.argumentos()
    if a.fuente == "vivo" and not a.si:
        print(f'Se va a capturar en la interfaz "{a.interfaz}" con dumpcap (Wireshark debe estar CERRADO).')
        if input("Escribe SI para continuar: ").strip().upper() != "SI":
            return 1
    ejecutar(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
