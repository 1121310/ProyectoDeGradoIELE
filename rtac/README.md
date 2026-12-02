# Envío de la clasificación al RTAC SEL-3555 por Modbus TCP

```
MU320E → SV → PC (LSTM + servidor_modbus_ia.py, SERVIDOR) ← Modbus TCP ← RTAC SEL-3555 (CLIENTE)
```

El PC clasifica con la LSTM (`clasificador_vivo/`) y publica el resultado en 6 registros Modbus. El RTAC los lee cada 500 ms con la aplicación de acSELerator RTAC (proyecto `LSTM_RTAC_Prueba`).

## Proyecto de acSELerator RTAC

`proyecto_acselerator/LSTM_RTAC_Prueba.exp` es el proyecto exportado y se abre con *Import Project* en acSELerator RTAC. La carpeta `proyecto_acselerator/LSTM_RTAC_Prueba/` tiene sus partes en XML, que son el dispositivo `PC_IA_MODBUS` (`Devices/`), el programa `PRG_IA` (`User Logic/`) y la pantalla `HMI_IA`.

## Archivos de Python

| Archivo | Para qué |
|---|---|
| `servidor_modbus_ia.py` | Servidor Modbus TCP, solo con Python estándar. El modo `prueba` publica valores ficticios |
| `cliente_prueba_rtac.py` | Imita al RTAC con el mismo poll y la misma lógica del programa `PRG_IA`. Sirve para probar sin el equipo |
| `prueba_automatica.py` | 16 comprobaciones del mapa, las escalas, la coherencia, la vigencia y las excepciones |

## Mapa de registros (holding registers, función 03)

| Dirección RTAC (0-based) | Tag en el RTAC | Contenido | Tipo y escala |
|---|---|---|---|
| 0 | `PC_IA_MODBUS.IA_SeqIni` | Secuencia del resultado | uint16, +1 por clasificación nueva |
| 1 | `PC_IA_MODBUS.IA_Clase` | Clase | int16, −1 si no hay resultado |
| 2 | `PC_IA_MODBUS.IA_ConfX100` | Confianza | % × 100 |
| 3 | `PC_IA_MODBUS.IA_Heartbeat` | Latido de la inferencia | uint16, +1 en cada iteración |
| 4 | `PC_IA_MODBUS.IA_Estado` | Estado | bit0 modelo cargado, bit1 SV recibiéndose |
| 5 | `PC_IA_MODBUS.IA_SeqFin` | Copia de la secuencia | Igual a SeqIni si la lectura es coherente |

- Python escribe los 6 registros juntos y el RTAC los lee en un solo poll. `PRG_IA` descarta las lecturas con SeqIni distinto de SeqFin, para no mezclar resultados.
- El resultado es vigente solo si el latido cambia en menos de 3 s y los dos bits de estado están activos. Si la LSTM se detiene, el latido se congela y la clasificación deja de ser válida aunque la conexión TCP siga abierta.

## Configuración en acSELerator RTAC

- Dispositivo `PC_IA_MODBUS`, Modbus cliente por Ethernet, puerto 502 y dirección Modbus 1.
- Poll de holding registers desde la dirección 0, 6 registros, cada 500 ms, con timeout de 2000 ms.
- `PRG_IA` lee `PC_IA_MODBUS.IA_*.status.stVal`.

## Pruebas sin el RTAC

```
python prueba_automatica.py
python servidor_modbus_ia.py --modo prueba --puerto 5020 --congelar-tras 20
python cliente_prueba_rtac.py --puerto 5020
```

La primera debe terminar con `16 pruebas, 0 fallas`. Con las otras dos, el resultado pasa a no válido antes de 3 s después de congelar el servidor.
