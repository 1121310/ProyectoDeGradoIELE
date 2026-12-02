# Clasificador LSTM de Sampled Values

Réplica de la Sección III de Pacheco Pérez *et al.* con los datos del banco HIL, una clase nueva (`IA`) y una quinta clase de régimen permanente (`Regimen`), construida a partir del tramo previo al evento. Los resultados están en [`INFORME_SV.md`](INFORME_SV.md).

## Datos

El dataset está en `banco_hil/Capturas_SV/dataset_total.npz`. Ese archivo incluye además 504 ventanas de régimen capturadas en el banco, pero este código construye la clase de régimen a partir de las ventanas de evento, así que se usa sin ellas. El archivo sin esas ventanas se crea una vez, desde la raíz del repositorio, con

```
python -c "import numpy as np; d=np.load('banco_hil/Capturas_SV/dataset_total.npz', allow_pickle=True); m=d['y'].astype(str)!='Regimen'; np.savez('banco_hil/Capturas_SV/dataset_eventos.npz', **{k:(d[k][m] if d[k].shape[:1]==m.shape else d[k]) for k in d.files})"
```

Los programas lo leen por defecto, y otra ruta se indica con `--datos` o con la variable `SV_DATASET_NPZ`. Con ese archivo se obtienen las mismas 2597 ventanas, 576 de régimen y 126 grupos, y `evaluar_sv.py` reproduce exactamente las métricas guardadas de todas las corridas. Al empezar avisa que el SHA-256 es distinto del de entrenamiento, porque el archivo se volvió a generar.

## Instalación

```
pip install -r requirements.txt
```

Las corridas se hicieron con Python 3.13, TensorFlow 2.21, Keras 3.15 y NumPy 2.5.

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

`python evaluar_sv.py --run-id <run_id>` vuelve a calcular las métricas de prueba de una corrida con su modelo guardado, sin reentrenar, y avisa si no coinciden.

## Archivos

| Archivo | Contenido |
|---|---|
| `config_sv.py` | Rutas, factores de calibración, clases, tramo del evento, hiperparámetros y semillas |
| `datos_sv.py` | Carga del `.npz`, calibración, grupos, particiones, diezmado, normalización, desplazamiento y oclusión |
| `modelo_sv.py` | Red de la Tabla V (`tabla_v`) y variantes (`conv_lstm`, `bilstm`) |
| `metricas_sv.py` | Métricas, matriz de confusión y CSV de probabilidades y de errores |
| `train_sv.py` | Entrena una corrida (`--run-id`, `--fs`, `--canales`, `--semilla`, `--augment`, `--norm`, `--modelo`) |
| `evaluar_sv.py` | Reproduce la evaluación de una corrida |
| `cv_sv.py` | Validación cruzada agrupada con varias semillas |
| `controles_sv.py` | Desplazamiento, oclusión y tablas comparativas |
| `figuras_sv.py` | Curvas, matriz de confusión y ejemplos por clase |
| `resultados/<run_id>/` | `modelo.keras`, `normalizacion.json`, `config.json`, `particiones.csv`, `historial.json`, `metricas.json`, `probabilidades_prueba.csv`, `errores_prueba.csv`, `curvas.png`, `matriz_confusion.png` y los `control_*.json` |

## Notas

- `resultados_4clases/` guarda las corridas sin la clase `Regimen` y, en `resultados_4clases/codigo/`, el código que las generó.
- Las semillas se fijan en Python, NumPy y TensorFlow y se activa el modo determinista de TensorFlow. En la misma máquina un comando da siempre el mismo resultado. Entre máquinas o sistemas operativos distintos las cifras pueden cambiar en los últimos decimales.
- Las primeras 16 muestras de cada ventana se descartan por el salto del reinicio del registro de la Typhoon, así que la ventana útil tiene 1904 muestras.
