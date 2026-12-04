# Banco hardware-in-the-loop

Genera los eventos, los reproduce en el banco y arma el dataset de Sampled Values que usa `clasificador_sv/`.

```
ATPDraw (.acp) → barrido de ángulo con ATP → tablas CSV → Typhoon HIL402 → OMICRON CMS 356
  → merging unit MU320E → Sampled Values (.pcapng) → ventanas de 0,4 s → Capturas_SV/dataset_total.npz
```

## Flujo usado en el proyecto

`pipeline_hil.py` hace todo el flujo. Cada etapa salta lo que ya está hecho.

| Etapa | Qué hace |
|---|---|
| `atp` | Barrido de ángulo de cada evento de ATP en pasos de 5° y exportación a CSV |
| `ia` | Casos del evento de entrenamiento de IA (`generar_dataset_IA.py`) |
| `regimen` | Casos de régimen permanente |
| `modelos` | Un modelo de Typhoon por caso, con las formas de onda en tablas |
| `hil` | Reproduce los casos en la HIL402 y graba los SV con dumpcap |
| `procesar` | Corta las capturas en ventanas de 0,4 s y arma el dataset |

```
python pipeline_hil.py                       todo
python pipeline_hil.py atp ia                solo esas etapas
python pipeline_hil.py --eventos Recierre    solo ese evento
python pipeline_hil.py --prueba              3 casos por evento
python pipeline_hil.py --inspeccionar        muestra interruptores y señales de cada .atp
```

Las rutas de ATP, Typhoon HIL Control Center, dumpcap y la tarjeta de red están al inicio de `pipeline_hil.py`.

## Contenido

| Carpeta o archivo | Contenido |
|---|---|
| `pipeline_hil.py` | Flujo completo |
| `generar_dataset_IA.py` | Evento sintético de inicio de entrenamiento de un centro de datos de IA en una barra de 230 kV |
| `Capturas_SV/` | Dataset de Sampled Values capturado en el banco (`dataset_total.npz`, 2525 ventanas de 0,4 s y 6 canales de los cuatro eventos y del régimen permanente), la bitácora de cada caso reproducido y el resumen de las capturas |
| `Dataset_IA/` | Dataset sintético del evento de IA (`dataset_IA_230kV.npz`) y la tabla de sus casos |
| `modelos_atp/` | Modelos de ATPDraw de banco de capacitores, transferencia de carga y recierre después de falla |
| `modelos_typhoon_ejemplo/` | Un modelo de Typhoon por evento como ejemplo. `pipeline_hil.py` genera los 370 en la etapa `modelos` |
| `flujo_manual/` | Herramientas para hacer el flujo paso a paso. Pl42mat para pasar .pl4 a .mat, conversión a COMTRADE, modelo de inyección de Typhoon, lectura de SV y corte de ventanas, y un COMTRADE de prueba |
| `documentacion/` | Diagrama de conexión de la MU320E, flujo de trabajo, tiempos del recierre, cálculo en MATLAB de los parámetros del recierre y revisión de las formas de onda de cada evento |

## Escalas del banco

| Equipo | Escalas |
|---|---|
| CMS 356 | 60 V/V y 6,4 A/V, con límite de 25 A eficaces en corriente |
| MU320E | RTC 400 y RTP 1917, stream 9-2LE y tiempo por PTP del RT434 |

Las relaciones de la MU se leen en `Capturas_SV/resumen_capturas.csv`. Los factores de calibración van en `CAL_MU_V` y `CAL_MU_I` al inicio de `pipeline_hil.py`.

## Lo que no está en el repositorio

Por tamaño, las capturas .pcapng (2 GB) están en OneDrive, en [Capturas_SV](https://1drv.ms/f/c/9578741b4a50261f/IgCi9ohGPOlfS6r7cTByMtnfAQ1iqvf7oFlZ8ISuX02mUwc?e=CDqPZY). Quedan solo en el computador, en la carpeta `SimuPRYG_IELE`, los CSV del barrido de ATP (824 MB), los 370 modelos de Typhoon compilados (1,3 GB) y los COMTRADE del evento de IA. Todos se regeneran con `pipeline_hil.py`. Los datasets finales sí están en `Capturas_SV/` y `Dataset_IA/`.
