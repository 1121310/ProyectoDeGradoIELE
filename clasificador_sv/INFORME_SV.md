# Informe: clasificador LSTM de eventos con Sampled Values (IEC 61850-9-2)

Réplica de la Sección III del paper de Pacheco Pérez, Tovar Lozada, Forero Rodríguez y Ramos
López (Uniandes) con los datos del banco HIL propio, la clase nueva `IA` y una quinta clase de
**régimen permanente** (`Regimen`). Todas las cifras salen de `resultados\` y se reproducen con
los comandos del `README.md`. La versión anterior, de 4 clases, está en `resultados_4clases\`.

## 1. Resumen

- Con la clase `Regimen`, la red ya no puede acertar por el punto de operación de cada circuito:
  tiene que encontrar el evento. Una red que solo ve los 37 ms previos baja de 100 % a 77,8 %,
  que es exactamente fallar todas las ventanas de régimen.
- **Tabla V con z-score: 97,9 % en prueba** (8 errores en 378 ventanas) y **0,917 ± 0,030** en la
  validación cruzada de 15 pliegues. Los errores son casi todos régimen permanente confundido
  con el evento de su mismo circuito.
- **Tabla V con normalización por ventana: 100 % en prueba** y **1,000 ± 0,000** en la validación
  cruzada. Es la configuración recomendada.
- Al borrar el evento de una ventana, esa red responde `Regimen` en el 100 % de los casos. Antes
  seguía respondiendo la clase del evento.
- Entrenada con desplazamiento aleatorio y normalización por ventana, la red llega a **100 % con
  la ventana desplazada**, pero necesita unas 90 épocas; con la paciencia de 10 se detiene antes
  de aprender.

## 2. Datos y partición

| Clase | Ventanas | Casos | Grupos |
|---|---|---|---|
| CapBank | 509 | 72 | 36 |
| LoadTransfer | 504 | 72 | 36 |
| Recierre | 504 | 72 | 36 |
| IA | 504 | 72 | 18 |
| Regimen | 576 | 288 | 126 (los mismos de arriba) |
| Total | 2597 | 576 | 126 |

El `.npz` venía sin calibrar (≈ 631 kV pico); el código lo detecta y aplica I/0,300 y V/3,372.

### Cómo se construyó la clase `Regimen`

El dataset no tiene capturas sin evento. Cada ventana de régimen se construye a partir de una
ventana real: se toman sus 2 primeros ciclos útiles (0,0033–0,0367 s, antes de cualquier evento)
y se repiten en fase hasta llenar los 0,4 s. Se usan las repeticiones 0 y 1 de cada uno de los
288 casos: 576 ventanas, 144 por circuito.

Cada ventana de régimen hereda el grupo de su caso de origen, así que siempre queda en la misma
partición que él. La partición de los eventos es idéntica a la de la versión de 4 clases.

| Partición fija (semilla 42) | Ventanas | % | Grupos | Regimen |
|---|---|---|---|---|
| Entrenamiento | 1841 | 70,9 | 90 | 408 |
| Validación | 378 | 14,6 | 18 | 84 |
| Prueba | 378 | 14,6 | 18 | 84 |

Un `assert` comprueba en cada corrida que ningún grupo ni caso aparece en dos particiones.

## 3. Decisiones propias (el paper no las especifica)

| Decisión | Valor |
|---|---|
| Optimizador y pérdida | Adam, lr 1e-3, `sparse_categorical_crossentropy` |
| Batch y épocas | 32, hasta 100 |
| Early stopping | paciencia 10 sobre `val_loss`, `min_delta` 1e-4, restaura los mejores pesos |
| Descarte inicial | 16 muestras (salto del reinicio del registro); quedan 1904 |
| Frecuencia de trabajo | 600 Hz (238 pasos) |
| Salida | 5 neuronas en vez de 4, por la clase `Regimen` |
| Clase `Regimen` | sintética, descrita en la sección 2 |

El resto de la arquitectura es la Tabla V sin cambios.

## 4. Línea base (`base_fs600`: Tabla V, 6 canales, z-score, 600 Hz)

| Real \ Predicha | CapBank | LoadTransfer | Recierre | IA | Regimen |
|---|---|---|---|---|---|
| CapBank | 70 | 0 | 0 | 0 | 0 |
| LoadTransfer | 0 | 70 | 0 | 0 | 0 |
| Recierre | 0 | 0 | 70 | 0 | 0 |
| IA | 0 | 0 | 0 | 84 | 0 |
| Regimen | 0 | 0 | 0 | 8 | 76 |

Accuracy 0,979 y F1 macro 0,981. Los 8 errores son el régimen permanente del perfil
`IA_E17_P300MW_f12Hz_r100ms` (sus cuatro ángulos, dos repeticiones cada uno) predicho como `IA`.
Las salidas cambian con la entrada: 245 vectores de probabilidad distintos en 378 ventanas.

### Validación cruzada, 5 pliegues × 3 semillas

| Configuración | Accuracy | F1 macro | Mínimo | Máximo |
|---|---|---|---|---|
| `cv_fs600` (z-score) | 0,917 ± 0,030 | 0,918 ± 0,029 | 0,860 | 0,969 |
| `cv_ventana` (por ventana) | 1,000 ± 0,000 | 1,000 ± 0,000 | 1,000 | 1,000 |

Matriz acumulada de `cv_fs600` (cada ventana se evalúa tres veces):

| Real \ Predicha | CapBank | LoadTransfer | Recierre | IA | Regimen |
|---|---|---|---|---|---|
| CapBank | 1527 | 0 | 0 | 0 | 0 |
| LoadTransfer | 0 | 1512 | 0 | 0 | 0 |
| Recierre | 0 | 0 | 1512 | 0 | 0 |
| IA | 0 | 0 | 35 | 1386 | 91 |
| Regimen | 0 | 0 | 388 | 133 | 1207 |

Con z-score la red sigue apoyándose en parte en el nivel de corriente: 388 ventanas de régimen
se van a `Recierre` (el circuito de 704 A) y 133 a `IA`. La corriente de falla del recierre
domina la desviación estándar y deja la rampa de `IA` muy pequeña en unidades normalizadas.

**Normalización por ventana** (`norm_ventana`): tensiones / 187,8 kV y corrientes / RMS de las
tres fases en la propia ventana. No usa la etiqueta. Da 1,000 en prueba, sin errores.

## 5. Longitud de la secuencia (z-score)

| Corrida | fs | Pasos | Accuracy val. | Accuracy prueba | Épocas | s/época | Entrenamiento |
|---|---|---|---|---|---|---|---|
| `base_fs600` | 600 Hz | 238 | 0,979 | 0,979 | 37 | 8,8 | 5,5 min |
| `base_fs1200` | 1200 Hz | 476 | 0,926 | 0,926 | 27 | 17,2 | 7,8 min |
| `base_fs4800` | 4800 Hz | 1904 | 0,926 | 0,926 | 41 | 68,0 | 46,5 min |

Se mantiene **600 Hz**: mejor accuracy en validación y ocho veces menos tiempo por época que
4800 Hz. A 1200 y 4800 Hz aparecen 20 errores más, todos régimen del circuito de recierre
predicho como `Recierre`. Tiempos en una CPU de 2 núcleos compartida: orden de magnitud.

## 6. Ablación de canales (z-score)

| Corrida | Canales | Accuracy val. | Accuracy prueba | F1 macro | Errores |
|---|---|---|---|---|---|
| `base_fs600` | 6 | 0,979 | 0,979 | 0,981 | 8 |
| `abl_corrientes` | IA, IB, IC | 0,905 | 0,905 | 0,903 | 36 |
| `abl_tensiones` | VA, VB, VC | 0,862 | 0,847 | 0,847 | 58 |

Los cuatro eventos se clasifican bien con solo corrientes; lo que falla es separar `Regimen`
(28 ventanas a `CapBank`, 8 a `IA`). Con solo tensiones también se confunden `IA`,
`LoadTransfer` y `Regimen` entre sí. Ahora los seis canales sí aportan.

## 7. Controles contra atajos

### 7.1 Solo régimen previo

Tabla V entrenada solo con el tramo 0,0033–0,040 s, antes de cualquier evento:

| Corrida | 4 clases (antes) | 5 clases |
|---|---|---|
| `previo_zscore` | 1,000 | 0,778 |
| `previo_ventana` | 1,000 | 0,778 |

0,778 = 294/378: acierta el circuito de las 294 ventanas con evento y falla las 84 de régimen,
que en ese tramo son indistinguibles de su evento. Sin ver el evento ya no se llega al 100 %.

### 7.2 Oclusión

El evento se sustituye por régimen previo de la misma ventana. Con la clase `Regimen`, la
respuesta correcta al borrar el evento es `Regimen`.

| Corrida | Eventos predichos como `Regimen`, evento intacto | Con todo borrado desde el evento |
|---|---|---|
| `base_fs600` | 0,000 | 0,905 |
| `norm_ventana` | 0,000 | 1,000 |
| `conv_lstm_fs600` | 0,000 | 1,000 |
| `aug_ventana_e100` | 0,000 | 1,000 |
| `aug_fs600_e100` | 0,034 | 0,493 |
| `abl_tensiones` | 0,024 | 0,544 |

- En las corridas con 100 % de accuracy, **borrar el evento lleva siempre a `Regimen`**. La
  decisión depende del evento.
- En `base_fs600` un tercio de las ventanas `IA` sin evento sigue saliendo como `IA`.
- Al ocluir solo el tramo del evento, `Recierre` e `IA` pasan a `Regimen`, mientras `CapBank` y
  `LoadTransfer` conservan su clase: tras el evento el régimen es otro (banco conectado, carga
  transferida), y eso sigue en la ventana.

### 7.3 Desplazamiento aleatorio

Prueba con la ventana original y con desplazamiento circular aleatorio (10 repeticiones):

| Corrida | Normalización | Entrenada con desplazamiento | Prueba original | Prueba desplazada |
|---|---|---|---|---|
| `base_fs600` | z-score | no | 0,979 | 0,558 ± 0,018 |
| `norm_ventana` | por ventana | no | 1,000 | 0,647 ± 0,021 |
| `aug_fs600` y `aug_fs600_p25` | z-score | sí, paciencia 10 y 25 | 0,630 | 0,646 ± 0,006 |
| `aug_ventana` | por ventana | sí, paciencia 10 | 0,759 | 0,766 ± 0,007 |
| `aug_fs600_e100` | z-score | sí, 100 épocas | 0,889 | 0,868 ± 0,008 |
| `aug_ventana_e100` | por ventana | sí, 100 épocas | 1,000 | 1,000 ± 0,000 |
| `aug_conv_ventana_e100` | por ventana, Conv1D+LSTM | sí, 100 épocas | 1,000 | 1,000 ± 0,000 |

- Sin desplazamiento en el entrenamiento la red sigue usando el instante del evento.
- Con desplazamiento y 5 clases el aprendizaje es lento: la pérdida se estanca decenas de
  épocas y el early stopping con paciencia 10 o 25 corta antes de que la red aprenda. Las
  corridas `_e100` usan `--paciencia 100` (100 épocas completas, se guardan los mejores pesos);
  la mejor época fue la 88 en `aug_ventana_e100`. Es una desviación declarada de la
  configuración base.
- `aug_fs600` y `aug_fs600_p25` dan el mismo resultado porque ambas restauran la época 17.

## 8. Variante de modelo

| Corrida | Modelo | Normalización | Accuracy prueba | s/época |
|---|---|---|---|---|
| `base_fs600` | Tabla V | z-score | 0,979 | 8,8 |
| `conv_lstm_fs600` | 2 × Conv1D (paso 2) + Tabla V | z-score | 1,000 | 2,5 |
| `norm_ventana` | Tabla V | por ventana | 1,000 | 8,5 |

Con 5 clases la variante Conv1D sí mejora a la Tabla V con z-score y entrena 3,5 veces más
rápido. La referencia sigue siendo la Tabla V. `bilstm` está implementada pero no se corrió.

## 9. Comparación con el paper

| | Paper (Sección III) | Esta réplica |
|---|---|---|
| Clases | banco, recierre monopolar, recierre tripolar, transferencia | banco, transferencia, recierre tripolar, `IA`, `Regimen` |
| Arquitectura | Tabla V, 4 salidas | Tabla V, 5 salidas |
| Partición | no agrupada; 58 muestras de validación | agrupada; 378 ventanas de prueba |
| Accuracy | 100 % (una partición) | z-score: 97,9 %; CV 0,917 ± 0,030. Por ventana: 100 %; CV 1,000 ± 0,000 |
| Sin evento | no reportado | la red responde `Regimen` |
| Con desplazamiento | no reportado | 1,000 entrenando con desplazamiento (100 épocas) |

Diferencias: el paper separa recierre monopolar y tripolar y aquí solo hay tripolar; `IA` y
`Regimen` son nuevas. Con solo las 4 clases de evento esta réplica daba 100 %
(`resultados_4clases\`), pero ese resultado se alcanzaba también sin ver el evento.

## 10. Limitaciones

- **La clase `Regimen` es sintética.** Se construye repitiendo 2 ciclos reales, así que es
  exactamente periódica y no tiene las variaciones lentas de una captura real de 0,4 s. La red
  podría apoyarse en esa periodicidad. Conviene sustituirla por capturas reales sin evento.
- **El régimen posterior al evento no está representado** como régimen permanente (banco ya
  conectado, carga ya transferida).
- **Un punto de operación por circuito.** Dentro de cada evento solo cambia el ángulo (y los
  18 perfiles en `IA`); el régimen previo sigue identificando el circuito.
- **Instante fijo por clase**, salvo que se entrene con desplazamiento.
- **Simplificaciones de ATP heredadas del paper:** fuentes ideales y cargas R–L estáticas.
- **Recierre solo tripolar** y **un solo punto de medida** por evento.
- **Una semilla** en longitud, ablación y controles; la validación cruzada usa tres.
- Con normalización por ventana, la corriente casi nula del circuito del banco se convierte en
  ruido amplificado; la red lo usa para reconocer ese circuito.
- La MU filtra por encima de unos 2 kHz; no se corrigió.

## 11. Recomendación

Usar la Tabla V con normalización por ventana (`norm_ventana`), y `aug_ventana_e100` si además
se quiere independencia del instante del evento. Para cerrar la limitación principal, capturar
en el banco ventanas reales de régimen permanente antes y después de cada evento y variar la
carga previa dentro de cada clase.
