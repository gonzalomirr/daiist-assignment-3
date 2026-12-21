@echo off
cd /d "%~dp0"
title Registro de muestras
if not exist ".venv\Scripts\python.exe" (
  echo Primero haz doble clic en INSTALAR.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" escanear.py %*
if errorlevel 1 (
  echo.
  echo El programa se cerro con un error. Haz una foto de esta ventana y mandala.
  pause
)
