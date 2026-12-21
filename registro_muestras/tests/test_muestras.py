import json
from types import SimpleNamespace

import numpy as np
import pytest

from muestras import etiquetas
from muestras.almacen import Almacen
from muestras.config import cargar
from muestras.detector import Caja, Estabilizador, recortar
from muestras.extractor import LectorGemini, esquema_json, normalizar_fecha, parsear_texto


@pytest.fixture
def cfg():
    return cargar()


def test_config_carga_campos(cfg):
    nombres = [c.nombre for c in cfg["campos"]]
    assert nombres[:3] == ["almazara", "deposito", "referencia"]


@pytest.mark.parametrize("entrada,salida", [
    ("3/11/26", "03/11/2026"), ("03-11-2026", "03/11/2026"), ("Fecha 3.11.2026", "03/11/2026"), ("", "")])
def test_normalizar_fecha(entrada, salida):
    assert normalizar_fecha(entrada) == salida


def test_parsear_texto_ocr(cfg):
    lineas = ["ALMAZARA: San Isidro", "Depósito nº 12", "Ref. A-2034", "Fecha 3/11/26", "Variedad: Picual",
              "entregar a laboratorio"]
    l = parsear_texto(lineas, cfg["campos"])
    assert l.valores["almazara"] == "San Isidro"
    assert l.valores["deposito"] == "12"
    assert l.valores["referencia"] == "A-2034"
    assert l.valores["fecha_muestra"] == "03/11/2026"
    assert l.valores["producto"] == "Picual"
    assert l.valores["observaciones"] == "entregar a laboratorio"
    assert l.dudosos == []


def test_parsear_valor_en_linea_siguiente(cfg):
    l = parsear_texto(["Almazara", "La Purísima", "Referencia:", "778"], cfg["campos"])
    assert l.valores["almazara"] == "La Purísima"
    assert l.valores["referencia"] == "778"
    assert l.dudosos == ["deposito"]  # obligatorio y vacío


def test_lector_gemini_con_cliente_falso(cfg):
    capturado = {}

    def generate_content(model, contents, config):
        capturado["schema"] = config.response_json_schema
        return SimpleNamespace(text=json.dumps({
            "almazara": "Coop. Virgen del Rosario", "deposito": "D-7", "referencia": "4471",
            "fecha_muestra": "2-12-26", "producto": None, "observaciones": None,
            "dudosos": ["deposito", "inventado"], "texto_completo": "..."}))

    cliente = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    l = LectorGemini(cfg, cliente=cliente).leer(np.zeros((100, 200, 3), np.uint8))
    assert l.valores["almazara"] == "Coop. Virgen del Rosario"
    assert l.valores["fecha_muestra"] == "02/12/2026"
    assert l.valores["producto"] == ""
    assert l.dudosos == ["deposito"]
    assert set(capturado["schema"]["required"]) >= {"almazara", "deposito", "referencia"}


def test_esquema_admite_nulos(cfg):
    assert esquema_json(cfg["campos"])["properties"]["almazara"]["type"] == ["string", "null"]


def test_estabilizador_dispara_una_vez():
    e = Estabilizador(n=3, nitidez_minima=10, fotogramas_vacios_para_rearmar=2)
    caja = Caja(10, 10, 100, 100, 0.9, "etiqueta")
    disparos = [e.actualizar(caja, 50) for _ in range(10)]
    assert disparos.count(True) == 1
    # foto movida: no dispara
    e.reiniciar()
    assert not any(e.actualizar(caja, 1) for _ in range(10))
    # se retira la muestra y vuelve: dispara otra vez
    e.reiniciar()
    [e.actualizar(caja, 50) for _ in range(5)]
    e.actualizar(None, 0), e.actualizar(None, 0)
    assert any(e.actualizar(caja, 50) for _ in range(5))


def test_recortar_respeta_bordes():
    img = np.zeros((100, 100, 3), np.uint8)
    assert recortar(img, Caja(0, 0, 50, 50, 1, "x"), 0.2).shape[:2] == (60, 60)
    assert recortar(img, None).shape == img.shape


def test_almacen_codigos_duplicados_y_exportacion(tmp_path, cfg):
    a = Almacen(tmp_path, cfg["campos"], "M")
    foto = np.full((50, 80, 3), 200, np.uint8)
    v = {"almazara": "San Isidro", "deposito": "12", "referencia": "A-1"}
    r1 = a.registrar(v, foto, lectura_original=dict(v))
    r2 = a.registrar({**v, "referencia": "A-2"}, None, lectura_original={**v, "referencia": "A-7"})
    assert r1["codigo"].endswith("-00001") and r2["codigo"].endswith("-00002")
    assert r1["corregido"] == 0 and r2["corregido"] == 1
    assert (tmp_path / r1["foto"]).exists()
    assert a.buscar_duplicado({"almazara": " san isidro", "referencia": "a-1"})["codigo"] == r1["codigo"]
    assert a.buscar_duplicado({"almazara": "Otra", "referencia": "A-1"}) is None

    csv = a.exportar_csv(tmp_path / "m.csv").read_text(encoding="utf-8-sig")
    assert csv.splitlines()[0].startswith("Código;Fecha registro;Almazara")
    assert len(csv.splitlines()) == 3
    from openpyxl import load_workbook
    hoja = load_workbook(a.exportar_excel(tmp_path / "m.xlsx")).active
    assert hoja.max_row == 3 and hoja["C2"].value == "San Isidro"


def test_almacen_anade_columnas_nuevas(tmp_path, cfg):
    Almacen(tmp_path, cfg["campos"][:3])
    a = Almacen(tmp_path, cfg["campos"])  # se añaden campos en config.yaml
    r = a.registrar({"almazara": "X", "deposito": "1", "referencia": "2", "producto": "Picual"})
    assert r["producto"] == "Picual"


def test_etiqueta_pdf_y_zpl(tmp_path, cfg):
    reg = {"codigo": "M-2026-00001", "almazara": "Almazara de Prueba con un nombre muy largo que no cabe",
           "deposito": "12", "referencia": "A-1", "fecha_muestra": "03/11/2026"}
    ruta = etiquetas.generar_e_imprimir(reg, cfg["campos"], cfg["etiqueta"], tmp_path, imprimir=False)
    assert ruta.read_bytes().startswith(b"%PDF")
    zpl = etiquetas.crear_zpl({**reg, "deposito": "1^2"}, cfg["campos"], cfg["etiqueta"])
    assert zpl.startswith("^XA") and zpl.endswith("^XZ")
    assert "^FDM-2026-00001^FS" in zpl and "1 2" in zpl


def test_lector_gemini_reintenta_y_usa_reserva(cfg, monkeypatch):
    monkeypatch.setattr("muestras.extractor.time.sleep", lambda s: None)
    cfg["lectura"]["modelos_reserva"] = ["reserva"]
    llamadas = []

    class Saturado(Exception):
        code = 503

    def generate_content(model, contents, config):
        llamadas.append(model)
        if model != "reserva":
            raise Saturado("high demand")
        return SimpleNamespace(text=json.dumps({"almazara": "A", "deposito": "1", "referencia": "2",
                                                "dudosos": [], "texto_completo": ""}))

    cliente = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    l = LectorGemini(cfg, cliente=cliente).leer(np.zeros((10, 10, 3), np.uint8))
    assert llamadas == [cfg["lectura"]["modelo_gemini"]] * 2 + ["reserva"]
    assert l.valores["almazara"] == "A"


def test_lector_gemini_no_reintenta_errores_de_clave(cfg):
    class ClaveMala(Exception):
        code = 400

    def generate_content(model, contents, config):
        raise ClaveMala("API key not valid")

    cliente = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    with pytest.raises(ClaveMala):
        LectorGemini(cfg, cliente=cliente).leer(np.zeros((10, 10, 3), np.uint8))
