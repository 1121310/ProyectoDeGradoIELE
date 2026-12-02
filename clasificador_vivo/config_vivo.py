"""
config_vivo.py — Configuración del clasificador LSTM en vivo.

    SV (MU320E, 9-2LE) → receptor → búfer → preprocesado → LSTM → Modbus TCP → RTAC

Todo lo modificable está aquí o se pasa por línea de comandos (ver `argumentos()`).
Dentro del repositorio las rutas apuntan a clasificador_sv/, banco_hil/ y rtac/.
Se pueden cambiar sin editar el archivo con variables de entorno
(VIVO_CODE_SV, VIVO_SIMU, VIVO_MODBUS, VIVO_MODELO, VIVO_DUMPCAP).
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def _ruta(variable: str, por_defecto: str | Path) -> Path:
    return Path(os.environ.get(variable, por_defecto))


def _repo_o_pc(carpeta: str, ruta_pc: str) -> Path:
    """Carpeta hermana dentro del repositorio si existe; si no, la del PC del banco."""
    en_repo = AQUI.parent / carpeta
    return en_repo if en_repo.is_dir() else Path(ruta_pc)


# --------------------------------------------------------------------------
# 1. Rutas
# --------------------------------------------------------------------------
AQUI = Path(__file__).resolve().parent
CODE_SV = _ruta("VIVO_CODE_SV", _repo_o_pc("clasificador_sv", r"C:\Users\jaime\Desktop\TESIS_IELE\code_SV"))  # solo lectura
SIMU = _ruta("VIVO_SIMU", _repo_o_pc("banco_hil", r"C:\Users\jaime\Desktop\Universidad\ProyectosDeGrado\SimuPRYG_IELE"))  # solo lectura
MODBUS_DIR = _ruta("VIVO_MODBUS", _repo_o_pc("rtac", r"C:\Users\jaime\Desktop\Proyecto_Grado_HIL_SV\7_Modbus_RTAC"))
CAPTURAS = SIMU / "Capturas_SV"
DATASET_NPZ = CAPTURAS / "dataset_total.npz"
BITACORA = CAPTURAS / "bitacora_casos.csv"
# Modelo: carpeta de una corrida de clasificador_sv (modelo.keras, normalizacion.json, config.json).
MODELO = _ruta("VIVO_MODELO", str(CODE_SV / "resultados" / "aug_ventana_e100"))
REGISTROS = AQUI / "registros"                    # CSV de cada ejecución
RESULTADOS_PRUEBAS = AQUI / "resultados_pruebas"  # salidas de pruebas_vivo.py
DUMPCAP = _ruta("VIVO_DUMPCAP", r"C:\Program Files\Wireshark\dumpcap.exe")

# --------------------------------------------------------------------------
# 2. Sampled Values (IEC 61850-9-2LE)
# --------------------------------------------------------------------------
INTERFAZ = "Ethernet 4"          # tarjeta conectada al switch de proceso
FILTRO_BPF = "ether proto 0x88ba or (vlan and ether proto 0x88ba)"   # el mismo de pipeline_hil.py
SVID = "MU01_MU01"               # svID de la MU (leído de resumen_capturas.csv). "" = el primero que llegue
FS = 4800                        # muestras/s; smpCnt va de 0 a FS-1
# seqData de 9-2LE: IA IB IC IN VA VB VC VN → se toman IA IB IC VA VB VC (igual que pipeline_hil.py)
IDX_SV = [0, 1, 2, 4, 5, 6]
ESC_SV = [0.001] * 3 + [0.01] * 3   # mA → A, 10 mV → V
BLOQUE = 48                      # muestras por bloque que entrega el receptor (10 ms)
INTERVALO_DUMPCAP_MS = 10        # --update-interval de dumpcap (cada cuánto vacía a la tubería)

# Escala de las salidas analógicas de la Typhoon respecto a la base de la MU
# (bitacora_casos.csv: escala_V / 115000 y escala_I / 512). El .npz está en estas unidades.
#   K_V: 1.0 en todos los eventos capturados (escala_V = 115000).
#   K_I: CapBank 1, LoadTransfer 1, IA 2.5, Recierre 10. Con normalización "ventana" NO
#        afecta al modelo (la corriente se divide por su propio RMS); solo cambia los
#        amperios que se ven en el registro. PENDIENTE si algún día se usa un modelo z-score.
K_V = 1.0
K_I = 1.0
# Calibración de la relación de la MU. None = usar config_sv.CAL_MU_V / CAL_MU_I (3.372 / 0.300).
CAL_MU_V = None
CAL_MU_I = None

# --------------------------------------------------------------------------
# 3. Ventana, inferencia y regla de publicación
# --------------------------------------------------------------------------
PASO_MS = 50.0            # tiempo de señal entre inferencias
RETENCION_S = 1.0         # una clase de evento (0–3) se mantiene publicada al menos este tiempo
UMBRAL_EVENTO = 0.5       # probabilidad mínima para aceptar una clase de evento
CONFIRMAR = 2             # inferencias seguidas con el mismo evento antes de publicarlo
PUBLICAR = "cambios"      # "cambios": publicar() solo cuando cambia la clase; "siempre": en cada inferencia
SV_TIMEOUT_MS = 100.0     # X: sin tramas durante este tiempo → bit1 = 0
VIGILANTE_S = 1.0         # si el lazo principal no avanza en este tiempo, un vigilante pone Estado = 0
ATRASO_MAX_BLOQUES = 10   # en tiempo real: si hay más bloques en cola, se salta la inferencia (se cuenta)

# --------------------------------------------------------------------------
# 4. Modbus (el PC es el SERVIDOR; el RTAC es el cliente)
# --------------------------------------------------------------------------
MODBUS_HOST = "0.0.0.0"
MODBUS_PUERTO = 502
MODBUS_UNIT_ID = 1
SIN_RESULTADO = -1


def argumentos(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Clasificador LSTM en vivo: SV → LSTM → Modbus TCP → RTAC",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--fuente", choices=["vivo", "pcap", "dataset"], required=True)
    p.add_argument("--modelo", type=Path, default=MODELO, help="carpeta de la corrida de clasificador_sv")
    # fuente vivo
    p.add_argument("--interfaz", default=INTERFAZ)
    p.add_argument("--svid", default=SVID, help='svID de la MU; "" = el primero que llegue')
    p.add_argument("--si", action="store_true", help="no pedir confirmación antes de capturar en vivo")
    # fuente pcap
    p.add_argument("--pcap", type=Path, nargs="+", help=".pcapng a reproducir (uno o varios, en orden)")
    # fuente dataset
    p.add_argument("--casos", nargs="*", default=None, help="casos del .npz (por defecto, uno de prueba por clase)")
    p.add_argument("--pre", type=float, default=1.0, help="s de régimen sintético antes de cada ventana")
    p.add_argument("--post", type=float, default=1.5, help="s de régimen sintético después de cada ventana")
    # ritmo de las fuentes sin red
    p.add_argument("--velocidad", type=float, default=1.0,
                   help="pcap/dataset: 1 = tiempo real, 4 = cuatro veces más rápido, 0 = lo más rápido posible")
    # escalas
    p.add_argument("--k-v", type=float, default=K_V)
    p.add_argument("--k-i", type=float, default=K_I)
    p.add_argument("--cal-v", type=float, default=CAL_MU_V)
    p.add_argument("--cal-i", type=float, default=CAL_MU_I)
    # inferencia y publicación
    p.add_argument("--paso-ms", type=float, default=PASO_MS)
    p.add_argument("--retencion", type=float, default=RETENCION_S, help="s")
    p.add_argument("--umbral", type=float, default=UMBRAL_EVENTO)
    p.add_argument("--confirmar", type=int, default=CONFIRMAR, help="inferencias seguidas para aceptar un evento")
    p.add_argument("--publicar", choices=["cambios", "siempre"], default=PUBLICAR)
    p.add_argument("--sv-timeout-ms", type=float, default=SV_TIMEOUT_MS)
    # modbus
    p.add_argument("--host", default=MODBUS_HOST)
    p.add_argument("--puerto", type=int, default=MODBUS_PUERTO)
    p.add_argument("--unit-id", type=int, default=MODBUS_UNIT_ID)
    p.add_argument("--sin-modbus", action="store_true", help="no abrir el servidor (pruebas)")
    # registro y pruebas de vigencia
    p.add_argument("--registro", type=Path, default=None, help="CSV de salida (por defecto registros/<fecha>.csv)")
    p.add_argument("--congelar-tras", type=float, default=0.0, help="PRUEBA: cuelga la inferencia tras N s")
    p.add_argument("--cortar-fuente-tras", type=float, default=0.0, help="PRUEBA: deja de entregar SV tras N s")
    return p.parse_args(argv)
