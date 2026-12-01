#!/usr/bin/env python3
"""
cv_sv.py — Validación cruzada agrupada y estratificada (StratifiedGroupKFold),
repetida con varias semillas. Reporta media ± desviación estándar.

    python cv_sv.py --run-id cv_fs600                      5 pliegues × 3 semillas
    python cv_sv.py --run-id cv_fs600 --semillas 42        una sola semilla
    python cv_sv.py --run-id cv_fs600 --resumir            solo agrega lo ya corrido

Se puede interrumpir y relanzar: los pliegues ya terminados no se repiten.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

import config_sv as C
import datos_sv as D
from train_sv import argumentos, entrenar_y_evaluar


def resumir(base: Path) -> dict | None:
    filas = []
    for f in sorted(base.glob("s*_p*/metricas.json")):
        m = json.loads(f.read_text(encoding="utf-8"))
        s, p = f.parent.name[1:].split("_p")
        filas.append({"semilla": int(s), "pliegue": int(p), "accuracy": m["accuracy"],
                      "f1_macro": m["f1_macro"],
                      "accuracy_desplazada": m["accuracy_prueba_desplazada_media"],
                      **{f"f1_{c}": m["por_clase"][c]["f1"] for c in C.CLASES},
                      "ventanas_prueba": m["n_ventanas"], "errores": m["n_ventanas"]
                      - int(np.trace(np.array(m["matriz_confusion"]))),
                      "epocas": m["epocas"]})
    if not filas:
        return None
    with open(base / "cv_pliegues.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]))
        w.writeheader(); w.writerows(filas)
    cm = sum(np.array(json.loads(f.read_text(encoding="utf-8"))["matriz_confusion"])
             for f in sorted(base.glob("s*_p*/metricas.json")))
    res = {"corridas": len(filas), "matriz_confusion_acumulada": cm.tolist(),
           "clases": C.CLASES}
    for k in ("accuracy", "f1_macro", "accuracy_desplazada", *[f"f1_{c}" for c in C.CLASES]):
        v = np.array([f[k] for f in filas])
        res[k] = {"media": float(v.mean()), "desv": float(v.std(ddof=1)) if len(v) > 1 else 0.0,
                  "min": float(v.min()), "max": float(v.max())}
    # media por semilla (cada semilla cubre todo el dataset una vez)
    res["accuracy_por_semilla"] = {
        str(s): float(np.mean([f["accuracy"] for f in filas if f["semilla"] == s]))
        for s in sorted({f["semilla"] for f in filas})}
    (base / "cv_resumen.json").write_text(json.dumps(res, indent=2, ensure_ascii=False),
                                          encoding="utf-8")
    print(f"\nVALIDACIÓN CRUZADA — {base.name}: {len(filas)} corridas")
    for k in ("accuracy", "f1_macro", "accuracy_desplazada"):
        print(f"  {k:<22s} {res[k]['media']:.4f} ± {res[k]['desv']:.4f}"
              f"   (mín {res[k]['min']:.4f}, máx {res[k]['max']:.4f})")
    try:
        import figuras_sv
        figuras_sv.matriz(cm, base / "matriz_confusion_acumulada.png",
                          f"{base.name} — {len(filas)} pliegues acumulados")
    except Exception:
        pass
    return res


def main() -> int:
    C.consola_utf8()
    ap = argparse.ArgumentParser(description="Validación cruzada agrupada")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--semillas", type=int, nargs="+", default=C.CV_SEMILLAS)
    ap.add_argument("--pliegues", type=int, default=C.CV_PLIEGUES)
    ap.add_argument("--resumir", action="store_true")
    argumentos(ap)
    args = ap.parse_args()
    base = C.RESULTADOS / args.run_id
    if not args.resumir:
        datos = D.cargar(args.datos, args.balanceado)
        for s in args.semillas:
            for i, part in D.pliegues_cv(datos, s, args.pliegues):
                salida = base / f"s{s}_p{i}"
                if (salida / "metricas.json").is_file():
                    continue
                a = {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()
                     if k not in ("run_id", "semillas", "pliegues", "resumir")}
                a["semilla"] = s                       # semilla de pesos = semilla del reparto
                rep = entrenar_y_evaluar(datos, part, a, salida, guardar_modelo=False, verbose=0)
                print(f"semilla {s} pliegue {i}: accuracy {rep['accuracy']:.4f}  "
                      f"F1 macro {rep['f1_macro']:.4f}  errores {rep['n_errores']}  "
                      f"épocas {rep['epocas']}", flush=True)
    return 0 if resumir(base) else 1


if __name__ == "__main__":
    raise SystemExit(main())
