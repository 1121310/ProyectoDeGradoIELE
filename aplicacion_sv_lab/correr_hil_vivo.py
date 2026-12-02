"""Corre UN caso en la Typhoon HIL en bucle para verlo en vivo en SV Lab (no graba nada).

Usa las mismas llamadas que pipeline_hil.py (etapa hil): load_model -> set_analog_output -> start_simulation.
La escala de cada salida se toma de bitacora_casos.csv (la misma con que se grabó el caso).
Uso:  correr_hil_vivo.bat [caso] [segundos]      p. ej.  correr_hil_vivo.bat CapBank_ang000 120
"""
import csv, os, sys, time
SIMU = r"C:\Users\jaime\Desktop\Universidad\ProyectosDeGrado\SimuPRYG_IELE"
MODELOS = os.path.join(SIMU, "Modelos_Typhoon")
BITACORA = os.path.join(SIMU, "Capturas_SV", "bitacora_casos.csv")
SENALES = ["Va", "Vb", "Vc", "Ia", "Ib", "Ic"]

caso = sys.argv[1] if len(sys.argv) > 1 else "CapBank_ang000"
seg = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
cpd = os.path.join(MODELOS, f"{caso} Target files", f"{caso}.cpd")
if not os.path.exists(cpd):
    sys.exit(f"No existe el modelo compilado: {cpd}")
esc = None
with open(BITACORA, encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        if r["caso"] == caso and r["estado"] == "OK":
            esc = float(r["escala_V"]), float(r["escala_I"])
if esc is None:
    sys.exit(f"{caso} no tiene escala en la bitacora; no se arranca para no arriesgar el CMS.")
ev, ei = esc
print(f"Caso {caso}\nEscalas AO: V {ev:g} V/V  I {ei:g} A/V  ->  en SV Lab usa K_V={ev/115000:g}  K_I={ei/512:g}")

from typhoon.api import hil
print("Cargando modelo en la HIL...", flush=True)
if not hil.load_model(file=cpd, offlineMode=False, vhil_device=False):
    sys.exit("No se pudo cargar el modelo (HIL conectada? HIL SCADA cerrado?)")
for ch, s in enumerate(SENALES + ["Va", "Ia"], 1):
    hil.set_analog_output(ch, s, scaling=ev if s[0] == "V" else ei, offset=0.0)
try:
    hil.start_simulation()
    t_ini = time.time()
    print(f"SIMULACION CORRIENDO {seg:.0f} s  (Ctrl+C para detener antes)", flush=True)
    t0 = time.time()
    while time.time() - t0 < seg:
        time.sleep(5)
        print(f"  {time.time() - t0:5.0f} s", flush=True)
except KeyboardInterrupt:
    print("Detenido por el usuario.")
finally:
    try: hil.stop_simulation()
    except Exception: pass
    try:
        reg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "registros", "tiempos_hil.csv")
        nuevo = not os.path.exists(reg)
        with open(reg, "a", encoding="utf-8") as fh:
            if nuevo: fh.write("caso,epoch_inicio,epoch_fin\n")
            fh.write(f"{caso},{t_ini:.3f},{time.time():.3f}\n")
    except Exception as e:
        print("No se pudo escribir tiempos_hil.csv:", e)
    print("Simulacion detenida.")
