# Clasificador en vivo

Clasifica en línea los Sampled Values de la merging unit y publica el resultado al RTAC SEL-3555 por Modbus TCP.

```
MU320E → receptor_sv.py → ventana.py → inferencia.py → clasificador_vivo.py → servidor Modbus (PC) ← RTAC SEL-3555
```

El receptor decodifica las tramas 9-2LE y guarda siempre los últimos 0,4 s (1904 muestras) en una ventana deslizante. Cada 50 ms esa ventana pasa por el mismo preprocesamiento y el mismo modelo del entrenamiento (`clasificador_sv/resultados/aug_ventana_e100`), sin cambios.

## Archivos

| Archivo | Qué hace |
|---|---|
| `config_vivo.py` | Rutas, interfaz de red, escalas y parámetros |
| `receptor_sv.py` | Decodifica las tramas 9-2LE. Lee en vivo de la red, de un `.pcapng` o del dataset |
| `ventana.py` | Ventana deslizante de 1904 muestras. Detecta huecos en `smpCnt` |
| `inferencia.py` | Calibración, preprocesamiento y modelo, importados de `clasificador_sv/` |
| `clasificador_vivo.py` | Lazo principal, regla de publicación, vigilancia y registro CSV |
| `pruebas_vivo.py` | Pruebas de equivalencia, decodificación, vigencia, tiempos y ventana deslizante |
| `resultados_pruebas/` | Resultados de `pruebas_vivo.py` y figuras de la prueba en el banco |

## Uso

```
python pruebas_vivo.py
python clasificador_vivo.py --fuente dataset --puerto 5020
python clasificador_vivo.py --fuente pcap --pcap <captura.pcapng> --puerto 5020
python clasificador_vivo.py --fuente vivo
```

Usa el entorno de `clasificador_sv/requirements.txt`. El modo `vivo` captura con `dumpcap` de Wireshark y Npcap en la tarjeta conectada a la MU y abre el puerto 502. Las pruebas de decodificación, reproducción y tiempos leen las capturas .pcapng, que están solo en el computador.

Las rutas apuntan a `clasificador_sv/`, `banco_hil/` y `rtac/` del repositorio, y se pueden cambiar con las variables `VIVO_CODE_SV`, `VIVO_SIMU` y `VIVO_MODBUS`.

## Regla de publicación

- Un evento se publica si supera una probabilidad de 0,5 en dos inferencias seguidas, y queda publicado al menos 1 s.
- Si la ventana está incompleta, tiene huecos de `smpCnt` o no llegan tramas en 100 ms, se publica −1, que significa resultado no válido.
- El latido Modbus solo avanza después de una inferencia completa. Si el lazo se detiene más de 1 s, un vigilante pone el estado en 0.

Los registros y el mapa Modbus están en `rtac/README.md`.

## Resultados

| Prueba | Resultado |
|---|---|
| Equivalencia con la evaluación fuera de línea (378 ventanas) | Diferencia máxima de probabilidad 6,0 × 10⁻⁷ y ninguna clase distinta |
| Decodificación de 8 capturas frente al dataset | 56 de 56 ventanas idénticas y ningún hueco |
| Vigencia con el servidor Modbus y la lógica del RTAC | Sin SV el resultado deja de ser válido en 0,5 s, y con la inferencia detenida en 1,5 s |
| Ventana deslizante sin red (42 casos) | 42 de 42 eventos detectados y ninguna falsa alarma en 1454 inferencias de régimen |
| Banco completo, unas 830 inferencias por caso | Clase correcta en el 97,1 % del banco de capacitores, el 97,2 % de la transferencia, el 99,8 % del recierre y el 97,2 % de la IA |
| Tiempo por inferencia, desde la trama hasta la publicación | Unos 35 ms, y el 95 % por debajo de 50 ms |

- Casi todos los errores en el banco ocurren al arrancar la reproducción, cuando la señal pasa de cero a su valor nominal y la red responde recierre durante cerca de 1 s.
- Después de conectar el banco de capacitores la red sigue respondiendo banco, porque ese estado no aparece como régimen en el entrenamiento.
- El enlace Modbus se verificó con un cliente en el mismo PC y con el proyecto del RTAC fuera de línea. Los tiempos hasta el RTAC son estimados.
