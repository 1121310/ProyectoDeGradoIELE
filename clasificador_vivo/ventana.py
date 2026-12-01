"""
ventana.py — Búfer circular de muestras SV y ventana deslizante.

Guarda las últimas `n` muestras (por defecto 1904 = 0,397 s a 4800 Hz, las que usa
el entrenamiento después de descartar 16). Vigila la continuidad de `smpCnt`:
si falta una muestra, el búfer se vacía y la ventana no vuelve a estar disponible
hasta que haya `n` muestras seguidas. Nunca se rellena un hueco.
"""
from __future__ import annotations

import numpy as np


class BuferVentana:
    def __init__(self, n: int = 1904, canales: int = 6, modulo: int = 4800):
        self.n, self.modulo = n, modulo
        self._buf = np.zeros((2 * n, canales), dtype=np.float32)   # copia doble: la ventana siempre es contigua
        self._pos = 0
        self.validas = 0          # muestras seguidas sin hueco (tope n)
        self.total = 0            # muestras aceptadas desde el arranque (reloj de la señal)
        self.huecos = 0           # veces que smpCnt no fue el esperado
        self.perdidas = 0         # muestras que faltaron (suma de los saltos)
        self.ultimo_cnt = None

    def _escribir(self, x: np.ndarray) -> None:
        if len(x) > self.n:
            x = x[-self.n:]
        idx = (self._pos + np.arange(len(x))) % self.n
        self._buf[idx] = x
        self._buf[idx + self.n] = x
        self._pos = int((self._pos + len(x)) % self.n)

    def agregar(self, cnt: np.ndarray, x: np.ndarray) -> int:
        """Añade un bloque. Devuelve cuántos huecos encontró en él."""
        cnt = np.asarray(cnt, dtype=np.int64)
        if len(cnt) == 0:
            return 0
        previo = cnt[0] - 1 if self.ultimo_cnt is None else self.ultimo_cnt
        salto = np.diff(np.concatenate([[previo], cnt])) % self.modulo   # 1 = continuo
        cortes = np.where(salto != 1)[0]
        inicio = 0
        for j in cortes:
            self._escribir(x[inicio:j])
            self.validas = min(self.n, self.validas + (j - inicio))
            self.huecos += 1
            self.perdidas += int((salto[j] - 1) % self.modulo)
            self.validas = 0                       # la ventana debe volver a llenarse
            inicio = j
        self._escribir(x[inicio:])
        self.validas = min(self.n, self.validas + (len(x) - inicio))
        self.total += len(x)
        self.ultimo_cnt = int(cnt[-1])
        return len(cortes)

    @property
    def lista(self) -> bool:
        return self.validas >= self.n

    def ultimas(self) -> np.ndarray:
        """Copia de las últimas n muestras, de la más antigua a la más reciente."""
        if not self.lista:
            raise RuntimeError("ventana incompleta o con huecos")
        return self._buf[self._pos:self._pos + self.n].copy()
