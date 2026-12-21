"""Entrena YOLO para detectar las etiquetas de las muestras.

1. Haz fotos con:      python capturar_fotos.py
2. Etiqueta las fotos (dibuja una caja alrededor de cada etiqueta, clase "etiqueta")
   en Roboflow, CVAT o Label Studio y exporta en formato "YOLO" (YOLOv8/YOLO11).
   Descomprime la exportación en dataset/ (debe quedar dataset/data.yaml).
3. Entrena:            python entrenar.py --datos dataset/data.yaml
   El mejor modelo se copia a modelos/etiquetas.pt y escanear.py lo usa solo.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from muestras.config import RAIZ


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--datos", type=Path, default=RAIZ / "dataset" / "data.yaml")
    p.add_argument("--base", default="yolo11n.pt", help="modelo de partida (n = rápido, s = más preciso)")
    p.add_argument("--epocas", type=int, default=80)
    p.add_argument("--tam", type=int, default=640)
    p.add_argument("--dispositivo", default=None, help="'cpu', '0' (GPU NVIDIA) o 'mps' (Mac)")
    args = p.parse_args()
    if not args.datos.exists():
        raise SystemExit(f"No existe {args.datos}. Exporta el dataset en formato YOLO a la carpeta dataset/.")

    from ultralytics import YOLO

    modelo = YOLO(args.base)
    res = modelo.train(data=str(args.datos), epochs=args.epocas, imgsz=args.tam, device=args.dispositivo,
                       project=str(RAIZ / "entrenamientos"), name="etiquetas", patience=20,
                       degrees=10, fliplr=0.0)  # sin volteo horizontal: el texto no se lee al revés
    mejor = Path(res.save_dir) / "weights" / "best.pt"
    destino = RAIZ / "modelos" / "etiquetas.pt"
    destino.parent.mkdir(exist_ok=True)
    shutil.copy(mejor, destino)
    metricas = YOLO(str(destino)).val(data=str(args.datos), verbose=False)
    print(f"\nModelo guardado en {destino}")
    print(f"mAP50 = {metricas.box.map50:.3f}  (por encima de 0.9 funciona bien para esto)")


if __name__ == "__main__":
    main()
