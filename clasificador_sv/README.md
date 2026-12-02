# Clasificador LSTM de eventos a partir de Sampled Values (IEC 61850-9-2)

Réplica de la Sección III del paper de Pacheco Pérez, Tovar Lozada, Forero Rodríguez y
Ramos López (Uniandes) con los datos del banco HIL propio, una clase nueva (`IA`) y una quinta
clase de régimen permanente (`Regimen`), construida a partir del tramo previo al evento.
Resultados y discusión: [`INFORME_SV.md`](INFORME_SV.md).

En el computador esta carpeta se llama `code_SV` (`TESIS_IELE\code_SV`). El dataset está en `datos/dataset_total.npz`. Ese archivo ya incluye 504 ventanas de régimen capturadas en el banco, y este código construye la clase de régimen a partir de las ventanas de evento. Para correrlo hay que quitar esas ventanas antes, con

```
python -c "import numpy as np; d=np.load('datos/dataset_total.npz', allow_pickle=True); m=d['y'].astype(str)!='Regimen'; np.savez('dataset_eventos.npz', **{k:(d[k][m] if d[k].shape[:1]==m.shape else d[k]) for k in d.files})"
```

y usar `--datos dataset_eventos.npz`. Así se obtienen las mismas 2597 ventanas, 576 de régimen y 126 grupos de las corridas reportadas. `resultados_4clases/` es la versión anterior de 4 clases, con el código que la produjo en `resultados_4clases/codigo/`.

Esta carpeta no importa nada de `..\code\` (clasificador GOOSE) ni escribe en la carpeta
del dataset. Lo reutilizado del GOOSE se copió y adaptó (`metricas_sv.py`).

## Instalación

```
cd C:\Users\jaime\Desktop\TESIS_IELE\code_SV
pip install -r requirements.txt
```

Python 3.13 y TensorFlow/Keras 2.21, igual que el proyecto GOOSE. El dataset se lee de la
ruta fijada en `config_sv.py`. Para usar otra copia: `set SV_DATASET_NPZ=ruta\dataset_total.npz`
o la opción `--datos`.

## Comandos en orden

```
:: 0. Comprobar datos, grupos, particiones y fugas (antes de entrenar)
python datos_sv.py --resumen
python figuras_sv.py --ejemplos

:: 1. Línea base: Tabla V, 6 canales, z-score, 600 Hz (238 pasos)
python train_sv.py --run-id base_fs600
python evaluar_sv.py --run-id base_fs600

:: 2. Longitud de la secuencia
python train_sv.py --run-id base_fs1200 --fs 1200
python train_sv.py --run-id base_fs4800 --fs 4800
python controles_sv.py comparar --run-ids base_fs600 base_fs1200 base_fs4800 --salida longitud.csv

:: 3. Ablación de canales
python train_sv.py --run-id abl_corrientes --canales corrientes
python train_sv.py --run-id abl_tensiones --canales tensiones
python controles_sv.py comparar --run-ids base_fs600 abl_corrientes abl_tensiones --salida ablacion_canales.csv

:: 4. Controles contra atajos
python train_sv.py --run-id norm_ventana --norm ventana
python train_sv.py --run-id aug_fs600 --augment
python train_sv.py --run-id aug_fs600_p25 --augment --paciencia 25
python train_sv.py --run-id aug_ventana --augment --norm ventana
python train_sv.py --run-id aug_fs600_e100 --augment --paciencia 100
python train_sv.py --run-id aug_ventana_e100 --augment --norm ventana --paciencia 100
python train_sv.py --run-id aug_conv_ventana_e100 --augment --norm ventana --modelo conv_lstm --paciencia 100
python train_sv.py --run-id previo_zscore --recorte previo
python train_sv.py --run-id previo_ventana --recorte previo --norm ventana
:: para cada corrida de interés:
python controles_sv.py desplazamiento --run-id norm_ventana
python controles_sv.py oclusion --run-id norm_ventana
python controles_sv.py comparar --run-ids base_fs600 norm_ventana aug_fs600 aug_fs600_p25 aug_ventana aug_fs600_e100 aug_ventana_e100 aug_conv_ventana_e100 --salida controles.csv
python controles_sv.py comparar --run-ids previo_zscore previo_ventana --salida regimen_previo.csv

:: 5. Variante de modelo (experimento adicional, misma partición)
python train_sv.py --run-id conv_lstm_fs600 --modelo conv_lstm
python controles_sv.py comparar --run-ids base_fs600 conv_lstm_fs600 --salida variantes.csv

:: 6. Validación cruzada agrupada: 5 pliegues × 3 semillas (42, 7, 2026)
python cv_sv.py --run-id cv_fs600
python cv_sv.py --run-id cv_ventana --norm ventana
```

Cada corrida se reproduce con un comando: `python evaluar_sv.py --run-id <run_id>` vuelve a
calcular las métricas de prueba con el modelo guardado y avisa si no coinciden.

## Archivos

| Archivo | Contenido |
|---|---|
| `config_sv.py` | rutas, factores de calibración, clases, tramo del evento, hiperparámetros, semillas |
| `datos_sv.py` | carga del `.npz`, calibración, `grupo()`, particiones, diezmado, normalización, desplazamiento y oclusión |
| `modelo_sv.py` | Tabla V (`tabla_v`) y variantes (`conv_lstm`, `bilstm`) |
| `metricas_sv.py` | métricas, matriz de confusión, CSV de probabilidades y de errores |
| `train_sv.py` | entrena una corrida (`--run-id --fs --canales --semilla --augment --norm --modelo`) |
| `evaluar_sv.py` | reproduce la evaluación de un `--run-id` |
| `cv_sv.py` | validación cruzada agrupada con varias semillas |
| `controles_sv.py` | desplazamiento, oclusión y tablas comparativas |
| `figuras_sv.py` | curvas, matriz de confusión, ejemplos por clase |
| `resultados\<run_id>\` | `modelo.keras`, `normalizacion.json`, `config.json`, `particiones.csv`, `historial.json`, `metricas.json`, `probabilidades_prueba.csv`, `errores_prueba.csv`, `curvas.png`, `matriz_confusion.png` y los `control_*.json` |

## Notas

- `resultados_4clases\` guarda la versión anterior (sin la clase `Regimen`) junto con el código
  que la generó, en `resultados_4clases\codigo\`. El código actual trabaja con 5 clases y no
  evalúa esos modelos de 4 salidas.

- Las semillas se fijan en Python, NumPy y TensorFlow y se activa el modo determinista de
  TensorFlow. En la misma máquina, un comando da siempre el mismo resultado. Entre máquinas
  o sistemas operativos distintos, las cifras pueden cambiar en los últimos decimales.
- Los resultados de `resultados\` se generaron en Linux con las mismas versiones de Python y
  TensorFlow. `evaluar_sv.py` permite comprobarlos en Windows sin reentrenar.
- Las primeras 16 muestras de cada ventana se descartan (salto del reinicio del registro de
  la Typhoon), así que la ventana útil tiene 1904 muestras.
