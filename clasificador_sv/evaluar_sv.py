#!/usr/bin/env python3
"""
evaluar_sv.py — Reproduce la evaluación de una corrida guardada.

    python evaluar_sv.py --run-id base_fs600

Carga el modelo .keras, la normalización y la lista de casos de la partición,
recalcula las métricas de prueba y las compara con las guardadas al entrenar.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

import config_sv as C
import datos_sv as D
import metricas_sv as M


def cargar_corrida(run_id: str, datos_npz: Path | None = None):
    """Devuelve (carpeta, argumentos, datos, particiones, X normalizado, modelo)."""
    from tensorflow import keras
    carpeta = C.RESULTADOS / run_id
    if not (carpeta / "modelo.keras").is_file():
        raise FileNotFoundError(f"No hay modelo guardado en {carpeta}")
    cfg = json.loads((carpeta / "config.json").read_text(encoding="utf-8"))
    a = cfg["argumentos"]
    datos = D.cargar(datos_npz or a.get("datos"), a.get("balanceado", False))
    if datos["sha256"] != cfg["dataset"]["sha256"]:
        print("AVISO: el dataset cambió desde el entrenamiento (SHA-256 distinto).")
    part = D.leer_particiones(datos, carpeta / "particiones.csv")
    norm = D.Normalizador.leer(carpeta / "normalizacion.json")
    modelo = keras.models.load_model(carpeta / "modelo.keras")
    return carpeta, a, datos, part, norm, modelo


def main() -> int:
    C.consola_utf8()
    ap = argparse.ArgumentParser(description="Reproduce la evaluación de un run-id")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--particion", default="prueba",
                    choices=["prueba", "validacion", "entrenamiento"])
    ap.add_argument("--datos", type=Path, default=None)
    args = ap.parse_args()

    carpeta, a, datos, part, norm, modelo = cargar_corrida(args.run_id, args.datos)
    idx = part[args.particion]
    X = norm.transformar(D.preparar(datos["X"][idx], a["fs"], a["canales"], a.get("recorte", "completo")))
    prob = modelo.predict(X, batch_size=256, verbose=0)
    rep = M.reporte(datos["y"][idx], prob.argmax(axis=1))
    M.imprimir(rep, f"EVALUACIÓN DE {args.run_id} — partición de {args.particion}")
    d = M.diagnostico_salidas(prob)
    print(f"Salidas: {d['vectores_distintos']} vectores distintos en {d['ventanas']} ventanas; "
          f"confianza media {d['confianza_media']:.4f}, mínima {d['confianza_minima']:.4f}")

    if args.particion == "prueba":
        guardado = json.loads((carpeta / "metricas.json").read_text(encoding="utf-8"))
        igual = rep["matriz_confusion"] == guardado["matriz_confusion"]
        print("Coincide con las métricas guardadas al entrenar: "
              + ("SÍ" if igual else "NO — revisa versiones y dataset"))
        return 0 if igual else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
