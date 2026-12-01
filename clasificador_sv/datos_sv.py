#!/usr/bin/env python3
"""
datos_sv.py — Carga del .npz, calibración, grupos, particiones, diezmado,
normalización, desplazamiento y oclusión.

    python datos_sv.py --resumen
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

import numpy as np

import config_sv as C


# ==========================================================================
# Carga y calibración
# ==========================================================================
def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as fh:
        for bloque in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def cargar(ruta: Path | None = None, solo_balanceado: bool = False,
           con_regimen: bool = True) -> dict:
    """Carga el dataset y lo lleva a amperios/voltios primarios reales.

    Detecta si el .npz ya viene calibrado comparando la tensión de régimen con
    230 kV·√2/√3 ≈ 187,8 kV pico (≈ 633 kV pico significa "falta calibrar").
    """
    ruta = Path(ruta or C.DATASET_NPZ)
    if not ruta.is_file():
        raise FileNotFoundError(
            f"No existe {ruta}. Usa --datos o la variable SV_DATASET_NPZ.")
    d = np.load(ruta, allow_pickle=True)
    X = d["X"].astype(np.float32)
    columnas = [str(c) for c in d["columnas"]]
    if columnas != C.CANALES:
        raise ValueError(f"Columnas inesperadas: {columnas}")
    y_txt = d["y"].astype(str)
    desconocidas = set(y_txt) - set(C.CLASES_EVENTO)
    if desconocidas:
        raise ValueError(f"Clases desconocidas: {desconocidas}")

    # Tensión pico de régimen: mediana del máximo en el primer ciclo útil.
    tramo = X[:, C.DESCARTE_INICIAL:C.DESCARTE_INICIAL + C.MUESTRAS_CICLO, 3:6]
    v_pico = float(np.median(np.abs(tramo).max(axis=1)))
    razon = v_pico / C.V_NOMINAL_PICO
    if 0.9 < razon < 1.1:
        calibrado_en_origen = True
    elif 0.9 < razon / C.CAL_MU_V < 1.1:
        calibrado_en_origen = False
        X[..., 0:3] /= C.CAL_MU_I
        X[..., 3:6] /= C.CAL_MU_V
    else:
        raise ValueError(f"Tensión de régimen {v_pico/1e3:.1f} kV pico: no coincide "
                         "ni con el dataset calibrado ni sin calibrar.")
    v_pico_final = v_pico if calibrado_en_origen else v_pico / C.CAL_MU_V

    datos = {
        "X": X,
        "y": np.array([C.CLASE_A_IDX[c] for c in y_txt], dtype=np.int64),
        "clase": y_txt,
        "caso": d["caso"].astype(str),
        "angulo": d["angulo"].astype(float),
        "repeticion": d["repeticion"].astype(int),
        "ruta": str(ruta),
        "sha256": sha256(ruta),
        "calibrado_en_origen": calibrado_en_origen,
        "v_pico_regimen": v_pico_final,
    }
    datos["circuito"] = datos["clase"].copy()       # circuito del que sale la ventana
    datos["grupo"] = np.array([grupo(c, a, k) for c, a, k in
                               zip(datos["caso"], datos["angulo"], datos["clase"])])
    if solo_balanceado:                     # descarta las repeticiones extra
        m = datos["repeticion"] < 7
        for k in CAMPOS:
            datos[k] = datos[k][m]
    if con_regimen:
        construir_regimen(datos)
    return datos


CAMPOS = ("X", "y", "clase", "caso", "angulo", "repeticion", "grupo", "circuito")


def construir_regimen(datos: dict) -> None:
    """Añade la clase `Regimen`: ventanas de régimen permanente, sin evento.

    El dataset no tiene capturas sin evento. Se construyen repitiendo en fase
    los 2 primeros ciclos útiles (antes de cualquier evento) de ventanas reales,
    hasta llenar los 0,4 s. Hay régimen de los cuatro circuitos, así que la red
    tiene que distinguir cada evento del régimen permanente de su mismo circuito.

    Cada ventana de régimen hereda el grupo del caso del que procede: nunca
    queda en una partición distinta de la de su caso de origen.
    """
    m = np.isin(datos["repeticion"], C.REPETICIONES_REGIMEN)
    idx = np.where(m)[0]
    c0, n = C.DESCARTE_INICIAL, C.MUESTRAS_REGIMEN
    t = np.arange(datos["X"].shape[1])
    Xr = datos["X"][idx][:, c0 + (t - c0) % n, :]
    Xr[:, :c0] = datos["X"][idx][:, :c0]           # tramo descartado: se deja igual
    nuevo = {
        "X": Xr,
        "y": np.full(len(idx), C.CLASE_A_IDX[C.CLASE_REGIMEN], dtype=np.int64),
        "clase": np.full(len(idx), C.CLASE_REGIMEN),
        "caso": np.array([f"{C.CLASE_REGIMEN}_{c}" for c in datos["caso"][idx]]),
        "angulo": datos["angulo"][idx], "repeticion": datos["repeticion"][idx],
        "grupo": datos["grupo"][idx], "circuito": datos["circuito"][idx],
    }
    for k in CAMPOS:
        datos[k] = np.concatenate([datos[k], nuevo[k]])


# ==========================================================================
# Grupos y particiones (sin fugas)
# ==========================================================================
def grupo(caso: str, angulo: float, clase: str) -> str:
    """Grupo al que pertenece una ventana; un grupo nunca se reparte.

    - Eventos de ATP: los casos θ y θ+180° son casi espejo → se agrupan por
      `angulo % 180` (y por tanto también todas las repeticiones del caso).
    - IA: los 4 ángulos de un perfil E01…E18 comparten forma → grupo = perfil
      (primeros 7 caracteres del caso, p. ej. `IA_E07_`).
    """
    if clase == "IA":
        return caso[:7]
    return f"{clase}_a{int(round(angulo)) % 180:03d}"


def parametros_ia(caso: str) -> dict:
    """Extrae potencia, frecuencia de oscilación y rampa del nombre de un caso IA."""
    m = re.match(r"IA_(E\d+)_P(\d+)MW_f([\dp]+)Hz_r(\d+)ms_ang(\d+)", caso)
    if not m:
        return {}
    return {"perfil": m.group(1), "P_MW": int(m.group(2)),
            "f_osc_Hz": float(m.group(3).replace("p", ".")),
            "rampa_ms": int(m.group(4))}


def particion_fija(datos: dict, semilla: int = C.SEMILLA) -> dict:
    """70/15/15 aprox., estratificada por clase y agrupada. Devuelve índices."""
    rng = np.random.default_rng(semilla)
    en = {"entrenamiento": [], "validacion": [], "prueba": []}
    # Se reparten los grupos de cada circuito; las ventanas de régimen comparten
    # grupo con su caso de origen y por tanto caen en la misma partición.
    for circuito in C.CLASES_EVENTO:
        grupos = np.unique(datos["grupo"][datos["circuito"] == circuito])
        grupos = rng.permutation(grupos)
        n_pr = max(1, int(round(C.FRAC_PRUEBA * len(grupos))))
        n_va = max(1, int(round(C.FRAC_VAL * len(grupos))))
        reparto = {"prueba": grupos[:n_pr], "validacion": grupos[n_pr:n_pr + n_va],
                   "entrenamiento": grupos[n_pr + n_va:]}
        for nombre, gs in reparto.items():
            en[nombre].append(np.where(np.isin(datos["grupo"], gs))[0])
    part = {n: np.sort(np.concatenate(v)) for n, v in en.items()}
    verificar_sin_fugas(datos, part)
    return part


def pliegues_cv(datos: dict, semilla: int, n: int = C.CV_PLIEGUES):
    """Genera (entrenamiento, validación, prueba) con StratifiedGroupKFold.

    El pliegue externo es la prueba. De lo que queda se separa, también por
    grupos y estratificada, una validación para el early stopping.
    """
    from sklearn.model_selection import StratifiedGroupKFold
    y, g = datos["y"], datos["grupo"]
    externo = StratifiedGroupKFold(n_splits=n, shuffle=True, random_state=semilla)
    for i, (resto, prueba) in enumerate(externo.split(y, y, g)):
        interno = StratifiedGroupKFold(n_splits=n, shuffle=True,
                                       random_state=semilla + 1000 + i)
        tr, va = next(interno.split(y[resto], y[resto], g[resto]))
        part = {"entrenamiento": resto[tr], "validacion": resto[va], "prueba": prueba}
        verificar_sin_fugas(datos, part)
        yield i, part


def verificar_sin_fugas(datos: dict, part: dict) -> None:
    """Ningún grupo (ni caso) puede aparecer en dos particiones."""
    nombres = list(part)
    for i, a in enumerate(nombres):
        for b in nombres[i + 1:]:
            for campo in ("grupo", "caso"):
                comunes = set(datos[campo][part[a]]) & set(datos[campo][part[b]])
                assert not comunes, f"FUGA: {campo} {sorted(comunes)[:5]} en {a} y {b}"
    todos = np.concatenate([part[n] for n in nombres])
    assert len(todos) == len(set(todos.tolist())), "FUGA: ventana repetida"


def guardar_particiones(datos: dict, part: dict, ruta: Path) -> None:
    """CSV con la lista de casos de cada partición."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["particion", "clase", "grupo", "caso", "angulo", "ventanas"])
        for nombre, idx in part.items():
            casos, cuenta = np.unique(datos["caso"][idx], return_counts=True)
            for c, n in zip(casos, cuenta):
                j = idx[np.where(datos["caso"][idx] == c)[0][0]]
                w.writerow([nombre, datos["clase"][j], datos["grupo"][j], c,
                            datos["angulo"][j], int(n)])


def leer_particiones(datos: dict, ruta: Path) -> dict:
    """Reconstruye los índices de una partición guardada."""
    por_caso: dict[str, str] = {}
    with open(ruta, encoding="utf-8") as fh:
        for fila in csv.DictReader(fh):
            por_caso[fila["caso"]] = fila["particion"]
    part: dict[str, list] = {}
    for i, c in enumerate(datos["caso"]):
        if c in por_caso:
            part.setdefault(por_caso[c], []).append(i)
    part = {n: np.array(v) for n, v in part.items()}
    verificar_sin_fugas(datos, part)
    return part


# ==========================================================================
# Preprocesamiento
# ==========================================================================
def indices_canales(canales: str) -> list[int]:
    return {"todos": [0, 1, 2, 3, 4, 5], "corrientes": [0, 1, 2],
            "tensiones": [3, 4, 5]}[canales]


def preparar(X: np.ndarray, fs: int, canales: str = "todos",
             recorte: str = "completo") -> np.ndarray:
    """Descarta el salto inicial, diezma con antialiasing y elige canales.

    recorte "previo": conserva solo el régimen anterior a cualquier evento
    (0,0033–0,040 s; el evento más temprano empieza en 0,045 s). Sirve como
    control: si la red acierta sin ver ningún evento, las clases se distinguen
    por el punto de operación de cada circuito y no por el evento.
    """
    if C.FS % fs:
        raise ValueError(f"fs={fs} no divide a {C.FS}")
    q = C.FS // fs
    X = X[:, C.DESCARTE_INICIAL:, :][..., indices_canales(canales)]
    if recorte == "previo":
        X = X[:, :C.MUESTRAS_PREVIO, :]
    elif recorte != "completo":
        raise ValueError(recorte)
    if q > 1:
        from scipy.signal import decimate
        X = decimate(X.astype(np.float64), q, ftype="fir", axis=1, zero_phase=True)
    return np.ascontiguousarray(X, dtype=np.float32)


class Normalizador:
    """Normalización ajustada SOLO con entrenamiento.

    - "zscore": media y desviación por canal (opción principal).
    - "ventana": tensiones / 187,8 kV pico y corrientes / RMS de la propia
      ventana (común a las tres fases). No usa la etiqueta y borra el nivel
      absoluto de corriente, que por sí solo delata la clase (control de atajo).
    """

    def __init__(self, modo: str = "zscore", canales: str = "todos"):
        if modo not in ("zscore", "ventana"):
            raise ValueError(modo)
        self.modo, self.canales = modo, canales
        self.mu = self.sd = None

    def ajustar(self, X: np.ndarray) -> "Normalizador":
        if self.modo == "zscore":
            self.mu = X.mean(axis=(0, 1)).astype(np.float64)
            self.sd = X.std(axis=(0, 1)).astype(np.float64)
            self.sd[self.sd == 0] = 1.0
        return self

    def transformar(self, X: np.ndarray) -> np.ndarray:
        if self.modo == "zscore":
            return ((X - self.mu) / self.sd).astype(np.float32)
        X = X.astype(np.float32).copy()
        nombres = [C.CANALES[i] for i in indices_canales(self.canales)]
        i_idx = [j for j, n in enumerate(nombres) if n.startswith("I")]
        v_idx = [j for j, n in enumerate(nombres) if n.startswith("V")]
        if v_idx:
            X[..., v_idx] /= C.V_NOMINAL_PICO
        if i_idx:
            rms = np.sqrt((X[..., i_idx] ** 2).mean(axis=(1, 2), keepdims=True))
            X[..., i_idx] /= np.maximum(rms, 1e-6)
        return X

    def guardar(self, ruta: Path) -> None:
        ruta.write_text(json.dumps({
            "modo": self.modo, "canales": self.canales,
            "mu": None if self.mu is None else self.mu.tolist(),
            "sd": None if self.sd is None else self.sd.tolist()}, indent=2),
            encoding="utf-8")

    @classmethod
    def leer(cls, ruta: Path) -> "Normalizador":
        d = json.loads(ruta.read_text(encoding="utf-8"))
        n = cls(d["modo"], d["canales"])
        if d["mu"] is not None:
            n.mu, n.sd = np.array(d["mu"]), np.array(d["sd"])
        return n


# ==========================================================================
# Controles: desplazamiento y oclusión
# ==========================================================================
def desplazar(X: np.ndarray, semilla: int) -> np.ndarray:
    """Desplazamiento circular aleatorio de cada ventana (misma fase en los 6 canales).

    El evento puede quedar en cualquier posición: el instante deja de informar
    sobre la clase. El empalme del desplazamiento aparece en todas las clases.
    """
    rng = np.random.default_rng(semilla)
    k = rng.integers(0, X.shape[1], size=len(X))
    return np.stack([np.roll(x, int(s), axis=0) for x, s in zip(X, k)])


def ocluir(X: np.ndarray, clases: np.ndarray, modo: str) -> np.ndarray:
    """Sustituye el evento por régimen permanente previo (a 4800 Hz, en crudo).

    modo "tramo": solo el intervalo TRAMO_EVENTO de la clase; después del tramo
                  queda la señal original (incluido el régimen posterior).
    modo "resto": desde el inicio del evento hasta el final; la ventana queda
                  como régimen permanente previo puro, sin evento ni post-evento.
    El relleno repite los dos primeros ciclos útiles de la propia ventana (continuación
    periódica en fase), de modo que no se introduce ningún salto artificial.
    """
    X = X.copy()
    n, c0 = C.MUESTRAS_REGIMEN, C.DESCARTE_INICIAL
    for i, k in enumerate(clases):
        if str(k) not in C.TRAMO_EVENTO:             # Regimen: no hay evento que ocluir
            continue
        ini, fin = C.TRAMO_EVENTO[str(k)]
        a = int(round(ini * C.FS))
        b = X.shape[1] if (modo == "resto" or fin is None) else int(round(fin * C.FS))
        ciclo = X[i, c0:c0 + n]                      # dos ciclos de régimen previo
        t = np.arange(a, b)
        X[i, a:b] = ciclo[(t - c0) % n]
    return X


# ==========================================================================
# Resumen
# ==========================================================================
def resumen(datos: dict, semilla: int = C.SEMILLA) -> dict:
    X = datos["X"]
    print("=" * 72)
    print("RESUMEN DEL DATASET DE SAMPLED VALUES")
    print("=" * 72)
    print(f"Archivo : {datos['ruta']}")
    print(f"SHA-256 : {datos['sha256']}")
    print(f"Forma de X: {X.shape}  ({X.dtype})   canales: {C.CANALES}")
    print(f"Calibración: {'ya venía calibrado' if datos['calibrado_en_origen'] else 'aplicada aquí (I/0,300, V/3,372)'}"
          f" → tensión de régimen {datos['v_pico_regimen']/1e3:.1f} kV pico "
          f"(nominal {C.V_NOMINAL_PICO/1e3:.1f} kV)")
    print(f"\n{'Clase':<14s}{'Ventanas':>9s}{'Casos':>7s}{'Grupos':>8s}")
    for k, nombre in enumerate(C.CLASES):
        m = datos["y"] == k
        print(f"{nombre:<14s}{m.sum():>9d}{len(np.unique(datos['caso'][m])):>7d}"
              f"{len(np.unique(datos['grupo'][m])):>8d}")
    mr = datos["clase"] == C.CLASE_REGIMEN
    print(f"  (Regimen se construye con el tramo previo al evento; por circuito: "
          f"{ {c: int((datos['circuito'][mr] == c).sum()) for c in C.CLASES_EVENTO} })")
    print(f"{'TOTAL':<14s}{len(X):>9d}{len(np.unique(datos['caso'])):>7d}"
          f"{len(np.unique(datos['grupo'])):>8d}")

    part = particion_fija(datos, semilla)
    print(f"\nPartición fija (semilla {semilla}), agrupada y estratificada:")
    print(f"{'Partición':<15s}{'Ventanas':>9s}{'%':>7s}{'Casos':>7s}{'Grupos':>8s}   por clase")
    for nombre, idx in part.items():
        por = {c: int((datos['y'][idx] == k).sum()) for k, c in enumerate(C.CLASES)}
        print(f"{nombre:<15s}{len(idx):>9d}{100*len(idx)/len(X):>7.1f}"
              f"{len(np.unique(datos['caso'][idx])):>7d}"
              f"{len(np.unique(datos['grupo'][idx])):>8d}   {por}")
    verificar_sin_fugas(datos, part)
    print("\nVerificación de fugas: OK — ningún grupo ni caso aparece en dos particiones.")
    n_cv = 0
    for s in C.CV_SEMILLAS:
        for _, p in pliegues_cv(datos, s):
            n_cv += 1
    print(f"Validación cruzada: {n_cv} pliegues ({C.CV_PLIEGUES} × {len(C.CV_SEMILLAS)} "
          "semillas) verificados sin fugas.")
    print("=" * 72)
    return part


if __name__ == "__main__":
    C.consola_utf8()
    ap = argparse.ArgumentParser(description="Datos del clasificador SV")
    ap.add_argument("--resumen", action="store_true")
    ap.add_argument("--datos", type=Path, default=None)
    ap.add_argument("--semilla", type=int, default=C.SEMILLA)
    ap.add_argument("--guardar-particiones", type=Path, default=None,
                    help="CSV donde guardar la lista de casos por partición")
    a = ap.parse_args()
    d = cargar(a.datos)
    p = resumen(d, a.semilla)
    if a.guardar_particiones:
        guardar_particiones(d, p, a.guardar_particiones)
        print(f"Particiones guardadas en {a.guardar_particiones}")
