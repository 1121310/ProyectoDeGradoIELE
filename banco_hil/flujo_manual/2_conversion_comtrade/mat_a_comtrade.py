"""
mat_a_comtrade.py

Convierte un archivo .mat (generado por pl42mat a partir de un .pl4 de ATP)
a un par de archivos COMTRADE (.cfg + .dat), formato IEEE Std C37.111,
para que el bloque comtrade_reader() ya existente en Typhoon HIL pueda
leerlo sin cambios.

Uso basico:
    python mat_a_comtrade.py entrada.mat salida_base

Genera: salida_base.cfg  y  salida_base.dat

Si no conoces los nombres exactos de las variables dentro del .mat,
corre primero:
    python mat_a_comtrade.py entrada.mat --inspect
"""

import sys
import argparse
import numpy as np
import scipy.io as sio
from datetime import datetime


def inspect_mat(path_mat):
    """Lista las variables del .mat para identificar tiempo y canales."""
    data = sio.loadmat(path_mat, squeeze_me=True)
    print(f"Variables encontradas en {path_mat}:")
    for k, v in data.items():
        if k.startswith("__"):
            continue
        arr = np.asarray(v)
        print(f"  {k:20s}  shape={arr.shape}  dtype={arr.dtype}")
    return data


def cargar_senales(path_mat, var_tiempo=None, canales=None):
    """
    Carga el .mat y devuelve (t, dict_canales).

    var_tiempo: nombre de la variable de tiempo. Si es None, se intenta
                autodetectar buscando un vector 1D monotonamente creciente.
    canales:    lista de nombres de variable a exportar como canales
                analogicos. Si es None, se exportan todas las variables
                numericas 1D del mismo largo que el tiempo (excepto la
                propia variable de tiempo).
    """
    data = sio.loadmat(path_mat, squeeze_me=True)
    data = {k: v for k, v in data.items() if not k.startswith("__")}

    # --- localizar vector de tiempo ---
    if var_tiempo is not None:
        t = np.asarray(data[var_tiempo], dtype=float).ravel()
    else:
        candidatos = []
        for k, v in data.items():
            arr = np.asarray(v)
            if arr.ndim == 1 and arr.size > 10:
                d = np.diff(arr.astype(float))
                if np.all(d > 0) and np.std(d) / np.mean(d) < 1e-3:
                    candidatos.append((k, arr))
        if not candidatos:
            raise ValueError(
                "No se pudo autodetectar el vector de tiempo. "
                "Pasa --tiempo NOMBRE_VARIABLE explicitamente. "
                "Usa --inspect para ver las variables disponibles."
            )
        var_tiempo, t = candidatos[0]
        t = t.astype(float)
        print(f"[auto] Vector de tiempo detectado: '{var_tiempo}' "
              f"({t.size} muestras, dt={t[1]-t[0]:.6g}s)")

    n = t.size

    # --- localizar canales ---
    if canales is None:
        canales = []
        for k, v in data.items():
            if k == var_tiempo:
                continue
            arr = np.asarray(v)
            if arr.ndim == 1 and arr.size == n and np.issubdtype(arr.dtype, np.number):
                canales.append(k)
        if not canales:
            raise ValueError(
                "No se encontraron canales del mismo largo que el tiempo. "
                "Usa --inspect y pasa --canales NOMBRE1 NOMBRE2 ..."
            )
        print(f"[auto] Canales detectados ({len(canales)}): {canales}")

    señales = {}
    for c in canales:
        arr = np.asarray(data[c], dtype=float).ravel()
        if arr.size != n:
            raise ValueError(f"Canal '{c}' tiene {arr.size} muestras, "
                              f"se esperaban {n} (igual al tiempo).")
        señales[c] = arr

    return t, señales


def clasificar_unidad(nombre):
    """Heuristica simple: nombres que empiezan con V -> voltios, I -> amperios."""
    n = nombre.upper()
    if n.startswith("V"):
        return "V"
    if n.startswith("I"):
        return "A"
    return ""


def escribir_comtrade(t, señales, base_out, station_name="ATP_MODEL",
                       rec_dev_id="1", freq_nominal=60.0):
    """
    Escribe base_out.cfg y base_out.dat en formato COMTRADE ASCII,
    IEEE Std C37.111 (version 1999, formato ASCII de datos).
    """
    n_samples = t.size
    canales = list(señales.keys())
    n_analog = len(canales)
    n_digital = 0

    dt = np.diff(t)
    fs = 1.0 / np.mean(dt)  # frecuencia de muestreo estimada

    # ---------------- .cfg ----------------
    cfg_lines = []
    cfg_lines.append(f"{station_name},{rec_dev_id},1999")
    cfg_lines.append(f"{n_analog + n_digital},{n_analog}A,{n_digital}D")

    for idx, nombre in enumerate(canales, start=1):
        unidad = clasificar_unidad(nombre)
        # An,ch_id,ph,ccbm,uu,a,b,skew,min,max,primary,secondary,PS
        # a=1 (multiplicador), b=0 (offset) -> el .dat ya trae el valor real
        cfg_lines.append(
            f"{idx},{nombre},,,{unidad},1,0,0,-99999,99999,1,1,P"
        )

    cfg_lines.append(f"{freq_nominal:g}")
    cfg_lines.append("1")  # 1 tasa de muestreo (uniforme)
    cfg_lines.append(f"{fs:.6f},{n_samples}")

    fecha_inicio = datetime.now()
    ts_str = fecha_inicio.strftime("%d/%m/%Y,%H:%M:%S.%f")[:-3]
    cfg_lines.append(ts_str)  # fecha/hora primer muestra
    cfg_lines.append(ts_str)  # fecha/hora del disparo (misma por defecto)
    cfg_lines.append("ASCII")
    cfg_lines.append("1")  # factor de multiplicacion de tiempo

    with open(base_out + ".cfg", "w", newline="\r\n") as f:
        f.write("\n".join(cfg_lines) + "\n")

    # ---------------- .dat ----------------
    t_us = (t - t[0]) * 1e6  # tiempo en microsegundos desde la 1a muestra
    with open(base_out + ".dat", "w", newline="\r\n") as f:
        for i in range(n_samples):
            fila = [str(i + 1), f"{t_us[i]:.3f}"]
            for c in canales:
                fila.append(f"{señales[c][i]:.6f}")
            f.write(",".join(fila) + "\n")

    print(f"Escritos: {base_out}.cfg  y  {base_out}.dat")
    print(f"  Canales: {n_analog} analogicos, {n_digital} digitales")
    print(f"  Muestras: {n_samples}, fs~{fs:.1f} Hz")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mat_path", help="Ruta al archivo .mat de entrada")
    ap.add_argument("out_base", nargs="?", default=None,
                     help="Ruta base de salida (sin extension). "
                          "Por defecto: mismo nombre que el .mat")
    ap.add_argument("--inspect", action="store_true",
                     help="Solo lista las variables del .mat y termina")
    ap.add_argument("--tiempo", default=None,
                     help="Nombre de la variable de tiempo")
    ap.add_argument("--canales", nargs="+", default=None,
                     help="Nombres de las variables a exportar como canales")
    ap.add_argument("--freq", type=float, default=60.0,
                     help="Frecuencia nominal del sistema (Hz), default 60")
    args = ap.parse_args()

    if args.inspect:
        inspect_mat(args.mat_path)
        return

    out_base = args.out_base or args.mat_path.rsplit(".", 1)[0]

    t, señales = cargar_senales(args.mat_path, args.tiempo, args.canales)
    escribir_comtrade(t, señales, out_base, freq_nominal=args.freq)


if __name__ == "__main__":
    main()
