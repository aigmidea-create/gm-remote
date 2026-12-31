@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 gm_remote.py
  goto end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python gm_remote.py
  goto end
)
echo Python 3 non trovato. Scaricalo gratis da https://www.python.org/downloads/windows/
echo Durante l'installazione seleziona Add Python to PATH.
:end
pause
