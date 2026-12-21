"""Lectura de los datos de la etiqueta: con Gemini (visión) o con OCR local."""
from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np

from .config import Campo


@dataclass
class Lectura:
    valores: dict[str, str]
    dudosos: list[str] = field(default_factory=list)   # campos que conviene revisar
    texto: str = ""                                     # texto leído en bruto
    cantidad_leida: str = ""                            # cantidad tal como aparece ("189.000 kg")
    error: str = ""


def _a_jpeg(imagen: np.ndarray, lado_max: int = 2000) -> bytes:
    h, w = imagen.shape[:2]
    escala = lado_max / max(h, w)
    if escala < 1:
        imagen = cv2.resize(imagen, (int(w * escala), int(h * escala)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", imagen, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("No se pudo codificar la imagen")
    return buf.tobytes()


# ---------------------------------------------------------------------------- cantidades

_KG = re.compile(r"k\s*g|kilo", re.IGNORECASE)
_TN = re.compile(r"\b(t|tn|tns|tm|ton|tons|tonelada|toneladas)\b\.?", re.IGNORECASE)
_CISTERNA = re.compile(r"cisterna", re.IGNORECASE)


def _numero(texto: str) -> float | None:
    """Número escrito a la española o a la inglesa: '189.000', '50600.00', '50.600', '28,5'."""
    m = re.search(r"\d[\d.,]*", texto)
    if not m:
        return None
    s = m.group(0).rstrip(".,")
    if "." in s and "," in s:  # el último separador es el decimal
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        mil = "." if dec == "," else ","
        s = s.replace(mil, "").replace(dec, ".")
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        if re.fullmatch(rf"\d{{1,3}}(\{sep}\d{{3}})+", s):  # 189.000 / 50.600 -> miles
            s = s.replace(sep, "")
        else:                                              # 50600.00 / 28,5 -> decimales
            s = s.replace(sep, ".")
    try:
        return float(s)
    except ValueError:
        return None


def _formato_es(x: float) -> str:
    texto = f"{x:.3f}".rstrip("0").rstrip(".")
    return texto.replace(".", ",")


def a_toneladas(texto: str | None) -> str | None:
    """Convierte la cantidad leída a toneladas (texto con coma decimal).

    '189.000 kg' -> '189'; '50600.00 kilos' -> '50,6'; '28 TN' -> '28';
    '2 cisternas' -> '2 cisternas'. Sin unidad: >= 1000 se toma como kg.
    Devuelve None si no hay número.
    """
    if not texto:
        return None
    n = _numero(texto)
    if n is None:
        return None
    if _CISTERNA.search(texto):
        return f"{_formato_es(n)} cisterna" + ("" if n == 1 else "s")
    if _KG.search(texto):
        return _formato_es(n / 1000)
    if _TN.search(texto):
        return _formato_es(n)
    return _formato_es(n / 1000 if n >= 1000 else n)


_PREFIJOS = {
    "deposito": r"dep[oó]sito|dep|tanque|n[uú]mero|n[ºo°]",
    "referencia": r"referencia|ref|lote|n[uú]mero|n[ºo°]",
    "variedad": r"variedad|var",
}


def _sin_encabezado(nombre: str, valor: str) -> str:
    """Quita la palabra del encabezado que a veces se cuela: 'Depósito nº 10' -> '10'."""
    patron = _PREFIJOS.get(nombre)
    if not patron:
        return valor
    rx = re.compile(rf"^(?:{patron})(?![A-Za-z0-9])\.?\s*[:.\-]?\s*", re.IGNORECASE)
    anterior = None
    while anterior != valor:
        anterior, valor = valor, rx.sub("", valor, count=1)
    return valor or anterior


def _limpiar(campos: list[Campo], valores: dict) -> dict[str, str]:
    out = {}
    for c in campos:
        v = valores.get(c.nombre)
        v = "" if v is None else " ".join(str(v).split())
        out[c.nombre] = _sin_encabezado(c.nombre, v)
    return out


def _ajustar_toneladas(lectura: Lectura, nombres: set[str]) -> None:
    """La conversión a toneladas la hace el código, no el modelo; si no cuadran, se marca."""
    if "toneladas" not in nombres or not lectura.cantidad_leida:
        return
    calculado = a_toneladas(lectura.cantidad_leida)
    if calculado is None:
        return
    propuesto = lectura.valores.get("toneladas", "")
    n_prop, n_calc = _numero(propuesto), _numero(calculado)
    no_cuadra = propuesto and (n_prop is None or n_calc is None or abs(n_prop - n_calc) > 0.01)
    if no_cuadra and "toneladas" not in lectura.dudosos:
        lectura.dudosos.append("toneladas")
    elif not no_cuadra and "toneladas" in lectura.dudosos and _sin_ambiguedad(lectura.cantidad_leida):
        lectura.dudosos.remove("toneladas")  # el modelo dudaba de la conversión, no de la lectura
    lectura.valores["toneladas"] = calculado


def _sin_ambiguedad(cantidad: str) -> bool:
    """Hay unidad explícita (o el número es tan grande que solo pueden ser kg)."""
    n = _numero(cantidad)
    return bool(_KG.search(cantidad) or _TN.search(cantidad) or _CISTERNA.search(cantidad)
                or (n is not None and n >= 10000))


# ---------------------------------------------------------------------------- Gemini

def esquema_json(campos: list[Campo]) -> dict:
    props = {c.nombre: {"type": ["string", "null"], "description": c.ayuda or c.etiqueta} for c in campos}
    props["cantidad_leida"] = {
        "type": ["string", "null"],
        "description": "La cantidad exactamente como aparece, con su unidad (p. ej. '189.000 kg', '28 TN').",
    }
    props["dudosos"] = {
        "type": "array",
        "items": {"type": "string", "enum": [c.nombre for c in campos]},
        "description": "Campos cuyo valor no se lee con claridad o se ha deducido.",
    }
    props["texto_completo"] = {"type": "string", "description": "Todo el texto de la botella principal."}
    requeridos = [*(c.nombre for c in campos), "cantidad_leida", "dudosos", "texto_completo"]
    return {"type": "object", "properties": props, "required": requeridos}


def instrucciones(campos: list[Campo], n_fotos: int = 1) -> str:
    lineas = "\n".join(f"- {c.nombre}: {c.ayuda or c.etiqueta}" for c in campos)
    fotos = ("Te paso una foto de una botella de muestra." if n_fotos == 1 else
             f"Te paso {n_fotos} fotos de LA MISMA botella desde distintos lados: la etiqueta da la "
             "vuelta a la botella y cada foto muestra una parte. Combínalas.")
    return (
        "Eres el auxiliar de registro de un corredor de aceite de oliva. Llegan muestras de aceite de "
        "distintas almazaras en botellas. La información puede venir en una etiqueta impresa, en una "
        "etiqueta impresa rellenada a mano, o escrita con rotulador directamente en el cristal "
        "(a menudo en vertical o girada).\n"
        f"{fotos}\n"
        "Lee SOLO la botella principal (la de primer plano, más grande y centrada). Ignora las botellas "
        "del fondo aunque tengan texto.\n\n"
        f"Campos:\n{lineas}\n\n"
        "Reglas:\n"
        "- Copia el texto tal como aparece; no corrijas nombres ni inventes datos.\n"
        "- Si un campo no aparece, devuelve null. Es normal que falten la referencia o la variedad.\n"
        "- En etiquetas tipo formulario, el valor a mano puede estar desplazado respecto a su "
        "encabezado: usa el sentido común (un depósito suele ser un número corto o un código como "
        "'B1-59'; una cantidad en kg suele tener miles; una referencia o lote suele ser un número "
        "largo o un código con letras).\n"
        "- Ignora direcciones, teléfonos, correos, registros sanitarios y códigos QR.\n"
        "- Si una letra o número es ambiguo (1/7, 0/O, 5/S, 6/G...), elige lo más probable y pon el "
        "campo en 'dudosos'. Pon también en 'dudosos' cualquier campo deducido y no leído."
    )


def _es_temporal(e: Exception) -> bool:
    """Errores de saturación o de red, que merece la pena reintentar."""
    codigo = getattr(e, "code", None) or getattr(e, "status_code", None)
    return codigo in (429, 500, 502, 503, 504) or isinstance(e, (ConnectionError, TimeoutError))


class LectorGemini:
    def __init__(self, cfg: dict, cliente=None):
        self.campos: list[Campo] = cfg["campos"]
        self.modelos = [cfg["lectura"]["modelo_gemini"], *cfg["lectura"].get("modelos_reserva", [])]
        self.lecturas = max(1, int(cfg["lectura"].get("lecturas", 2)))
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

    def leer(self, imagenes: np.ndarray | list[np.ndarray]) -> Lectura:
        """Lee las fotos. Con `lecturas` > 1 lee varias veces a la vez y marca como dudoso
        todo campo en el que las lecturas no coinciden (letra ambigua)."""
        from google.genai import types

        if isinstance(imagenes, np.ndarray):
            imagenes = [imagenes]
        contenido = [types.Part.from_bytes(data=_a_jpeg(im), mime_type="image/jpeg") for im in imagenes]
        contenido.append(instrucciones(self.campos, len(imagenes)))
        temperaturas = [0.0] + [1.0] * (self.lecturas - 1)  # las extra, con variación, para destapar dudas
        with ThreadPoolExecutor(max_workers=len(temperaturas)) as pool:
            futuros = [pool.submit(self._una_lectura, contenido, t) for t in temperaturas]
            resultados, errores = [], []
            for f in futuros:
                try:
                    resultados.append(f.result())
                except Exception as e:  # noqa: BLE001
                    errores.append(e)
        if not resultados:
            raise errores[0]
        principal = resultados[0]
        for otra in resultados[1:]:
            for c in self.campos:
                if _comparable(principal.valores[c.nombre]) != _comparable(otra.valores[c.nombre]) \
                        and c.nombre not in principal.dudosos:
                    principal.dudosos.append(c.nombre)
        return principal

    def _una_lectura(self, contenido: list, temperatura: float) -> Lectura:
        from google.genai import types

        config = types.GenerateContentConfig(
            temperature=temperatura,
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
        lectura = Lectura(
            valores=_limpiar(self.campos, datos),
            dudosos=[d for d in datos.get("dudosos") or [] if d in nombres],
            texto=datos.get("texto_completo") or "",
            cantidad_leida=(datos.get("cantidad_leida") or "").strip(),
        )
        _ajustar_toneladas(lectura, nombres)
        return lectura


def _comparable(valor: str) -> str:
    """Para comparar lecturas: sin mayúsculas, tildes, espacios ni puntuación."""
    import unicodedata

    v = unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", v)


# ---------------------------------------------------------------------------- OCR local

def parsear_texto(lineas: list[str], campos: list[Campo]) -> Lectura:
    """Reparte las líneas de OCR entre los campos usando los patrones de config.yaml.

    Admite "Etiqueta: valor" en la misma línea o la etiqueta en una línea y el valor
    en la siguiente.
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
    limpios = _limpiar(campos, valores)
    lectura = Lectura(valores=limpios, texto="\n".join(lineas))
    if "toneladas" in nombres and limpios.get("toneladas"):
        lectura.cantidad_leida = limpios["toneladas"]
        lectura.valores["toneladas"] = ""  # el valor lo pone la conversión
        _ajustar_toneladas(lectura, nombres)
        lectura.valores["toneladas"] = lectura.valores["toneladas"] or lectura.cantidad_leida
    lectura.dudosos += [c.nombre for c in campos if c.obligatorio and not lectura.valores[c.nombre]]
    return lectura


class LectorOCR:
    def __init__(self, cfg: dict):
        import easyocr  # opcional: pip install easyocr

        self.campos: list[Campo] = cfg["campos"]
        self.lector = easyocr.Reader(cfg["lectura"]["idiomas_ocr"], gpu=False, verbose=False)

    def leer(self, imagenes: np.ndarray | list[np.ndarray]) -> Lectura:
        if isinstance(imagenes, np.ndarray):
            imagenes = [imagenes]
        lineas: list[str] = []
        for im in imagenes:
            lineas += self.lector.readtext(im, detail=0, paragraph=False)
        return parsear_texto(lineas, self.campos)


def crear_lector(cfg: dict):
    motor = cfg["lectura"]["motor"].lower()
    if motor == "gemini":
        return LectorGemini(cfg)
    if motor == "ocr":
        return LectorOCR(cfg)
    raise ValueError(f"Motor de lectura desconocido: {motor!r} (usa 'gemini' u 'ocr')")
