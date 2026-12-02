"""
Cliente Modbus TCP que imita al RTAC para probar el servidor en el mismo PC.

Hace lo mismo que el poll del RTAC (FC03, direccion 0, cantidad 6, Unit ID 1)
y aplica la misma logica que PRG_IA: coherencia SeqIni = SeqFin, heartbeat
con tiempo maximo, bits de estado y validacion de clase/confianza.

IMPORTANTE: esto prueba el servidor Python. NO demuestra que el RTAC fisico
lea correctamente; eso solo se comprueba con el equipo.

Uso:
    python cliente_prueba_rtac.py                      (127.0.0.1:502)
    python cliente_prueba_rtac.py --host 192.168.0.4 --puerto 502
"""

import argparse
import socket
import struct
import time

T_HEARTBEAT_MAX = 3.0   # igual que T_HEARTBEAT_MAX en PRG_IA
CLASE_MAX = 99          # PROVISIONAL, igual que en PRG_IA


def a_int16(v):
    """El RTAC esta configurado con variacion '16 bit signed MSB'."""
    return v - 65536 if v > 32767 else v


class ErrorModbus(Exception):
    pass


class ClienteModbus:
    def __init__(self, host, puerto, unit_id=1, timeout=2.0):
        self.unit_id = unit_id
        self._tid = 0
        self._s = socket.create_connection((host, puerto), timeout=timeout)

    def _recibir(self, n):
        datos = b""
        while len(datos) < n:
            trozo = self._s.recv(n - len(datos))
            if not trozo:
                raise ConnectionError("el servidor cerro la conexion")
            datos += trozo
        return datos

    def peticion(self, pdu, unit=None):
        self._tid = (self._tid + 1) & 0xFFFF
        unit = self.unit_id if unit is None else unit
        self._s.sendall(struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, unit) + pdu)
        tid, proto, longitud, _ = struct.unpack(">HHHB", self._recibir(7))
        resp = self._recibir(longitud - 1)
        if tid != self._tid:
            raise ErrorModbus("transaction id distinto")
        if resp[0] & 0x80:
            raise ErrorModbus("excepcion Modbus 0x%02X" % resp[1])
        return resp

    def leer_holding(self, inicio, cantidad, unit=None):
        resp = self.peticion(struct.pack(">BHH", 0x03, inicio, cantidad), unit)
        n = resp[1] // 2
        return list(struct.unpack(">%dH" % n, resp[2:2 + 2 * n]))

    def cerrar(self):
        self._s.close()


class LogicaPRG_IA:
    """Traduccion directa a Python de la logica de PRG_IA."""

    def __init__(self):
        self.hb_anterior = None
        self.t_ultimo_cambio_hb = None
        self.seq_anterior = None
        self.ult = {"clase": -1, "conf_x100": 0, "estado": 0}
        self.contador_resultados = 0
        self.lecturas_incoherentes = 0

    def actualizar(self, regs, ahora):
        seq_ini, clase, conf, hb, estado, seq_fin = [a_int16(v) for v in regs]
        coherente = seq_ini == seq_fin
        nuevo = False
        if coherente:
            self.ult = {"clase": clase, "conf_x100": conf, "estado": estado}
            if seq_ini != self.seq_anterior:
                if self.seq_anterior is not None:
                    nuevo = True
                    self.contador_resultados += 1
                self.seq_anterior = seq_ini
            if hb != self.hb_anterior:
                self.hb_anterior = hb
                self.t_ultimo_cambio_hb = ahora
        else:
            self.lecturas_incoherentes += 1

        hb_vivo = (self.t_ultimo_cambio_hb is not None
                   and ahora - self.t_ultimo_cambio_hb < T_HEARTBEAT_MAX)
        modelo = bool(self.ult["estado"] & 0x1)
        sv = bool(self.ult["estado"] & 0x2)
        rx_clase = self.ult["clase"]
        rx_conf = self.ult["conf_x100"] / 100.0
        vigente = hb_vivo and modelo and sv
        valido = vigente and 0 <= rx_clase <= CLASE_MAX and 0.0 <= rx_conf <= 100.0
        return {
            "coherente": coherente, "nuevo": nuevo, "hb_vivo": hb_vivo,
            "modelo": modelo, "sv": sv, "vigente": vigente, "valido": valido,
            "clase_mostrar": rx_clase if valido else -1,
            "conf_mostrar": rx_conf if valido else 0.0,
        }

    def sin_lectura(self, ahora):
        """Llamar cuando un poll falla: los registros quedan con el ultimo valor."""
        hb_vivo = (self.t_ultimo_cambio_hb is not None
                   and ahora - self.t_ultimo_cambio_hb < T_HEARTBEAT_MAX)
        return {"hb_vivo": hb_vivo, "valido": False if not hb_vivo else None}


def main():
    p = argparse.ArgumentParser(description="Cliente que imita al RTAC (FC03 0..5)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--puerto", type=int, default=502)
    p.add_argument("--unit-id", type=int, default=1)
    p.add_argument("--periodo", type=float, default=0.5, help="igual al Poll Period del RTAC (500 ms)")
    args = p.parse_args()

    cli = ClienteModbus(args.host, args.puerto, args.unit_id)
    logica = LogicaPRG_IA()
    print("Leyendo %s:%d cada %.1f s. Ctrl+C para salir." % (args.host, args.puerto, args.periodo))
    try:
        while True:
            ahora = time.monotonic()
            regs = cli.leer_holding(0, 6)
            r = logica.actualizar(regs, ahora)
            print("regs=%s | coherente=%s hb_vivo=%s estado(modelo=%s,sv=%s) "
                  "-> ResultadoValido=%s Clase=%d Conf=%.2f%%%s"
                  % (regs, r["coherente"], r["hb_vivo"], r["modelo"], r["sv"],
                     r["valido"], r["clase_mostrar"], r["conf_mostrar"],
                     "  [NUEVO]" if r["nuevo"] else ""), flush=True)
            time.sleep(args.periodo)
    except KeyboardInterrupt:
        pass
    finally:
        cli.cerrar()


if __name__ == "__main__":
    main()
