@echo off
cd /d "%~dp0"
set CASO=%1
if "%CASO%"=="" set CASO=CapBank_ang000
set SEG=%2
if "%SEG%"=="" set SEG=120
set PY=
for %%V in (2026.3 2025.3) do if exist "C:\Program Files\Typhoon HIL Control Center %%V\python3_portable\python.exe" if not defined PY set PY="C:\Program Files\Typhoon HIL Control Center %%V\python3_portable\python.exe"
if not defined PY (echo No encuentro el Python de Typhoon HIL Control Center & pause & exit /b 1)
echo Usando %PY%
%PY% correr_hil_vivo.py %CASO% %SEG%
pause
