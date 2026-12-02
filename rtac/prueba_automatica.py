"""
Prueba automatica del servidor Modbus de la IA, sin RTAC.

Levanta el servidor en 127.0.0.1 (puerto libre) y comprueba con el cliente
que imita al RTAC:
  1. Lectura FC03 de 6 registros con el mapa v1.
  2. Escalas: confianza x100, clase -1 en complemento a 2.
  3. Coherencia SeqIni = SeqFin bajo publicaciones muy rapidas.
  4. Vigencia: si el latido se detiene, ResultadoValido pasa a FALSE
     aunque la conexion TCP siga activa.
  5. Bits de estado: sin SV -> no vigente.
  6. Excepciones: direccion fuera de mapa, funcion no soportada, Unit ID distinto.

Uso:  python prueba_automatica.py
"""

import threading
import time

from servidor_modbus_ia import ServidorModbusIA
from cliente_prueba_rtac import ClienteModbus, ErrorModbus, LogicaPRG_IA, T_HEARTBEAT_MAX

resultados = []


def comprobar(nombre, condicion, detalle=""):
    resultados.append((nombre, bool(condicion)))
    print("[%s] %s %s" % ("OK " if condicion else "FALLA", nombre, detalle), flush=True)


def main():
    srv = ServidorModbusIA(host="127.0.0.1", puerto=0, unit_id=1, verbose=False)
    srv.iniciar()
    puerto = srv.direccion[1]
    cli = ClienteModbus("127.0.0.1", puerto, unit_id=1)
    logica = LogicaPRG_IA()

    # --- Estado inicial: sin resultado, sin latido ---
    regs = cli.leer_holding(0, 6)
    comprobar("estado inicial", regs == [0, 0xFFFF, 0, 0, 0, 0], str(regs))
    r = logica.actualizar(regs, time.monotonic())
    comprobar("inicial no valido", not r["valido"])

    # --- Publicacion normal ---
    srv.mapa.fijar_estado(True, True)
    srv.mapa.latido()
    srv.mapa.publicar(2, 87.65)
    regs = cli.leer_holding(0, 6)
    comprobar("mapa tras publicar", regs == [1, 2, 8765, 1, 3, 1], str(regs))
    r = logica.actualizar(regs, time.monotonic())
    comprobar("resultado valido", r["valido"] and r["clase_mostrar"] == 2
              and abs(r["conf_mostrar"] - 87.65) < 1e-9, str(r))

    # --- Clase -1 (sin resultado) ---
    srv.mapa.latido()
    srv.mapa.publicar(-1, 0)
    regs = cli.leer_holding(0, 6)
    comprobar("clase -1 en complemento a 2", regs[1] == 0xFFFF, str(regs))
    r = logica.actualizar(regs, time.monotonic())
    comprobar("clase -1 no se muestra como valida", not r["valido"] and r["clase_mostrar"] == -1)

    # --- Lecturas parciales (otras direcciones) ---
    comprobar("lectura parcial 3..4", cli.leer_holding(3, 2) == regs[3:5])

    # --- Coherencia bajo publicaciones rapidas ---
    parar = threading.Event()

    def publicador():
        k = 0
        while not parar.is_set():
            srv.mapa.publicar(k % 50, (k % 100) + 0.5)
            srv.mapa.latido()
            k += 1

    h = threading.Thread(target=publicador)
    h.start()
    incoherentes = 0
    n = 2000
    for _ in range(n):
        regs = cli.leer_holding(0, 6)
        if regs[0] != regs[5]:
            incoherentes += 1
    parar.set()
    h.join()
    comprobar("coherencia SeqIni=SeqFin en %d lecturas" % n, incoherentes == 0,
              "(incoherentes=%d)" % incoherentes)

    # --- Vigencia: latido detenido con TCP activo ---
    srv.mapa.fijar_estado(True, True)
    srv.mapa.latido()
    srv.mapa.publicar(1, 95.0)
    t = time.monotonic()
    r = logica.actualizar(cli.leer_holding(0, 6), t)
    comprobar("vigente con latido", r["valido"])
    time.sleep(T_HEARTBEAT_MAX + 0.5)  # nadie llama a latido()
    r = logica.actualizar(cli.leer_holding(0, 6), time.monotonic())
    comprobar("NO vigente tras %.1f s sin latido (TCP sigue conectado)" % T_HEARTBEAT_MAX,
              not r["hb_vivo"] and not r["valido"], str(r))
    srv.mapa.latido()
    r = logica.actualizar(cli.leer_holding(0, 6), time.monotonic())
    comprobar("se recupera al volver el latido", r["valido"])

    # --- Bits de estado ---
    srv.mapa.fijar_estado(True, False)
    srv.mapa.latido()
    r = logica.actualizar(cli.leer_holding(0, 6), time.monotonic())
    comprobar("sin SV -> no vigente", not r["vigente"] and not r["valido"])
    srv.mapa.fijar_estado(True, True)

    # --- Excepciones Modbus ---
    def espera_excepcion(fn, codigo):
        try:
            fn()
        except ErrorModbus as e:
            return ("0x%02X" % codigo) in str(e)
        return False

    comprobar("direccion fuera de mapa -> excepcion 02",
              espera_excepcion(lambda: cli.leer_holding(4, 3), 0x02))
    comprobar("funcion 04 no soportada -> excepcion 01",
              espera_excepcion(lambda: cli.peticion(bytes([0x04, 0, 0, 0, 6])), 0x01))
    comprobar("Unit ID 255 distinto -> excepcion 0B",
              espera_excepcion(lambda: cli.leer_holding(0, 6, unit=255), 0x0B))
    comprobar("la conexion sigue util tras excepciones", len(cli.leer_holding(0, 6)) == 6)

    cli.cerrar()
    srv.detener()

    fallas = [n for n, ok in resultados if not ok]
    print("\nResumen: %d pruebas, %d fallas" % (len(resultados), len(fallas)))
    if fallas:
        print("Fallaron:", ", ".join(fallas))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
