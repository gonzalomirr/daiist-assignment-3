"""Hace fotos para entrenar YOLO: pulsa ESPACIO para guardar, Q para salir.

Consejo: 150-300 fotos de muestras reales, con distintas posiciones, luz, fondos,
etiquetas impresas y escritas a mano. Incluye también algunas fotos sin muestra.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import cv2

from muestras.config import RAIZ, cargar


def main() -> None:
    cfg = cargar()
    p = argparse.ArgumentParser()
    p.add_argument("--camara", type=int, default=cfg["camara"]["indice"])
    p.add_argument("--salida", type=Path, default=RAIZ / "dataset" / "fotos")
    args = p.parse_args()
    args.salida.mkdir(parents=True, exist_ok=True)

    cam = cv2.VideoCapture(args.camara)
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, cfg["camara"]["ancho"])
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg["camara"]["alto"])
    n = len(list(args.salida.glob("*.jpg")))
    while True:
        ok, frame = cam.read()
        if not ok:
            print("No llega imagen de la cámara.")
            break
        vista = frame.copy()
        cv2.putText(vista, f"Fotos: {n}  [ESPACIO] guardar  [Q] salir", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        cv2.imshow("Capturar fotos para entrenar", vista)
        tecla = cv2.waitKey(1) & 0xFF
        if tecla == ord(" "):
            ruta = args.salida / f"{datetime.now():%Y%m%d_%H%M%S_%f}.jpg"
            cv2.imwrite(str(ruta), frame)
            n += 1
        elif tecla in (ord("q"), 27):
            break
    cam.release()
    cv2.destroyAllWindows()
    print(f"{n} fotos en {args.salida}")


if __name__ == "__main__":
    main()
