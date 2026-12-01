# Proyecto de grado de Ingeniería Eléctrica

**Clasificación en línea de eventos y cargas de IA con Sampled Values. Validación en un banco hardware-in-the-loop de subestación digital**

Jaime Alfonso Rueda Pérez · Universidad de los Andes · Departamento de Ingeniería Eléctrica y Electrónica
Asesor: Felipe Forero Rodríguez

El proyecto replica el clasificador LSTM de Sampled Values de Pacheco Pérez *et al.* con datos propios capturados en un banco *hardware-in-the-loop* (Typhoon HIL402, amplificador OMICRON CMS 356 y merging unit). Agrega como evento nuevo la carga de un centro de datos de inteligencia artificial y una clase de régimen permanente, y lleva la clasificación en vivo hasta un RTAC SEL-3555 por Modbus TCP.

## Organización

| Carpeta | Contenido |
|---|---|
| [`clasificador_sv/`](clasificador_sv/) | Clasificador LSTM de Sampled Values. Código, resultados de todas las corridas (`resultados/`, 5 clases) y la versión anterior de 4 clases (`resultados_4clases/`). `INFORME_SV.md` explica qué se probó y qué salió |
| [`clasificador_vivo/`](clasificador_vivo/) | Clasificador en vivo (recepción de SV, ventana deslizante, inferencia y envío al RTAC). Código y resultados de las pruebas |
| `documento/` | Documento final en LaTeX (`main.tex` y capítulos), vista previa en PDF, figuras disponibles e informe de avance |
| `presentacion/` | Presentación final en Beamer (`main.tex` y figuras), vista previa y guion |
| `poster/` | Póster para la DEMO IELE |
| `videos/` | Video sobre la validación cruzada y los experimentos |

## Notas

- El documento usa algunas figuras que solo están en Overleaf (fotos de los equipos y diagramas del banco). Las que existen en el computador están en `documento/`.
- El dataset de Sampled Values (`dataset_total.npz`) y las capturas del banco no se suben por su tamaño.

## Proyecto relacionado

El proyecto de grado de Ingeniería Electrónica (clasificador GOOSE con múltiples IED) está en [ProyectoDeGradoIELC](https://github.com/1121310/ProyectoDeGradoIELC).
