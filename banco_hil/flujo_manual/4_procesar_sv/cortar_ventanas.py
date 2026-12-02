"""
cortar_ventanas.py - Recorta, de la captura SV ya convertida a CSV (sv_pcap_a_csv.py),
ventanas de 1920 muestras (0,4 s a 4800 Hz, como Pacheco) alrededor de cada evento.

Typhoon repite el registro en bucle, asi que la captura trae el evento varias veces y, ademas,
un salto artificial cada vez que el registro vuelve a empezar. Este script:
  1. Revisa que smpCnt no tenga huecos (paquetes perdidos).
  2. Detecta todos los cambios bruscos.
  3. Si le das --t-evento (columna t_evento_s de resumen_casos.csv), se queda solo con los
     cambios que ocurren t_evento segundos despues de un reinicio del registro (= el evento real).
  4. Guarda cada ventana como CSV (IA IB IC VA VB VC) y un .npz con todas, forma (n, 1920, 6).

Uso:
  python cortar_ventanas.py caso_SV.csv --t-evento 0.35 --pre 0.1 --etiqueta reconexion_tripolar
"""
import argparse
import os

import numpy as np

FS = 4800
N_VENT = 1920
COLS = ["IA", "IB", "IC", "VA", "VB", "VC"]


def leer_csv(ruta):
    d = np.genfromtxt(ruta, delimiter=",", names=True, dtype=None, encoding="utf-8")
    return d


def detectar_cambios(x, fs=FS, f0=60.0, umbral=5.0, separacion=0.05):
    """x: (n, canales). Cambio ciclo a ciclo vs. el nivel tipico (mediana) de cada canal."""
    n_c = int(round(fs / f0))
    d = np.abs(x[n_c:] - x[:-n_c])
    ref = np.median(d, axis=0) + 1e-3 * np.max(np.abs(x), axis=0) + 1e-12
    marca = np.any(d > umbral * ref, axis=1)
    idx = np.where(marca)[0] + n_c
    cambios, ultimo = [], -10**9
    for i in idx:
        if i - ultimo > separacion * fs:
            cambios.append(i)
        ultimo = i
    return np.array(cambios, dtype=int)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_sv")
    ap.add_argument("--svid", default=None)
    ap.add_argument("--t-evento", type=float, default=None,
                    help="instante del evento dentro del registro (s), de resumen_casos.csv")
    ap.add_argument("--tol", type=float, default=0.02, help="tolerancia del emparejamiento (s)")
    ap.add_argument("--pre", type=float, default=0.1, help="tiempo antes del evento en la ventana (s)")
    ap.add_argument("--etiqueta", default="sin_etiqueta")
    ap.add_argument("--salida", default=None)
    a = ap.parse_args()

    d = leer_csv(a.csv_sv)
    if a.svid:
        d = d[d["svID"] == a.svid]
    cnt = d["smpCnt"].astype(int)
    salto = np.diff(cnt) % 4800
    perdidas = int(np.sum(salto[salto != 1] - 1)) if np.any(salto != 1) else 0
    print(f"Muestras: {len(d)} | paquetes perdidos segun smpCnt: {perdidas}")

    x = np.column_stack([d[c].astype(float) for c in COLS])
    cambios = detectar_cambios(x)
    print(f"Cambios detectados: {len(cambios)} en t = {np.round(cambios / FS, 3).tolist()}")

    if a.t_evento is not None and len(cambios) > 1:
        lag = int(round(a.t_evento * FS))
        tol = int(round(a.tol * FS))
        eventos = [c for c in cambios if np.any(np.abs((c - cambios) - lag) <= tol)]
        if not eventos:
            print("No se encontro el par reinicio->evento; se guardan todos los cambios. "
                  "Revisa --t-evento o etiqueta a mano.")
            eventos = list(cambios)
    else:
        eventos = list(cambios)

    pre = int(round(a.pre * FS))
    salida = a.salida or os.path.splitext(a.csv_sv)[0] + "_ventanas"
    os.makedirs(salida, exist_ok=True)
    ventanas = []
    for k, c in enumerate(eventos):
        i0 = c - pre
        if i0 < 0 or i0 + N_VENT > len(x):
            continue
        w = x[i0:i0 + N_VENT]
        ventanas.append(w)
        np.savetxt(os.path.join(salida, f"{a.etiqueta}_{k:03d}.csv"), w, delimiter=",",
                   header=",".join(COLS), comments="", fmt="%.4f")
    ventanas = np.array(ventanas)
    np.savez(os.path.join(salida, f"{a.etiqueta}.npz"), X=ventanas,
             y=np.array([a.etiqueta] * len(ventanas)))
    print(f"Ventanas guardadas: {len(ventanas)} de {N_VENT} muestras -> {salida}")


if __name__ == "__main__":
    main()
