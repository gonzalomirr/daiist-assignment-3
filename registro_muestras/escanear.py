"""Registro de muestras con cámara (o escáner) + YOLO + lectura automática de la etiqueta.

Uso:
    python escanear.py                    # cámara en vivo (la de config.yaml)
    python escanear.py --camara 1         # otra cámara
    python escanear.py --carpeta ENTRADA  # modo escáner: procesa cada imagen nueva de la carpeta
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from muestras.config import RAIZ, cargar


def cargar_env(ruta: Path) -> None:
    """Lee claves del archivo .env (p. ej. GEMINI_API_KEY) sin pisar las del sistema."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


def main() -> None:
    p = argparse.ArgumentParser(description="Registro de muestras")
    p.add_argument("--config", default=str(RAIZ / "config.yaml"))
    p.add_argument("--camara", type=int, help="índice de la cámara (sobrescribe config.yaml)")
    p.add_argument("--carpeta", type=Path, help="carpeta donde el escáner deja las imágenes")
    args = p.parse_args()

    cargar_env(RAIZ / ".env")
    cfg = cargar(args.config)
    if args.camara is not None:
        cfg["camara"]["indice"] = args.camara
    if args.carpeta:
        args.carpeta.mkdir(parents=True, exist_ok=True)

    from muestras.interfaz import App

    App(cfg, carpeta_entrada=args.carpeta.resolve() if args.carpeta else None, camara=args.camara).iniciar()


if __name__ == "__main__":
    main()
