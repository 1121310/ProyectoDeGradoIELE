"""
metricas_sv.py — Accuracy, precisión, recall, F1 y matriz de confusión.

Adaptado de metrics.py del proyecto GOOSE (copiado, no importado). Solo NumPy,
para que el resultado sea idéntico en train_sv.py y evaluar_sv.py.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

import config_sv as C
from datos_sv import parametros_ia


def matriz_confusion(y_real, y_pred, n: int = C.N_CLASES) -> np.ndarray:
    cm = np.zeros((n, n), dtype=int)
    for t, p in zip(np.asarray(y_real, int), np.asarray(y_pred, int)):
        cm[t, p] += 1
    return cm


def reporte(y_real, y_pred) -> dict:
    cm = matriz_confusion(y_real, y_pred)
    por_clase = {}
    for i, nombre in enumerate(C.CLASES):
        tp = int(cm[i, i]); fp = int(cm[:, i].sum() - tp); fn = int(cm[i].sum() - tp)
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        por_clase[nombre] = {"precision": p, "recall": r, "f1": f1,
                             "soporte": int(cm[i].sum())}
    n = int(cm.sum())
    return {"accuracy": float(np.trace(cm) / n) if n else 0.0,
            "f1_macro": float(np.mean([v["f1"] for v in por_clase.values()])),
            "precision_macro": float(np.mean([v["precision"] for v in por_clase.values()])),
            "recall_macro": float(np.mean([v["recall"] for v in por_clase.values()])),
            "por_clase": por_clase, "matriz_confusion": cm.tolist(),
            "clases": C.CLASES, "n_ventanas": n}


def imprimir(rep: dict, titulo: str = "RESULTADOS SOBRE LA PARTICIÓN DE PRUEBA") -> None:
    cm = np.array(rep["matriz_confusion"])
    print("\n" + "=" * 66 + f"\n{titulo}\n" + "=" * 66)
    print("Matriz de confusión (filas = real, columnas = predicha)")
    print(" " * 14 + "".join(f"{c[:8]:>10s}" for c in C.CLASES))
    for i, c in enumerate(C.CLASES):
        print(f"{c:<14s}" + "".join(f"{v:>10d}" for v in cm[i]))
    print(f"\n{'Clase':<14s}{'Precisión':>10s}{'Recall':>9s}{'F1':>9s}{'Soporte':>9s}")
    for c in C.CLASES:
        m = rep["por_clase"][c]
        print(f"{c:<14s}{m['precision']:>10.4f}{m['recall']:>9.4f}{m['f1']:>9.4f}{m['soporte']:>9d}")
    print(f"\nAccuracy: {rep['accuracy']:.4f}   F1 macro: {rep['f1_macro']:.4f}"
          f"   ({rep['n_ventanas']} ventanas)")
    print("=" * 66)


def diagnostico_salidas(prob: np.ndarray) -> dict:
    """Lección del GOOSE: comprobar que la salida cambia con la entrada."""
    unicos = len(np.unique(np.round(prob, 6), axis=0))
    return {"vectores_distintos": int(unicos), "ventanas": int(len(prob)),
            "desv_por_clase": {c: float(prob[:, i].std()) for i, c in enumerate(C.CLASES)},
            "confianza_media": float(prob.max(axis=1).mean()),
            "confianza_minima": float(prob.max(axis=1).min()),
            "salida_constante": bool(unicos <= C.N_CLASES or prob.std(axis=0).max() < 1e-4)}


def guardar_probabilidades(datos: dict, idx, prob: np.ndarray, ruta: Path) -> None:
    """CSV por ventana: caso, clase real, predicha y p de cada clase."""
    pred = prob.argmax(axis=1)
    with open(ruta, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["caso", "angulo", "repeticion", "real", "predicha", "acierto"]
                   + [f"p_{c}" for c in C.CLASES])
        for j, i in enumerate(idx):
            w.writerow([datos["caso"][i], datos["angulo"][i], datos["repeticion"][i],
                        datos["clase"][i], C.CLASES[pred[j]],
                        int(pred[j] == datos["y"][i])] + [f"{p:.6f}" for p in prob[j]])


def guardar_errores(datos: dict, idx, prob: np.ndarray, ruta: Path) -> int:
    """Lista de ventanas mal clasificadas con su ángulo y parámetros de IA."""
    pred = prob.argmax(axis=1)
    n = 0
    with open(ruta, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["caso", "angulo", "repeticion", "real", "predicha", "p_predicha",
                    "p_real", "perfil_IA", "P_MW", "f_osc_Hz", "rampa_ms"])
        for j, i in enumerate(idx):
            if pred[j] == datos["y"][i]:
                continue
            ia = parametros_ia(datos["caso"][i])
            w.writerow([datos["caso"][i], datos["angulo"][i], datos["repeticion"][i],
                        datos["clase"][i], C.CLASES[pred[j]], f"{prob[j, pred[j]]:.4f}",
                        f"{prob[j, datos['y'][i]]:.4f}", ia.get("perfil", ""),
                        ia.get("P_MW", ""), ia.get("f_osc_Hz", ""), ia.get("rampa_ms", "")])
            n += 1
    return n
