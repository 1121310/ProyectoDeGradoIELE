#!/usr/bin/env python3
"""
train_sv.py — Entrena y evalúa una corrida.

    python train_sv.py --run-id base_fs600
    python train_sv.py --run-id base_fs1200 --fs 1200
    python train_sv.py --run-id solo_I --canales corrientes
    python train_sv.py --run-id aug_fs600 --augment

Guarda en resultados/<run_id>/: modelo .keras, normalización, configuración,
particiones, historial, métricas, probabilidades, errores y figuras.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import time
from pathlib import Path

import numpy as np

import config_sv as C
import datos_sv as D
import metricas_sv as M
from modelo_sv import MODELOS, construir

SEMILLA_DESPLAZAMIENTO_VAL = 9001      # desplazamientos fijos de validación


def entrenar_y_evaluar(datos: dict, part: dict, a: dict, salida: Path,
                       guardar_modelo: bool = True, verbose: int = 2) -> dict:
    """Entrena con `part` y evalúa en la partición de prueba. `a` = argumentos."""
    import tensorflow as tf
    from tensorflow import keras

    C.fijar_semillas(a["semilla"])
    salida.mkdir(parents=True, exist_ok=True)
    D.verificar_sin_fugas(datos, part)
    D.guardar_particiones(datos, part, salida / "particiones.csv")

    Xp = D.preparar(datos["X"], a["fs"], a["canales"], a.get("recorte", "completo"))
    norm = D.Normalizador(a["norm"], a["canales"]).ajustar(Xp[part["entrenamiento"]])
    norm.guardar(salida / "normalizacion.json")
    Xn = norm.transformar(Xp)
    y = datos["y"]
    Xtr, ytr = Xn[part["entrenamiento"]], y[part["entrenamiento"]]
    Xva, yva = Xn[part["validacion"]], y[part["validacion"]]
    Xte, yte = Xn[part["prueba"]], y[part["prueba"]]
    pasos = Xn.shape[1]

    modelo = construir(a["modelo"], pasos, Xn.shape[2], a["lr"])
    if a["augment"]:
        # Desplazamiento circular aleatorio, distinto en cada época (solo train).
        g = tf.random.Generator.from_seed(a["semilla"])
        def rodar(x, etiqueta):
            return tf.roll(x, g.uniform([], 0, pasos, dtype=tf.int32), axis=0), etiqueta
        entrada = (tf.data.Dataset.from_tensor_slices((Xtr, ytr))
                   .shuffle(len(Xtr), seed=a["semilla"], reshuffle_each_iteration=True)
                   .map(rodar).batch(a["batch"]))
        Xva_fit = D.desplazar(Xva, SEMILLA_DESPLAZAMIENTO_VAL)   # fijo entre épocas
        kw = {"x": entrada}
    else:
        Xva_fit = Xva
        kw = {"x": Xtr, "y": ytr, "batch_size": a["batch"], "shuffle": True}

    t0 = time.time()
    hist = modelo.fit(
        validation_data=(Xva_fit, yva), epochs=a["epocas"], verbose=verbose,
        callbacks=[keras.callbacks.EarlyStopping(
            monitor="val_loss", patience=a["paciencia"], min_delta=a["min_delta"],
            restore_best_weights=True)],
        **kw)
    segundos = time.time() - t0
    epocas = len(hist.history["loss"])

    prob = modelo.predict(Xte, batch_size=256, verbose=0)
    rep = M.reporte(yte, prob.argmax(axis=1))
    # Misma prueba con desplazamiento circular aleatorio (control de la sección 6).
    accs = []
    for s in range(5):
        p = modelo.predict(D.desplazar(Xte, 5000 + s), batch_size=256, verbose=0)
        accs.append(float((p.argmax(axis=1) == yte).mean()))
    prob_va = modelo.predict(Xva_fit, batch_size=256, verbose=0)

    rep.update({
        "run_id": salida.name,
        "accuracy_validacion": float((prob_va.argmax(axis=1) == yva).mean()),
        "perdida_validacion_min": float(min(hist.history["val_loss"])),
        "accuracy_prueba_desplazada_media": float(np.mean(accs)),
        "accuracy_prueba_desplazada_desv": float(np.std(accs)),
        "diagnostico_salidas": M.diagnostico_salidas(prob),
        "epocas": epocas, "mejor_epoca": int(np.argmin(hist.history["val_loss"])) + 1,
        "segundos_entrenamiento": round(segundos, 1),
        "segundos_por_epoca": round(segundos / epocas, 2),
        "pasos": int(pasos), "parametros": int(modelo.count_params()),
        "tamanos": {n: int(len(i)) for n, i in part.items()},
    })

    (salida / "config.json").write_text(json.dumps({
        "argumentos": a, "config": C.como_dict(),
        "dataset": {"ruta": datos["ruta"], "sha256": datos["sha256"],
                    "calibrado_en_origen": datos["calibrado_en_origen"]},
        "versiones": {"python": platform.python_version(), "tensorflow": tf.__version__,
                      "keras": keras.__version__, "numpy": np.__version__},
    }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    (salida / "historial.json").write_text(json.dumps(
        {k: [float(v) for v in vs] for k, vs in hist.history.items()}, indent=2),
        encoding="utf-8")
    (salida / "metricas.json").write_text(
        json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    M.guardar_probabilidades(datos, part["prueba"], prob, salida / "probabilidades_prueba.csv")
    rep["n_errores"] = M.guardar_errores(datos, part["prueba"], prob, salida / "errores_prueba.csv")
    if guardar_modelo:
        modelo.save(salida / "modelo.keras")
    return rep


def argumentos(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--fs", type=int, default=C.FS_POR_DEFECTO, choices=[4800, 1200, 600],
                    help="frecuencia de muestreo tras el diezmado")
    ap.add_argument("--canales", default="todos", choices=["todos", "corrientes", "tensiones"])
    ap.add_argument("--recorte", default="completo", choices=["completo", "previo"],
                    help="'previo' = solo el régimen anterior al evento (control de atajo)")
    ap.add_argument("--norm", default=C.NORM_POR_DEFECTO, choices=["zscore", "ventana"])
    ap.add_argument("--modelo", default="tabla_v", choices=MODELOS)
    ap.add_argument("--semilla", type=int, default=C.SEMILLA)
    ap.add_argument("--augment", action="store_true",
                    help="desplazamiento circular aleatorio en entrenamiento")
    ap.add_argument("--epocas", type=int, default=C.EPOCAS)
    ap.add_argument("--batch", type=int, default=C.BATCH)
    ap.add_argument("--lr", type=float, default=C.LR)
    ap.add_argument("--paciencia", type=int, default=C.PACIENCIA)
    ap.add_argument("--min-delta", dest="min_delta", type=float, default=C.MIN_DELTA,
                    help="mejora mínima de la pérdida de validación para el early stopping")
    ap.add_argument("--balanceado", action="store_true",
                    help="usa solo repeticion < 7 (clases exactamente balanceadas)")
    ap.add_argument("--datos", type=Path, default=None)


def main() -> int:
    C.consola_utf8()
    ap = argparse.ArgumentParser(description="Entrena una corrida del clasificador SV")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--sobrescribir", action="store_true")
    ap.add_argument("--silencio", action="store_true")
    argumentos(ap)
    args = ap.parse_args()
    if not args.run_id.replace("_", "").replace("-", "").replace(".", "").isalnum():
        ap.error("run-id inválido: usa letras, números, '_', '-' o '.'")
    salida = C.RESULTADOS / args.run_id
    if salida.exists() and any(salida.iterdir()):
        if not args.sobrescribir:
            ap.error(f"{salida} ya tiene resultados; usa --sobrescribir")
        shutil.rmtree(salida)

    datos = D.cargar(args.datos, args.balanceado)
    part = D.particion_fija(datos, args.semilla)
    a = {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()
         if k not in ("run_id", "sobrescribir", "silencio")}
    rep = entrenar_y_evaluar(datos, part, a, salida, verbose=0 if args.silencio else 2)
    M.imprimir(rep)
    d = rep["diagnostico_salidas"]
    print(f"Prueba con desplazamiento circular aleatorio: "
          f"{rep['accuracy_prueba_desplazada_media']:.4f} ± {rep['accuracy_prueba_desplazada_desv']:.4f}")
    print(f"Salidas: {d['vectores_distintos']} vectores distintos en {d['ventanas']} ventanas"
          f" — {'¡SALIDA CONSTANTE!' if d['salida_constante'] else 'la salida cambia con la entrada'}")
    print(f"Épocas: {rep['epocas']} (mejor: {rep['mejor_epoca']}), "
          f"{rep['segundos_por_epoca']} s/época. Errores: {rep['n_errores']}")
    try:
        import figuras_sv
        figuras_sv.figuras_corrida(salida)
    except Exception as e:                       # las figuras no deben tumbar la corrida
        print(f"(figuras no generadas: {e})")
    print(f"\nResultados en {salida}\nReproduce con: python evaluar_sv.py --run-id {args.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
