#!/usr/bin/env python3
"""
Generador del evento "inicio de entrenamiento de IA" (centro de datos) en una barra de 230 kV / 60 Hz.

Cada caso es una ventana de 0.4 s: carga en reposo -> rampa rapida -> entrenamiento con
oscilacion por iteraciones. Se resuelve el circuito  fuente Thevenin -> barra -> carga electronica
de potencia constante, de modo que tension y corriente son coherentes entre si.

Salidas:
  comtrade/<caso>.cfg/.dat   COMTRADE 1999 ASCII (valores primarios) para inyectar en la HIL
  dataset_IA_230kV.npz       X[N, T, 8] = Va Vb Vc Ia Ib Ic P Q ; t ; metadatos
  casos.csv                  indice de casos con todos los parametros
Uso:  python generar_dataset_IA.py [carpeta_salida]
"""
import sys, os, itertools
import numpy as np
import pandas as pd
from scipy.signal import butter, sosfiltfilt

# ----------------------------- parametros editables -----------------------------
F0       = 60.0            # Hz
V_LL     = 230e3           # V rms linea-linea
T_SIM    = 0.4             # s, igual que los otros eventos
FS_OUT   = 9600            # Hz de salida (160 muestras/ciclo; 4800 = 80 m/c de IEC 61850-9-2LE)
OVERS    = 10              # sobremuestreo interno (96 kHz)
T_EVENT  = 0.1             # s, instante de inicio del evento
SCC_MVA  = 6000.0          # nivel de cortocircuito en la barra
X_R      = 10.0
ANGULOS  = np.arange(0, 360, 15)          # rotacion del angulo de incepcion (grados, ref. seno fase A)
P_TRAIN  = [100e6, 200e6, 300e6]          # W en entrenamiento
F_ITER   = [1.33, 5.0, 12.0]              # Hz de la oscilacion por iteraciones
T_RAMPA  = [0.10, 0.25]                   # s de rampa reposo -> entrenamiento
FRAC_IDLE = 0.34           # P_reposo / P_entrenamiento (del dataset original: 3.97 / 11.69 kW)
ARM2      = 0.6            # 2.o armonico de la oscilacion respecto a su fundamental (dataset original)
HARM = {5: (-1, 0.035), 7: (+1, 0.025), 11: (-1, 0.015), 13: (+1, 0.010)}   # orden: (secuencia, pu de I1)
VT = (230000.0, 115.0)     # relacion TP para el .cfg
CT = (1000.0, 1.0)         # relacion TC para el .cfg
A_V, A_I = 8.0, 0.06       # V/cuenta y A/cuenta en el .dat
SEED = 2026
# --------------------------------------------------------------------------------

W0 = 2 * np.pi * F0
Z = V_LL**2 / (SCC_MVA * 1e6)
X_TH = Z * X_R / np.hypot(1, X_R); R_TH = X_TH / X_R; L_TH = X_TH / W0
VM = V_LL * np.sqrt(2 / 3)
A120 = np.exp(1j * 2 * np.pi / 3)


def simular(theta_deg, p_train, f_it, t_rampa, rng):
    fs = FS_OUT * OVERS
    n = int(round(T_SIM * fs)); t = np.arange(n) / fs
    # --- fuente: fase A = VM*sin(w t + phi0), con  w*T_EVENT + phi0 = theta ---
    phi0 = np.deg2rad(theta_deg) - W0 * T_EVENT
    x = W0 * t + phi0 - np.pi / 2
    e1 = VM * np.exp(1j * x)
    e = e1 + VM * (0.004 * np.exp(-1j * (5 * x + rng.uniform(0, 2 * np.pi)))
                   + 0.003 * np.exp(+1j * (7 * x + rng.uniform(0, 2 * np.pi))))   # distorsion de fondo
    # --- perfil de potencia ---
    p_tr = p_train * rng.uniform(0.97, 1.03)
    p_id = p_tr * FRAC_IDLE * rng.uniform(0.95, 1.05)
    prof = rng.uniform(0.06, 0.14)                     # profundidad de la oscilacion (pu de P_train)
    psi, psi2 = rng.uniform(0, 2 * np.pi, 2)
    pf = rng.uniform(0.95, 0.99)
    r = np.clip((t - T_EVENT) / t_rampa, 0, 1)
    k = int(0.010 * fs); r = np.convolve(np.pad(r, k, mode='edge'), np.ones(k) / k, 'same')[k:-k]
    tau = t - T_EVENT
    forma = (np.cos(2 * np.pi * f_it * tau + psi) + ARM2 * np.cos(4 * np.pi * f_it * tau + psi2)) / (1 + ARM2)
    ruido = sosfiltfilt(butter(4, 100, fs=fs, output='sos'), rng.standard_normal(n)) * 0.02   # ~0.1 % rms, < 100 Hz
    P = p_id + (p_tr - p_id) * r + p_tr * prof * r * forma + p_tr * ruido
    S = P * (1 + 1j * np.tan(np.arccos(pf)))            # factor de potencia en atraso
    # --- carga de potencia constante: iteracion sobre la componente fundamental ---
    # (marco dq sincronico; la derivada de la envolvente se limita a 200 Hz para que converja)
    rot = np.exp(1j * x); sos = butter(4, 200, fs=fs, output='sos')
    vdq = np.full(n, VM, complex)
    for _ in range(8):
        idq = np.conj(S) / (1.5 * np.conj(vdq))
        ilp = sosfiltfilt(sos, idq.real) + 1j * sosfiltfilt(sos, idq.imag)
        vdq = VM - (R_TH + 1j * X_TH) * idq - L_TH * np.gradient(ilp, 1 / fs)
    i1 = idq * rot
    # --- armonicos de corriente (mas altos en pu a carga baja, tipico de PFC) ---
    th1 = np.unwrap(np.angle(i1)); mag = np.abs(i1)
    esc = 1 + 0.8 * (1 - P / P.max())
    ih = sum(kh * esc * mag * np.exp(sec * 1j * (h * th1 + rng.uniform(0, 2 * np.pi)))
             for h, (sec, kh) in HARM.items())
    i = i1 + ih
    v = e - R_TH * i - L_TH * np.gradient(i, 1 / fs)
    v, i, t = v[::OVERS], i[::OVERS], t[::OVERS]
    abc = lambda s: np.stack([s.real, (s / A120).real, (s * A120).real], 1)
    V = abc(v) + rng.standard_normal((len(t), 3)) * VM * 0.001
    I = abc(i) + rng.standard_normal((len(t), 3)) * np.abs(i).max() * 0.002
    p3 = (V * I).sum(1)
    q3 = ((V[:, 1] - V[:, 2]) * I[:, 0] + (V[:, 2] - V[:, 0]) * I[:, 1] + (V[:, 0] - V[:, 1]) * I[:, 2]) / np.sqrt(3)
    meta = dict(P_train_MW=p_tr / 1e6, P_idle_MW=p_id / 1e6, prof_osc_pu=prof, fp=pf)
    return t, np.column_stack([V, I, p3, q3]), meta


def escribir_comtrade(carpeta, nombre, t, X):
    n = len(t)
    cfg = [f"SE_230kV,CARGA_IA,1999", "6,6A,0D"]
    for k, ch in enumerate(["VA", "VB", "VC"], 1):
        cfg.append(f"{k},{ch},{ch[1]},,V,{A_V},0,0,-32767,32767,{VT[0]},{VT[1]},P")
    for k, ch in enumerate(["IA", "IB", "IC"], 4):
        cfg.append(f"{k},{ch},{ch[1]},,A,{A_I},0,0,-32767,32767,{CT[0]},{CT[1]},P")
    cfg += [f"{F0:g}", "1", f"{FS_OUT},{n}", "01/01/2026,00:00:00.000000",
            f"01/01/2026,00:00:{T_EVENT:09.6f}", "ASCII", "1"]
    open(os.path.join(carpeta, nombre + ".cfg"), "w", newline="\r\n").write("\n".join(cfg) + "\n")
    q = np.column_stack([np.rint(X[:, :3] / A_V), np.rint(X[:, 3:6] / A_I)]).astype(int)
    assert np.abs(q).max() <= 32767
    us = np.rint(t * 1e6).astype(int)
    with open(os.path.join(carpeta, nombre + ".dat"), "w", newline="\r\n") as f:
        for k in range(n):
            f.write(f"{k+1},{us[k]}," + ",".join(map(str, q[k])) + "\n")


def main(out):
    os.makedirs(os.path.join(out, "comtrade"), exist_ok=True)
    rng = np.random.default_rng(SEED)
    filas, Xs = [], []
    for esc_id, (p, f, tr) in enumerate(itertools.product(P_TRAIN, F_ITER, T_RAMPA), 1):
        for th in ANGULOS:
            nombre = f"IA_E{esc_id:02d}_P{int(p/1e6)}MW_f{f:g}Hz_r{int(tr*1000)}ms_ang{int(th):03d}"
            t, X, meta = simular(th, p, f, tr, rng)
            escribir_comtrade(os.path.join(out, "comtrade"), nombre, t, X)
            Xs.append(X.astype(np.float32))
            filas.append(dict(caso=nombre, escenario=esc_id, angulo_deg=int(th), P_nominal_MW=p / 1e6,
                              f_iter_Hz=f, t_rampa_s=tr, **meta, clase="entrenamiento_IA"))
    df = pd.DataFrame(filas); df.to_csv(os.path.join(out, "casos.csv"), index=False)
    np.savez_compressed(os.path.join(out, "dataset_IA_230kV.npz"), X=np.stack(Xs), t=t,
                        canales=np.array(["Va_V", "Vb_V", "Vc_V", "Ia_A", "Ib_A", "Ic_A", "P_W", "Q_var"]),
                        casos=df.caso.values, angulo_deg=df.angulo_deg.values, fs=FS_OUT)
    print(len(df), "casos;", "R_th=%.3f ohm, L_th=%.2f mH" % (R_TH, L_TH * 1e3))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dataset_IA_230kV")
