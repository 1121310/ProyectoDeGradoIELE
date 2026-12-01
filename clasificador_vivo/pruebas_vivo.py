#!/usr/bin/env python3
"""
pruebas_vivo.py — Pruebas del clasificador en vivo que NO necesitan red ni laboratorio.

    python pruebas_vivo.py                    (todas)
    python pruebas_vivo.py equivalencia tiempos
    python pruebas_vivo.py deslizante --por-clase 3

    equivalencia   ventanas de prueba del dataset por la tubería en vivo = probabilidades_prueba.csv
    decodificacion el receptor, leyendo un .pcapng, reproduce bit a bit las ventanas del .npz
    reproduccion   .pcapng por clase con ventana deslizante (medición)
    deslizante     señal continua régimen → evento → régimen (medición)
    tiempos        tiempo por inferencia y ritmo de decodificación en ESTE equipo
    vigencia       servidor Modbus real + cliente que imita al RTAC: corte de SV, cuelgue y cierre
    modbus16       las 16 pruebas de prueba_automatica.py

Los resultados quedan en resultados_pruebas/. Las pruebas "reproduccion" y "deslizante"
son MEDICIONES del modelo tal como está: no ajustan ni reentrenan nada.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import numpy as np

import config_vivo as V
import receptor_sv as R
from clasificador_vivo import ejecutar
from inferencia import Clasificador, importar_code_sv
from ventana import BuferVentana

TOL_EQUIVALENCIA = 1e-4       # diferencia absoluta máxima admitida en una probabilidad
EVENTOS = ["CapBank", "LoadTransfer", "Recierre", "IA"]
SALIDA = {}


def args_vivo(*extra):
    return V.argumentos(["--fuente", "dataset", "--sin-modbus", "--velocidad", "0", *map(str, extra)])


def casos_de_prueba(carpeta: Path, por_clase: int) -> dict:
    """{clase: [casos]} de la partición de prueba del modelo (casos que la red no vio)."""
    r = {e: [] for e in EVENTOS}
    with open(Path(carpeta) / "particiones.csv", encoding="utf-8") as fh:
        for f in csv.DictReader(fh):
            if f["particion"] == "prueba" and f["clase"] in r and len(r[f["clase"]]) < por_clase:
                r[f["clase"]].append(f["caso"])
    return r


def t_evento(clase: str, caso: str, C) -> float:
    """Instante del evento dentro de la ventana de 0,4 s (resumen.csv del barrido; si no, config_sv)."""
    ruta = V.SIMU / "Dataset_ATP" / clase / "resumen.csv"
    if ruta.is_file():
        with open(ruta, encoding="utf-8") as fh:
            for f in csv.DictReader(fh):
                if f["caso"] == caso and f.get("t_evento_s"):
                    return float(f["t_evento_s"])
    return C.TRAMO_EVENTO[clase][0]


def titulo(t):
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78, flush=True)


# ==========================================================================
def prueba_equivalencia(cl, a):
    titulo("EQUIVALENCIA con probabilidades_prueba.csv")
    C, D = cl.C, cl.D
    d = np.load(V.DATASET_NPZ, allow_pickle=True)
    crudo = {"X": d["X"].astype(np.float32), "caso": d["caso"].astype(str),
             "repeticion": d["repeticion"].astype(int), "angulo": d["angulo"].astype(float),
             "clase": d["y"].astype(str)}
    crudo["y"] = np.array([C.CLASE_A_IDX[c] for c in crudo["clase"]])
    crudo["circuito"] = crudo["clase"].copy()
    crudo["grupo"] = np.array([D.grupo(c, g, k) for c, g, k in zip(crudo["caso"], crudo["angulo"], crudo["clase"])])
    D.construir_regimen(crudo)                       # misma clase Regimen sintética, sin calibrar
    indice = {(c, int(r)): i for i, (c, r) in enumerate(zip(crudo["caso"], crudo["repeticion"]))}

    # (a) el preprocesado de una ventana frente al del entrenamiento por lotes
    lote = crudo["X"][:64].copy()
    lote[..., 0:3] /= C.CAL_MU_I; lote[..., 3:6] /= C.CAL_MU_V
    ref_d = D.preparar(lote, cl.fs)
    ref = cl.norm.transformar(ref_d)
    uno = [np.zeros((1, 1920, 6), np.float32) for _ in range(64)]
    for u, x in zip(uno, crudo["X"][:64]):
        u[0, C.DESCARTE_INICIAL:] = x[C.DESCARTE_INICIAL:]
        u[..., 0:3] /= C.CAL_MU_I; u[..., 3:6] /= C.CAL_MU_V
    diezmado_igual = bool(np.array_equal(ref_d, np.concatenate([D.preparar(u, cl.fs) for u in uno])))
    mio = np.concatenate([cl.preprocesar(x[C.DESCARTE_INICIAL:]) for x in crudo["X"][:64]])
    dif_norm = float(np.abs(ref - mio).max())
    identico = diezmado_igual and dif_norm <= 1e-6
    print(f"(a) 64 ventanas, de a una frente al lote: calibración + diezmado "
          f"{'IDÉNTICOS bit a bit' if diezmado_igual else 'DISTINTOS'}; tras normalizar, dif. máx {dif_norm:.1e} "
          "(el RMS en float32 suma en otro orden con lote de 1; admitido ≤ 1e-6)")

    # (b) cada ventana de prueba pasa por búfer → preprocesado → modelo
    filas = list(csv.DictReader(open(Path(a.modelo) / "probabilidades_prueba.csv", encoding="utf-8")))
    dif_max, distintas, faltan = 0.0, 0, 0
    for f in filas:
        i = indice.get((f["caso"], int(f["repeticion"])))
        if i is None:
            faltan += 1; continue
        buf = BuferVentana(cl.n_ventana)
        x = crudo["X"][i][C.DESCARTE_INICIAL:]
        for j in range(0, len(x), V.BLOQUE):
            buf.agregar((j + np.arange(len(x[j:j + V.BLOQUE]))) % V.FS, x[j:j + V.BLOQUE])
        p, _, _ = cl.clasificar(buf.ultimas())
        esperado = np.array([float(f[f"p_{c}"]) for c in cl.clases])
        dif_max = max(dif_max, float(np.abs(p - esperado).max()))
        distintas += int(cl.clases[int(np.argmax(p))] != f["predicha"])
    ok = identico and dif_max <= TOL_EQUIVALENCIA and distintas == 0 and faltan == 0
    print(f"(b) {len(filas)} ventanas de prueba: diferencia máxima {dif_max:.2e} "
          f"(tolerancia {TOL_EQUIVALENCIA:g}); clases distintas {distintas}; no encontradas {faltan}")
    print("RESULTADO:", "PASA" if ok else "FALLA")
    SALIDA["equivalencia"] = dict(pasa=ok, ventanas=len(filas), dif_max=dif_max, clases_distintas=distintas,
                                  no_encontradas=faltan, diezmado_identico=diezmado_igual, dif_normalizacion=dif_norm, tolerancia=TOL_EQUIVALENCIA)


# ==========================================================================
def decodificar_pcap(ruta: Path):
    """Todo el stream de un .pcapng con el receptor en vivo (smpCnt, x, resumen)."""
    f = R.FuentePcap([ruta], velocidad=0).iniciar()
    cnts, xs = [], []
    while (b := f.cola.get()) is not None:
        cnts.append(b[0]); xs.append(b[1])
    return np.concatenate(cnts), np.concatenate(xs), f


def inicios_en_stream(x, ventanas):
    """Índices donde cada ventana del .npz aparece EXACTA en el stream decodificado."""
    r = []
    for wv in ventanas:
        cand = np.where(np.all(x[:len(x) - len(wv) + 1] == wv[0], axis=1))[0]
        r.append(next((int(i) for i in cand if np.array_equal(x[i:i + len(wv)], wv)), None))
    return r


def prueba_decodificacion(cl, a, casos):
    titulo("DECODIFICACIÓN: el receptor reproduce las ventanas del .npz")
    d = np.load(V.DATASET_NPZ, allow_pickle=True)
    caso_npz, X = d["caso"].astype(str), d["X"]
    total = exactas = 0
    res = {}
    for clase, lista in casos.items():
        for caso in lista:
            ruta = V.CAPTURAS / clase / f"{caso}.pcapng"
            if not ruta.is_file():
                print(f"{caso}: no existe {ruta}"); continue
            cnt, x, f = decodificar_pcap(ruta)
            idx = np.where(caso_npz == caso)[0]
            ini = inicios_en_stream(x, X[idx])
            salto = np.diff(cnt) % V.FS
            total += len(idx); exactas += sum(i is not None for i in ini)
            res[caso] = dict(clase=clase, muestras=len(x), huecos=int((salto != 1).sum()), inicios=ini,
                             escala=f.escalas.get(caso), **f.resumen())
            print(f"{caso}: {len(x)} muestras, huecos {res[caso]['huecos']}, APPID {res[caso]['appids']}, "
                  f"escala (k_v, k_i) {f.escalas.get(caso)}; ventanas del .npz halladas exactas: "
                  f"{sum(i is not None for i in ini)}/{len(idx)}")
    ok = total > 0 and exactas == total
    print(f"RESULTADO: {'PASA' if ok else 'FALLA'} ({exactas}/{total} ventanas idénticas bit a bit)")
    SALIDA["decodificacion"] = dict(pasa=ok, ventanas=total, exactas=exactas, casos=res)
    return res


# ==========================================================================
def nombres(cl, k):
    return cl.clases[k] if k >= 0 else "sin_resultado"


def secuencia(cl, filas, campo=3):
    """Lista compacta [(clase, t_inicio_s, n_inferencias)] de la clase publicada (3) o cruda (2)."""
    r = []
    for f in filas:
        k = nombres(cl, f[campo])
        if r and r[-1][0] == k:
            r[-1][2] += 1
        else:
            r.append([k, round(f[0] / V.FS, 3), 1])
    return r


def prueba_reproduccion(cl, a, casos, deco):
    titulo("REPRODUCCIÓN de .pcapng con ventana deslizante (medición)")
    print("Cada captura es: ~1,5 s sin señal → el registro de 0,4 s repetido en bucle → sin señal.\n"
          "La ventana (0,397 s) casi iguala al bucle (0,4 s): tras la primera vuelta SIEMPRE hay un evento dentro.")
    res = {}
    for clase, lista in casos.items():
        for caso in lista:
            ruta = V.CAPTURAS / clase / f"{caso}.pcapng"
            if not ruta.is_file() or caso not in deco:
                continue
            ini = [i for i in deco[caso]["inicios"] if i is not None]
            fuente = R.FuentePcap([ruta], velocidad=0)
            r = ejecutar(args_vivo("--paso-ms", a.paso_ms, "--retencion", a.retencion, "--umbral", a.umbral, "--confirmar", a.confirmar,
                                   "--registro", V.RESULTADOS_PRUEBAS / f"reproduccion_{caso}.csv"),
                         fuente=fuente, clasif=cl, silencioso=True)
            filas = r["filas"]
            k = cl.clases.index(clase)
            te = t_evento(clase, caso, cl.C)
            i_ev = ini[0] + int(round(te * V.FS)) if ini else None      # primer evento de la captura
            i_fin = ini[-1] + 1920 if ini else None
            antes = [f for f in filas if ini and f[0] <= ini[0]]         # ventana 100 % sin señal
            durante = [f for f in filas if ini and ini[0] + cl.n_ventana + 1920 <= f[0] <= i_fin]
            det = next((f[0] for f in filas if i_ev and f[0] >= i_ev and f[3] == k), None)
            res[caso] = dict(
                clase=clase, inferencias=len(filas), huecos=r.get("huecos"),
                sin_senal_crudas=dict(Counter(nombres(cl, f[2]) for f in antes)),
                en_bucle_crudas=dict(Counter(nombres(cl, f[2]) for f in durante)),
                en_bucle_publicadas=dict(Counter(nombres(cl, f[3]) for f in durante)),
                retardo_primera_deteccion_ms=None if det is None else round((det - i_ev) / V.FS * 1e3, 1),
                secuencia_publicada=secuencia(cl, filas))
            x = res[caso]
            print(f"\n{caso}  (evento a {te * 1e3:.1f} ms de cada vuelta; {len(ini)} vueltas completas)")
            print(f"  sin señal (antes del play), clase cruda: {x['sin_senal_crudas']}")
            print(f"  en el bucle, clase cruda:     {x['en_bucle_crudas']}")
            print(f"  en el bucle, clase publicada: {x['en_bucle_publicadas']}")
            print(f"  primera publicación de {clase}: {x['retardo_primera_deteccion_ms']} ms tras el primer evento "
                  "(esa ventana aún contiene tramo sin señal)")
            print("  secuencia publicada [clase, t_inicio s, n]:", x["secuencia_publicada"])
    SALIDA["reproduccion"] = res


# ==========================================================================
def prueba_deslizante(cl, a, casos):
    titulo("VENTANA DESLIZANTE sobre señal continua: régimen → evento → régimen (medición)")
    print(f"Señal: {a.pre:g} s de régimen previo (2 ciclos repetidos, como la clase Regimen sintética) + ventana real\n"
          f"de la MU + {a.post:g} s de régimen posterior (2 últimos ciclos repetidos; en IA la oscilación real no es\n"
          f"periódica, así que ese tramo NO es fiel). Paso {a.paso_ms:g} ms, umbral {a.umbral:g}, confirmación {a.confirmar}, retención {a.retencion:g} s.")
    d = np.load(V.DATASET_NPZ, allow_pickle=True)
    caso_npz, X = d["caso"].astype(str), d["X"]
    reg = cl.idx_regimen
    res, tabla = {}, []
    for clase, lista in casos.items():
        k = cl.clases.index(clase)
        for caso in lista:
            i = np.where(caso_npz == caso)[0][0]
            senal, n_pre = R.senal_continua(X[i], a.pre, a.post)
            te = t_evento(clase, caso, cl.C)
            i_ev = n_pre + int(round(te * V.FS)) - cl.C.DESCARTE_INICIAL
            i_sale = n_pre + 1904 + cl.n_ventana                 # la ventana ya no contiene nada del registro real
            r = ejecutar(args_vivo("--paso-ms", a.paso_ms, "--retencion", a.retencion, "--umbral", a.umbral, "--confirmar", a.confirmar,
                                   "--registro", V.RESULTADOS_PRUEBAS / f"deslizante_{caso}.csv"),
                         fuente=R.FuenteDataset([senal], velocidad=0), clasif=cl, silencioso=True)
            filas = r["filas"]
            pre = [f for f in filas if f[0] <= i_ev]
            ev = [f for f in filas if i_ev < f[0] <= i_sale]
            post = [f for f in filas if f[0] > i_sale + int(a.retencion * V.FS)]
            det_c = next((f[0] for f in ev if f[2] == k), None)
            det_p = next((f[0] for f in ev if f[3] == k), None)
            ms = lambda v: None if v is None else round((v - i_ev) / V.FS * 1e3, 1)
            x = dict(clase=clase, t_evento_ms=round(te * 1e3, 1),
                     pre_inferencias=len(pre), pre_falsos_crudos=sum(f[2] != reg for f in pre),
                     pre_falsos_publicados=sum(f[3] != reg for f in pre),
                     pre_clases=dict(Counter(nombres(cl, f[2]) for f in pre if f[2] != reg)),
                     retardo_cruda_ms=ms(det_c), retardo_publicada_ms=ms(det_p),
                     otras_publicadas_en_evento=dict(Counter(nombres(cl, f[3]) for f in ev if f[3] not in (k, reg))),
                     s_publicada_correcta=round(sum(f[3] == k for f in filas) * a.paso_ms / 1e3, 2),
                     conf_min_evento=round(min((f[4] for f in ev if f[3] == k), default=0.0), 3),
                     post_inferencias=len(post), post_no_regimen_crudas=sum(f[2] != reg for f in post),
                     post_clases=dict(Counter(nombres(cl, f[2]) for f in post)),
                     secuencia_publicada=secuencia(cl, filas), secuencia_cruda=secuencia(cl, filas, 2))
            res[caso] = x
            tabla.append(x)
            print(f"{caso:<40s} FP previo {x['pre_falsos_crudos']:>2d}/{x['pre_inferencias']:<3d} "
                  f"retardo {str(x['retardo_publicada_ms']):>6s} ms  otras en evento {x['otras_publicadas_en_evento']}  "
                  f"posterior {x['post_clases']}")
    print("\nResumen por clase:")
    print(f"{'Clase':<13s}{'casos':>6s}{'detect.':>8s}{'retardo ms (mín/med/máx)':>28s}{'FP previo':>12s}"
          f"{'otra clase en evento':>22s}{'posterior ≠ Regimen':>21s}{'publicada mín. s':>18s}")
    por_clase = {}
    for clase in casos:
        t = [x for x in tabla if x["clase"] == clase]
        if not t:
            continue
        ret = [x["retardo_publicada_ms"] for x in t if x["retardo_publicada_ms"] is not None]
        s = dict(casos=len(t), detectados=len(ret),
                 retardo_ms=[min(ret), float(np.median(ret)), max(ret)] if ret else None,
                 fp_previo=sum(x["pre_falsos_crudos"] for x in t), inf_previo=sum(x["pre_inferencias"] for x in t),
                 casos_con_otra_clase=sum(bool(x["otras_publicadas_en_evento"]) for x in t),
                 s_publicada_min=min(x["s_publicada_correcta"] for x in t),
                 post_no_regimen=sum(x["post_no_regimen_crudas"] for x in t),
                 inf_post=sum(x["post_inferencias"] for x in t))
        por_clase[clase] = s
        rr = "—" if not ret else f"{s['retardo_ms'][0]:.0f} / {s['retardo_ms'][1]:.0f} / {s['retardo_ms'][2]:.0f}"
        print(f"{clase:<13s}{s['casos']:>6d}{s['detectados']:>8d}{rr:>28s}"
              f"{str(s['fp_previo']) + '/' + str(s['inf_previo']):>12s}{s['casos_con_otra_clase']:>22d}"
              f"{str(s['post_no_regimen']) + '/' + str(s['inf_post']):>21s}{s['s_publicada_min']:>18.2f}")
    SALIDA["deslizante"] = dict(parametros=dict(paso_ms=a.paso_ms, umbral=a.umbral, retencion=a.retencion, confirmar=a.confirmar,
                                                pre=a.pre, post=a.post), por_clase=por_clase, casos=res)


# ==========================================================================
def prueba_tiempos(cl, a, casos):
    titulo("TIEMPOS en este equipo")
    import platform
    d = np.load(V.DATASET_NPZ, allow_pickle=True)
    X = d["X"]                                       # el .npz se descomprime una sola vez
    rng = np.random.default_rng(0)
    idx = rng.integers(0, len(X), 300)
    pre, mod = [], []
    for i in idx:
        _, a1, a2 = cl.clasificar(X[i][16:].astype(np.float32))
        pre.append(a1); mod.append(a2)
    tot = np.array(pre) + np.array(mod)
    est = lambda v: dict(media=round(float(np.mean(v)), 2), p50=round(float(np.percentile(v, 50)), 2),
                         p95=round(float(np.percentile(v, 95)), 2), max=round(float(np.max(v)), 2))
    x = cl.preprocesar(X[0][16:].astype(np.float32))
    t = []
    for _ in range(30):
        t0 = time.perf_counter(); cl.modelo.predict(x, verbose=0); t.append((time.perf_counter() - t0) * 1e3)
    r = dict(equipo=platform.platform(), python=platform.python_version(), cpus=os.cpu_count(),
             preprocesado_ms=est(pre), modelo_ms=est(mod), total_ms=est(tot), predict_ms=est(t))
    print(f"Equipo: {r['equipo']}, Python {r['python']}, {r['cpus']} CPU")
    for n in ("preprocesado_ms", "modelo_ms", "total_ms", "predict_ms"):
        print(f"  {n:<16s} {r[n]}")
    caso = next(c for l in casos.values() for c in l)
    ruta = V.CAPTURAS / caso.split("_")[0] / f"{caso}.pcapng"
    if ruta.is_file():
        t0 = time.perf_counter(); cnt, _, _ = decodificar_pcap(ruta); dt_ = time.perf_counter() - t0
        r["decodificacion_tramas_por_s"] = round(len(cnt) / dt_)
        print(f"  decodificación desde archivo: {r['decodificacion_tramas_por_s']} tramas/s (la MU envía 4800)")
        # reproducción a ritmo real: ¿el lazo completo sostiene 4800 tramas/s + una inferencia por paso?
        rr = ejecutar(args_vivo("--velocidad", 1, "--paso-ms", a.paso_ms,
                                "--registro", V.RESULTADOS_PRUEBAS / "tiempo_real.csv"),
                      fuente=R.FuentePcap([ruta], velocidad=1.0), clasif=cl, silencioso=True)
        esperadas = (rr["muestras"] - cl.n_ventana) // int(a.paso_ms * 1e-3 * V.FS)
        filas = list(csv.DictReader(open(rr["registro"], encoding="utf-8")))
        edad = [float(f["ms_desde_llegada"]) for f in filas]
        r["tiempo_real"] = dict(muestras=rr["muestras"], huecos=rr["huecos"], inferencias=rr["inferencias"],
                                esperadas=int(esperadas), saltadas=rr["inferencias_saltadas"],
                                ms_desde_llegada=est(edad))
        print(f"  reproducción a ritmo real ({rr['muestras'] / V.FS:.1f} s): {rr['inferencias']} inferencias de "
              f"{esperadas} posibles, {rr['inferencias_saltadas']} bloques con inferencia saltada, huecos {rr['huecos']}; "
              f"ms desde la llegada de la última muestra hasta publicar: {r['tiempo_real']['ms_desde_llegada']}")
    SALIDA["tiempos"] = r


# ==========================================================================
def prueba_vigencia(cl, a):
    titulo("VIGENCIA con el servidor Modbus real y la lógica de PRG_IA (cliente_prueba_rtac.py)")
    sys.path.insert(0, str(V.MODBUS_DIR))
    from cliente_prueba_rtac import ClienteModbus, LogicaPRG_IA
    d = np.load(V.DATASET_NPZ, allow_pickle=True)
    senal, _ = R.senal_continua(d["X"][0], 120.0, 0.0)          # 2 min de régimen a ritmo real
    fuente = R.FuenteDataset([senal], velocidad=1.0)
    congelar = threading.Event()
    puerto = 5020
    args = V.argumentos(["--fuente", "dataset", "--host", "127.0.0.1", "--puerto", str(puerto),
                         "--registro", str(V.RESULTADOS_PRUEBAS / "vigencia.csv")])
    hilo = threading.Thread(target=ejecutar, args=(args,), daemon=True,
                            kwargs=dict(fuente=fuente, clasif=cl, congelar=congelar, silencioso=True))
    hilo.start()
    time.sleep(1.0)
    cli, logica = ClienteModbus("127.0.0.1", puerto), LogicaPRG_IA()
    PERIODO = 0.5                                                # igual al poll del RTAC

    def sondear():
        regs = cli.leer_holding(0, 6)
        return logica.actualizar(regs, time.monotonic()), regs

    def esperar(cond, tope):
        t0 = time.monotonic()
        while time.monotonic() - t0 < tope:
            r, regs = sondear()
            if cond(r, regs):
                return time.monotonic() - t0, r, regs
            time.sleep(PERIODO)
        return None, r, regs

    res, ok = {}, True

    def anotar(nombre, t, cond=True, extra=""):
        nonlocal ok
        bien = t is not None and cond
        ok &= bien
        res[nombre] = None if t is None else round(t, 2)
        print(f"[{'OK ' if bien else 'FALLA'}] {nombre}: {'no ocurrió' if t is None else '%.2f s' % t} {extra}")

    t, r, regs = esperar(lambda r, g: r["valido"], 15)
    anotar("arranque → ResultadoValido = True", t, extra=f"(clase {r['clase_mostrar']}, regs {regs})")
    hb0 = regs[3]; time.sleep(1.0); _, regs = sondear()
    anotar("el latido avanza con la inferencia", 0.0, regs[3] != hb0, f"({hb0} → {regs[3]})")

    fuente.cortada.set()                                         # dejan de llegar SV (cable, MU, receptor)
    t, r, regs = esperar(lambda r, g: not r["valido"], 6)
    anotar("sin SV → ResultadoValido = False (< 3 s)", t, t is not None and t < 3 and not (regs[4] & 2),
           f"(bit1 = {(regs[4] >> 1) & 1}, clase {regs[1] - 65536 if regs[1] > 32767 else regs[1]})")
    fuente.cortada.clear()
    t, r, regs = esperar(lambda r, g: r["valido"], 8)
    anotar("vuelven los SV → se recupera", t)

    congelar.set()                                               # la inferencia se cuelga; TCP sigue
    t, r, regs = esperar(lambda r, g: not r["valido"], 6)
    anotar("inferencia colgada → ResultadoValido = False (< 3 s)", t, t is not None and t < 3,
           f"(Estado = {regs[4]})")
    hb1 = regs[3]; time.sleep(1.0); _, regs = sondear()
    anotar("latido detenido durante el cuelgue", 0.0, regs[3] == hb1)
    congelar.clear()
    t, r, regs = esperar(lambda r, g: r["valido"], 8)
    anotar("fin del cuelgue → se recupera", t)

    fuente.detener()                                             # se mata el receptor: el programa termina
    t0 = time.monotonic(); t = None
    try:
        while time.monotonic() - t0 < 6:
            r, regs = sondear()
            if not r["valido"]:
                t = time.monotonic() - t0; break
            time.sleep(PERIODO)
    except (ConnectionError, OSError):
        t = time.monotonic() - t0                                # servidor cerrado: el RTAC deja de leer
    anotar("receptor detenido → no válido o conexión cerrada (< 3 s)", t, t is not None and t < 3)
    hilo.join(timeout=5)
    try:
        cli.cerrar()
    except Exception:
        pass
    print("RESULTADO:", "PASA" if ok else "FALLA", "(resolución de las medidas: un poll de 0,5 s)")
    SALIDA["vigencia"] = dict(pasa=ok, tiempos_s=res)


def prueba_modbus16():
    titulo("LAS 16 PRUEBAS de prueba_automatica.py (servidor Modbus sin cambios)")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "prueba_automatica.py"], cwd=V.MODBUS_DIR, env=env,
                       capture_output=True, text=True)
    ultima = (r.stdout.strip().splitlines() or ["(sin salida)"])[-1]
    print(r.stdout[-1500:], r.stderr[-500:])
    SALIDA["modbus16"] = dict(pasa=r.returncode == 0, resumen=ultima)


# ==========================================================================
def main() -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    todas = ["equivalencia", "decodificacion", "reproduccion", "deslizante", "tiempos", "vigencia", "modbus16"]
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pruebas", nargs="*", default=todas)
    p.add_argument("--modelo", type=Path, default=V.MODELO)
    p.add_argument("--por-clase", type=int, default=99, help="casos de prueba por clase en 'deslizante'")
    p.add_argument("--pcap-por-clase", type=int, default=2, help=".pcapng por clase en decodificacion/reproduccion")
    p.add_argument("--paso-ms", type=float, default=V.PASO_MS)
    p.add_argument("--retencion", type=float, default=V.RETENCION_S)
    p.add_argument("--umbral", type=float, default=V.UMBRAL_EVENTO)
    p.add_argument("--confirmar", type=int, default=V.CONFIRMAR)
    p.add_argument("--pre", type=float, default=2.0)
    p.add_argument("--post", type=float, default=2.0)
    a = p.parse_args()
    malas = [x for x in a.pruebas if x not in todas]
    if malas:
        sys.exit(f"Pruebas desconocidas: {malas}. Opciones: {todas}")
    V.RESULTADOS_PRUEBAS.mkdir(exist_ok=True)
    cl = None
    if set(a.pruebas) - {"modbus16"}:
        cl = Clasificador(a.modelo)
    casos_pcap = casos_de_prueba(a.modelo, a.pcap_por_clase)
    deco = None
    for nombre in a.pruebas:
        if nombre == "equivalencia": prueba_equivalencia(cl, a)
        elif nombre == "decodificacion": deco = prueba_decodificacion(cl, a, casos_pcap)
        elif nombre == "reproduccion":
            if deco is None:
                deco = prueba_decodificacion(cl, a, casos_pcap)
            prueba_reproduccion(cl, a, casos_pcap, deco)
        elif nombre == "deslizante": prueba_deslizante(cl, a, casos_de_prueba(a.modelo, a.por_clase))
        elif nombre == "tiempos": prueba_tiempos(cl, a, casos_pcap)
        elif nombre == "vigencia": prueba_vigencia(cl, a)
        elif nombre == "modbus16": prueba_modbus16()
    ruta = V.RESULTADOS_PRUEBAS / ("resumen_" + "_".join(a.pruebas if len(a.pruebas) < 4 else ["pruebas"]) + ".json")
    ruta.write_text(json.dumps(SALIDA, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    titulo("RESUMEN")
    for k, v in SALIDA.items():
        print(f"  {k:<15s} {'PASA' if v.get('pasa') else 'FALLA' if 'pasa' in v else 'medición (ver arriba)'}")
    print("Detalle en", ruta)
    return 0 if all(v.get("pasa", True) for v in SALIDA.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
