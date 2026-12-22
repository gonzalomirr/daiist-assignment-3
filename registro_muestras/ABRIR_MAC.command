#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Primero instala:  bash INSTALAR_MAC.command"
  exit 1
fi
.venv/bin/python escanear.py "$@"
