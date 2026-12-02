"""
inferencia.py — Preprocesado idéntico al del entrenamiento + modelo LSTM.

Reutiliza, sin modificarlos, `datos_sv.preparar` y `datos_sv.Normalizador` de clasificador_sv.
La cadena para una ventana de 1904 muestras (unidades del .npz) es:

    1. calibración  I / CAL_MU_I (0,300)  y  V / CAL_MU_V (3,372)     (= datos_sv.cargar)
    2. datos_sv.preparar(X, fs)  → diezmado FIR de fase cero 4800 → 600 Hz, 238 pasos
    3. Normalizador.leer(normalizacion.json).transformar(X)            (modo "ventana")
    4. modelo(x, training=False) → 5 probabilidades
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

import config_vivo as V


def importar_code_sv():
    """Importa config_sv y datos_sv de clasificador_sv (solo lectura)."""
    os.environ.setdefault("SV_DATASET_NPZ", str(V.DATASET_NPZ))
    if str(V.CODE_SV) not in sys.path:
        sys.path.insert(0, str(V.CODE_SV))
    import config_sv as C
    import datos_sv as D
    return C, D


class Clasificador:
    def __init__(self, carpeta: Path = V.MODELO, cal_v: float | None = None, cal_i: float | None = None):
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        self.C, self.D = importar_code_sv()
        C = self.C
        carpeta = Path(carpeta)
        if not (carpeta / "modelo.keras").is_file():
            raise FileNotFoundError(f"No hay modelo.keras en {carpeta}")
        cfg = json.loads((carpeta / "config.json").read_text(encoding="utf-8"))
        a = cfg["argumentos"]
        self.fs, self.canales, self.recorte = a["fs"], a["canales"], a.get("recorte", "completo")
        if self.canales != "todos" or self.recorte != "completo":
            raise ValueError(f"El modelo de {carpeta} usa canales={self.canales}, recorte={self.recorte}: "
                             "el clasificador en vivo solo admite 'todos' y 'completo'.")
        self.clases = list(cfg["config"]["CLASES"])
        if self.clases != list(C.CLASES):
            raise ValueError(f"Las clases del modelo {self.clases} no coinciden con config_sv {C.CLASES}")
        self.idx_regimen = self.clases.index(C.CLASE_REGIMEN)
        self.cal_v = C.CAL_MU_V if cal_v is None else cal_v
        self.cal_i = C.CAL_MU_I if cal_i is None else cal_i
        self.descarte = C.DESCARTE_INICIAL
        self.n_ventana = 1920 - self.descarte            # 1904 muestras = 0,397 s
        self.pasos = self.n_ventana // (C.FS // self.fs)
        self.norm = self.D.Normalizador.leer(carpeta / "normalizacion.json")
        self.carpeta = carpeta

        import tensorflow as tf
        self.modelo = tf.keras.models.load_model(carpeta / "modelo.keras")
        esperado = tuple(self.modelo.input_shape[1:])
        if esperado != (self.pasos, 6):
            raise ValueError(f"El modelo espera {esperado} y el preprocesado da {(self.pasos, 6)}")
        firma = [tf.TensorSpec([1, self.pasos, 6], tf.float32)]
        self._llamar = tf.function(lambda x: self.modelo(x, training=False), input_signature=firma)
        self._llamar(tf.zeros([1, self.pasos, 6]))        # primera llamada: compila el grafo

    def preprocesar(self, ventana: np.ndarray) -> np.ndarray:
        """(1904, 6) en unidades del .npz → (1, 238, 6) float32 listo para el modelo."""
        if ventana.shape != (self.n_ventana, 6):
            raise ValueError(f"ventana de forma {ventana.shape}; se espera {(self.n_ventana, 6)}")
        X = np.zeros((1, self.descarte + self.n_ventana, 6), dtype=np.float32)
        X[0, self.descarte:] = ventana                    # preparar() descarta las 16 primeras
        X[..., 0:3] /= self.cal_i                         # misma operación que datos_sv.cargar
        X[..., 3:6] /= self.cal_v
        return self.norm.transformar(self.D.preparar(X, self.fs, self.canales, self.recorte))

    def clasificar(self, ventana: np.ndarray):
        """Devuelve (probabilidades[5], ms de preprocesado, ms del modelo)."""
        t0 = time.perf_counter()
        x = self.preprocesar(ventana)
        t1 = time.perf_counter()
        p = self._llamar(x).numpy()[0]
        t2 = time.perf_counter()
        return p, (t1 - t0) * 1e3, (t2 - t1) * 1e3

    def tension_pico_pu(self, ventana: np.ndarray) -> float:
        """Pico de tensión de la ventana en pu de 187,8 kV (≈1 en régimen si la escala es correcta)."""
        return float(np.abs(ventana[:, 3:6]).max() / self.cal_v / self.C.V_NOMINAL_PICO)
