# Proyecto de grado de Ingeniería Eléctrica

**Clasificación en línea de eventos de operación y cargas de entrenamiento de IA a partir de Sampled Values en un banco HIL de subestación digital**

Jaime Alfonso Rueda Pérez · Universidad de los Andes · Departamento de Ingeniería Eléctrica y Electrónica\
Asesor: Gustavo Andrés Ramos López

El proyecto replica el clasificador LSTM de Sampled Values de Pacheco Pérez *et al.* con datos propios capturados en un banco *hardware-in-the-loop* (Typhoon HIL402, OMICRON CMS 356 y merging unit MU320E). Agrega como evento nuevo el inicio del entrenamiento en un centro de datos de inteligencia artificial y una clase de régimen permanente. La clasificación se lleva en vivo hasta un RTAC SEL-3555 por Modbus TCP.

```
ATPDraw → Typhoon HIL402 → CMS 356 → MU320E → Sampled Values → LSTM en el PC → Modbus TCP → RTAC SEL-3555
```

`banco_hil/` cubre la cadena desde ATPDraw hasta las capturas de Sampled Values. `clasificador_sv/` entrena y evalúa la LSTM, `clasificador_vivo/` y `aplicacion_sv_lab/` la corren en vivo y `rtac/` tiene la lectura del resultado en el RTAC.

## Organización

| Carpeta | Contenido |
|---|---|
| [`banco_hil/`](banco_hil/) | Generación de eventos y reproducción en el banco (`pipeline_hil.py`), modelos de ATPDraw y de Typhoon, documentación del banco y los datasets. `Capturas_SV/` tiene el dataset de Sampled Values capturado en el banco y `Dataset_IA/` el del evento sintético de IA |
| [`clasificador_sv/`](clasificador_sv/) | Clasificador LSTM de Sampled Values. Código y resultados de todas las corridas. `INFORME_SV.md` explica qué se probó y qué salió |
| [`clasificador_vivo/`](clasificador_vivo/) | Clasificación en vivo (recepción de SV, ventana deslizante e inferencia). Código y resultados de las pruebas |
| [`aplicacion_sv_lab/`](aplicacion_sv_lab/) | SV Lab 3.1, aplicación de escritorio del clasificador en vivo. Muestra las formas de onda, la clase publicada y el estado del enlace Modbus, y guarda un registro de cada sesión |
| [`rtac/`](rtac/) | Proyecto de acSELerator RTAC (`LSTM_RTAC_Prueba`), servidor Modbus TCP que publica la clasificación y pruebas de la comunicación |
| `documento/` | Documento final en LaTeX (`main.tex`, capítulos y figuras) e informe de avance (`informe_avance/`) |
| `presentacion/` | Presentación final en Beamer (`main.tex` y figuras) y su versión en PDF |
| `poster/` | Póster para la DEMO IELE |
| `referencias/` | Artículo y proyecto de grado de Pacheco Pérez, y trabajos previos del banco (Cristancho y Quiroga) |
| `videos/` | Video sobre la validación cruzada y los experimentos |

## Corridas reportadas

Todas las corridas del clasificador están en `clasificador_sv/resultados/` (5 clases) y `clasificador_sv/resultados_4clases/` (4 clases). El modelo final es `aug_ventana_e100`, que también usa el clasificador en vivo. `clasificador_sv/README.md` explica cómo reproducirlas con el dataset de `banco_hil/Capturas_SV/`.

## Lo que no está en el repositorio

Por tamaño, las capturas .pcapng de Sampled Values (2 GB) y el dataset procesado están en OneDrive, en [Capturas_SV](https://1drv.ms/f/c/9578741b4a50261f/IgCi9ohGPOlfS6r7cTByMtnfAQ1iqvf7oFlZ8ISuX02mUwc?e=CDqPZY). Los CSV del barrido de ATP (824 MB) y los 370 modelos de Typhoon compilados (1,3 GB) no se suben porque se regeneran con `banco_hil/pipeline_hil.py`. Las fotos de los equipos y dos diagramas del documento están solo en Overleaf.

## Proyecto relacionado

El proyecto de grado de Ingeniería Electrónica (clasificador GOOSE con múltiples IED) está en [ProyectoDeGradoIELC](https://github.com/1121310/ProyectoDeGradoIELC).
