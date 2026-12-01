"""
modelo_sv.py — Arquitectura de la Tabla V del paper y variantes experimentales.

La Tabla V es SIEMPRE la referencia. Las variantes solo se comparan con ella
sobre la misma partición.
"""
from __future__ import annotations

import config_sv as C

MODELOS = ("tabla_v", "conv_lstm", "bilstm")


def construir(nombre: str, pasos: int, canales: int, lr: float = C.LR):
    from tensorflow import keras
    from tensorflow.keras import layers

    capas = [layers.Input(shape=(pasos, canales), name="entrada")]
    if nombre == "tabla_v":                       # Tabla V del paper, sin cambios
        capas += [layers.LSTM(C.LSTM_1, activation="tanh", return_sequences=True),
                  layers.Dropout(C.DROPOUT),
                  layers.LSTM(C.LSTM_2, activation="tanh", return_sequences=False),
                  layers.Dropout(C.DROPOUT)]
    elif nombre == "conv_lstm":                   # variante: Conv1D reduce la secuencia ×4
        capas += [layers.Conv1D(32, 7, strides=2, padding="same", activation="relu"),
                  layers.Conv1D(32, 5, strides=2, padding="same", activation="relu"),
                  layers.LSTM(C.LSTM_1, activation="tanh", return_sequences=True),
                  layers.Dropout(C.DROPOUT),
                  layers.LSTM(C.LSTM_2, activation="tanh", return_sequences=False),
                  layers.Dropout(C.DROPOUT)]
    elif nombre == "bilstm":                      # variante: primera capa bidireccional
        capas += [layers.Bidirectional(
                      layers.LSTM(C.LSTM_1, activation="tanh", return_sequences=True)),
                  layers.Dropout(C.DROPOUT),
                  layers.LSTM(C.LSTM_2, activation="tanh", return_sequences=False),
                  layers.Dropout(C.DROPOUT)]
    else:
        raise ValueError(f"Modelo desconocido: {nombre} (opciones: {MODELOS})")
    capas += [layers.Dense(C.DENSA, activation="relu"),
              layers.Dense(C.N_CLASES, activation="softmax")]

    m = keras.Sequential(capas, name=f"LSTM_SV_{nombre}")
    m.compile(optimizer=keras.optimizers.Adam(learning_rate=lr),
              loss="sparse_categorical_crossentropy", metrics=["accuracy"])
    return m
