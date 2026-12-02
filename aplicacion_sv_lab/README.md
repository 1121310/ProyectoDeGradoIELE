# SV Lab 3.1 — aplicación de escritorio del clasificador en vivo

En el computador está en `Documents\Codex\2026-11-12\ent\outputs\SV_Lab` y se abre con el acceso directo «SV Lab» del escritorio. La ruta del clasificador se cambia con la variable `VIVO_DIR` y la del modelo en `configuracion_app.json`. Los registros de las pruebas están en `registros/` y las gráficas del lazo en `registros/graficas_lazo/`.

Aplicación de escritorio para Windows (Python 3.13, Tkinter, Matplotlib). Importa **sin modificar** el receptor, el búfer, la inferencia y la **regla de publicación** de `clasificador_vivo/` (en el computador `TESIS_IELE\code_vivo`) y toma todos los parámetros de `config_vivo.py`. Las versiones anteriores de la aplicación quedan solo en el computador.

## Interfaz 3.1 (estilo SCADA)

La lógica es la de la 3.0; solo cambió la presentación (`app.py`, `com_panel.py` y el nuevo `tema.py`). 

- Fondo gris neutro y paneles planos. El color indica estado: azul acero = normal/activo, ámbar = evento o aviso, rojo = alarma, gris = inactivo.
- **Monitor** reorganizado: cadena de procesamiento con lámparas (pulsa un proceso para ver su detalle), recuadro grande con la clase publicada y su código Modbus, probabilidades, eventos recientes, formas de onda (tensión en kV) con RMS por fase, y columna de medidas.
- Navegación por botones en la barra superior; la ventana abre maximizada.
- Usa `customtkinter` 6.0.0, incluido en `vendor\` (no hay que instalar nada con pip).
- Si la app no abre, el motivo queda en `error_arranque.log` y se muestra en un cuadro de mensaje.
- Revisada con capturas en una máquina virtual Linux con datos simulados; **falta verla en Windows**.

## Qué cambió respecto a la versión 2

| Tema | Antes | Ahora (igual que `clasificador_vivo.py`) |
|---|---|---|
| Regla de decisión | Propia: 2 inferencias ≥ 50 %, sin retención | `ReglaPublicacion` original: ≥ `UMBRAL_EVENTO` en `CONFIRMAR` inferencias seguidas y retención de `RETENCION_S` (1 s) |
| Qué se muestra | "Clase confirmada" | **Clase publicada** (la que ve el RTAC) y, debajo, la clase cruda |
| Sin SV | Reinicio a los 100 ms sin bloque | bit1 = 0 y −1 cuando la última trama tiene más de `SV_TIMEOUT_MS`; la ventana vuelve a llenarse |
| Hueco de `smpCnt` | Invalida | Igual: no clasifica y publica −1 hasta tener 1904 muestras seguidas |
| Calidad SV ≠ 0 | Vaciaba la ventana | Solo se cuenta (como el original) |
| Atraso | Descartaba bloques de más de 250 ms | Salta la inferencia si hay más de `ATRASO_MAX_BLOQUES` en cola y lo cuenta |
| Modbus | Publicaba en cada inferencia; vigilante 0,3 s | Publica solo al cambiar la clase; latido tras cada inferencia; vigilante `VIGILANTE_S` (1 s) pone Estado = 0; al salir, −1 y Estado = 0 |
| Modbus en reproducción | Prohibido | Permitido con confirmación (paso 6 del checklist del RTAC) |
| Registro CSV | Solo la probabilidad máxima | Mismas columnas que el original (`p_<clase>`, `smpCnt`, `v_pico_pu`, `inferencias_saltadas`…) y el caso en el nombre del archivo. Se crea con la primera inferencia |
| Escala | Sin comprobación | Tensión pico en pu en pantalla y aviso si no está entre 0,5 y 2 pu |
| Modelo | Se recargaba en cada sesión | Se carga una vez y se reutiliza; se calienta toda la cadena antes de empezar |
| Adaptador | Texto "Ethernet 4" | Lista llenada con `dumpcap -D`; aviso en Diagnóstico si el adaptador guardado no existe |
| Dataset | 2 s + ventana + 3 s | 2 s de régimen + ventana real + 2 s de régimen |

## Abrir

Doble clic en **SV Lab** en el escritorio, o en **Abrir SV Lab.vbs**. La primera sesión carga TensorFlow (decenas de segundos); las siguientes empiezan de inmediato.

1. **Casos y pruebas HIL** → elige un caso → **Reproducir caso en el monitor**.
2. **Abrir captura…** reproduce un `.pcapng` al ritmo de 4800 muestras/s (la escala del caso se lee de `bitacora_casos.csv`).
3. **Ethernet en vivo**: elige el adaptador en Configuración. Requiere dumpcap y Npcap, Wireshark cerrado y la MU conectada. Deja cada caso más de 2 s: el arranque de la señal se publica como Recierre durante ~1 s.

## Cómo leer la pantalla

- **Clase publicada**: resultado de la regla (confirmación + retención). Un evento queda publicado al menos 1 s; mientras tanto se ignoran las demás clases. "Sin resultado" = −1.
- **Clase cruda**: la de mayor probabilidad en esa inferencia.
- **Tensión pico (pu)**: debe estar cerca de 1. Por debajo de 0,1 pu la app avisa "sin señal", pero **no cambia lo publicado**: esa decisión (la 6 del documento) sigue pendiente.
- **Huecos / saltadas**: huecos de `smpCnt` e inferencias saltadas por atraso.
- **Llegada → publicación**: ms desde que llegó el último bloque hasta publicar.
- **Historial**: una fila por cada cambio de la clase publicada. Inicio y retraso estimados son una heurística de la app, no una medida sincronizada con la HIL (con corriente previa nula, como en CapBank, no estima).

## Límites que no cambian

Son del modelo, no de la app: la clase Regimen es sintética, CapBank no vuelve a Regimen, y sin señal o en el arranque el modelo publica una clase que no es válida. No se ha probado con la MU, la Typhoon ni el RTAC.

## Verificación de esta versión (15 de noviembre, máquina virtual Linux, sin interfaz gráfica)

- Misma captura y mismo caso pasados por `clasificador_vivo.ejecutar` y por el motor de la app: clase publicada idéntica en todas las inferencias comunes y diferencia de probabilidad 0 (capturas IA y Recierre, caso LoadTransfer del dataset).
- Dataset: LoadTransfer, Recierre e IA se publican una vez, 1,15–1,3 s, y vuelven a Regimen; CapBank se queda en CapBank.
- Modbus en un puerto de prueba: la secuencia solo avanza al cambiar la clase, el latido avanza con cada inferencia, al cortar los SV pasa a −1 con bit1 = 0 y al salir queda −1 con Estado = 0.
- **Falta** abrir la ventana real en Windows y repetir con la MU y el RTAC. La lógica de la interfaz se ejercitó con dobles de Tk.

## Registros

`registros/` tiene un CSV por sesión, con el caso en el nombre (`dataset_`, `pcap_` o `vivo_`). `20261118_122100_vivo_Ethernet_4.csv` es la sesión en vivo por Ethernet y `tiempos_hil.csv` tiene los tiempos medidos del lazo. Las gráficas del lazo están en `registros/graficas_lazo/`.

## Archivos

`app.py` interfaz · `motor.py` lazo y reglas · `com_panel.py`, `serial_monitor.py` diagnóstico serial (independiente de los SV) · `verificar.py`, `verificar_v2.py` pruebas locales.

Rutas: `motor.py` busca `code_vivo` en `C:\Users\jaime\Desktop\TESIS_IELE\code_vivo` o en la variable de entorno `VIVO_DIR`; el resto sale de `config_vivo.py` (`VIVO_CODE_SV`, `VIVO_SIMU`, `VIVO_MODBUS`, `VIVO_MODELO`, `VIVO_DUMPCAP`). Diagnóstico de arranque: `python -B app.py`; los fallos del motor se acumulan en `error_motor.log`.
