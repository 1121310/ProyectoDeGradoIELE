"""Diagnostico: arranca dumpcap igual que SV Lab y cuenta lo que llega por la tuberia."""
import os, subprocess, sys, time
_vivo = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "clasificador_vivo")
sys.path.insert(0, os.environ.get("VIVO_DIR", _vivo if os.path.isdir(_vivo) else r"C:\Users\jaime\Desktop\TESIS_IELE\code_vivo"))
import config_vivo as V
import receptor_sv as R

log = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "diag_dumpcap.txt"), "w", encoding="utf-8")
def p(*a):
    print(*a); print(*a, file=log); log.flush()

idx = R.indice_interfaz(V.INTERFAZ)
p("indice", V.INTERFAZ, "=", idx)
for nombre, extra in [("con --update-interval", ["--update-interval", "10"]), ("sin --update-interval", [])]:
    orden = [str(V.DUMPCAP), "-i", idx, "-f", V.FILTRO_BPF, "-q", *extra, "-w", "-"]
    p("\n==", nombre, orden)
    pr = subprocess.Popen(orden, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    t0, total = time.time(), 0
    os.set_blocking(pr.stdout.fileno(), True)
    import threading
    def lee():
        global total
        while True:
            b = pr.stdout.read1(65536)
            if not b: break
            total += len(b)
    th = threading.Thread(target=lee, daemon=True); th.start()
    for s in range(5):
        time.sleep(1); p(f"  {s+1}s bytes={total} vivo={pr.poll() is None}")
    pr.terminate()
    try:
        err = pr.stderr.read().decode("utf-8", "replace")
    except Exception as e:
        err = repr(e)
    p("  stderr:", err[-600:])

# Prueba con el receptor real
p("\n== FuenteVivo de receptor_sv")
f = R.FuenteVivo(interfaz=V.INTERFAZ, svid=V.SVID)
try:
    f.iniciar()
except AttributeError:
    threading.Thread(target=f._producir, daemon=True).start()
time.sleep(5)
try:
    p("  resumen:", f.resumen())
except Exception as e:
    p("  resumen error", repr(e))
f.detener()
p("FIN")
log.close()
