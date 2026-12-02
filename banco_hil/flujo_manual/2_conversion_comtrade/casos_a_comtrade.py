"""
casos_a_comtrade.py - Convierte en lote los .mat de ATP (Pl42mat, p.ej. a 1 MHz) a COMTRADE
de 6 canales (VA VB VC IA IB IC) a 10 kHz, listos para comtrade_inyection.tse de Cristancho.

Que hace con cada caso:
  1. Lee el .mat y toma los 6 canales que le indiques (en ese orden).
  2. Diezma con filtro antialiasing (resample_poly) a --fs (por defecto 10 kHz).
  3. Opcional: agrega prefalla repitiendo los primeros 3 ciclos (--pre-ms), para que el evento
     quede lejos del salto que se produce cuando Typhoon vuelve a empezar el registro.
  4. Revisa margenes del banco (AMP IN del CMS 356 = 7,07 V pico; 45,3 A pico secundario).
  5. Escribe .cfg/.dat (escritor de Cristancho) y un resumen_casos.csv.

Uso (en la carpeta 4_Conversion_COMTRADE_Python de Cristancho, porque reutiliza su escritor):
  python casos_a_comtrade.py CARPETA_MAT --canales vA vB vC iA iB iC --inspect
  python casos_a_comtrade.py CARPETA_MAT --canales vA vB vC iA iB iC --patron "*.mat" --pre-ms 300

Ver nombres de variables de un .mat:  python mat_a_comtrade.py archivo.mat --inspect
"""
import argparse
import csv
import glob
import os
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

from mat_a_comtrade import cargar_senales, escribir_comtrade, inspect_mat

AMP_IN_PICO = 7.071      # rango 5 V ef. del CMS 356
I_SEC_PICO = 45.25       # 32 A ef. por canal


def diezmar(t, senales, fs_obj):
    dt = float(np.median(np.diff(t)))
    fs_in = 1.0 / dt
    r = Fraction(fs_obj / fs_in).limit_denominator(10000)
    up, down = r.numerator, r.denominator
    out = {k: resample_poly(v, up, down, padtype="line") for k, v in senales.items()}
    n = len(next(iter(out.values())))
    t_out = t[0] + np.arange(n) / fs_obj
    return t_out, out, fs_in


def agregar_prefalla(t, senales, fs, pre_ms, f0=60.0):
    """Repite los primeros 3 ciclos (50 ms a 60 Hz, numero entero de muestras a 10 kHz)."""
    if pre_ms <= 0:
        return t, senales
    # Se copia el bloque de 50 ms que va de 50 a 100 ms (evita el borde del filtro al inicio)
    # y reemplaza tambien los primeros 50 ms; 3 ciclos = 500 muestras exactas a 10 kHz.
    n_bloque = int(round(3 / f0 * fs))
    n_rep = int(np.ceil(pre_ms / 1000 * fs / n_bloque)) + 1
    out = {k: np.concatenate([np.tile(v[n_bloque:2 * n_bloque], n_rep), v[n_bloque:]])
           for k, v in senales.items()}
    n = len(next(iter(out.values())))
    return np.arange(n) / fs, out


def instante_evento(senales, nombres, fs, f0=60.0):
    """Primera muestra donde el cambio ciclo a ciclo de alguna senal supera 5x el de los
    primeros 2 ciclos (detector simple; sirve para eventos sin falla como banco o carga)."""
    n_c = int(round(fs / f0))
    idx_min = None
    for k in nombres:
        x = senales[k]
        d = np.abs(x[n_c:] - x[:-n_c])
        ref = np.max(d[:2 * n_c]) + 1e-6 * np.max(np.abs(x))
        idx = np.where(d > 5 * ref)[0]
        if idx.size:
            i = idx[0] + n_c
            idx_min = i if idx_min is None else min(idx_min, i)
    return None if idx_min is None else idx_min / fs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("carpeta")
    ap.add_argument("--canales", nargs=6, required=True,
                    metavar=("VA", "VB", "VC", "IA", "IB", "IC"))
    ap.add_argument("--patron", default="*.mat")
    ap.add_argument("--fs", type=float, default=10000.0)
    ap.add_argument("--pre-ms", type=float, default=0.0)
    ap.add_argument("--esc-v", type=float, default=115020.0, help="60 x RTP")
    ap.add_argument("--esc-i", type=float, default=2560.0, help="6.4 x RCT")
    ap.add_argument("--rct", type=float, default=400.0)
    ap.add_argument("--salida", default=None)
    ap.add_argument("--inspect", action="store_true", help="inspecciona el primer .mat y sale")
    a = ap.parse_args()

    archivos = sorted(glob.glob(os.path.join(a.carpeta, a.patron)))
    if not archivos:
        raise SystemExit(f"No hay '{a.patron}' en {a.carpeta}")
    if a.inspect:
        inspect_mat(archivos[0])
        return

    salida = a.salida or os.path.join(a.carpeta, "COMTRADE_10k")
    os.makedirs(salida, exist_ok=True)
    filas, problemas = [], []
    for arch in archivos:
        nombre = os.path.splitext(os.path.basename(arch))[0]
        try:
            t, s = cargar_senales(arch, canales=list(a.canales))
            t, s, fs_in = diezmar(t, s, a.fs)
            t, s = agregar_prefalla(t, s, a.fs, a.pre_ms)
            # renombrar a VA..IC para que el orden y las unidades queden claros en Typhoon
            s = dict(zip(["VA", "VB", "VC", "IA", "IB", "IC"], [s[c] for c in a.canales]))
            v_pk = max(np.max(np.abs(s[k])) for k in ("VA", "VB", "VC"))
            i_pk = max(np.max(np.abs(s[k])) for k in ("IA", "IB", "IC"))
            ao_v, ao_i = v_pk / a.esc_v, i_pk / a.esc_i
            i_sec = i_pk / a.rct
            ok = ao_v < AMP_IN_PICO and ao_i < AMP_IN_PICO and i_sec < I_SEC_PICO
            t_ev = instante_evento(s, ["IA", "IB", "IC", "VA", "VB", "VC"], a.fs)
            escribir_comtrade(t, s, os.path.join(salida, nombre))
            filas.append([nombre, f"{fs_in:.0f}", len(t), f"{t[-1]:.4f}",
                          "" if t_ev is None else f"{t_ev:.4f}", f"{v_pk:.0f}", f"{i_pk:.1f}",
                          f"{ao_v:.3f}", f"{ao_i:.3f}", f"{i_sec:.2f}", "OK" if ok else "EXCEDE"])
            if not ok:
                problemas.append(nombre)
        except Exception as e:
            print(f"[ERROR] {nombre}: {e}")
            problemas.append(nombre)

    with open(os.path.join(salida, "resumen_casos.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["caso", "fs_original", "muestras", "duracion_s", "t_evento_s", "V_pico",
                    "I_pico", "AO_V_pico", "AO_I_pico", "I_sec_pico", "estado"])
        w.writerows(filas)

    print(f"\n{len(filas)}/{len(archivos)} convertidos -> {salida}")
    print(f"Resumen: {os.path.join(salida, 'resumen_casos.csv')}")
    if problemas:
        print("Revisar (exceden limites o fallaron):", *problemas, sep="\n  - ")
    else:
        print("Todos dentro de los limites del banco (AMP IN < 7,07 V, I sec < 45,3 A pico).")


if __name__ == "__main__":
    main()
