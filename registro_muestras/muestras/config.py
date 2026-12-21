"""Carga de config.yaml con valores por defecto."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent

POR_DEFECTO: dict = {
    "camara": {"indice": 0, "ancho": 1920, "alto": 1080},
    "deteccion": {
        "modelo": "modelos/etiquetas.pt",
        "modelo_generico": "yolo11n.pt",
        "clases_genericas": [39],
        "confianza": 0.45,
        "fotogramas_estables": 12,
        "nitidez_minima": 60,
        "margen_recorte": 0.08,
    },
    "lectura": {"motor": "gemini", "modelo_gemini": "gemini-3.5-flash-lite", "modelos_reserva": [], "idiomas_ocr": ["es"]},
    "campos": [
        {"nombre": "almazara", "etiqueta": "Almazara", "obligatorio": True},
        {"nombre": "deposito", "etiqueta": "Depósito", "obligatorio": True},
        {"nombre": "referencia", "etiqueta": "Nº referencia", "obligatorio": True},
    ],
    "almacen": {"carpeta": "datos", "prefijo_codigo": "M", "avisar_duplicados": True},
    "etiqueta": {
        "ancho_mm": 62,
        "alto_mm": 40,
        "campos": ["almazara", "deposito", "referencia"],
        "formato": "pdf",
        "imprimir_automaticamente": True,
        "impresora": "",
        "zpl_ip": "192.168.1.50",
        "zpl_puerto": 9100,
        "zpl_dpmm": 8,
    },
}


@dataclass(frozen=True)
class Campo:
    nombre: str
    etiqueta: str
    obligatorio: bool = False
    ayuda: str = ""
    patron: str | None = None


def _mezclar(base: dict, encima: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (encima or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _mezclar(out[k], v)
        else:
            out[k] = v
    return out


def cargar(ruta: str | Path | None = None) -> dict:
    ruta = Path(ruta) if ruta else RAIZ / "config.yaml"
    datos = {}
    if ruta.exists():
        with open(ruta, encoding="utf-8") as f:
            datos = yaml.safe_load(f) or {}
    cfg = _mezclar(POR_DEFECTO, datos)
    cfg["campos"] = [Campo(**c) for c in cfg["campos"]]
    nombres = [c.nombre for c in cfg["campos"]]
    if len(set(nombres)) != len(nombres):
        raise ValueError("Hay campos repetidos en config.yaml")
    for n in nombres:
        if not n.isidentifier():
            raise ValueError(f"Nombre de campo no válido: {n!r} (solo letras, números y _)")
    return cfg


def ruta_relativa(p: str | Path) -> Path:
    """Rutas de config.yaml relativas a la carpeta del programa."""
    p = Path(p)
    return p if p.is_absolute() else RAIZ / p
