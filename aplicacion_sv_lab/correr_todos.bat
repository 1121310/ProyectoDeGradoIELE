@echo off
cd /d "%~dp0"
set PY=C:\Program Files\Typhoon HIL Control Center 2026.3\python3_portable\python.exe
if not exist "%PY%" set PY=C:\Program Files\Typhoon HIL Control Center 2025.3\python3_portable\python.exe
set SEG=40
for %%C in (Regimen_CBpost_v01_ang160 CapBank_ang000 LoadTransfer_ang000 Recierre_ang000 IA_E01_P100MW_f1p33Hz_r100ms_ang000) do (
  echo.
  echo ===== %%C =====
  "%PY%" correr_hil_vivo.py %%C %SEG%
  timeout /t 8 /nobreak >nul
)
echo TODOS LOS CASOS TERMINADOS
pause
