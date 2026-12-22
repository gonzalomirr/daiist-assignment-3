#!/bin/bash
# Descarga la última versión del programa y la copia encima de esta carpeta,
# conservando .env (clave), .venv (Python instalado) y datos/ (muestras).
set -e
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
cd "$(dirname "$0")"
URL="https://codeload.github.com/gonzalomirr/daiist-assignment-3/tar.gz/refs/heads/claude/amazing-edison-wrgugy"
TMP="$(mktemp -d)"
echo "Descargando la última versión…"
curl -fsSL "$URL" | tar xz -C "$TMP"
NUEVO="$(echo "$TMP"/*/registro_muestras)"
(cd "$NUEVO" && tar cf - --exclude ./.env --exclude ./.venv --exclude ./datos --exclude ./modelos .) | tar xf -
chmod +x ./*.command
rm -rf "$TMP"
if [ -x .venv/bin/python ]; then
  echo "Comprobando librerías…"
  (command -v uv >/dev/null && uv pip install -q --python .venv/bin/python -r requirements.txt) \
    || .venv/bin/python -m pip install -q -r requirements.txt || true
fi
echo ""
echo "Actualizado. Ábrelo con ABRIR_MAC.command (o el acceso del Escritorio)."
