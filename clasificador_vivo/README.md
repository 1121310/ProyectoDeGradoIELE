# Clasificador LSTM en vivo (SV → LSTM → Modbus TCP → RTAC)

En el computador esta carpeta se llama `code_vivo` (`TESIS_IELE\code_vivo`) y la del clasificador de SV `code_SV`. Los resultados de las pruebas y sus figuras están en `resultados_pruebas/`.

Las rutas por defecto son las del computador. Desde este repositorio se cambian con variables de entorno.

| Variable | Carpeta del repositorio |
|---|---|
| `VIVO_CODE_SV` | `clasificador_sv/` |
| `VIVO_MODBUS` | `rtac/` |
| `VIVO_SIMU` | Carpeta `SimuPRYG_IELE` del computador, con las capturas .pcapng (no se suben por tamaño) |

```
MU320E → "Ethernet 4" → receptor_sv.py → ventana.py → inferencia.py → clasificador_vivo.py
       → servidor_modbus_ia.py (PC = SERVIDOR) ← RTAC SEL-3555 (CLIENTE, poll cada 500 ms)
```

Escrito el 13 de noviembre de 2026. **No se probó con la MU, con la Typhoon ni con el RTAC**, y tampoco
se ejecutó en el Python de Windows: todas las pruebas de abajo corrieron en una máquina virtual Linux
dentro de este PC (Python 3.13.16, TensorFlow 2.21.0, Keras 3.15.1, NumPy 2.4.4, 2 CPU), leyendo los
archivos reales de las carpetas. Lo primero que hay que hacer es el paso 1 de "Cómo ejecutar".

## Archivos

| Archivo | Qué hace |
|---|---|
| `config_vivo.py` | Rutas, interfaz, escalas, parámetros y argumentos de línea de comandos |
| `receptor_sv.py` | Decodifica 9-2LE y entrega bloques de muestras. Tres fuentes: `vivo`, `pcap`, `dataset` |
| `ventana.py` | Búfer circular de 1904 muestras. Detecta huecos de `smpCnt` y nunca los rellena |
| `inferencia.py` | Calibración + `datos_sv.preparar` + `Normalizador` + modelo (importa `code_SV` sin tocarlo) |
| `clasificador_vivo.py` | Lazo principal, regla de publicación, vigilante, registro CSV, salida con Ctrl+C |
| `pruebas_vivo.py` | Las pruebas de este documento |
| `registros\` | Un CSV por ejecución: hora, smpCnt, 5 probabilidades, clase cruda y publicada, tiempos |
| `resultados_pruebas\` | Salidas de `pruebas_vivo.py` (JSON de resumen y un CSV por caso) |

No se modificó `code_SV`, `pipeline_hil.py`, los datos, el servidor Modbus ni el proyecto del RTAC.

## Cómo ejecutar (consola de Windows, en esta carpeta)

No hay nada nuevo que instalar: usa el mismo Python de `code_SV` (`requirements.txt`) y, para el modo
`vivo`, el `dumpcap.exe` de Wireshark que ya usa `pipeline_hil.py`.

```
cd C:\Users\jaime\Desktop\TESIS_IELE\code_vivo

1) python pruebas_vivo.py
      Todas las pruebas, unos 5 min. No usa red ni laboratorio. Debe terminar con PASA en
      equivalencia, decodificacion, vigencia y modbus16. Anota la tabla de "TIEMPOS".

2) python clasificador_vivo.py --fuente dataset --puerto 5020
   python ..\..\Proyecto_Grado_HIL_SV\7_Modbus_RTAC\cliente_prueba_rtac.py --puerto 5020   (otra consola)
      Sin red: régimen → evento → régimen con un caso de prueba por clase, uno tras otro.
      El empalme entre dos casos es un salto artificial: ahí pueden salir clases que no son.

3) python clasificador_vivo.py --fuente pcap --puerto 5020 --pcap "C:\Users\jaime\Desktop\Universidad\ProyectosDeGrado\SimuPRYG_IELE\Capturas_SV\Recierre\Recierre_ang080.pcapng"
      Reproduce una captura al ritmo real. --velocidad 0 la pasa lo más rápido posible.

4) python clasificador_vivo.py --fuente vivo
      Captura en "Ethernet 4" y abre el puerto 502. Pide escribir SI. Wireshark debe estar cerrado.
```

## Parámetros (`config_vivo.py` o línea de comandos)

| Parámetro | Valor | Qué es |
|---|---|---|
| `--modelo` | `code_SV\resultados\aug_ventana_e100` | Carpeta de la corrida. Sirve para una v2 si conserva `fs`, 6 canales y las 5 clases |
| `--interfaz` | `Ethernet 4` | Tarjeta de los SV |
| `--svid` | `MU01_MU01` | svID de la MU (visto en las capturas, APPID 0x4001, 1 ASDU por trama) |
| `--paso-ms` | 50 | Tiempo de señal entre inferencias |
| `--umbral` | 0,5 | Probabilidad mínima para aceptar un evento |
| `--confirmar` | 2 | Inferencias seguidas con el mismo evento antes de publicarlo |
| `--retencion` | 1,0 s | Tiempo mínimo que un evento queda publicado |
| `--publicar` | `cambios` | `cambios`: la secuencia sube solo al cambiar la clase. `siempre`: en cada inferencia |
| `--sv-timeout-ms` | 100 | X: sin tramas durante este tiempo → bit1 = 0 y clase −1 |
| `VIGILANTE_S` | 1,0 s | Si el lazo no avanza en este tiempo, un vigilante pone Estado = 0 |
| `--puerto`, `--unit-id` | 502, 1 | Modbus. En las pruebas se usa 5020 |
| `--k-v`, `--k-i` | 1, 1 | Escala de la salida analógica de la Typhoon respecto a 115000 V/V y 512 A/V |
| `--cal-v`, `--cal-i` | 3,372 y 0,300 | Relación de la MU (se leen de `config_sv.py`) |

## Unidades y escala de los SV (sección 3.3 del encargo)

- `procesar` hace `valor = entero_SV × (0,001 A | 0,01 V) × (escala_caso / escala_base)`. Lo propio del
  bucle de la HIL (correlación con lo inyectado, recorte en repeticiones) no se usa en vivo.
- El receptor hace esa misma cuenta, con `K_V` y `K_I` en lugar de la escala del caso, y entrega las
  unidades del `.npz`. Después `inferencia.py` divide por 0,300 y 3,372, igual que `datos_sv.cargar`.
- **Tensión:** la bitácora tiene `escala_V = 115000` en todos los casos, así que `K_V = 1` vale siempre
  que la Typhoon use esa escala.
- **Corriente:** la escala cambia por evento (CapBank y LoadTransfer 512, IA 1280, Recierre 5120). Con el
  modelo recomendado no importa: la normalización `ventana` divide la corriente por su propio RMS. Solo
  cambia los amperios del registro. Con un modelo z-score sí importaría: **PENDIENTE** en ese caso.
- Si la tensión de la ventana no está entre 0,5 y 2 pu de 187,8 kV, el programa avisa una vez.

## Reglas de vigencia

- **Latido:** `latido()` solo se llama después de una inferencia completa. Sin SV, con un hueco o con el
  modelo colgado, el latido se detiene.
- **bit1 (SV recibiéndose) = 1** solo si la última trama llegó hace menos de 100 ms **y** las últimas
  1904 muestras son seguidas (sin saltos de `smpCnt`). Tras un hueco tarda 0,4 s en volver a 1.
- **Ventana incompleta o con hueco:** no se clasifica y se publica −1.
- **Vigilante:** un hilo aparte que solo invalida (Estado = 0) si el lazo se queda quieto más de 1 s.
  Nunca hace latir. Sin él, un cuelgue tardaría 3 s (`T_HEARTBEAT_MAX`) más un poll en notarse.
- **Ctrl+C o error:** publica −1, Estado = 0, cierra dumpcap y el servidor.

## Regla de publicación (umbral, confirmación y retención)

1. Clase cruda = la de mayor probabilidad. Evento firme = clase 0–3 con probabilidad ≥ 0,5.
2. Un evento se publica cuando sale firme en 2 inferencias seguidas.
3. Queda publicado hasta 1 s después de la última inferencia en que fue la clase cruda. Mientras
   tanto se ignoran las demás clases.
4. Sin evento retenido: Regimen si la clase cruda es Regimen; −1 si es un evento por debajo del umbral.

Efecto medido: cada evento quedó publicado al menos 1,15 s (más de 2 polls de 500 ms). La confirmación
añade un paso (50 ms) al retardo. Un segundo evento distinto dentro de la retención no se vería.

La primera versión de la regla cambiaba de clase de inmediato. Se cambió porque al entrar y salir el
evento de la ventana la red da 1 o 2 inferencias de otra clase (IA o LoadTransfer), y la retención dejaba
publicada esa clase equivocada durante 1 s en 22 de 42 casos.

## Resultados medidos (máquina virtual Linux de este PC, 13-nov-2026)

### Pruebas con criterio de paso

| Prueba | Datos | Resultado |
|---|---|---|
| Equivalencia | Las 378 ventanas de `probabilidades_prueba.csv`, por búfer → preprocesado → modelo | **PASA.** Diferencia máxima 6,0e-7 (tolerancia declarada 1e-4; el CSV tiene 6 decimales). 0 clases distintas |
| Preprocesado | 64 ventanas, de a una frente al lote | Calibración y diezmado idénticos bit a bit. Tras normalizar, 4,8e-7: `Normalizador` suma el RMS en otro orden con un lote de 1 |
| Decodificación | 8 `.pcapng` (2 por clase), 56 ventanas del `.npz` | **PASA.** 56 de 56 ventanas aparecen idénticas bit a bit en el stream decodificado. 0 huecos |
| Vigencia | Servidor Modbus real + lógica de PRG_IA de `cliente_prueba_rtac.py`, poll de 0,5 s | **PASA.** Sin SV: no válido en 0,5 s con bit1 = 0. Inferencia colgada: 1,5 s. Receptor detenido: 0,5 s. Se recupera en 0,5 s. Resolución: un poll |
| 16 pruebas Modbus | `prueba_automatica.py` sin cambios | **16 pruebas, 0 fallas** |

### Tiempos (máquina virtual; hay que repetirlos en Windows)

| Medida | Media | p95 | Máximo |
|---|---|---|---|
| Preprocesado | 1,5 ms | 1,8 ms | 153 ms (una vez, la primera llamada) |
| Modelo con `model(x, training=False)` compilado | 12,2 ms | 13,9 ms | 15,6 ms |
| Total por inferencia (300 ventanas) | 13,7 ms | 15,1 ms | 166 ms |
| `model.predict` (descartado) | 87 ms | 80 ms | 481 ms |
| Desde que llega la última muestra hasta publicar, a ritmo real | 14,2 ms | 16,5 ms | 21,5 ms |

- Decodificación desde archivo: unas 90 000 tramas/s (la MU envía 4800).
- Reproducción de un `.pcapng` a ritmo real (6,2 s): 117 inferencias, 0 saltadas, 0 huecos.
- **Tramas perdidas en vivo: no medido.** Las capturas reproducidas tienen 0 huecos.

### Ventana deslizante sobre señal continua (medición, 42 casos de prueba)

Señal: 2 s de régimen previo + ventana real de la MU + 2 s de régimen posterior. Paso 50 ms.

| Clase | Casos detectados | Retardo de publicación (mín / mediana / máx) | Falsos positivos en el régimen previo | Otra clase publicada | Después del evento |
|---|---|---|---|---|---|
| CapBank | 10 de 10 | 51 / 75 / 98 ms | 0 de 345 | 0 | **Sigue en CapBank** (120 de 120) |
| LoadTransfer | 10 de 10 | 141 / 148 / 155 ms desde la apertura (el cierre es unos 25 ms después) | 0 de 366 | 0 | Regimen |
| Recierre | 10 de 10 | 96 / 104 / 145 ms desde la falla | 0 de 335 | 0 | Regimen |
| IA | 12 de 12 | 153 ms | 0 de 408 | 0 | Regimen (tramo no fiel) |

Cómo leerlo:
- El retardo incluye hasta 50 ms de espera al siguiente paso y 50 ms de confirmación.
- **0 falsos positivos en 1454 inferencias de régimen previo, pero ese régimen es el mismo tipo de señal
  sintética con que se entrenó la clase Regimen.** No dice nada del régimen real de la MU.
- **CapBank no vuelve a Regimen:** con el banco ya conectado la red sigue diciendo CapBank. Reconoce el
  estado "banco conectado", no la maniobra.
- El régimen posterior se fabricó repitiendo los 2 últimos ciclos. En IA la oscilación real no es
  periódica, así que ese tramo no representa lo que haría la MU.

### Reproducción de `.pcapng` con ventana deslizante (medición, 2 capturas por clase)

Cada captura es 1,5 s sin señal, el registro de 0,4 s en bucle (7 vueltas) y otra vez sin señal.

| Tramo | Qué publicó |
|---|---|
| Sin señal (MU enviando ceros) | **Regimen**, con confianza cercana a 100 %, en las 8 capturas |
| Arranque del play (de cero a señal) | **Recierre** durante 1 s en 6 de 8 capturas (CapBank, LoadTransfer, IA). En Recierre coincide con la clase |
| Bucle, ya con la ventana llena de señal | La clase correcta en 40 de 40 inferencias, en las 8 capturas |
| Primera publicación de la clase correcta | Recierre 55–59 ms; CapBank, LoadTransfer e IA 0,96–1,08 s (tapadas por el "Recierre" del arranque) |
| Fin del play | Vuelve a Regimen al cumplirse la retención |

Cómo leerlo:
- La ventana (0,397 s) casi iguala al bucle (0,4 s): después de la primera vuelta siempre hay un evento
  dentro. Con la Typhoon en bucle **no se puede medir el retardo de detección ni los falsos positivos**.
- El salto de cero a señal no existe en el entrenamiento y la red lo llama Recierre.

## No probado

| Qué | Por qué | Cómo probarlo |
|---|---|---|
| Ejecución en Windows con Python 3.13 | Las pruebas corrieron en Linux | Paso 1 de "Cómo ejecutar" |
| Tiempo por inferencia en Windows | Ídem | Tabla "TIEMPOS" del paso 1. Si el p95 total pasa de 40 ms, subir `--paso-ms` a 100 |
| Fuente `vivo` (dumpcap por tubería) | Necesita la red del laboratorio y tu permiso | Paso 4 con la MU encendida. Al salir, el resumen trae `huecos`, `muestras_perdidas` y las tramas descartadas que informa dumpcap |
| Opción `--update-interval` de dumpcap | No verifiqué la versión de Wireshark instalada | Si dumpcap la rechaza, el programa muestra su mensaje. Quita esa opción en `FuenteVivo._producir` |
| Npcap instalado | No pude ejecutar nada en Windows | `"C:\Program Files\Wireshark\dumpcap.exe" -D` debe listar "Ethernet 4" |
| Escala real de los SV en vivo | Depende de la escala que fije la Typhoon | El aviso de tensión del programa y la columna `v_pico_pu` del registro (debe ser cercana a 1) |
| Régimen real, períodos largos sin evento | La clase Regimen real está por recapturar | Tras recapturarla, `--fuente pcap` con esas capturas |
| RTAC físico | No hay equipo | Checklist de abajo |
| Puerto 502 y firewall de Windows | Las pruebas usaron 5020 en 127.0.0.1 | Fase 3 |
| GOOSE y sus tiempos | Fuera del alcance | — |

## Decisiones pendientes (con recomendación)

1. **Paso entre inferencias.** Recomiendo 50 ms si en Windows el p95 total queda por debajo de 40 ms; si
   no, 100 ms. En la máquina virtual fue 15 ms.
2. **Retención y poll.** Recomiendo dejar 1 s de retención y el poll en 500 ms: cada evento quedó
   publicado al menos 1,15 s. Bajar el poll a 250 ms solo haría falta con una retención menor de 0,5 s.
3. **Política de publicación.** Recomiendo `cambios`: la secuencia cuenta cambios de clase, que es lo
   que sirve para el registro del RTAC, y el latido ya prueba que la inferencia vive. Desventaja: la
   confianza publicada es la del momento del cambio.
4. **Umbral.** Recomiendo 0,5 con confirmación de 2. En los 42 casos la confianza del evento nunca bajó
   de 0,99, así que el umbral casi no actúa; lo que evita clases equivocadas es la confirmación.
5. **Clase Regimen sintética.** Recomiendo usarla solo para probar el enlace y no presentar los "0
   falsos positivos" como resultado. Cuando exista la Regimen real (o la v2), cambiar `--modelo` y
   repetir `pruebas_vivo.py deslizante`.
6. **Nueva: sin señal y arranque.** Hoy "MU enviando ceros" se publica como Regimen y el arranque del play
   como Recierre. Propongo publicar −1 mientras alguna parte de la ventana tenga tensión menor de 0,1 pu.
   No lo implementé: antes hay que confirmar que en el recierre real la tensión medida no cae a cero.
7. **Nueva: CapBank permanente.** Con el banco conectado la red sigue en CapBank. Es del modelo, no de
   este código. Va para la v2 (régimen posterior de cada evento como parte de Regimen).

## El día del RTAC (fases del documento de referencia)

0. **Antes:** `python pruebas_vivo.py` en Windows (PASA en las cuatro). `CLASE_MAX` de 99 a **4** en PRG_IA
   (lo haces tú en acSELerator). Averiguar IP, firmware y permiso para sobrescribir el RTAC.
1. **Red:** tarjeta distinta de "Ethernet 4" para el RTAC, IP fija, `ping`.
2. **Equipo y proyecto:** leer firmware, respaldar con Read, poner la IP del PC en `PC_IA_MODBUS`
   (hoy 192.168.0.4, **PENDIENTE** de confirmar).
3. **Servidor:** permitir TCP 502 en el firewall. Primero `servidor_modbus_ia.py --modo prueba`.
4. **Send y en línea:** ver `IA_Heartbeat` subir y `LecturaCoherente = TRUE`.
5. **Vigencia con valores ficticios:** `--congelar-tras 20`, Ctrl+C, `--sin-sv`, cable.
6. **LSTM:**
   - `python clasificador_vivo.py --fuente dataset` (puerto 502): en el RTAC la clase pasa por
     Regimen (4) → CapBank (0) → … y `ResultadoValido = TRUE`.
   - `--cortar-fuente-tras 20` y `--congelar-tras 20`: `ResultadoValido` cae a FALSE. Anota el tiempo.
   - Con la MU y la Typhoon: `--fuente vivo`. Deja correr cada caso más de 2 s (el primer segundo sale
     Recierre). Guarda el CSV de `registros\` y anota huecos, inferencias saltadas y `ms_desde_llegada`.
