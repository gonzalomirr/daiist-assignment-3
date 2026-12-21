"""Genera la hoja de calibración de las pegatinas (datos/calibracion.pdf).

1. Imprímela en papel normal, a tamaño real (sin "ajustar a la página").
2. Ponla encima de una hoja de pegatinas, a contraluz (contra una ventana).
3. Si los valores no caen en su hueco, corrige en config.yaml:
   - etiqueta.hoja.ajuste_x_mm / ajuste_y_mm  -> mueve todo (positivo = derecha / abajo)
   - x, y de cada línea                         -> mueve un dato dentro de la pegatina
4. Vuelve a ejecutar este script hasta que cuadre.
"""
from __future__ import annotations

from muestras.config import cargar, ruta_relativa
from muestras.etiquetas import crear_pdf_calibracion


def main() -> None:
    cfg = cargar()
    carpeta = ruta_relativa(cfg["almacen"]["carpeta"])
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = crear_pdf_calibracion(cfg["etiqueta"]["hoja"], carpeta / "calibracion.pdf")
    print(f"Hoja de calibración: {ruta}")


if __name__ == "__main__":
    main()
