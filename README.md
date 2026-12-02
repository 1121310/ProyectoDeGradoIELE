# Proyecto de grado de Ingeniería Eléctrica

**Clasificación en línea de eventos de operación y cargas de entrenamiento de IA a partir de Sampled Values en un banco HIL de subestación digital**

Jaime Alfonso Rueda Pérez · Universidad de los Andes · Departamento de Ingeniería Eléctrica y Electrónica
Asesor: Gustavo Andrés Ramos López

El proyecto replica el clasificador LSTM de Sampled Values de Pacheco Pérez *et al.* con datos propios capturados en un banco *hardware-in-the-loop* (Typhoon HIL402, OMICRON CMS 356 y merging unit MU320E). Agrega como evento nuevo el inicio del entrenamiento en un centro de datos de inteligencia artificial y una clase de régimen permanente. La clasificación se lleva en vivo hasta un RTAC SEL-3555 por Modbus TCP.

```
ATPDraw → Typhoon HIL402 → CMS 356 → MU320E → Sampled Values → LSTM en el PC → Modbus TCP → RTAC SEL-3555
   banco_hil/                                     datos/         clasificador_sv/          rtac/
                                                                 clasificador_vivo/
                                                                 aplicacion_sv_lab/
```

## Organización

| Carpeta | Contenido |
|---|---|
| [`banco_hil/`](banco_hil/) | Generación de eventos y reproducción en el banco (`pipeline_hil.py`), modelos de ATPDraw y de Typhoon y documentación del banco |
| `datos/` | Dataset de Sampled Values capturado en el banco (`dataset_total.npz`, con `bitacora_casos.csv` y `resumen_capturas.csv`) y dataset sintético del evento de IA (`dataset_IA_230kV.npz` y `casos_IA.csv`) |
| [`clasificador_sv/`](clasificador_sv/) | Clasificador LSTM de Sampled Values. Código y resultados de todas las corridas. `INFORME_SV.md` explica qué se probó y qué salió |
| [`clasificador_vivo/`](clasificador_vivo/) | Clasificación en vivo (recepción de SV, ventana deslizante e inferencia). Código y resultados de las pruebas |
| [`aplicacion_sv_lab/`](aplicacion_sv_lab/) | SV Lab 3.1, aplicación de escritorio del clasificador en vivo. Muestra las formas de onda, la clase publicada y el estado del enlace Modbus, y guarda un registro de cada sesión |
| [`rtac/`](rtac/) | Proyecto de acSELerator RTAC (`LSTM_RTAC_Prueba`), servidor Modbus TCP que publica la clasificación y pruebas de la comunicación |
| `documento/` | Documento final en LaTeX (`main.tex` y capítulos), vista previa en PDF, figuras, informe de avance e informe del banco HIL (`informes/`) |
| `presentacion/` | Presentación final en Beamer (`main.tex` y figuras), vista previa y guion |
| `poster/` | Póster para la DEMO IELE |
| `referencias/` | Artículo de Pacheco Pérez *et al.* y trabajos previos del banco (Cristancho y Quiroga) |
| `videos/` | Video sobre la validación cruzada y los experimentos |

## Corridas reportadas

Todas las corridas del clasificador están en `clasificador_sv/resultados/` (5 clases) y `clasificador_sv/resultados_4clases/` (4 clases). El modelo final es `aug_ventana_e100`, que también usa el clasificador en vivo. `clasificador_sv/README.md` explica cómo reproducirlas con `datos/dataset_total.npz`.

## Lo que queda solo en el computador

Por tamaño no se suben las capturas .pcapng (2 GB), los CSV del barrido de ATP (824 MB) ni los 370 modelos de Typhoon compilados (1,3 GB). Se regeneran con `banco_hil/pipeline_hil.py`. Algunas figuras del documento (fotos de los equipos y diagramas del banco) están solo en Overleaf.

## Proyecto relacionado

El proyecto de grado de Ingeniería Electrónica (clasificador GOOSE con múltiples IED) está en [ProyectoDeGradoIELC](https://github.com/1121310/ProyectoDeGradoIELC).
