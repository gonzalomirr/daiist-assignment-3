"""Lectura de los datos de la etiqueta: con Gemini (visión) o con OCR local."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from .config import Campo


@dataclass
class Lectura:
    valores: dict[str, str]
    dudosos: list[str] = field(default_factory=list)   # campos que conviene revisar
    texto: str = ""                                     # texto leído en bruto
    error: str = ""


def _a_jpeg(imagen: np.ndarray, lado_max: int = 1600) -> bytes:
    h, w = imagen.shape[:2]
    escala = lado_max / max(h, w)
    if escala < 1:
        imagen = cv2.resize(imagen, (int(w * escala), int(h * escala)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", imagen, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("No se pudo codificar la imagen")
    return buf.tobytes()


def normalizar_fecha(texto: str) -> str:
    m = re.search(r"(\d{1,2})\s*[/\-\.]\s*(\d{1,2})\s*[/\-\.]\s*(\d{2,4})", texto or "")
    if not m:
        return (texto or "").strip()
    d, mes, a = m.groups()
    if len(a) == 2:
        a = "20" + a
    return f"{int(d):02d}/{int(mes):02d}/{a}"


def _limpiar(campos: list[Campo], valores: dict) -> dict[str, str]:
    out = {}
    for c in campos:
        v = valores.get(c.nombre)
        v = "" if v is None else str(v).strip()
        if v and c.nombre.startswith("fecha"):
            v = normalizar_fecha(v)
        out[c.nombre] = v
    return out


# ---------------------------------------------------------------------------- Gemini

def esquema_json(campos: list[Campo]) -> dict:
    props = {c.nombre: {"type": ["string", "null"], "description": c.ayuda or c.etiqueta} for c in campos}
    props["dudosos"] = {
        "type": "array",
        "items": {"type": "string", "enum": [c.nombre for c in campos]},
        "description": "Campos cuyo valor no se lee con claridad o se ha deducido.",
    }
    props["texto_completo"] = {"type": "string", "description": "Todo el texto visible, línea a línea."}
    return {"type": "object", "properties": props, "required": [*(c.nombre for c in campos), "dudosos", "texto_completo"]}


def instrucciones(campos: list[Campo]) -> str:
    lineas = "\n".join(f"- {c.nombre}: {c.ayuda or c.etiqueta}" for c in campos)
    return (
        "Eres el auxiliar de registro de un laboratorio que recibe muestras de aceite y aceituna "
        "de almazaras. La foto muestra la etiqueta (impresa o escrita a mano) de una muestra.\n"
        "Extrae estos campos:\n"
        f"{lineas}\n\n"
        "Reglas:\n"
        "- Copia el texto tal como aparece; no corrijas nombres ni inventes datos.\n"
        "- Si un campo no aparece en la etiqueta, devuelve null.\n"
        "- Si una letra o número es ambiguo (1/7, 0/O, 5/S...), elige lo más probable y pon el "
        "campo en 'dudosos'.\n"
        "- Fechas en formato DD/MM/AAAA."
    )


def _es_temporal(e: Exception) -> bool:
    """Errores de saturación o de red, que merece la pena reintentar."""
    codigo = getattr(e, "code", None) or getattr(e, "status_code", None)
    return codigo in (429, 500, 502, 503, 504) or isinstance(e, (ConnectionError, TimeoutError))


class LectorGemini:
    def __init__(self, cfg: dict, cliente=None):
        self.campos: list[Campo] = cfg["campos"]
        self.modelos = [cfg["lectura"]["modelo_gemini"], *cfg["lectura"].get("modelos_reserva", [])]
        if cliente is None:
            from google import genai

            clave = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
            if not clave:
                raise RuntimeError(
                    "Falta la clave de Gemini. Crea un archivo .env con GEMINI_API_KEY=... "
                    "(ver README) o cambia lectura.motor a 'ocr' en config.yaml."
                )
            cliente = genai.Client(api_key=clave)
        self.cliente = cliente

    def leer(self, imagen: np.ndarray) -> Lectura:
        from google.genai import types

        contenido = [types.Part.from_bytes(data=_a_jpeg(imagen), mime_type="image/jpeg"),
                     instrucciones(self.campos)]
        config = types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=esquema_json(self.campos),
        )
        ultimo_error: Exception | None = None
        for modelo in self.modelos:
            for intento in range(2):
                try:
                    resp = self.cliente.models.generate_content(model=modelo, contents=contenido, config=config)
                    datos = json.loads(resp.text)
                    break
                except Exception as e:  # noqa: BLE001
                    ultimo_error = e
                    if not _es_temporal(e):
                        raise
                    time.sleep(1.5 * (intento + 1))
            else:
                continue
            break
        else:
            raise RuntimeError(f"Gemini no responde ahora mismo ({ultimo_error})")
        nombres = {c.nombre for c in self.campos}
        return Lectura(
            valores=_limpiar(self.campos, datos),
            dudosos=[d for d in datos.get("dudosos") or [] if d in nombres],
            texto=datos.get("texto_completo") or "",
        )


# ---------------------------------------------------------------------------- OCR local

def parsear_texto(lineas: list[str], campos: list[Campo]) -> Lectura:
    """Reparte las líneas de OCR entre los campos usando los patrones de config.yaml.

    Admite "Etiqueta: valor" en la misma línea o la etiqueta en una línea y el valor
    en la siguiente. Las líneas sin usar van a 'observaciones' si existe ese campo.
    """
    lineas = [l.strip() for l in lineas if l and l.strip()]
    valores: dict[str, str] = {}
    usadas: set[int] = set()
    for c in campos:
        if not c.patron:
            continue
        rx = re.compile(c.patron, re.IGNORECASE)
        for i, linea in enumerate(lineas):
            if i in usadas:
                continue
            m = rx.search(linea)
            if not m:
                continue
            valor = (m.group(1) if m.groups() else m.group(0)) or ""
            valor = valor.strip(" :-")
            usadas.add(i)
            if not valor and i + 1 < len(lineas) and i + 1 not in usadas:
                valor = lineas[i + 1]
                usadas.add(i + 1)
            if valor:
                valores[c.nombre] = valor
                break
    nombres = {c.nombre for c in campos}
    if "observaciones" in nombres and "observaciones" not in valores:
        resto = [l for i, l in enumerate(lineas) if i not in usadas and len(l) > 2]
        if resto:
            valores["observaciones"] = " | ".join(resto)
    limpios = _limpiar(campos, valores)
    dudosos = [c.nombre for c in campos if c.obligatorio and not limpios[c.nombre]]
    return Lectura(valores=limpios, dudosos=dudosos, texto="\n".join(lineas))


class LectorOCR:
    def __init__(self, cfg: dict):
        import easyocr  # opcional: pip install easyocr

        self.campos: list[Campo] = cfg["campos"]
        self.lector = easyocr.Reader(cfg["lectura"]["idiomas_ocr"], gpu=False, verbose=False)

    def leer(self, imagen: np.ndarray) -> Lectura:
        lineas = self.lector.readtext(imagen, detail=0, paragraph=False)
        return parsear_texto(lineas, self.campos)


def crear_lector(cfg: dict):
    motor = cfg["lectura"]["motor"].lower()
    if motor == "gemini":
        return LectorGemini(cfg)
    if motor == "ocr":
        return LectorOCR(cfg)
    raise ValueError(f"Motor de lectura desconocido: {motor!r} (usa 'gemini' u 'ocr')")
