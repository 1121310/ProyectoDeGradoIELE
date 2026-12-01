#!/usr/bin/env python3
"""
controles_sv.py — Controles contra atajos y tablas comparativas.

    python controles_sv.py desplazamiento --run-id base_fs600
    python controles_sv.py oclusion       --run-id base_fs600
    python controles_sv.py comparar --run-ids base_fs600 abl_corrientes abl_tensiones \
                                    --salida ablacion_canales.csv

- desplazamiento: accuracy de prueba con la ventana original y con desplazamiento
  circular aleatorio (10 repeticiones). Si cae, la red usaba el instante del evento.
- oclusión: sustituye el evento por régimen permanente previo y mide cuánto baja
  la confianza en la clase real. Si la red sigue acertando, usa un atajo.
- comparar: tabla con las métricas de varias corridas (ablación de canales,
  longitud de secuencia, normalización, variantes de modelo).
"""
from __future__ import annotations

import argparse
import csv
import json

import numpy as np

import config_sv as C
import datos_sv as D
from evaluar_sv import cargar_corrida


def _por_clase(y, acierto) -> dict:
    return {c: float(acierto[y == k].mean()) for k, c in enumerate(C.CLASES)}


def desplazamiento(run_id: str, repeticiones: int = 10) -> dict:
    carpeta, a, datos, part, norm, modelo = cargar_corrida(run_id)
    idx = part["prueba"]; y = datos["y"][idx]
    X = norm.transformar(D.preparar(datos["X"][idx], a["fs"], a["canales"], a.get("recorte", "completo")))
    ok0 = modelo.predict(X, batch_size=256, verbose=0).argmax(axis=1) == y
    accs, por = [], []
    for s in range(repeticiones):
        ok = modelo.predict(D.desplazar(X, 7000 + s), batch_size=256, verbose=0).argmax(axis=1) == y
        accs.append(float(ok.mean())); por.append(_por_clase(y, ok))
    res = {"run_id": run_id, "entrenado_con_desplazamiento": bool(a["augment"]),
           "accuracy_sin_desplazar": float(ok0.mean()),
           "accuracy_desplazada_media": float(np.mean(accs)),
           "accuracy_desplazada_desv": float(np.std(accs)),
           "por_clase_sin_desplazar": _por_clase(y, ok0),
           "por_clase_desplazada": {c: float(np.mean([p[c] for p in por])) for c in C.CLASES},
           "repeticiones": repeticiones}
    (carpeta / "control_desplazamiento.json").write_text(
        json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nCONTROL DE DESPLAZAMIENTO — {run_id}")
    print(f"  sin desplazar : {res['accuracy_sin_desplazar']:.4f}")
    print(f"  desplazada    : {res['accuracy_desplazada_media']:.4f} ± {res['accuracy_desplazada_desv']:.4f}")
    print(f"  por clase (desplazada): { {c: round(v, 3) for c, v in res['por_clase_desplazada'].items()} }")
    return res


def oclusion(run_id: str) -> dict:
    carpeta, a, datos, part, norm, modelo = cargar_corrida(run_id)
    idx = part["prueba"]; y = datos["y"][idx]; clases = datos["clase"][idx]
    def evaluar(Xcrudo):
        X = norm.transformar(D.preparar(Xcrudo, a["fs"], a["canales"], a.get("recorte", "completo")))
        if a["augment"]:                 # mismo régimen de entrada que en entrenamiento
            X = D.desplazar(X, 8000)
        return modelo.predict(X, batch_size=256, verbose=0)
    variantes = {"original": datos["X"][idx],
                 "tramo": D.ocluir(datos["X"][idx], clases, "tramo"),
                 "resto": D.ocluir(datos["X"][idx], clases, "resto")}
    res = {"run_id": run_id, "nota": {
        "tramo": "solo el intervalo del evento sustituido por régimen previo; queda el régimen posterior",
        "resto": "todo desde el inicio del evento sustituido: ventana de régimen previo puro"}}
    filas = []
    for nombre, Xc in variantes.items():
        p = evaluar(Xc); pred = p.argmax(axis=1); p_real = p[np.arange(len(y)), y]
        res[nombre] = {
            "accuracy": float((pred == y).mean()),
            "p_clase_real_media": float(p_real.mean()),
            "accuracy_por_clase": _por_clase(y, pred == y),
            "p_clase_real_por_clase": {c: float(p_real[y == k].mean()) for k, c in enumerate(C.CLASES)},
            # Con la clase Regimen, lo correcto al borrar el evento es responder "Regimen".
            "fraccion_predicha_regimen_por_clase": {
                c: float((pred[y == k] == C.CLASE_A_IDX[C.CLASE_REGIMEN]).mean())
                for k, c in enumerate(C.CLASES)},
            "fraccion_predicha_regimen_eventos": float(
                (pred[y != C.CLASE_A_IDX[C.CLASE_REGIMEN]] == C.CLASE_A_IDX[C.CLASE_REGIMEN]).mean()),
            "prediccion_mas_frecuente_por_clase": {
                c: C.CLASES[int(np.bincount(pred[y == k], minlength=C.N_CLASES).argmax())]
                for k, c in enumerate(C.CLASES)}}
        for c in C.CLASES:
            filas.append([nombre, c, res[nombre]["accuracy_por_clase"][c],
                          res[nombre]["p_clase_real_por_clase"][c],
                          res[nombre]["fraccion_predicha_regimen_por_clase"][c],
                          res[nombre]["prediccion_mas_frecuente_por_clase"][c]])
    (carpeta / "control_oclusion.json").write_text(
        json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(carpeta / "control_oclusion.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["oclusion", "clase", "accuracy", "p_clase_real", "fraccion_predicha_regimen", "prediccion_mas_frecuente"])
        w.writerows(filas)
    print(f"\nCONTROL DE OCLUSIÓN — {run_id}")
    print(f"{'oclusión':<10s}{'accuracy':>9s}{'p(real)':>9s}{'→Regimen':>10s}   fracción predicha como Regimen, por clase")
    for n in variantes:
        r = res[n]
        print(f"{n:<10s}{r['accuracy']:>9.4f}{r['p_clase_real_media']:>9.4f}"
              f"{r['fraccion_predicha_regimen_eventos']:>10.4f}   "
              f"{ {c: round(v, 3) for c, v in r['fraccion_predicha_regimen_por_clase'].items()} }")
    return res


def comparar(run_ids: list[str], salida: str) -> None:
    campos = ["run_id", "modelo", "fs", "pasos", "canales", "norm", "augment", "semilla",
              "accuracy_validacion", "perdida_validacion_min", "accuracy", "f1_macro",
              "accuracy_prueba_desplazada_media", "errores", "epocas", "segundos_por_epoca",
              "segundos_entrenamiento", "parametros"]
    filas = []
    for r in run_ids:
        carpeta = C.RESULTADOS / r
        m = json.loads((carpeta / "metricas.json").read_text(encoding="utf-8"))
        a = json.loads((carpeta / "config.json").read_text(encoding="utf-8"))["argumentos"]
        m["errores"] = m["n_ventanas"] - int(np.trace(np.array(m["matriz_confusion"])))
        filas.append({k: (r if k == "run_id" else m.get(k, a.get(k))) for k in campos})
    ruta = C.RESULTADOS / salida
    with open(ruta, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=campos)
        w.writeheader(); w.writerows(filas)
    print(f"\n{'run_id':<22s}{'pasos':>6s}{'canales':>12s}{'norm':>9s}{'val':>8s}"
          f"{'prueba':>8s}{'F1':>8s}{'despl.':>8s}{'épocas':>7s}{'s/ép':>7s}")
    for f in filas:
        print(f"{f['run_id']:<22s}{f['pasos']:>6d}{f['canales']:>12s}{f['norm']:>9s}"
              f"{f['accuracy_validacion']:>8.4f}{f['accuracy']:>8.4f}{f['f1_macro']:>8.4f}"
              f"{f['accuracy_prueba_desplazada_media']:>8.4f}{f['epocas']:>7d}"
              f"{f['segundos_por_epoca']:>7.1f}")
    print(f"Tabla guardada en {ruta}")


if __name__ == "__main__":
    C.consola_utf8()
    ap = argparse.ArgumentParser(description="Controles del clasificador SV")
    sub = ap.add_subparsers(dest="orden", required=True)
    for nombre in ("desplazamiento", "oclusion"):
        s = sub.add_parser(nombre); s.add_argument("--run-id", required=True)
    s = sub.add_parser("comparar")
    s.add_argument("--run-ids", nargs="+", required=True)
    s.add_argument("--salida", required=True)
    a = ap.parse_args()
    if a.orden == "desplazamiento":
        desplazamiento(a.run_id)
    elif a.orden == "oclusion":
        oclusion(a.run_id)
    else:
        comparar(a.run_ids, a.salida)
