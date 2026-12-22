#!/bin/bash
# Instalador para macOS. Uso: abre Terminal en esta carpeta y ejecuta  bash INSTALAR_MAC.command
cd "$(dirname "$0")" || exit 1
CARPETA="$(pwd)"

echo
echo " =================================================="
echo "    Instalando el Registro de muestras (Mac)"
echo "    (la primera vez tarda 5-10 minutos)"
echo " =================================================="
echo

fallo() { echo; echo " ERROR: $1"; echo " Haz una captura de esta ventana y mándala."; exit 1; }

# ------------------------------------------------------------------ 1. uv (gestor de Python)
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "[1/5] Instalando uv (gestiona Python)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh || fallo "no se pudo instalar uv"
  export PATH="$HOME/.local/bin:$PATH"
fi
command -v uv >/dev/null 2>&1 || fallo "uv no está disponible"
echo "[1/5] uv: $(uv --version)"

# ------------------------------------------------------------------ 2. Python + librerías
echo "[2/5] Instalando Python 3.12 y las librerías (YOLO, Gemini...)"
if [ ! -x .venv/bin/python ]; then
  uv venv --python 3.12 .venv || fallo "no se pudo crear el entorno de Python"
fi
uv pip install --python .venv/bin/python -r requirements.txt || fallo "falló la instalación de librerías (¿hay internet?)"
echo "      Descargando el modelo de YOLO..."
.venv/bin/python -c "from ultralytics import YOLO; YOLO('yolo11n.pt')" >/dev/null || fallo "no se pudo descargar el modelo de YOLO"

# ------------------------------------------------------------------ 3. Clave de Gemini
if [ ! -s .env ]; then
  echo
  echo "[3/5] Hace falta una clave de Gemini (gratis) para leer las etiquetas."
  echo "      Se abre la página de Google: inicia sesión, pulsa 'Create API key' y cópiala."
  open "https://aistudio.google.com/apikey" 2>/dev/null
  echo
  read -r -p "      Pega aquí la clave (Cmd+V) y pulsa Intro: " CLAVE
  CLAVE="$(echo "$CLAVE" | tr -d '[:space:]')"
  if [ -n "$CLAVE" ]; then
    echo "GEMINI_API_KEY=$CLAVE" > .env
    chmod 600 .env
  else
    echo "      No has pegado nada. Puedes ponerla luego en el archivo .env"
  fi
fi
[ -s .env ] && echo "[3/5] Clave de Gemini: OK"

# ------------------------------------------------------------------ 4. Acceso directo
echo "[4/5] Creando 'Registro de muestras' en el Escritorio..."
chmod +x ABRIR_MAC.command 2>/dev/null
ACCESO="$HOME/Desktop/Registro de muestras.command"
printf '#!/bin/bash\ncd "%s" && exec bash ABRIR_MAC.command\n' "$CARPETA" > "$ACCESO"
chmod +x "$ACCESO"

# ------------------------------------------------------------------ 5. Comprobación
echo "[5/5] Comprobando..."
.venv/bin/python -c "import cv2, tkinter, ultralytics, google.genai, reportlab, openpyxl, yaml; tkinter.Tcl(); print('      Todo correcto.')" \
  || fallo "algo no se instaló bien"

echo
echo " =================================================="
echo "    LISTO. Para abrirlo: doble clic en"
echo "    'Registro de muestras' del Escritorio,"
echo "    o aquí mismo:  bash ABRIR_MAC.command"
echo " =================================================="
echo
echo " La primera vez macOS preguntará si dejas usar la cámara: pulsa Permitir."
