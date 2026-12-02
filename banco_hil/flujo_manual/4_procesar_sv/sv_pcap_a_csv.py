"""
sv_pcap_a_csv.py - Extrae Sampled Values IEC 61850-9-2LE de una captura de Wireshark
(.pcap o .pcapng) y los guarda en CSV listo para analisis / LSTM.

Uso:
    pip install scapy numpy
    python sv_pcap_a_csv.py captura.pcapng                 # todos los svID
    python sv_pcap_a_csv.py captura.pcapng --svid HIL_LOC  # solo un stream
    python sv_pcap_a_csv.py captura.pcapng --raw           # sin escalar (enteros)

Dataset 9-2LE (8 canales, cada uno = valor INT32 + calidad 32 bits):
    IA, IB, IC, IN  -> 1 LSB = 1 mA   (escala 0.001)
    VA, VB, VC, VN  -> 1 LSB = 10 mV  (escala 0.01)
Si tu publicador usa otro dataset, ajusta CANALES y ESCALAS.
"""
import argparse
import csv
import struct
import sys

from scapy.all import PcapReader, Ether, Dot1Q

ETHERTYPE_SV = 0x88BA
CANALES = ["IA", "IB", "IC", "IN", "VA", "VB", "VC", "VN"]
ESCALAS = [0.001] * 4 + [0.01] * 4


def leer_tlv(buf, i):
    """Lee un TLV BER: devuelve (tag, valor, siguiente_indice)."""
    tag = buf[i]
    i += 1
    largo = buf[i]
    i += 1
    if largo & 0x80:
        n = largo & 0x7F
        largo = int.from_bytes(buf[i:i + n], "big")
        i += n
    return tag, buf[i:i + largo], i + largo


def decodificar_sv(payload):
    """payload = bytes despues del Ethertype 0x88BA. Devuelve lista de ASDU (dict)."""
    appid = struct.unpack(">H", payload[0:2])[0]
    apdu = payload[8:]                       # APPID(2) Length(2) Res1(2) Res2(2)
    tag, savpdu, _ = leer_tlv(apdu, 0)       # 0x60 savPdu
    if tag != 0x60:
        return []
    asdus = []
    i = 0
    while i < len(savpdu):
        tag, val, i = leer_tlv(savpdu, i)
        if tag != 0xA2:                      # seqASDU (0x80 = noASDU)
            continue
        j = 0
        while j < len(val):
            t_asdu, asdu, j = leer_tlv(val, j)    # 0x30 ASDU
            if t_asdu != 0x30:
                continue
            d = {"appid": appid}
            k = 0
            while k < len(asdu):
                t, v, k = leer_tlv(asdu, k)
                if t == 0x80:
                    d["svID"] = v.decode(errors="replace")
                elif t == 0x82:
                    d["smpCnt"] = int.from_bytes(v, "big")
                elif t == 0x83:
                    d["confRev"] = int.from_bytes(v, "big")
                elif t == 0x84:              # refrTm (opcional)
                    seg = int.from_bytes(v[0:4], "big")
                    frac = int.from_bytes(v[4:7], "big") / 2**24
                    d["refrTm"] = seg + frac
                elif t == 0x85:
                    d["smpSynch"] = int.from_bytes(v, "big")
                elif t == 0x87:              # seqData: pares (valor, calidad)
                    n = len(v) // 8
                    d["valores"] = [struct.unpack(">i", v[8*c:8*c+4])[0] for c in range(n)]
                    d["calidad"] = [struct.unpack(">I", v[8*c+4:8*c+8])[0] for c in range(n)]
            asdus.append(d)
    return asdus


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("captura")
    ap.add_argument("--svid", default=None, help="filtrar por svID")
    ap.add_argument("--raw", action="store_true", help="no escalar a A / V")
    ap.add_argument("-o", "--salida", default=None)
    a = ap.parse_args()

    salida = a.salida or a.captura.rsplit(".", 1)[0] + "_SV.csv"
    n_tramas = n_asdu = 0
    calidad_mala = 0
    with PcapReader(a.captura) as pcap, open(salida, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_captura", "svID", "appid", "smpCnt", "smpSynch"] + CANALES + ["q_max"])
        for pkt in pcap:
            if Ether not in pkt:
                continue
            eth = pkt[Ether]
            capa = eth[Dot1Q] if Dot1Q in eth else eth
            if capa.type != ETHERTYPE_SV:
                continue
            n_tramas += 1
            for d in decodificar_sv(bytes(capa.payload)):
                if a.svid and d.get("svID") != a.svid:
                    continue
                vals = d.get("valores", [])[:len(CANALES)]
                if not a.raw:
                    vals = [v * e for v, e in zip(vals, ESCALAS)]
                q = max(d.get("calidad", [0]) or [0])
                calidad_mala += q != 0
                w.writerow([f"{float(pkt.time):.6f}", d.get("svID"), hex(d["appid"]),
                            d.get("smpCnt"), d.get("smpSynch")] + vals + [q])
                n_asdu += 1

    print(f"Tramas SV: {n_tramas} | ASDU escritos: {n_asdu} | con calidad != 0: {calidad_mala}")
    print(f"CSV: {salida}")
    if n_tramas == 0:
        print("No hubo tramas 0x88BA: revisa cable, port mirroring del switch o filtro de captura.")
        sys.exit(1)


if __name__ == "__main__":
    main()
