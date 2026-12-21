import json
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from muestras import etiquetas
from muestras.almacen import Almacen
from muestras.config import cargar
from muestras.detector import Caja, Estabilizador, puntuacion, recortar
from muestras.extractor import (LectorGemini, Lectura, _ajustar_toneladas, _sin_encabezado, a_toneladas,
                                esquema_json, parsear_texto)


@pytest.fixture
def cfg():
    return cargar()


def cliente_falso(respuesta=None, error=None, registro=None):
    def generate_content(model, contents, config):
        if registro is not None:
            registro.append((model, contents, config))
        if error is not None:
            raise error(model) if callable(error) else error
        return SimpleNamespace(text=json.dumps(respuesta))

    return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))


# ----------------------------------------------------------------------------- configuración
def test_config_campos_de_la_empresa(cfg):
    assert [c.nombre for c in cfg["campos"]] == ["almazara", "deposito", "toneladas", "referencia", "variedad"]
    assert [c.nombre for c in cfg["campos"] if c.obligatorio] == ["almazara"]


# ----------------------------------------------------------------------------- cantidades
@pytest.mark.parametrize("texto,toneladas", [
    ("189.000 kg", "189"),          # etiqueta impresa: KG ACEITE APROXIM. 189.000
    ("189.000", "189"),             # sin unidad pero son miles -> kg
    ("50600.00 kg", "50,6"),        # etiqueta con QR: KILOS DISPONIBLES 50600.00
    ("50.000 Kg aprox.", "50"),     # escrito en la botella
    ("28 TN", "28"),                # "28 TN"
    ("28,5 t", "28,5"),
    ("1.250,5 kg", "1,25"),
    ("2 cisternas", "2 cisternas"),
    ("1 cisterna", "1 cisterna"),
    ("25", "25"),                   # número pequeño sin unidad -> toneladas
    ("sin datos", None),
])
def test_a_toneladas(texto, toneladas):
    assert a_toneladas(texto) == toneladas


def test_toneladas_la_calcula_el_codigo_y_avisa_si_no_cuadra():
    nombres = {"toneladas"}
    l = Lectura(valores={"toneladas": "50.6"}, cantidad_leida="50600.00 kg", dudosos=["toneladas"])
    _ajustar_toneladas(l, nombres)
    assert l.valores["toneladas"] == "50,6" and l.dudosos == []  # cuadra: no hace falta revisar
    l = Lectura(valores={"toneladas": "506"}, cantidad_leida="50600.00 kg")
    _ajustar_toneladas(l, nombres)
    assert l.valores["toneladas"] == "50,6" and l.dudosos == ["toneladas"]


@pytest.mark.parametrize("campo,entrada,salida", [
    ("deposito", "Depósito nº 10", "10"), ("deposito", "DEP.: 59", "59"), ("deposito", "Depósito 9", "9"),
    ("deposito", "B1-59", "B1-59"), ("referencia", "REF.: 26123456", "26123456"),
    ("referencia", "Lote número 261001", "261001"), ("referencia", "L2001E", "L2001E"),
    ("variedad", "Variedad: Picual", "Picual"), ("almazara", "SAT 1234 Almazara Ejemplo", "SAT 1234 Almazara Ejemplo"),
])
def test_quita_encabezados(campo, entrada, salida):
    assert _sin_encabezado(campo, entrada) == salida


# ----------------------------------------------------------------------------- lectura
def test_lector_gemini_varias_fotos(cfg):
    llamadas = []
    respuesta = {"almazara": "SAT 1234 ALMAZARA EJEMPLO", "deposito": "Depósito número 15",
                 "toneladas": "189", "referencia": "LOTE NUMERO 261001", "variedad": None,
                 "cantidad_leida": "189.000", "dudosos": ["toneladas", "inventado"], "texto_completo": "..."}
    lector = LectorGemini(cfg, cliente=cliente_falso(respuesta, registro=llamadas))
    l = lector.leer([np.zeros((100, 80, 3), np.uint8), np.zeros((100, 80, 3), np.uint8)])
    assert l.valores == {"almazara": "SAT 1234 ALMAZARA EJEMPLO", "deposito": "15", "toneladas": "189",
                         "referencia": "261001", "variedad": ""}
    assert l.dudosos == []
    _, contenido, config = llamadas[0]
    assert len(contenido) == 3 and "2 fotos de LA MISMA botella" in contenido[-1]
    assert "cantidad_leida" in config.response_json_schema["required"]


def test_esquema_admite_nulos(cfg):
    assert esquema_json(cfg["campos"])["properties"]["variedad"]["type"] == ["string", "null"]


def test_lector_gemini_reintenta_y_usa_reserva(cfg, monkeypatch):
    monkeypatch.setattr("muestras.extractor.time.sleep", lambda s: None)
    cfg["lectura"]["modelos_reserva"] = ["reserva"]
    cfg["lectura"]["lecturas"] = 1
    llamadas = []

    class Saturado(Exception):
        code = 503

    def generate_content(model, contents, config):
        llamadas.append(model)
        if model != "reserva":
            raise Saturado("high demand")
        return SimpleNamespace(text=json.dumps({"almazara": "A", "dudosos": [], "texto_completo": ""}))

    cliente = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    l = LectorGemini(cfg, cliente=cliente).leer(np.zeros((10, 10, 3), np.uint8))
    assert llamadas == [cfg["lectura"]["modelo_gemini"]] * 2 + ["reserva"]
    assert l.valores["almazara"] == "A"


def test_lector_gemini_no_reintenta_errores_de_clave(cfg):
    class ClaveMala(Exception):
        code = 400

    with pytest.raises(ClaveMala):
        LectorGemini(cfg, cliente=cliente_falso(error=ClaveMala("API key not valid"))).leer(
            np.zeros((10, 10, 3), np.uint8))


def test_parsear_texto_ocr(cfg):
    lineas = ["OLEOS EJEMPLO", "REF.: 26123456", "VARIEDAD: Diferentes variedades", "KILOS DISPONIBLES: 50600.00 kg",
              "DEP.: 59", "COOP: 5"]
    l = parsear_texto(lineas, cfg["campos"])
    assert l.valores["referencia"] == "26123456"
    assert l.valores["deposito"] == "59"
    assert l.valores["toneladas"] == "50,6"
    assert l.valores["variedad"] == "Diferentes variedades"
    assert l.dudosos == ["almazara"]  # el logo no lo saca el OCR: obligatorio y vacío


# ----------------------------------------------------------------------------- detección
def test_estabilizador_dispara_una_vez():
    e = Estabilizador(n=3, nitidez_minima=10, fotogramas_vacios_para_rearmar=2)
    caja = Caja(10, 10, 100, 100, 0.9, "bottle")
    assert [e.actualizar(caja, 50) for _ in range(10)].count(True) == 1
    e.reiniciar()
    assert not any(e.actualizar(caja, 1) for _ in range(10))  # foto movida
    e.reiniciar()
    [e.actualizar(caja, 50) for _ in range(5)]
    e.actualizar(None, 0), e.actualizar(None, 0)  # se retira la botella
    assert any(e.actualizar(caja, 50) for _ in range(5))


def test_prefiere_la_botella_centrada():
    fondo = Caja(0, 0, 400, 1000, 0.9, "bottle")         # botella del fondo, en la esquina
    delante = Caja(600, 300, 1000, 1500, 0.5, "bottle")  # la de primer plano, centrada
    assert puntuacion(delante, 1500, 2000) > puntuacion(fondo, 1500, 2000)


def test_recortar_respeta_bordes():
    img = np.zeros((100, 100, 3), np.uint8)
    assert recortar(img, Caja(0, 0, 50, 50, 1, "x"), 0.2).shape[:2] == (60, 60)
    assert recortar(img, None).shape == img.shape


# ----------------------------------------------------------------------------- almacén
def test_almacen_codigos_duplicados_y_exportacion(tmp_path, cfg):
    a = Almacen(tmp_path, cfg["campos"], "{aa}-{n:04d}", numero_inicial=6060)
    foto = np.full((50, 80, 3), 200, np.uint8)
    v = {"almazara": "Oleos Ejemplo", "deposito": "B1-59", "toneladas": "50,6", "referencia": "26123456"}
    r1 = a.registrar(v, foto, lectura_original=dict(v))
    r2 = a.registrar({**v, "referencia": "X"}, None, lectura_original={**v, "referencia": "Y"})
    aa = datetime.now().year % 100
    assert (r1["codigo"], r2["codigo"]) == (f"{aa:02d}-6060", f"{aa:02d}-6061")
    assert r1["corregido"] == 0 and r2["corregido"] == 1
    assert (tmp_path / r1["foto"]).exists()
    assert a.buscar_duplicado({"almazara": " oleos ejemplo", "referencia": "26123456"})["codigo"] == r1["codigo"]
    assert a.buscar_duplicado({"almazara": "Otra", "referencia": "26123456"}) is None

    csv = a.exportar_csv(tmp_path / "m.csv").read_text(encoding="utf-8-sig")
    assert csv.splitlines()[0].startswith("Ref. interna;Fecha registro;Almazara;Depósito;Toneladas")
    from openpyxl import load_workbook
    hoja = load_workbook(a.exportar_excel(tmp_path / "m.xlsx")).active
    assert hoja.max_row == 3 and hoja["C2"].value == "Oleos Ejemplo"


def test_almacen_numero_sigue_aunque_cambie_el_inicial(tmp_path, cfg):
    Almacen(tmp_path, cfg["campos"], numero_inicial=10).registrar({"almazara": "A"})
    r = Almacen(tmp_path, cfg["campos"], numero_inicial=1).registrar({"almazara": "B"})
    assert r["codigo"].endswith("-0011")


def test_almacen_ajustes_y_columnas_nuevas(tmp_path, cfg):
    Almacen(tmp_path, cfg["campos"][:2])
    a = Almacen(tmp_path, cfg["campos"])  # se añaden campos en config.yaml
    assert a.registrar({"almazara": "X", "variedad": "Picual"})["variedad"] == "Picual"
    assert a.ajuste("siguiente_pegatina", "1") == "1"
    a.poner_ajuste("siguiente_pegatina", 7)
    assert Almacen(tmp_path, cfg["campos"]).ajuste("siguiente_pegatina") == "7"


# ----------------------------------------------------------------------------- pegatinas
REG = {"codigo": "26-6060", "registrado": "2026-12-21T10:00:00", "almazara": "Oleos Ejemplo", "deposito": "B1-59",
       "toneladas": "50,6", "referencia": "26123456", "variedad": "Diferentes variedades"}


def _texto_pdf(ruta):
    from pypdf import PdfReader
    return [p.extract_text() for p in PdfReader(str(ruta)).pages]


def test_dato_de():
    assert etiquetas.dato_de(REG, "fecha") == "21/12/2026"
    assert etiquetas.dato_de(REG, "toneladas") == "50,6 t"
    assert etiquetas.dato_de({**REG, "toneladas": "2 cisternas"}, "toneladas") == "2 cisternas"
    assert etiquetas.dato_de(REG, "codigo") == "26-6060"


def test_hoja_posiciones_y_salto_de_pagina(tmp_path, cfg):
    hoja = cfg["etiqueta"]["hoja"]
    assert etiquetas.total_pegatinas(hoja) == 18
    assert etiquetas._origen_pegatina(hoja, 1) == (0, 0)
    assert etiquetas._origen_pegatina(hoja, 5) == (70, 49.5)       # fila 2, columna 2
    ruta, siguiente = etiquetas.crear_pdf_hoja([REG], hoja, 4, tmp_path / "a.pdf")
    assert siguiente == 5
    texto = _texto_pdf(ruta)
    assert len(texto) == 1 and "26-6060" in texto[0] and "B1-59" in texto[0] and "Oleos Ejemplo" not in texto[0]
    # 3 pegatinas empezando en la 17: 17, 18 y la 1 de una hoja nueva
    regs = [{**REG, "codigo": f"26-{n}"} for n in (1, 2, 3)]
    ruta, siguiente = etiquetas.crear_pdf_hoja(regs, hoja, 17, tmp_path / "b.pdf")
    assert siguiente == 2 and len(_texto_pdf(ruta)) == 2


def test_calibracion_rollo_y_zpl(tmp_path, cfg):
    assert etiquetas.crear_pdf_calibracion(cfg["etiqueta"]["hoja"], tmp_path / "c.pdf").read_bytes().startswith(b"%PDF")
    cfg_et = {**cfg["etiqueta"], "modo": "rollo"}
    ruta, sig = etiquetas.generar_e_imprimir([REG], cfg["campos"], cfg_et, tmp_path, imprimir=False)
    assert ruta.read_bytes().startswith(b"%PDF") and sig is None
    zpl = etiquetas.crear_zpl({**REG, "deposito": "1^2"}, cfg["campos"], cfg["etiqueta"]["rollo"], cfg["etiqueta"]["zpl"])
    assert zpl.startswith("^XA") and zpl.endswith("^XZ") and "^FD26-6060^FS" in zpl and "1 2" in zpl


def test_generar_en_modo_hoja(tmp_path, cfg):
    ruta, sig = etiquetas.generar_e_imprimir([REG], cfg["campos"], cfg["etiqueta"], tmp_path, imprimir=False, posicion=18)
    assert sig == 1 and ruta.name == "26-6060.pdf"


def test_dos_lecturas_marcan_lo_que_no_coincide(cfg):
    respuestas = iter([
        {"almazara": "Almazara Ejemplo", "deposito": "9", "referencia": "L2001E", "cantidad_leida": "28 TN",
         "dudosos": [], "texto_completo": ""},
        {"almazara": "ALMAZARA EJEMPLO", "deposito": "9", "referencia": "L207GE", "cantidad_leida": "28 tn",
         "dudosos": [], "texto_completo": ""},
    ])
    temperaturas = []

    def generate_content(model, contents, config):
        temperaturas.append(config.temperature)
        return SimpleNamespace(text=json.dumps(next(respuestas)))

    cfg["lectura"]["lecturas"] = 2
    l = LectorGemini(cfg, cliente=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))).leer(
        np.zeros((10, 10, 3), np.uint8))
    assert sorted(temperaturas) == [0.0, 1.0]
    assert l.dudosos == ["referencia"]  # mayúsculas distintas no cuentan; letras distintas sí
    assert l.valores["toneladas"] == "28"
