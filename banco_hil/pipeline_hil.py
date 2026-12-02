# -*- coding: utf-8 -*-
"""
pipeline_hil.py - TODO el flujo en un solo archivo: ATP -> barrido -> CSV -> Typhoon HIL -> SV -> dataset.

Etapas (se ejecutan en este orden; cada una salta lo que ya esta hecho):
  atp       Para cada evento de ATP: toma el .atp que ATPDraw genero (F2), detecta solo los
            interruptores que operan, hace el barrido de angulo con tpbig y guarda los CSV.
  ia        Evento "entrenamiento de IA": genera (o lee) los 432 casos y los deja en el mismo formato.
  modelos   Crea y compila un modelo de Typhoon (6 Dynamic Table) por caso.
  hil       Reproduce todos los casos en la HIL402 y graba los Sampled Values con dumpcap.
  procesar  Corta las capturas en ventanas de 0,4 s y arma el dataset para la LSTM.

Uso (o simplemente "Run" en VS Code, que corre ETAPAS completo):
  python pipeline_hil.py                       todo
  python pipeline_hil.py atp ia                solo esas etapas
  python pipeline_hil.py --eventos Recierre    solo ese evento
  python pipeline_hil.py --prueba              3 casos por evento (probar la cadena)
  python pipeline_hil.py --inspeccionar        solo corre el caso base de cada .atp y muestra
                                               interruptores y senales disponibles (HACERLO PRIMERO)
  --rehacer  repite aunque exista     --si  no pide Enter antes de la HIL

Requiere numpy. La etapa ia necesita ademas scipy y pandas si hay que generar los casos.
"""
import argparse, csv, json, math, os, shutil, struct, subprocess, sys, time
import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))

# =============================== CONFIGURACION ===============================
ETAPAS     = ["atp", "ia", "regimen", "modelos", "hil", "procesar"]
ATP_WORK   = r"C:\ATP\work"                      # donde ATPDraw deja los .atp
TPBIG      = r"C:\ATP\atpmingw\tpbig.exe"
RUN_ATP    = r"C:\ATP\tools\runATP.exe"          # respaldo
TYPHOON_PY = r"C:\Program Files\Typhoon HIL Control Center 2026.3\python3_portable\python.exe"
DUMPCAP    = r"C:\Program Files\Wireshark\dumpcap.exe"
INTERFAZ   = "Ethernet 4"                        # adaptador conectado al switch de proceso

F_SISTEMA  = 60.0
ANGULOS    = list(range(0, 360, 5))              # barrido de los eventos de ATP
DT_CSV     = 10e-6                               # CSV intermedio
DT_TYPHOON = 100e-6                              # paso de las tablas en la Typhoon
DURACION_S = 2.2                                 # play por caso (el registro se repite ~5 veces)
ESCALA_V_MU = 115000.0   # V primarios por voltio de AO para los que esta configurada la MU (TP x CMS)
ESCALA_I_MU = 512.0      # A primarios por voltio de AO (TC 400/5 x 6,4 A/V)
# Correccion de la relacion configurada en la MU (medido/esperado). 1.0 = la MU ya entrega primarios
# correctos. Se lee en resumen_capturas.csv: CAL_MU_V = 1/relacion_V, CAL_MU_I = 1/relacion_I.
CAL_MU_V, CAL_MU_I = 1.0, 1.0
I_MAX_CMS_PICO = 10.0   # A pico maximos hacia la MU. Con 35,7 A pico el CMS 356 se saturo (recorto en ~15 A)
LIMITE_AO_V = 7.0        # pico maximo permitido en la AO (entrada del CMS: 5 V rms)
GAN_CMS_V, GAN_CMS_I = 60.0, 6.4   # ganancia del CMS: V y A de salida por voltio de entrada (solo para informar)
# Si un evento supera el limite con la escala de la MU, se le sube la escala SOLO a ese evento
# y la etapa "procesar" devuelve los SV a valores primarios multiplicando por el mismo factor.

# Eventos. "V" = nodo trifasico de la tension de la MU (sin la letra de fase).
# "I" = (desde, hacia) de la rama/interruptor con salida de corriente. None = elegir automaticamente.
# "interruptores": None = automatico (todo interruptor con un tiempo entre 0 y Tmax se desplaza
# completo, asi se conserva la secuencia falla -> disparo -> recierre). Para fijarlo a mano:
#   {("BUSA", "CAPA"): ["Tclose"], ...}   campos posibles: "Tclose", "Top"
EVENTOS = {
    "CapBank":      dict(tipo="atp", atp="CapacitorBankConnectionEvent.atp",
                         # MU en la bahia del banco: tension de la barra donde llega la linea (nodo CAP;
                         # requiere una sonda de tension trifasica en ese nodo) y corriente ENTRANDO al
                         # banco. En el .acp el banco cuelga del nodo BUS y el interruptor va BUS -> CAP,
                         # por eso la corriente se toma de CAP hacia BUS.
                         V="CAP", I=("CAP", "BUS"), signo_I=1, interruptores=None),
    "LoadTransfer": dict(tipo="atp", atp="LoadTransferEvent.atp",
                         V="X0001", I=("X0005", "X0001"), signo_I=1, interruptores=None),
    "Recierre":     dict(tipo="atp", atp="PostFaultTransmissionLineReclosing.atp",
                         V="X0001", I=("X0008", "X0001"), signo_I=1, interruptores=None,
                         # 1280 A/V (35,7 A pico al CMS) saturo el CMS 356. Con 5120 A/V la falla de
                         # 7,1 kA llega como 8,9 A pico, del orden de los otros eventos (~7 A pico).
                         escala_I=5120.0),
    # escala_I = 1280 A/V equivale a un TC 1000/5: la corriente maxima del dataset (1406 A pico)
    # queda en 5 A rms en la entrada de la MU. Con 512 (TC 400/5) serian 12,4 A rms sostenidos.
    "IA":           dict(tipo="ia", angulos=[0, 90, 180, 270], escala_I=1280.0),
    # Regimen permanente SIN evento, con los puntos de operacion de los otros eventos (antes y
    # despues de cada uno). Se genera en Python a partir de sus registros (etapa "regimen").
    "Regimen":      dict(tipo="regimen", escala_I=1280.0, variaciones=8),   # 18 perfiles x 4 angulos = 72 casos (None = los 432)
}
# ==============================================================================

DATASET  = os.path.join(AQUI, "Dataset_ATP")
MODELOS  = os.path.join(AQUI, "Modelos_Typhoon")
CAPTURAS = os.path.join(AQUI, "Capturas_SV")
BITACORA = os.path.join(CAPTURAS, "bitacora_casos.csv")
SENALES  = ["Va", "Vb", "Vc", "Ia", "Ib", "Ic"]
CAMPOS_RES = ["caso", "angulo_deg", "t_evento_s", "V_pico_prim_V", "I_pico_prim_A"]


# ------------------------------- utilidades -------------------------------
def carpeta_ev(ev):   return os.path.join(DATASET, ev)
def csv_typhoon(ev, caso): return os.path.join(carpeta_ev(ev), "typhoon", f"{caso}_typhoon.csv")
def cpd_de(caso):     return os.path.join(MODELOS, f"{caso} Target files", f"{caso}.cpd")


def leer_resumen(ev):
    """{caso: fila} de Dataset_ATP/<ev>/resumen.csv (acepta el formato viejo, sin columna caso)."""
    ruta, r = os.path.join(carpeta_ev(ev), "resumen.csv"), {}
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            for fila in csv.DictReader(f):
                caso = fila.get("caso") or f"{ev}_ang{int(float(fila['angulo_deg'])):03d}"
                r[caso] = {c: (caso if c == "caso" else float(fila[c])) for c in CAMPOS_RES}
    return r


def guardar_resumen(ev, r):
    with open(os.path.join(carpeta_ev(ev), "resumen.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_RES); w.writeheader()
        w.writerows(r[c] for c in sorted(r))


def diezmar(m, q):
    """Filtro antialiasing + diezmado por q de las columnas de m."""
    if q <= 1:
        return m
    try:
        from scipy.signal import decimate
        return decimate(m, q, ftype="fir", axis=0, zero_phase=True)
    except ImportError:
        k = np.ones(q) / q
        return np.column_stack([np.convolve(m[:, j], k, mode="same") for j in range(m.shape[1])])[::q]


def guardar_typhoon(ruta, y):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    t = np.arange(len(y)) * DT_TYPHOON
    np.savetxt(ruta, np.column_stack([t, y]), delimiter=",", fmt=["%.5f"] + ["%.6g"] * 6,
               header="Time," + ",".join(SENALES), comments="")


# ------------------------------- etapa ATP -------------------------------
def leer_pl4(ruta):
    b = open(ruta, "rb").read()
    h = [struct.unpack("<i", b[o:o + 4])[0] for o in range(0x13, 0x2F, 4)]
    n_nombres, nvar, off = h[0] + 5, h[2] // 2, h[5] - 1
    nombres = [b[0x2F + 6 * k:0x2F + 6 * k + 6].decode("latin1").strip() for k in range(n_nombres)]
    o = 0x2F + 6 * n_nombres
    pares = [struct.unpack("<ii", b[o + 8 * k:o + 8 * k + 8]) for k in range(nvar)]
    pasos = (len(b) - off) // ((nvar + 1) * 4)
    d = np.frombuffer(b, "<f4", count=pasos * (nvar + 1), offset=off).reshape(pasos, nvar + 1)
    s = {}
    for k, (a, c) in enumerate(pares):
        clave = ("V", nombres[a + 4]) if c == 0 else ("I", nombres[a + 4], nombres[c + 4] or "TIERRA")
        if clave in s:
            clave = clave + (k,)
        s[clave] = d[:, k + 1].astype(np.float64)
    return d[:, 0].astype(np.float64), s


def tmax_del_atp(texto):
    lineas = texto.splitlines()
    for ln in lineas[1:]:
        if ln.strip() and not ln.upper().startswith(("C", "BEGIN")) and not ln.startswith("$"):
            return float(ln[8:16])
    raise RuntimeError("No pude leer Tmax del .atp")


def leer_switches(texto):
    """Lista de (n1, n2, k, Tclose, Top) de las tarjetas /SWITCH con tiempos numericos.
    k = numero de aparicion del par (n1, n2): el recierre tiene dos tarjetas entre los mismos nodos."""
    sw, en, vistos = [], False, {}
    for ln in texto.splitlines():
        u = ln.upper()
        if ln.startswith("/"):
            en = u.startswith("/SWITCH"); continue
        if u.startswith("BLANK"):
            en = False
        if en and not u.startswith("C ") and len(ln) > 14:
            try:
                n1, n2 = ln[2:8].strip(), ln[8:14].strip()
                tcl, top = float(ln[14:24].strip() or 0), float(ln[24:34].strip() or 0)
                k = vistos.get((n1, n2), 0); vistos[(n1, n2)] = k + 1
                sw.append((n1, n2, k, tcl, top))
            except ValueError:
                pass                                   # MEASURING u otro tipo sin tiempos
    return sw


def detectar_evento(texto, cfg):
    """{(n1,n2): {campo: tiempo_base}} de lo que hay que desplazar."""
    tmax, todos = tmax_del_atp(texto), leer_switches(texto)
    manual, ev = cfg.get("interruptores"), {}
    for n1, n2, k, tcl, top in todos:
        vals = {"Tclose": tcl, "Top": top}
        if manual:
            campos = manual.get((n1, n2), [])
        else:
            campos = [c for c, v in vals.items() if 1e-9 < v < tmax]
        if campos:
            ev[(n1, n2, k)] = {c: vals[c] for c in campos}
    if manual and set(manual) - {p[:2] for p in ev}:
        raise RuntimeError(f"Interruptores que no estan en el .atp: {set(manual) - {p[:2] for p in ev}}")
    if not ev:
        raise RuntimeError("Ningun interruptor opera entre 0 y Tmax: no hay evento que barrer.")
    return ev, tmax


def escribir_atp(texto, evento, desp):
    out, en, vistos = [], False, {}
    for ln in texto.splitlines():
        u = ln.upper()
        if ln.startswith("/"):
            en = u.startswith("/SWITCH")
        elif u.startswith("BLANK"):
            en = False
        par = None
        if en and not u.startswith("C ") and len(ln) > 14:
            n12 = (ln[2:8].strip(), ln[8:14].strip())
            k = vistos.get(n12, 0); vistos[n12] = k + 1
            par = n12 + (k,)
        if par in evento:
            ln = ln.ljust(34)
            for campo, base in evento[par].items():
                c0 = 14 if campo == "Tclose" else 24
                ln = ln[:c0] + f"{base + desp:10.7f}" + ln[c0 + 10:]
        out.append(ln)
    return "\n".join(out) + "\n"


def correr_atp(nombre_atp):
    base = os.path.join(ATP_WORK, os.path.splitext(nombre_atp)[0].lower())
    pl4, lis = base + ".pl4", base + ".lis"
    for f in (pl4, lis):
        if os.path.exists(f): os.remove(f)
    usar_tpbig = os.path.exists(TPBIG) and not getattr(correr_atp, "falla", False)
    if usar_tpbig:
        st = os.path.join(ATP_WORK, "startup")
        if not os.path.exists(st):
            shutil.copy(os.path.join(os.path.dirname(TPBIG), "startup"), st)
        env = dict(os.environ, PATH=os.path.dirname(TPBIG) + os.pathsep + os.environ.get("PATH", ""))
        with open(os.path.join(ATP_WORK, "tpbig_log.txt"), "w") as log:
            subprocess.run([TPBIG, "disk", nombre_atp, "s", "-r"], cwd=ATP_WORK, env=env,
                           stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        time.sleep(1)
        if not os.path.exists(lis):
            print("  tpbig directo no genero el .lis; uso el lanzador de ATPDraw (puede pedir una tecla).")
            correr_atp.falla = True
    if not usar_tpbig or getattr(correr_atp, "falla", False):
        subprocess.run([RUN_ATP, os.path.join(ATP_WORK, nombre_atp)], cwd=ATP_WORK)
    t0 = time.time()
    while time.time() - t0 < 180:
        if os.path.exists(lis) and "Totals" in open(lis, errors="ignore").read():
            time.sleep(0.5); return pl4
        time.sleep(0.5)
    raise RuntimeError(f"ATP no termino o fallo. Revisa {lis}")


def grupos_trifasicos(s):
    V = sorted({k[1][:-1] for k in s if k[0] == "V" and len(k) == 2
                and all(("V", k[1][:-1] + f) in s for f in "ABC")})
    I = sorted({(k[1][:-1], k[2][:-1]) for k in s if k[0] == "I" and len(k) == 3
                and all(("I", k[1][:-1] + f, k[2][:-1] + f) in s for f in "ABC")})
    return V, I


def elegir_senales(s, cfg, ev):
    """Devuelve (nodo V, (desde, hacia), signo) comprobando que existan en el .pl4."""
    V, I = grupos_trifasicos(s)
    if not V or not I:
        raise RuntimeError(f"{ev}: el .pl4 no tiene tension o corriente trifasica de salida. "
                           "Activa las sondas / 'Output: Current' en ATPDraw.")
    v, i, signo = cfg.get("V"), cfg.get("I"), cfg.get("signo_I", 1)
    if v is None:
        v = V[0]; print(f"  {ev}: V sin definir; uso '{v}'. Disponibles: {V}")
    elif v not in V:
        raise RuntimeError(f"la tension del nodo '{v}' no esta en el .pl4 (falta una sonda de tension "
                           f"trifasica en ese nodo en ATPDraw). Disponibles: {V}")
    if i is not None and tuple(i) not in I and tuple(i[::-1]) in I:
        i, signo = tuple(i[::-1]), -signo
    if i is None:
        i = I[0]; print(f"  {ev}: I sin definir; uso {i}. Disponibles: {I}")
    elif tuple(i) not in I:
        raise RuntimeError(f"la corriente {i} no esta en el .pl4. Disponibles: {I}")
    return v, tuple(i), signo


def cruce_cero_positivo_antes(t, v, t_lim):
    idx = np.where((v[:-1] < 0) & (v[1:] >= 0) & (t[1:] <= t_lim))[0]
    if len(idx) == 0:
        raise RuntimeError("No hay cruce por cero positivo de la referencia antes del evento.")
    i = idx[-1]
    return t[i] - v[i] * (t[i + 1] - t[i]) / (v[i + 1] - v[i])


def pedir_tension(texto, nodo):
    """Agrega al .atp la salida de tension de nodoA/B/C si no esta (asi no hace falta una sonda en ATPDraw)."""
    lineas, nombres = texto.splitlines(), [nodo + f for f in "ABC"]
    i = next((k for k, ln in enumerate(lineas) if ln.upper().startswith("/OUTPUT")), None)
    if i is not None:
        j, ya = i + 1, set()
        while j < len(lineas) and not lineas[j].startswith("/") and not lineas[j].upper().startswith("BLANK"):
            ya |= {lineas[j][c:c + 6].strip() for c in range(2, len(lineas[j]), 6)}; j += 1
        faltan = [n for n in nombres if n not in ya]
        if faltan:
            lineas.insert(i + 1, "  " + "".join(n.ljust(6) for n in faltan))
    else:                                               # sin seccion /OUTPUT: va antes del primer BLANK
        k = next(k for k, ln in enumerate(lineas) if ln.upper().startswith("BLANK"))
        lineas[k:k] = ["/OUTPUT", "  " + "".join(n.ljust(6) for n in nombres)]
    return "\n".join(lineas) + "\n"


def preparar_base(ev, cfg):
    """Corre el caso base y devuelve (texto, evento, tmax, t_base, t, senales)."""
    origen = next((p for p in (os.path.join(ATP_WORK, cfg["atp"]), os.path.join(AQUI, cfg["atp"]))
                   if os.path.exists(p)), None)
    if origen is None:
        raise RuntimeError(f"No encuentro {cfg['atp']} en {ATP_WORK}. Abre el .acp en ATPDraw y "
                           "corre una vez (F2) para que lo genere.")
    texto = open(origen, encoding="latin1").read()
    if cfg.get("V"):
        texto = pedir_tension(texto, cfg["V"])
    evento, tmax = detectar_evento(texto, cfg)
    t_base = min(v for d in evento.values() for v in d.values())
    open(os.path.join(ATP_WORK, f"{ev}_base.atp"), "w", encoding="latin1").write(texto)
    t, s = leer_pl4(correr_atp(f"{ev}_base.atp"))
    return texto, evento, tmax, t_base, t, s


def etapa_atp(ev, cfg, a):
    os.makedirs(carpeta_ev(ev), exist_ok=True)
    res = leer_resumen(ev)
    angulos = [0, 90, 180] if a.prueba else ANGULOS
    caso_de = lambda th: f"{ev}_ang{th:03d}"
    faltan = [th for th in angulos if a.rehacer or caso_de(th) not in res
              or not os.path.exists(csv_typhoon(ev, caso_de(th)))]
    if not faltan and not a.inspeccionar:
        print(f"[atp] {ev}: {len(angulos)} casos ya hechos"); return
    texto, evento, tmax, t_base, t, s = preparar_base(ev, cfg)
    v, i, signo = elegir_senales(s, cfg, ev)
    print(f"[atp] {ev}: Tmax = {tmax} s. Se desplazan estos interruptores:")
    for par, d in sorted(evento.items(), key=lambda kv: min(kv[1].values())):
        print(f"        {par[0]:>6} -> {par[1]:<6} " + "  ".join(f"{c} = {x:.4f} s" for c, x in d.items()))
    print(f"      Tension MU: nodo {v}   Corriente MU: {i[0]} -> {i[1]} (signo {signo:+d})")
    if a.inspeccionar:
        V, I = grupos_trifasicos(s)
        print(f"      Senales trifasicas en el .pl4:  V {V}   I {I}"); return
    t_zc = cruce_cero_positivo_antes(t, s[("V", v + "A")], t_base)
    paso = max(1, int(round(DT_CSV / (t[1] - t[0]))))
    for k, th in enumerate(faltan, 1):
        desp = (t_zc + th / (360.0 * F_SISTEMA)) - t_base
        nombre = f"{caso_de(th)}.atp"
        open(os.path.join(ATP_WORK, nombre), "w", encoding="latin1").write(escribir_atp(texto, evento, desp))
        pl4 = correr_atp(nombre)
        t, s = leer_pl4(pl4)
        m = np.column_stack([s[("V", v + f)] for f in "ABC"] + [signo * s[("I", i[0] + f, i[1] + f)] for f in "ABC"])
        pv, pi = np.abs(m[:, :3]).max(), np.abs(m[:, 3:]).max()
        m10 = diezmar(m, paso)
        np.savetxt(os.path.join(carpeta_ev(ev), f"{caso_de(th)}.csv"),
                   np.column_stack([np.arange(len(m10)) * DT_CSV, m10]), delimiter=",", fmt="%.9g",
                   header="t_s,Va_V,Vb_V,Vc_V,Ia_A,Ib_A,Ic_A", comments="")
        guardar_typhoon(csv_typhoon(ev, caso_de(th)), diezmar(m10, int(round(DT_TYPHOON / DT_CSV))))
        res[caso_de(th)] = dict(caso=caso_de(th), angulo_deg=th, t_evento_s=round(t_base + desp, 7),
                                V_pico_prim_V=pv, I_pico_prim_A=pi)
        guardar_resumen(ev, res)
        print(f"  [{k}/{len(faltan)}] θ={th:3d}°  t_evento={t_base + desp:.6f} s  "
              f"Vpico={pv / 1e3:.1f} kV  Ipico={pi:.0f} A")
        for f in (pl4, os.path.join(ATP_WORK, nombre)):
            try: os.remove(f)
            except OSError: pass


# ------------------------------- etapa IA -------------------------------
def etapa_ia(ev, cfg, a):
    carpeta_ia = os.path.join(AQUI, "Dataset_IA")
    npz = os.path.join(carpeta_ia, "dataset_IA_230kV.npz")
    if not os.path.exists(npz):
        print("[ia] generando los casos con generar_dataset_IA.py (tarda unos minutos)...")
        sys.path.insert(0, AQUI)
        import generar_dataset_IA as g
        g.main(carpeta_ia)
    d = np.load(npz, allow_pickle=True)
    X, t, casos, ang = d["X"], d["t"], [str(c) for c in d["casos"]], d["angulo_deg"]
    sel = [k for k in range(len(casos)) if cfg.get("angulos") is None or int(ang[k]) in cfg["angulos"]]
    if a.prueba:
        sel = sel[:3]
    os.makedirs(carpeta_ev(ev), exist_ok=True)
    res = {} if a.rehacer else leer_resumen(ev)
    tn, n = np.arange(int(round(0.4 / DT_TYPHOON)) + 1) * DT_TYPHOON, 0
    for k in sel:
        caso = casos[k].replace(".", "p")              # sin puntos: nombre valido para el modelo
        if caso in res and os.path.exists(csv_typhoon(ev, caso)):
            continue
        y = np.column_stack([np.interp(tn, t, X[k, :, j]) for j in range(6)])
        guardar_typhoon(csv_typhoon(ev, caso), y)
        res[caso] = dict(caso=caso, angulo_deg=int(ang[k]), t_evento_s=0.1,
                         V_pico_prim_V=float(np.abs(y[:, :3]).max()), I_pico_prim_A=float(np.abs(y[:, 3:]).max()))
        n += 1
    if cfg.get("angulos") is not None and not a.prueba:      # fuera los casos de angulos no elegidos
        res = {c: r for c, r in res.items() if int(r["angulo_deg"]) in cfg["angulos"]}
    guardar_resumen(ev, res)
    print(f"[ia] {ev}: {n} casos nuevos, {len(res)} en total")

# ------------------------------- etapa regimen -------------------------------
# Puntos de operacion: (nombre, evento de origen, caso de origen, t_ini, t_fin) del tramo en regimen
REGIMENES = [
    ("CBpre",  "CapBank",      "CapBank_ang000",                      0.010, 0.090),
    ("CBpost", "CapBank",      "CapBank_ang000",                      0.300, 0.400),
    ("LTpre",  "LoadTransfer", "LoadTransfer_ang000",                 0.010, 0.190),
    ("LTpost", "LoadTransfer", "LoadTransfer_ang000",                 0.300, 0.400),
    ("RCpre",  "Recierre",     "Recierre_ang000",                     0.005, 0.040),
    ("RCpost", "Recierre",     "Recierre_ang000",                     0.360, 0.400),
    ("IA100",  "IA",           "IA_E01_P100MW_f1p33Hz_r100ms_ang000", 0.010, 0.095),
    ("IA200",  "IA",           "IA_E07_P200MW_f1p33Hz_r100ms_ang000", 0.010, 0.095),
    ("IA300",  "IA",           "IA_E13_P300MW_f1p33Hz_r100ms_ang000", 0.010, 0.095),
]
ARMONICOS = (1, 2, 3, 5, 7)


def fasores(t, y, h=ARMONICOS):
    """Ajuste por minimos cuadrados de los armonicos h (60 Hz) de cada columna de y: complejos (len(h), 6)."""
    w = 2 * np.pi * F_SISTEMA * t
    A = np.column_stack([f(k * w) for k in h for f in (np.cos, np.sin)])
    c = np.linalg.lstsq(A, y, rcond=None)[0]
    return c[0::2] - 1j * c[1::2]                       # y = Re{F e^{j k w t}}


def etapa_regimen(ev, cfg, a):
    """Casos de regimen permanente sin evento, con variaciones, listos para la Typhoon.

    Cada caso dura 0,4 s = 24 ciclos exactos, asi que el bucle de la Typhoon empalma sin salto.
    Variaciones por caso: tension x0,95-1,05, corriente x0,85-1,15, giro de la corriente +-5 grados
    (factor de potencia), desbalance +-2 % y +-1 grado por fase, armonicos x0,5-1,5, angulo inicial
    multiplo de 5 grados y una modulacion lenta de 2,5 Hz (0,3 % en V, 1,5 % en I) que imita las
    variaciones de una red real y deja un registro no periodico dentro de los 0,4 s.
    """
    os.makedirs(carpeta_ev(ev), exist_ok=True)
    res = {} if a.rehacer else leer_resumen(ev)
    rng = np.random.default_rng(61850)
    tn = np.arange(int(round(0.4 / DT_TYPHOON)) + 1) * DT_TYPHOON
    w = 2 * np.pi * F_SISTEMA * tn
    n_var, nuevos, saltados = int(cfg.get("variaciones", 8)), 0, []
    for nombre, ev_o, caso_o, t0, t1 in REGIMENES:
        ruta = csv_typhoon(ev_o, caso_o)
        params = [dict(kv=rng.uniform(0.95, 1.05), ki=rng.uniform(0.85, 1.15),
                       gi=np.deg2rad(rng.uniform(-5, 5)), ub_a=rng.uniform(-0.02, 0.02, 6),
                       ub_f=np.deg2rad(rng.uniform(-1, 1, 6)), kh=rng.uniform(0.5, 1.5),
                       th=int(rng.integers(0, 72)) * 5, fm=rng.uniform(0, 2 * np.pi, 2))
                  for _ in range(n_var)]                    # se sortean siempre, para que sean reproducibles
        if not os.path.exists(ruta):
            saltados.append(caso_o); continue
        d = np.loadtxt(ruta, delimiter=",", skiprows=1)
        m = (d[:, 0] >= t0) & (d[:, 0] <= t1)
        F = fasores(d[m, 0], d[m, 1:7])                     # columnas Va Vb Vc Ia Ib Ic
        for v, p in enumerate(params, 1):
            caso = f"Regimen_{nombre}_v{v:02d}_ang{p['th']:03d}"
            if caso in res and os.path.exists(csv_typhoon(ev, caso)):
                continue
            y = np.zeros((len(tn), 6))
            mod_v = 1 + 0.003 * np.sin(2 * np.pi * 2.5 * tn + p["fm"][0])
            mod_i = 1 + 0.015 * np.sin(2 * np.pi * 2.5 * tn + p["fm"][1])
            for kh, h in enumerate(ARMONICOS):
                esc = 1.0 if h == 1 else p["kh"]
                for j in range(6):
                    g = (p["kv"] if j < 3 else p["ki"]) * (1 + p["ub_a"][j]) * esc
                    fase = h * np.deg2rad(p["th"]) + p["ub_f"][j] + (h * p["gi"] if j >= 3 else 0.0)
                    y[:, j] += g * np.real(F[kh, j] * np.exp(1j * (h * w + fase)))
            y[:, :3] *= mod_v[:, None]; y[:, 3:] *= mod_i[:, None]
            guardar_typhoon(csv_typhoon(ev, caso), y)
            res[caso] = dict(caso=caso, angulo_deg=p["th"], t_evento_s=0.0,
                             V_pico_prim_V=float(np.abs(y[:, :3]).max()), I_pico_prim_A=float(np.abs(y[:, 3:]).max()))
            nuevos += 1
    guardar_resumen(ev, res)
    if saltados:
        print(f"[regimen] sin registro de origen (corre antes su evento): {saltados}")
    pv = max(r["V_pico_prim_V"] for r in res.values()); pi = max(r["I_pico_prim_A"] for r in res.values())
    print(f"[regimen] {ev}: {nuevos} casos nuevos, {len(res)} en total | V pico max {pv / 1e3:.1f} kV, I pico max {pi:.0f} A")


# ------------------------------- etapa modelos -------------------------------
def casos_de(ev, a):
    """Casos del evento que tienen CSV para la Typhoon (respeta --prueba)."""
    r = [c for c in sorted(leer_resumen(ev)) if os.path.exists(csv_typhoon(ev, c))]
    if a.prueba and EVENTOS[ev]["tipo"] == "atp":
        r = [c for c in r if c[-3:] in ("000", "090", "180")]
    return r[:3] if a.prueba else r


def etapa_modelos(eventos, a):
    from typhoon.api.schematic_editor import SchematicAPI
    pend = [(ev, c) for ev in eventos for c in casos_de(ev, a) if a.rehacer or not os.path.exists(cpd_de(c))]
    print(f"[modelos] por compilar: {len(pend)}")
    if not pend:
        return
    os.makedirs(MODELOS, exist_ok=True)
    print("Conectando con Typhoon HIL (si se queda aqui, abre Typhoon HIL Control Center)...", flush=True)
    mdl, fallidos, t0 = SchematicAPI(), [], time.time()
    for k, (ev, caso) in enumerate(pend, 1):
        try:
            with open(csv_typhoon(ev, caso)) as f:
                cab = f.readline().strip().split(",")
                cols = list(zip(*[l.strip().split(",") for l in f if l.strip()]))
            datos = dict(zip(cab, cols))
            tt = datos["Time"]; dt = float(tt[1]) - float(tt[0])
            mdl.create_new_model(caso)
            mdl.set_model_property_value("hil_device", "HIL402")
            mdl.set_model_property_value("hil_configuration_id", 3)
            mdl.set_model_property_value("code_section", "external memory")
            mdl.set_model_property_value("data_section", "external memory")
            for j, s in enumerate(SENALES):
                y = 8000 + 120 * j
                tab = mdl.create_component("core/Dynamic Table", name=f"Tabla_{s}", position=(7800, y))
                mdl.set_property_value(mdl.prop(tab, "signal_names"), f"['{s}']")
                mdl.set_property_value(mdl.prop(tab, "x_vec"), "[" + ", ".join(tt) + "]")
                mdl.set_property_value(mdl.prop(tab, "y_vec"), "[[" + ", ".join(datos[s]) + "]]")
                mdl.set_property_value(mdl.prop(tab, "execution_rate"), repr(dt))
                probe = mdl.create_component("core/Probe", name=s, position=(8100, y))
                salida = None
                for nombre in (s, "out", "Out"):
                    try:
                        salida = mdl.term(tab, nombre); break
                    except Exception:
                        pass
                if salida is None:
                    raise RuntimeError(f"no encontre el terminal de salida de Tabla_{s}")
                mdl.create_connection(salida, mdl.term(probe, "in"))
            tse = os.path.join(MODELOS, f"{caso}.tse")
            mdl.save_as(tse)
            if not mdl.compile():
                raise RuntimeError("la compilacion fallo; abre el .tse en Schematic Editor")
            print(f"  [{k}/{len(pend)}] {caso} compilado", flush=True)
        except Exception as e:
            print(f"  [{k}/{len(pend)}] {caso} ERROR: {e}"); fallidos.append(caso)
        finally:
            try: mdl.close_model()
            except Exception: pass
    print(f"[modelos] listo en {(time.time() - t0) / 60:.1f} min. Fallidos: {fallidos or 'ninguno'}")


# ------------------------------- etapa HIL -------------------------------
def escalas_de(ev):
    """Escala de AO del evento: la de la MU, o mayor si algun caso superaria el limite."""
    res = leer_resumen(ev)
    pv = max((r["V_pico_prim_V"] for r in res.values()), default=0.0)
    pi = max((r["I_pico_prim_A"] for r in res.values()), default=0.0)
    techo = lambda pico, base: base * max(1.0, math.ceil(pico / base / (0.9 * LIMITE_AO_V) * 2) / 2)
    cfg = EVENTOS[ev]                                  # "escala_V"/"escala_I" del evento = minimo a usar
    esc_v = max(techo(pv, ESCALA_V_MU), cfg.get("escala_V", 0.0))
    esc_i = max(techo(pi, ESCALA_I_MU), cfg.get("escala_I", 0.0))
    while pi / esc_i * GAN_CMS_I > I_MAX_CMS_PICO:     # nunca mas de I_MAX_CMS_PICO hacia la MU
        esc_i += ESCALA_I_MU / 2
    return esc_v, esc_i


def leer_bitacora():
    if not os.path.exists(BITACORA):
        return []
    with open(BITACORA, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def etapa_hil(eventos, a):
    from typhoon.api import hil
    hechos = {r["caso"] for r in leer_bitacora() if r["estado"] == "OK"
              and os.path.exists(os.path.join(CAPTURAS, r["evento"], r["captura"]))}
    pend, esc = [], {}
    for ev in eventos:
        esc[ev] = escalas_de(ev)
        todos = casos_de(ev, a)
        listos = [c for c in todos if os.path.exists(cpd_de(c))]
        if len(listos) < len(todos):
            print(f"[hil] {ev}: {len(todos) - len(listos)} casos sin .cpd (corre la etapa modelos)")
        pend += [(ev, c) for c in listos if a.rehacer or c not in hechos]
        nota = "" if esc[ev] == (ESCALA_V_MU, ESCALA_I_MU) else "  <- distinta de la escala base (procesar lo compensa)"
        print(f"[hil] {ev}: escala AO  V {esc[ev][0]:g}  I {esc[ev][1]:g}{nota}")
        r_ev = leer_resumen(ev).values()
        pv = max((r["V_pico_prim_V"] for r in r_ev), default=0.0) / esc[ev][0]
        pi = max((r["I_pico_prim_A"] for r in r_ev), default=0.0) / esc[ev][1]
        print(f"        pico maximo: AO {pv:.2f} V / {pi:.2f} V  ->  salida del CMS "
              f"{pv * GAN_CMS_V:.0f} V pico / {pi * GAN_CMS_I:.1f} A pico hacia la MU")
    print(f"[hil] ya grabados: {len(hechos)} | por correr: {len(pend)} | ~{len(pend) * (DURACION_S + 8) / 60:.0f} min")
    if not pend:
        return
    out = subprocess.run([DUMPCAP, "-D"], capture_output=True, text=True).stdout
    iface = next((l.split(".")[0].strip() for l in out.splitlines() if l.strip().endswith(f"({INTERFAZ})")), None)
    if iface is None:
        print(out); sys.exit(f"dumpcap no muestra la interfaz '{INTERFAZ}'.")
    print("Revisa: HIL SCADA y Wireshark CERRADOS, CMS encendido en modo entrada analogica, MU encendida.")
    if not a.si:
        input("Enter para empezar (Ctrl+C detiene todo de forma segura)...")
    nuevo, dump = not os.path.exists(BITACORA), None
    os.makedirs(CAPTURAS, exist_ok=True)
    with open(BITACORA, "a", newline="", encoding="utf-8") as fb:
        w = csv.writer(fb)
        if nuevo:
            w.writerow(["evento", "caso", "captura", "t_play_epoch", "t_stop_epoch", "escala_V", "escala_I", "estado"])
        try:
            for k, (ev, caso) in enumerate(pend, 1):
                os.makedirs(os.path.join(CAPTURAS, ev), exist_ok=True)
                ruta = os.path.join(CAPTURAS, ev, f"{caso}.pcapng")
                print(f"[{k}/{len(pend)}] {caso}: cargando...", end=" ", flush=True)
                if not hil.load_model(file=cpd_de(caso), offlineMode=False, vhil_device=False):
                    print("no se pudo cargar"); w.writerow([ev, caso, "", "", "", "", "", "ERROR_CARGA"]); continue
                ev_v, ev_i = esc[ev]
                for ch, s in enumerate(SENALES + ["Va", "Ia"], 1):       # AO7 y AO8: osciloscopio
                    hil.set_analog_output(ch, s, scaling=ev_v if s[0] == "V" else ev_i, offset=0.0)
                dump = subprocess.Popen([DUMPCAP, "-i", iface, "-f",
                                         "ether proto 0x88ba or (vlan and ether proto 0x88ba)",
                                         "-a", f"duration:{int(math.ceil(DURACION_S + 3))}", "-q", "-w", ruta])
                time.sleep(1.5)
                hil.start_simulation(); t_play = time.time()
                time.sleep(DURACION_S)
                hil.stop_simulation(); t_stop = time.time()
                estado = "OK"
                try:
                    dump.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    dump.terminate(); estado = "CAPTURA_INCOMPLETA"
                dump = None
                tam = os.path.getsize(ruta) / 1e6 if os.path.exists(ruta) else 0
                if tam < 0.1:
                    estado = "SIN_SV"
                print(f"{tam:.1f} MB [{estado}]")
                w.writerow([ev, caso, f"{caso}.pcapng", f"{t_play:.3f}", f"{t_stop:.3f}", ev_v, ev_i, estado])
                fb.flush()
                if estado == "SIN_SV":
                    print("La captura casi no tiene SV. Revisa la MU / el cable y vuelve a correr."); break
        except KeyboardInterrupt:
            print("\nDetenido por el usuario.")
        finally:
            try: hil.stop_simulation()
            except Exception: pass
            if dump is not None:
                dump.terminate()
    print("[hil] simulacion detenida. Bitacora:", BITACORA)


# ------------------------------- etapa procesar -------------------------------
FS, N_VENT, PERIODO_S, DESFASE = 4800, 1920, 0.4001, 3
COLS, IDX_SV = ["IA", "IB", "IC", "VA", "VB", "VC"], [0, 1, 2, 4, 5, 6]   # seqData: IA IB IC IN VA VB VC VN
ESC_SV = np.array([0.001] * 3 + [0.01] * 3)                              # mA -> A, 10 mV -> V


def _tlv(b, j):
    t = b[j]; L = b[j + 1]; j += 2
    if L & 0x80:
        k = L & 0x7F; L = int.from_bytes(b[j:j + k], "big"); j += k
    return t, j, L


def leer_sv(ruta):
    """(svID mas frecuente, smpCnt (n,), valores (n, 8) enteros) de un pcapng."""
    data = open(ruta, "rb").read()
    n, i, le, filas = len(data), 0, "<", []
    while i + 12 <= n:
        btype, blen = struct.unpack_from("<II", data, i)
        if btype == 0x0A0D0D0A:
            le = "<" if data[i + 8:i + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            btype, blen = struct.unpack_from(le + "II", data, i)
        if blen < 12 or i + blen > n:
            break
        if btype == 6:
            caplen = struct.unpack_from(le + "I", data, i + 20)[0]
            fr = data[i + 28:i + 28 + caplen]
            et, off = int.from_bytes(fr[12:14], "big"), 14
            if et == 0x8100:
                et, off = int.from_bytes(fr[16:18], "big"), 18
            if et == 0x88BA:
                try:
                    ap = fr[off + 8:]
                    _, j, L = _tlv(ap, 0); fin = j + L
                    while j < fin:
                        t, j2, L = _tlv(ap, j)
                        if t == 0xA2:
                            k, k_fin = j2, j2 + L
                            while k < k_fin:
                                _, q, L3 = _tlv(ap, k); a_fin = q + L3
                                sid = cnt = vals = None
                                while q < a_fin:
                                    t4, q4, L4 = _tlv(ap, q); v = ap[q4:q4 + L4]
                                    if t4 == 0x80: sid = v.decode("latin1")
                                    elif t4 == 0x82: cnt = int.from_bytes(v, "big")
                                    elif t4 == 0x87: vals = struct.unpack(">" + "ii" * (L4 // 8), v)[0::2]
                                    q = q4 + L4
                                if vals is not None and len(vals) >= 8:
                                    filas.append((sid, cnt, vals[:8]))
                                k = a_fin
                        j = j2 + L
                except Exception:
                    pass
        i += blen
    if not filas:
        return None, np.zeros(0, int), np.zeros((0, 8), int)
    ids = [f[0] for f in filas]
    svid = max(set(ids), key=ids.count)
    filas = [f for f in filas if f[0] == svid]
    return svid, np.array([f[1] for f in filas]), np.array([f[2] for f in filas])


def detectar_cambios(x, umbral=0.08, separacion=0.05):
    n_c = int(round(FS / F_SISTEMA))
    d = np.abs(x[n_c:] - x[:-n_c])
    idx = np.where(np.any(d > umbral * (np.abs(x).max(axis=0) + 1e-12), axis=1))[0] + n_c
    cambios, ultimo = [], -10 ** 9
    for i in idx:
        if i - ultimo > separacion * FS:
            cambios.append(i)
        ultimo = i
    return np.array(cambios, dtype=int)


def alinear(x, e, n, umbral=0.9, sep=0.9):
    """Inicio de cada repeticion: correlacion normalizada de la captura x contra el registro inyectado e."""
    num = np.zeros(len(x) - n + 1); ex = np.zeros(len(x) - n + 1); ee = 0.0
    for j in range(x.shape[1]):                               # cada canal pesa igual
        xj, ej = x[:, j] / (np.abs(x[:, j]).max() + 1e-12), e[:, j] / (np.abs(e[:, j]).max() + 1e-12)
        num += np.correlate(xj, ej, mode="valid")
        c = np.concatenate([[0.0], np.cumsum(xj * xj)]); ex += c[n:] - c[:-n]; ee += ej @ ej
    ncc, ini = num / np.sqrt(ex * ee + 1e-30), []
    for i in np.argsort(ncc)[::-1]:
        if ncc[i] < umbral:
            break
        if all(abs(i - k) > sep * n for k in ini):
            ini.append(int(i))
    return sorted(ini)


def etapa_procesar(eventos, a):
    bit = [r for r in leer_bitacora() if r["estado"] == "OK" and r["evento"] in eventos]
    ult = {r["caso"]: r for r in bit}                         # ultima grabacion de cada caso
    X, Y, CASO, ANG, REP, tabla = [], [], [], [], [], []
    for caso, r in sorted(ult.items(), key=lambda kv: (kv[1]["evento"], kv[0])):
        ev, ruta = r["evento"], os.path.join(CAPTURAS, r["evento"], r["captura"])
        info = leer_resumen(ev).get(caso)
        if not os.path.exists(ruta) or info is None:
            print(f"{caso}: falta la captura o su fila en resumen.csv"); continue
        svid, cnt, vals = leer_sv(ruta)
        if len(cnt) < N_VENT:
            print(f"{caso}: casi sin SV ({len(cnt)} muestras)"); continue
        salto = np.diff(cnt) % FS
        perdidas = int(np.sum(salto[salto != 1] - 1)) if np.any(salto != 1) else 0
        k_i, k_v = float(r["escala_I"]) / ESCALA_I_MU, float(r["escala_V"]) / ESCALA_V_MU
        x = vals[:, IDX_SV] * ESC_SV * np.array([k_i / CAL_MU_I] * 3 + [k_v / CAL_MU_V] * 3)
        v = np.abs(x[:, 3:6]); activo = np.where(np.any(v > 0.2 * v.max(axis=0), axis=1))[0]
        if not len(activo):
            print(f"{caso}: no encontre el inicio del play"); continue
        i_ini, i_fin = int(activo[0]), int(activo[-1])          # la Typhoon solo reproduce entre estos dos
        reinicios, metodo, desf = [], "correlacion", 0
        if os.path.exists(csv_typhoon(ev, caso)):             # alinear contra el registro que se inyecto
            d = np.loadtxt(csv_typhoon(ev, caso), delimiter=",", skiprows=1)
            esp = np.column_stack([np.interp(np.arange(N_VENT) / FS, d[:, 0], d[:, j]) for j in (4, 5, 6, 1, 2, 3)])
            reinicios = alinear(x, esp, N_VENT)
        if not reinicios:                                     # respaldo: periodo fijo desde el play
            reinicios = [i_ini + int(round(j * PERIODO_S * FS)) for j in range(int(len(x) / (PERIODO_S * FS)) + 1)]
            metodo, desf = "periodo fijo", DESFASE
        n_ok = 0
        for j, r0 in enumerate(reinicios):
            i0 = r0 + desf
            if i0 < i_ini - 5 or i0 + N_VENT > i_fin + 5:      # solo ventanas completas dentro del play
                continue
            X.append(x[i0:i0 + N_VENT].astype(np.float32)); Y.append(ev); CASO.append(caso)
            ANG.append(info["angulo_deg"]); REP.append(j); n_ok += 1
        pv, pi = np.abs(x[:, 3:6]).max(), np.abs(x[:, 0:3]).max()
        tabla.append(dict(evento=ev, caso=caso, svID=svid, ventanas=n_ok, perdidas=perdidas, metodo=metodo,
                          V_pico_SV=round(pv, 1), I_pico_SV=round(pi, 2),
                          relacion_V=round(info["V_pico_prim_V"] / pv, 3) if pv else "",
                          relacion_I=round(info["I_pico_prim_A"] / pi, 3) if pi else ""))
        print(f"{caso}: {n_ok} ventanas ({metodo}) | perdidos {perdidas} | V pico {pv:,.0f} | I pico {pi:,.1f}")
    if not X:
        print("[procesar] no salio ninguna ventana."); return
    salida = os.path.join(CAPTURAS, "dataset_total.npz")
    np.savez_compressed(salida, X=np.array(X), y=np.array(Y), caso=np.array(CASO), angulo=np.array(ANG),
                        repeticion=np.array(REP), columnas=np.array(COLS))
    with open(os.path.join(CAPTURAS, "resumen_capturas.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(tabla[0])); w.writeheader(); w.writerows(tabla)
    por_ev = {e: Y.count(e) for e in sorted(set(Y))}
    print(f"[procesar] {len(X)} ventanas de {N_VENT}x6 -> {salida}\n           por evento: {por_ev}")


# ------------------------------- principal -------------------------------
def main():
    ap = argparse.ArgumentParser(description="ATP -> barrido -> CSV -> Typhoon HIL -> SV -> dataset")
    ap.add_argument("etapas", nargs="*", choices=ETAPAS + [[]], default=[])
    ap.add_argument("--eventos", default="")
    ap.add_argument("--prueba", action="store_true")
    ap.add_argument("--rehacer", action="store_true")
    ap.add_argument("--inspeccionar", action="store_true")
    ap.add_argument("--si", action="store_true")
    a = ap.parse_args()
    etapas = ["atp"] if a.inspeccionar else [e for e in ETAPAS if e in (a.etapas or ETAPAS)]
    eventos = [e.strip() for e in a.eventos.split(",") if e.strip()] or list(EVENTOS)
    malos = [e for e in eventos if e not in EVENTOS]
    if malos:
        sys.exit(f"Eventos desconocidos: {malos}. Opciones: {list(EVENTOS)}")

    if {"modelos", "hil"} & set(etapas):                      # esas etapas necesitan la API de Typhoon
        try:
            import typhoon.api.hil  # noqa: F401
        except ImportError:
            if os.path.exists(TYPHOON_PY) and os.path.abspath(sys.executable) != os.path.abspath(TYPHOON_PY):
                print("Relanzando con el Python de Typhoon HIL...")
                sys.exit(subprocess.call([TYPHOON_PY, os.path.abspath(__file__)] + sys.argv[1:]))
            raise

    for etapa in etapas:
        print(f"\n================ ETAPA {etapa.upper()} ================")
        if etapa in ("atp", "ia", "regimen"):
            for ev in eventos:
                if EVENTOS[ev]["tipo"] != etapa:
                    continue
                try:
                    {"atp": etapa_atp, "ia": etapa_ia, "regimen": etapa_regimen}[etapa](ev, EVENTOS[ev], a)
                except Exception as e:                        # un evento malo no detiene los demas
                    print(f"[{etapa}] {ev}: ERROR - {e}")
        elif etapa == "modelos":
            etapa_modelos(eventos, a)
        elif etapa == "hil":
            etapa_hil(eventos, a)
        elif etapa == "procesar":
            etapa_procesar(eventos, a)


if __name__ == "__main__":
    main()
