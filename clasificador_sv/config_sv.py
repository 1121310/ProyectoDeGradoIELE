"""
config_sv.py — Configuración central del clasificador LSTM de Sampled Values.

Réplica de la Sección III (formas de onda, IEC 61850-9-2) del paper de
Pacheco Pérez, Tovar Lozada, Forero Rodríguez y Ramos López (Uniandes), más la
clase nueva `IA` (inicio de entrenamiento de IA en un centro de datos).

Todo lo modificable vive aquí o se pasa por línea de comandos.
"""
from __future__ import annotations

import os
import random
import sys
from pathlib import Path

# --------------------------------------------------------------------------
# 1. Rutas
# --------------------------------------------------------------------------
RAIZ = Path(__file__).resolve().parent
RESULTADOS = RAIZ / "resultados"

# Dataset fuente (SOLO LECTURA). Por defecto, el dataset de eventos que se arma
# desde banco_hil/Capturas_SV/dataset_total.npz como indica el README. Se puede
# cambiar con la variable de entorno SV_DATASET_NPZ o con --datos.
DATASET_POR_DEFECTO = RAIZ.parent / "banco_hil" / "Capturas_SV" / "dataset_eventos.npz"
DATASET_NPZ = Path(os.environ.get("SV_DATASET_NPZ", DATASET_POR_DEFECTO))

# --------------------------------------------------------------------------
# 2. Señal y calibración de la Merging Unit
# --------------------------------------------------------------------------
FS = 4800                    # muestras/s (80 por ciclo a 60 Hz)
F_RED = 60.0
MUESTRAS_CICLO = 80
CANALES = ["IA", "IB", "IC", "VA", "VB", "VC"]
CAL_MU_I = 0.300             # I_primario = X[..., 0:3] / CAL_MU_I
CAL_MU_V = 3.372             # V_primario = X[..., 3:6] / CAL_MU_V
V_NOMINAL_PICO = 230e3 * 2 ** 0.5 / 3 ** 0.5     # ≈ 187,8 kV pico fase-tierra

# El primer milisegundo de cada ventana contiene el salto del reinicio del
# registro de la Typhoon (ESTADO_DEL_PROYECTO.md). Se descartan 16 muestras
# (3,3 ms): quedan 1904 = 8 × 238, divisible por los factores de diezmado.
DESCARTE_INICIAL = 16
# Régimen previo a cualquier evento: 176 muestras tras el descarte (hasta 0,040 s).
MUESTRAS_PREVIO = 176
# Ciclos de régimen previo que se repiten para construir la clase Regimen y para
# la oclusión: 2 ciclos (160 muestras, hasta 0,0367 s), disponibles en todas las clases.
MUESTRAS_REGIMEN = 2 * MUESTRAS_CICLO
# Repeticiones de cada caso de las que se deriva una ventana de régimen:
# 2 × 288 casos = 576 ventanas (144 por circuito), del orden de las demás clases.
REPETICIONES_REGIMEN = (0, 1)

# --------------------------------------------------------------------------
# 3. Clases e instante del evento dentro de la ventana de 0,4 s
# --------------------------------------------------------------------------
CLASES_EVENTO = ["CapBank", "LoadTransfer", "Recierre", "IA"]
# Quinta clase: régimen permanente (sin evento), construida a partir del tramo
# previo al evento de las ventanas capturadas (ver datos_sv.construir_regimen).
CLASE_REGIMEN = "Regimen"
CLASES = CLASES_EVENTO + [CLASE_REGIMEN]
N_CLASES = len(CLASES)
CLASE_A_IDX = {c: i for i, c in enumerate(CLASES)}

# (inicio, fin) en segundos del tramo que contiene el evento, con margen.
# "fin" None = el evento dura hasta el final de la ventana.
TRAMO_EVENTO = {
    "CapBank": (0.090, 0.160),       # cierre 0,096–0,112 s + transitorio
    "LoadTransfer": (0.190, 0.260),  # apertura 0,196–0,212; salto 0,221–0,237
    "Recierre": (0.040, 0.330),      # falla 0,045–0,061; disparo +0,10; recierre +0,25
    "IA": (0.095, None),             # rampa desde 0,1 s y oscilación sostenida
}

# --------------------------------------------------------------------------
# 4. Partición
# --------------------------------------------------------------------------
FRAC_VAL = 0.15
FRAC_PRUEBA = 0.15
CV_PLIEGUES = 5
CV_SEMILLAS = [42, 7, 2026]

# --------------------------------------------------------------------------
# 5. Modelo y entrenamiento (Tabla V del paper + decisiones propias)
# --------------------------------------------------------------------------
LSTM_1, LSTM_2, DENSA, DROPOUT = 64, 32, 32, 0.2
# El paper NO da optimizador, lr, épocas ni batch: lo siguiente es decisión propia.
LR = 1e-3
BATCH = 32
EPOCAS = 100
PACIENCIA = 10
# Mejora mínima de val_loss que cuenta para el early stopping. Sin ella la pérdida
# sigue bajando en la cuarta cifra decimal y se agotan las 100 épocas sin ganar nada.
MIN_DELTA = 1e-4
SEMILLA = 42
FS_POR_DEFECTO = 600         # elegido en el experimento de longitud (ver INFORME_SV.md)
NORM_POR_DEFECTO = "zscore"


def fijar_semillas(semilla: int) -> None:
    """Fija todas las fuentes de aleatoriedad (Python, NumPy, TensorFlow)."""
    os.environ["PYTHONHASHSEED"] = str(semilla)
    random.seed(semilla)
    import numpy as np
    np.random.seed(semilla)
    import tensorflow as tf
    tf.keras.utils.set_random_seed(semilla)
    try:
        tf.config.experimental.enable_op_determinism()
    except Exception:
        pass


def consola_utf8() -> None:
    """Evita errores de codificación en la consola de Windows."""
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def como_dict() -> dict:
    return {k: (str(v) if isinstance(v, Path) else v)
            for k, v in globals().items()
            if k.isupper() and isinstance(v, (int, float, str, list, dict, Path))}
