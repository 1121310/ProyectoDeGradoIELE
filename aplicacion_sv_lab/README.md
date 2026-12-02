# SV Lab 3.1

Aplicación de escritorio para Windows que ejecuta el clasificador en vivo y muestra su estado. Usa sin cambios el receptor, la ventana deslizante, la inferencia y la regla de publicación de `clasificador_vivo/`, así que publica exactamente lo mismo que el clasificador por consola.

## Pantallas

| Pantalla | Contenido |
|---|---|
| Monitor | Cadena de procesamiento (modelo, adquisición, ventana, LSTM, decisión, Modbus y registro) con su estado, clase publicada con su código Modbus, probabilidades, formas de onda con su valor RMS y medidas de tiempo |
| Casos y pruebas | Selección de un caso del dataset o de una captura .pcapng para reproducirlo en el monitor |
| Historial | Una fila por cada cambio de la clase publicada |
| Puertos COM | Monitor serial de apoyo |
| Diagnóstico | Comprobación de recursos, adaptadores de red y modelo |
| Configuración | Adaptador de red, carpeta del modelo, escalas y dirección del servidor Modbus |

El color indica el estado. Azul es normal, ámbar es evento o aviso, rojo es alarma y gris es inactivo.

## Uso

Se abre con `python app.py`, o con `Abrir SV Lab.vbs` en el PC del banco, que llama a su instalación de Python. Las librerías de la interfaz están en `vendor/`, así que solo hace falta el Python del clasificador.

1. **Reproducir un caso.** En Casos y pruebas se elige un caso y se reproduce en el monitor.
2. **Reproducir una captura.** Una captura .pcapng se reproduce a 4800 muestras por segundo.
3. **En vivo.** Se elige en Configuración el adaptador conectado a la MU. Requiere dumpcap y Npcap.

La aplicación usa `clasificador_vivo/` del repositorio, u otra carpeta indicada con la variable `VIVO_DIR`. La carpeta del modelo se elige en Configuración y se guarda en `configuracion_app.json`. `correr_hil_vivo.py` reproduce un caso en la Typhoon mientras la aplicación clasifica en vivo.

## Cómo leer la pantalla

- **Clase publicada.** Es la que recibe el RTAC. Un evento queda publicado al menos 1 s, y −1 significa que no hay resultado válido.
- **Clase cruda.** Es la de mayor probabilidad en cada inferencia.
- **Tensión pico.** Debe estar cerca de 1 pu. La aplicación avisa si está fuera de 0,5 a 2 pu.
- **Huecos e inferencias saltadas.** Cuentan los saltos de `smpCnt` y las inferencias omitidas por atraso.

## Registros

`registros/` tiene un CSV por sesión, con el origen de la señal en el nombre (`dataset_`, `pcap_` o `vivo_`). `20261118_122100_vivo_Ethernet_4.csv` es la prueba con el banco completo, `tiempos_hil.csv` tiene los intervalos en que se reprodujo cada caso. Las gráficas de esa prueba están en `clasificador_vivo/resultados_pruebas/figuras/`.

## Archivos

| Archivo | Contenido |
|---|---|
| `app.py` | Interfaz |
| `motor.py` | Lazo de adquisición, inferencia y publicación |
| `tema.py` | Colores y tipografía |
| `com_panel.py`, `serial_monitor.py` | Monitor serial |
| `correr_hil_vivo.py` | Reproducción de un caso en la Typhoon durante la prueba en vivo |
| `correr_rapido.bat`, `correr_todos.bat` | Reproducen en la Typhoon un caso de cada clase, uno tras otro, durante 15 s o 40 s cada uno |
| `diag_dumpcap.py` | Diagnóstico de la captura con dumpcap |
| `verificar.py`, `verificar_v2.py` | Pruebas locales del motor y de la interfaz. `verificacion.json` guarda el último resultado |
