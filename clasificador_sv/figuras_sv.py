#!/usr/bin/env python3
"""
figuras_sv.py — Curvas de pérdida/accuracy, matriz de confusión y ejemplos por clase.

    python figuras_sv.py --run-id base_fs600      figuras de una corrida
    python figuras_sv.py --ejemplos               una ventana de cada clase (primarios)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

import config_sv as C


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def curvas(historial: dict, ruta: Path) -> None:
    """Pérdida y accuracy de entrenamiento y validación (como Fig. 9 del paper)."""
    plt = _plt()
    ep = np.arange(1, len(historial["loss"]) + 1)
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    ax[0].plot(ep, historial["loss"], label="Entrenamiento")
    ax[0].plot(ep, historial["val_loss"], label="Validación")
    ax[0].set_title("a) Pérdida"); ax[0].set_xlabel("Época"); ax[0].set_ylabel("Pérdida")
    ax[1].plot(ep, historial["accuracy"], label="Entrenamiento")
    ax[1].plot(ep, historial["val_accuracy"], label="Validación")
    ax[1].set_title("b) Accuracy"); ax[1].set_xlabel("Época"); ax[1].set_ylabel("Accuracy")
    ax[1].set_ylim(0, 1.05)
    for e in ax:
        e.grid(alpha=.3); e.legend()
    fig.tight_layout(); fig.savefig(ruta, dpi=160); plt.close(fig)


def matriz(cm, ruta: Path, titulo: str = "") -> None:
    """Matriz de confusión con conteos (como Fig. 10 del paper)."""
    plt = _plt()
    cm = np.asarray(cm)
    fig, ax = plt.subplots(figsize=(5.6, 4.9))
    ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(C.N_CLASES), C.CLASES, rotation=20)
    ax.set_yticks(range(C.N_CLASES), C.CLASES)
    ax.set_xlabel("Clase predicha"); ax.set_ylabel("Clase real")
    if titulo:
        ax.set_title(titulo, fontsize=10)
    umbral = cm.max() / 2 if cm.max() else 0
    for i in range(C.N_CLASES):
        for j in range(C.N_CLASES):
            ax.text(j, i, int(cm[i, j]), ha="center", va="center",
                    color="white" if cm[i, j] > umbral else "black")
    fig.tight_layout(); fig.savefig(ruta, dpi=160); plt.close(fig)


def figuras_corrida(carpeta: Path) -> None:
    hist = json.loads((carpeta / "historial.json").read_text(encoding="utf-8"))
    met = json.loads((carpeta / "metricas.json").read_text(encoding="utf-8"))
    curvas(hist, carpeta / "curvas.png")
    matriz(met["matriz_confusion"], carpeta / "matriz_confusion.png",
           f"{carpeta.name} — prueba, accuracy {met['accuracy']:.3f}")


def ejemplos(ruta: Path, datos_npz: Path | None = None) -> None:
    """Una ventana por clase en amperios y kilovoltios primarios."""
    import datos_sv as D
    plt = _plt()
    d = D.cargar(datos_npz)
    t = np.arange(d["X"].shape[1]) / C.FS
    fig, ax = plt.subplots(C.N_CLASES, 2, figsize=(12, 2.3 * C.N_CLASES), sharex=True)
    for k, clase in enumerate(C.CLASES):
        i = np.where(d["y"] == k)[0][0]
        for c in range(3):
            ax[k, 0].plot(t, d["X"][i, :, c], lw=.7, label=C.CANALES[c])
            ax[k, 1].plot(t, d["X"][i, :, 3 + c] / 1e3, lw=.7, label=C.CANALES[3 + c])
        for e in ax[k]:
            if clase in C.TRAMO_EVENTO:
                ini, fin = C.TRAMO_EVENTO[clase]
                e.axvspan(ini, fin or t[-1], color="orange", alpha=.12)
            e.grid(alpha=.3)
        ax[k, 0].set_ylabel("Corriente [A]"); ax[k, 1].set_ylabel("Tensión [kV]")
        ax[k, 0].set_title(f"{clase} — {d['caso'][i]}", fontsize=9)
        ax[k, 1].set_title("tramo del evento sombreado", fontsize=9)
    ax[0, 0].legend(ncol=3, fontsize=7); ax[0, 1].legend(ncol=3, fontsize=7)
    ax[-1, 0].set_xlabel("Tiempo [s]"); ax[-1, 1].set_xlabel("Tiempo [s]")
    fig.tight_layout(); ruta.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(ruta, dpi=150); plt.close(fig)


if __name__ == "__main__":
    C.consola_utf8()
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id")
    ap.add_argument("--ejemplos", action="store_true")
    ap.add_argument("--datos", type=Path, default=None)
    a = ap.parse_args()
    if a.run_id:
        figuras_corrida(C.RESULTADOS / a.run_id)
        print(f"Figuras en {C.RESULTADOS / a.run_id}")
    if a.ejemplos:
        ejemplos(C.RESULTADOS / "ejemplos_por_clase.png", a.datos)
        print(f"Figura en {C.RESULTADOS / 'ejemplos_por_clase.png'}")
