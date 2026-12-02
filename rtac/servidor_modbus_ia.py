"""
Servidor Modbus TCP para publicar los resultados de la LSTM hacia el RTAC.

Arquitectura: PC (este programa = SERVIDOR)  <--- Modbus TCP ---  RTAC (CLIENTE)

No necesita librerias externas: solo Python 3.8+ estandar.
Implementa unicamente la funcion 03 (Read Holding Registers), que es la que
usa el poll configurado en el RTAC. Cualquier otra funcion responde con
excepcion 01 (funcion ilegal).

MAPA DE REGISTROS v1  (holding registers, 16 bits cada uno)
-----------------------------------------------------------------
Offset RTAC  Ref. 4xxxx  Campo          Tipo / escala
   0         40001       SeqIni         uint16, +1 por cada resultado nuevo
   1         40002       Clase          int16 en complemento a 2; -1 = sin resultado
   2         40003       ConfX100       uint16, confianza % x 100 (0..10000)
   3         40004       Heartbeat      uint16, lo incrementa el lazo de inferencia
   4         40005       Estado         bit0 = modelo cargado, bit1 = SV recibiendose
   5         40006       SeqFin         copia de SeqIni (detecta lecturas mezcladas)
El RTAC usa direccion 0-based: 40001 en documentacion = direccion 0 en el RTAC.
Todos los campos son de 1 registro, por lo que no hay orden de palabras.

Uso en modo prueba (valores ficticios, sin LSTM):
    python servidor_modbus_ia.py --modo prueba
    python servidor_modbus_ia.py --modo prueba --puerto 5020 --congelar-tras 20

Uso desde el programa de la LSTM (mas adelante):
    from servidor_modbus_ia import ServidorModbusIA
    srv = ServidorModbusIA(host="0.0.0.0", puerto=502, unit_id=1)
    srv.iniciar()
    srv.mapa.fijar_estado(modelo_cargado=True, sv_recibiendo=True)
    # dentro del lazo de inferencia, en cada iteracion:
    srv.mapa.latido()
    # cuando haya una clasificacion nueva:
    srv.mapa.publicar(clase, confianza_porcentaje)
"""

import argparse
import itertools
import socket
import socketserver
import struct
import threading
import time

N_REGISTROS = 6
OFF_SEQ_INI, OFF_CLASE, OFF_CONF, OFF_HB, OFF_ESTADO, OFF_SEQ_FIN = range(N_REGISTROS)

BIT_MODELO_CARGADO = 0x0001
BIT_SV_RECIBIENDO = 0x0002


class MapaIA:
    """Bloque de 6 registros protegido por un lock.

    Toda escritura y toda lectura se hace bajo el mismo lock, asi una
    respuesta Modbus nunca mezcla campos de dos resultados distintos.
    SeqIni/SeqFin permiten al RTAC comprobarlo de todos modos.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._regs = [0] * N_REGISTROS
        self._regs[OFF_CLASE] = 0xFFFF  # -1: todavia no hay resultado

    def publicar(self, clase, confianza):
        """Publica una clasificacion nueva. confianza en % (0..100)."""
        clase = int(clase)
        if not -1 <= clase <= 32767:
            raise ValueError("clase fuera de rango int16 permitido: %r" % clase)
        conf = int(round(float(confianza) * 100.0))
        conf = max(0, min(10000, conf))
        with self._lock:
            seq = (self._regs[OFF_SEQ_INI] + 1) & 0xFFFF
            self._regs[OFF_SEQ_INI] = seq
            self._regs[OFF_CLASE] = clase & 0xFFFF
            self._regs[OFF_CONF] = conf
            self._regs[OFF_SEQ_FIN] = seq

    def latido(self):
        """Llamar en CADA iteracion del lazo de inferencia (no desde un hilo aparte)."""
        with self._lock:
            self._regs[OFF_HB] = (self._regs[OFF_HB] + 1) & 0xFFFF

    def fijar_estado(self, modelo_cargado, sv_recibiendo):
        estado = (BIT_MODELO_CARGADO if modelo_cargado else 0) | (
            BIT_SV_RECIBIENDO if sv_recibiendo else 0
        )
        with self._lock:
            self._regs[OFF_ESTADO] = estado

    def leer(self, inicio, cantidad):
        with self._lock:
            return list(self._regs[inicio:inicio + cantidad])


class _Manejador(socketserver.BaseRequestHandler):
    """Atiende una conexion Modbus TCP (el RTAC mantiene la conexion abierta)."""

    def _recibir(self, n):
        datos = b""
        while len(datos) < n:
            trozo = self.request.recv(n - len(datos))
            if not trozo:
                raise ConnectionError("conexion cerrada")
            datos += trozo
        return datos

    def _responder(self, tid, unit, pdu):
        cabecera = struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit)
        self.request.sendall(cabecera + pdu)

    def handle(self):
        srv = self.server
        srv.log("Cliente conectado: %s:%d" % self.client_address)
        try:
            while True:
                tid, proto, longitud, unit = struct.unpack(">HHHB", self._recibir(7))
                if longitud < 2 or longitud > 254:
                    raise ConnectionError("longitud MBAP invalida: %d" % longitud)
                pdu = self._recibir(longitud - 1)
                if proto != 0:
                    continue  # no es Modbus; se ignora la trama
                funcion = pdu[0]
                srv.contador_peticiones += 1

                if unit != srv.unit_id:
                    # Unit ID distinto al configurado: excepcion 0x0B
                    self._responder(tid, unit, bytes([funcion | 0x80, 0x0B]))
                    continue

                if funcion != 0x03:
                    self._responder(tid, unit, bytes([funcion | 0x80, 0x01]))
                    continue

                if len(pdu) != 5:
                    self._responder(tid, unit, bytes([0x83, 0x03]))
                    continue

                inicio, cantidad = struct.unpack(">HH", pdu[1:5])
                if not 1 <= cantidad <= 125:
                    self._responder(tid, unit, bytes([0x83, 0x03]))
                    continue
                if inicio + cantidad > N_REGISTROS:
                    self._responder(tid, unit, bytes([0x83, 0x02]))
                    continue

                valores = srv.mapa.leer(inicio, cantidad)
                cuerpo = struct.pack(">%dH" % cantidad, *valores)
                self._responder(tid, unit, bytes([0x03, len(cuerpo)]) + cuerpo)
        except (ConnectionError, OSError):
            pass
        finally:
            srv.log("Cliente desconectado: %s:%d" % self.client_address)


class _ServidorTCP(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class ServidorModbusIA:
    def __init__(self, host="0.0.0.0", puerto=502, unit_id=1, verbose=True):
        self.mapa = MapaIA()
        self._tcp = _ServidorTCP((host, puerto), _Manejador)
        self._tcp.mapa = self.mapa
        self._tcp.unit_id = unit_id
        self._tcp.contador_peticiones = 0
        self._tcp.log = self._log
        self._verbose = verbose
        self._hilo = None

    def _log(self, texto):
        if self._verbose:
            print(time.strftime("%H:%M:%S"), texto, flush=True)

    @property
    def direccion(self):
        return self._tcp.server_address

    @property
    def peticiones_atendidas(self):
        return self._tcp.contador_peticiones

    def iniciar(self):
        self._hilo = threading.Thread(target=self._tcp.serve_forever, daemon=True)
        self._hilo.start()
        self._log("Servidor Modbus TCP escuchando en %s:%d (Unit ID %d)"
                  % (self.direccion[0], self.direccion[1], self._tcp.unit_id))

    def detener(self):
        self._tcp.shutdown()
        self._tcp.server_close()


def _modo_prueba(args):
    """Simula la LSTM: latido cada periodo y una clasificacion ficticia cada N latidos."""
    srv = ServidorModbusIA(args.host, args.puerto, args.unit_id)
    srv.iniciar()
    srv.mapa.fijar_estado(modelo_cargado=True, sv_recibiendo=not args.sin_sv)

    # Clases y confianzas FICTICIAS solo para probar la comunicacion.
    clases_prueba = itertools.cycle([(0, 97.5), (1, 88.25), (2, 76.0), (3, 91.4), (-1, 0.0)])
    t0 = time.monotonic()
    n = 0
    print("Modo prueba: Ctrl+C para salir.", flush=True)
    try:
        while True:
            transcurrido = time.monotonic() - t0
            congelado = args.congelar_tras > 0 and transcurrido >= args.congelar_tras
            if not congelado:
                srv.mapa.latido()
                if n % args.latidos_por_resultado == 0:
                    clase, conf = next(clases_prueba)
                    srv.mapa.publicar(clase, conf)
                    r = srv.mapa.leer(0, N_REGISTROS)
                    print("Publicado seq=%d clase=%d conf=%.2f%% | regs=%s"
                          % (r[0], clase, conf, r), flush=True)
            elif n % 5 == 0:
                print("Inferencia CONGELADA (heartbeat detenido, TCP sigue activo)", flush=True)
            n += 1
            time.sleep(args.periodo)
    except KeyboardInterrupt:
        pass
    finally:
        srv.detener()


def main():
    p = argparse.ArgumentParser(description="Servidor Modbus TCP de resultados LSTM -> RTAC")
    p.add_argument("--modo", choices=["prueba"], default="prueba",
                   help="por ahora solo 'prueba' (valores ficticios)")
    p.add_argument("--host", default="0.0.0.0", help="IP local donde escuchar (0.0.0.0 = todas)")
    p.add_argument("--puerto", type=int, default=502)
    p.add_argument("--unit-id", type=int, default=1, help="debe coincidir con Server MODBUS Address del RTAC")
    p.add_argument("--periodo", type=float, default=0.5, help="segundos entre latidos")
    p.add_argument("--latidos-por-resultado", type=int, default=6)
    p.add_argument("--sin-sv", action="store_true", help="simula que no llegan SV (bit1 = 0)")
    p.add_argument("--congelar-tras", type=float, default=0.0,
                   help="segundos tras los cuales se detiene el latido (prueba de vigencia)")
    args = p.parse_args()
    _modo_prueba(args)


if __name__ == "__main__":
    main()
