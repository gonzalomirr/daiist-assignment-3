@echo off
setlocal
cd /d "%~dp0"
title Instalando Registro de muestras
echo.
echo  ==================================================
echo     Instalando el Registro de muestras
echo     (la primera vez tarda 5-10 minutos)
echo  ==================================================
echo.

rem ---------------------------------------------------------------- 1. Python
set "PYEXE="
py -3.12 -c "import sys" >nul 2>nul
if not errorlevel 1 for /f "delims=" %%i in ('py -3.12 -c "import sys;print(sys.executable)"') do set "PYEXE=%%i"
if defined PYEXE goto python_ok
python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 for /f "delims=" %%i in ('python -c "import sys;print(sys.executable)"') do set "PYEXE=%%i"
if defined PYEXE goto python_ok

echo [1/5] Python no esta instalado. Instalandolo...
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PYEXE%" goto python_ok
echo.
echo  No se pudo instalar Python automaticamente.
echo  Instalalo desde https://www.python.org/downloads/ marcando
echo  "Add Python to PATH" y vuelve a hacer doble clic en INSTALAR.bat
start "" https://www.python.org/downloads/
pause
exit /b 1

:python_ok
echo [1/5] Python: %PYEXE%

rem ---------------------------------------------------------------- 2. Librerias
echo [2/5] Instalando librerias (YOLO, Gemini, etc.)...
if not exist ".venv\Scripts\python.exe" "%PYEXE%" -m venv .venv
if not exist ".venv\Scripts\python.exe" (
  echo  No se pudo crear el entorno de Python.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo  Fallo la instalacion de librerias. Revisa la conexion a internet y vuelve a ejecutar INSTALAR.bat
  pause
  exit /b 1
)
echo  Descargando el modelo de YOLO...
".venv\Scripts\python.exe" -c "from ultralytics import YOLO; YOLO('yolo11n.pt')"

rem ---------------------------------------------------------------- 3. Impresion a tamano real
echo [3/5] Instalando SumatraPDF (para imprimir las pegatinas a tamano real)...
winget install -e --id SumatraPDF.SumatraPDF --scope user --accept-package-agreements --accept-source-agreements >nul 2>nul
if errorlevel 1 echo  (No se pudo instalar SumatraPDF; se imprimira con el lector de PDF predeterminado.)

rem ---------------------------------------------------------------- 4. Clave de Gemini
if exist ".env" goto clave_ok
echo.
echo [4/5] Hace falta una clave de Gemini (gratis) para leer las etiquetas.
echo  Se va a abrir la pagina de Google: inicia sesion, pulsa "Create API key"
echo  y copia la clave.
start "" https://aistudio.google.com/apikey
echo.
set "CLAVE="
set /p "CLAVE=  Pega aqui la clave (clic derecho = pegar) y pulsa Intro: "
if "%CLAVE%"=="" (
  echo  No has pegado nada. Puedes ponerla luego en el archivo .env
  goto clave_fin
)
> ".env" echo GEMINI_API_KEY=%CLAVE%
:clave_ok
echo [4/5] Clave de Gemini: OK
:clave_fin

rem ---------------------------------------------------------------- 5. Acceso directo
echo [5/5] Creando el acceso directo en el escritorio...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Registro de muestras.lnk'); $s.TargetPath='%~dp0ABRIR.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%SystemRoot%\System32\imageres.dll,72'; $s.Save()"

echo.
echo  Comprobando la instalacion...
".venv\Scripts\python.exe" -c "import cv2, tkinter, ultralytics, google.genai, reportlab, openpyxl, yaml; print('  Todo correcto.')"
if errorlevel 1 (
  echo  Algo no se instalo bien. Haz una foto de esta ventana y mandala.
  pause
  exit /b 1
)
echo.
echo  ==================================================
echo     LISTO. Abre "Registro de muestras" desde el
echo     escritorio (o doble clic en ABRIR.bat).
echo  ==================================================
echo.
pause
