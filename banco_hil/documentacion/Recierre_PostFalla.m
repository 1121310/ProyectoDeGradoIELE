%% RECIERRE POST-FALLA DE LINEA (tripolar y monopolar) - valores para ATPDraw
% Base: Paper A = Pacheco et al. (evento, Fig. 7) ; Paper B = Tovar Lozada et al. (ref. [3], sistema)
% Etiquetas: [PAPER A/B] = dado en el paper | [SUP] = supuesto | [CALC] = calculado
clc; clear;

%% 1. Simulacion
dT   = 1e-6;            % [PAPER A/B] 1 MHz
Tmax = 0.4;             % [PAPER A/B] 0,4 s
f    = 60;              % [PAPER B] 60 Hz
w    = 2*pi*f;          % [CALC]
a    = exp(1j*2*pi/3);  % [CALC] operador de fase

%% 2. Fuentes (RMS L-L) - extremo fuerte = izquierda, debil = derecha
Vs = 235e3; angS = 20;  % [PAPER B] Tabla I, fuente fuerte
Vw = 230e3; angW = 0;   % [PAPER B] Tabla I, fuente debil
Es = Vs/sqrt(3)*exp(1j*deg2rad(angS));   % [CALC] fasor fase-neutro RMS
Ew = Vw/sqrt(3)*exp(1j*deg2rad(angW));   % [CALC]
AmpS = Vs*sqrt(2/3);  AmpW = Vw*sqrt(2/3);  % [CALC] pico F-N que escribe ATP

%% 3. Equivalentes de red (LINEPI3S, 1 m, Xopt=0 -> L en mH)
% L en mH porque X/R = 10,000 exacto en las 4 parejas de la Tabla I
R0s = 0.385795; L0s = 10.234; R1s = 0.5228; L1s = 13.870;   % [PAPER B] fuerte
R0w = 1.7339;   L0w = 45.993; R1w = 2.35;   L1w = 62.336;   % [PAPER B] debil
Zs1 = R1s + 1j*w*L1s*1e-3;  Zs0 = R0s + 1j*w*L0s*1e-3;      % [CALC] ohm
Zw1 = R1w + 1j*w*L1w*1e-3;  Zw0 = R0w + 1j*w*L0w*1e-3;      % [CALC] ohm
Sccs = Vs^2/abs(Zs1)/1e6;   Sccw = Vw^2/abs(Zw1)/1e6;       % [CALC] MVA

%% 4. Linea: 2 LCC JMarti de 50 km (falla en el medio)
Ltot = 100;  Lt = 50;                % [PAPER B] 100 km, 2 tramos
% Valores por km obtenidos con Verify de la LCC (geometria [SUP]: 2xDrake, horizontal)
R1 = 0.0368; X1 = 0.373; C1 = 0.0118;   % [CALC] Verify, sec. + (ohm/km, uF/km)
R0 = 0.204;  X0 = 1.389; C0 = 0.0075;   % [CALC] Verify, sec. 0
ZL1 = (R1+1j*X1)*Lt;  ZL0 = (R0+1j*X0)*Lt;   % [CALC] por tramo
Zc1 = sqrt(X1/(w*C1*1e-6));                 % [CALC] imp. caracteristica sec. +
Qc  = Vs^2*w*C1*1e-6*Ltot/1e6;              % [CALC] Mvar de carga de la linea

%% 5. Falla y tiempos
Rf    = 5;      % [PAPER B] Rf en {0,5,50}; se toma 5 ohm
tf    = 0.05;   % [SUP] 3 ciclos de prefalla (3/60 s exactos -> 0 grados)
tTrip = 0.15;   % [PAPER B] despeje ~6 ciclos despues de la falla
tExt  = 0.20;   % [SUP] arco se extingue en el tiempo muerto (recierre exitoso)
tRC0  = 0.30;   % [SUP] tiempo muerto 150 ms (real 0,3-1 s; no cabe en 0,4 s)
dth   = 5;      % [PAPER A] angulo de insercion cada 5 grados (aplicado al recierre)
th    = 0:dth:355;              % [CALC] 72 casos
tRC   = tRC0 + th/(360*f);      % [CALC] t_rc = 0,30 + theta/21600

%% 6. Prefalla (se desprecia la C de la linea)
Zser = Zs1 + 2*ZL1 + Zw1;        % [CALC]
Ipre = (Es - Ew)/Zser;           % [CALC] corriente de fase A, fuerte -> debil
Vlin_s = Es - Zs1*Ipre;          % [CALC] tension lado linea, extremo fuerte
Vlin_w = Ew + Zw1*Ipre;          % [CALC] tension lado linea, extremo debil

%% 7. Falla AG en el punto medio (componentes simetricas)
Za1 = Zs1+ZL1;  Zb1 = Zw1+ZL1;  Za0 = Zs0+ZL0;  Zb0 = Zw0+ZL0;   % [CALC] ramas a cada lado
Zth1 = Za1*Zb1/(Za1+Zb1);  Zth0 = Za0*Zb0/(Za0+Zb0);           % [CALC] Thevenin en la falla
Vf   = Es - Za1*Ipre;                                          % [CALC] tension prefalla en la falla
If   = 3*Vf/(2*Zth1 + Zth0 + 3*Rf);                            % [CALC] corriente de falla
I1s = Ipre + If/3*Zb1/(Za1+Zb1);  I2s = If/3*Zb1/(Za1+Zb1);  I0s = If/3*Zb0/(Za0+Zb0); % [CALC] fuerte
I1w = -Ipre + If/3*Za1/(Za1+Zb1); I2w = If/3*Za1/(Za1+Zb1);  I0w = If/3*Za0/(Za0+Zb0); % [CALC] debil
Is_abc = [I1s+I2s+I0s, a^2*I1s+a*I2s+I0s, a*I1s+a^2*I2s+I0s];  % [CALC]
Iw_abc = [I1w+I2w+I0w, a^2*I1w+a*I2w+I0w, a*I1w+a^2*I2w+I0w];  % [CALC]
V1s = Es - Zs1*I1s;  V2s = -Zs1*I2s;  V0s = -Zs0*I0s;           % [CALC]
V1w = Ew - Zw1*I1w;  V2w = -Zw1*I2w;  V0w = -Zw0*I0w;           % [CALC]
Vs_abc = [V1s+V2s+V0s, a^2*V1s+a*V2s+V0s, a*V1s+a^2*V2s+V0s];   % [CALC]
Vw_abc = [V1w+V2w+V0w, a^2*V1w+a*V2w+V0w, a*V1w+a^2*V2w+V0w];   % [CALC]
Vb = Vs/sqrt(3);  Vbw = Vw/sqrt(3);                             % [CALC] bases pu

%% 8. IMPRESION: valores para ATPDraw
fprintf('===== ATP -> Settings =====\n');
fprintf('dT = %g s | Tmax = %g s | Xopt = 0 | Copt = 0 | Freq = %d Hz\n', dT, Tmax, f);
fprintf('\n===== Fuentes AC 3-ph (tipo 14, RMS L-L) =====\n');
fprintf('Fuerte (izq): Amp = %d V, f = %d Hz, Pha = %d deg  (ATP escribe %.3f V pico F-N)\n', Vs, f, angS, AmpS);
fprintf('Debil  (der): Amp = %d V, f = %d Hz, Pha = %d deg  (ATP escribe %.3f V pico F-N)\n', Vw, f, angW, AmpW);
fprintf('\n===== Equivalentes LINEPI3S (Length = 1 m) =====\n');
fprintf('Fuerte: R0=%g L0=%g C0=0 R+=%g L+=%g C+=0  -> Scc = %.0f MVA\n', R0s, L0s, R1s, L1s, Sccs);
fprintf('Debil : R0=%g L0=%g C0=0 R+=%g L+=%g C+=0  -> Scc = %.0f MVA\n', R0w, L0w, R1w, L1w, Sccw);
fprintf('\n===== LCC LT230 (x2, Length = %d km) =====\n', Lt);
fprintf('Model: Overhead, 3 ph, Transposed, Auto bundling, Skin, Segmented ground, Real transf.\n');
fprintf('       Metric, Rho = 100, Freq.init = 0.01, JMarti: 10 dec, 10 pts/dec, 6000 Hz, SS 60 Hz\n');
fprintf('Data : fases 1-3: Rin 0.52 Rout 1.407 R 0.0718 Horiz -8/0/8 Vtow 22 Vmid 12 Sep 45 NB 2\n');
fprintf('       guarda 0 : Rin 0 Rout 0.489 R 1.463 Horiz -5/5 Vtow 30 Vmid 22 NB 0\n');
fprintf('Verify: R1=%.4f X1=%.3f C1=%.4f | R0=%.3f X0=%.3f C0=%.4f -> Zc=%.0f ohm, Qc=%.1f Mvar\n', R1,X1,C1,R0,X0,C0,Zc1,Qc);
fprintf('\n===== Bloque de falla =====\n');
fprintf('TSWITCH fase A -> FCOM : T-cl = %.2f  T-op = %.2f  Imar = 0\n', tf, tExt);
fprintf('TSWITCH fase B, C -> FCOM y A-B, B-C, C-A : T-cl = 1  T-op = 2 (no operan)\n');
fprintf('RESISTOR FCOM -> tierra : R = %g ohm\n', Rf);
fprintf('\n===== Interruptores TSWITCH por extremo (TRIP // RC, mismos tiempos en ambos) =====\n');
fprintf('TRIPOLAR : TRIP  A/B/C: T-cl = -1          T-op = %.2f/%.2f/%.2f\n', tTrip, tTrip, tTrip);
fprintf('           RC    A/B/C: T-cl = t_rc (x3)   T-op = 1/1/1\n');
fprintf('MONOPOLAR: TRIP  A: T-cl = -1, T-op = %.2f | B, C: T-cl = -1, T-op = 1\n', tTrip);
fprintf('           RC    A: T-cl = t_rc, T-op = 1  | B, C: T-cl = 1,  T-op = 2\n');
fprintf('\n===== Barrido del recierre: t_rc = %.2f + theta/%d s =====\n', tRC0, 360*f);
fprintf('theta = %3d deg -> t_rc = %.6f s\n', [th; tRC]);

%% 9. IMPRESION: comprobacion esperada (fase A/B/C, RMS)
fprintf('\n===== Comprobacion (tripolar) - V lado linea en pu, I en A RMS =====\n');
fprintf('PREFALLA  : V fuerte = %.2f pu | V debil = %.2f pu | I = %.0f A (3 fases)\n', abs(Vlin_s)/Vb, abs(Vlin_w)/Vbw, abs(Ipre));
fprintf('FALLA AG  : V fuerte A/B/C = %.2f/%.2f/%.2f pu | V debil A/B/C = %.2f/%.2f/%.2f pu\n', abs(Vs_abc)/Vb, abs(Vw_abc)/Vbw);
fprintf('            I fuerte A/B/C = %.0f/%.0f/%.0f A | I debil A/B/C = %.0f/%.0f/%.0f A | If = %.0f A\n', abs(Is_abc), abs(Iw_abc), abs(If));
fprintf('T. MUERTO : I = 0 A | V fase A ~ 0 | B y C con carga atrapada (DC, depende del instante de apertura)\n');
fprintf('POST-RC   : igual a prefalla -> V = %.2f / %.2f pu, I = %.0f A\n', abs(Vlin_s)/Vb, abs(Vlin_w)/Vbw, abs(Ipre));
fprintf('Nota: se desprecia la C de la linea (%.1f Mvar); ATP la incluye.\n', Qc);
