"""Pegatinas: sobre hojas A4 ya impresas, etiqueta completa en PDF, o ZPL para Zebra."""
from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
from datetime import datetime
from pathlib import Path

from .config import Campo

A4 = (210.0, 297.0)  # mm


def dato_de(registro: dict, dato: str) -> str:
    """Valor a imprimir: 'codigo', 'fecha' (de registro) o el nombre de un campo."""
    if dato == "codigo":
        return str(registro.get("codigo") or "")
    if dato == "fecha":
        r = registro.get("registrado")
        return datetime.fromisoformat(r).strftime("%d/%m/%Y") if r else ""
    v = registro.get(dato)
    if dato == "toneladas" and v and str(v).replace(",", "").replace(".", "").isdigit():
        return f"{v} t"
    return "" if v is None else str(v)


# =============================================================================== hoja A4
def total_pegatinas(cfg_hoja: dict) -> int:
    return int(cfg_hoja["columnas"]) * int(cfg_hoja["filas"])


def _origen_pegatina(cfg_hoja: dict, posicion: int) -> tuple[float, float]:
    """Esquina superior izquierda (mm, desde arriba) de la pegatina nº `posicion` (1 = arriba izq.)."""
    i = posicion - 1
    col, fila = i % int(cfg_hoja["columnas"]), i // int(cfg_hoja["columnas"])
    x = cfg_hoja["margen_izquierdo_mm"] + cfg_hoja.get("ajuste_x_mm", 0) + col * cfg_hoja["ancho_mm"]
    y = cfg_hoja["margen_superior_mm"] + cfg_hoja.get("ajuste_y_mm", 0) + fila * cfg_hoja["alto_mm"]
    return x, y


def _texto_ajustado(c, texto: str, x_mm: float, y_mm: float, ancho_max_mm: float, fuente: str, tam: float) -> None:
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    while tam > 5 and stringWidth(texto, fuente, tam) > ancho_max_mm * mm:
        tam -= 0.5
    while texto and stringWidth(texto, fuente, tam) > ancho_max_mm * mm:
        texto = texto[:-2] + "…"
    c.setFont(fuente, tam)
    c.drawString(x_mm * mm, (A4[1] - y_mm) * mm, texto)


def crear_pdf_hoja(registros: list[dict], cfg_hoja: dict, posicion_inicial: int, ruta: str | Path) -> tuple[Path, int]:
    """Escribe cada registro en una pegatina de la hoja, empezando en `posicion_inicial`.

    Solo se imprimen los valores (los textos "Ref.:", "Depósito:"... ya vienen en la
    pegatina). Si no caben, sigue en otra página desde la pegatina 1.
    Devuelve la ruta del PDF y la siguiente pegatina libre.
    """
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    ruta = Path(ruta)
    total = total_pegatinas(cfg_hoja)
    pos = min(max(1, int(posicion_inicial)), total)
    c = canvas.Canvas(str(ruta), pagesize=(A4[0] * mm, A4[1] * mm))
    c.setTitle(", ".join(r.get("codigo", "") for r in registros))
    for k, registro in enumerate(registros):
        if k and pos == 1:
            c.showPage()
        ox, oy = _origen_pegatina(cfg_hoja, pos)
        for linea in cfg_hoja["lineas"]:
            valor = dato_de(registro, linea["dato"])
            if valor:
                ancho_max = cfg_hoja["ancho_mm"] - linea["x"] - 2
                _texto_ajustado(c, valor, ox + linea["x"], oy + linea["y"], ancho_max,
                                "Helvetica", float(cfg_hoja.get("tamano_letra", 10)))
        pos = pos % total + 1
    c.showPage()
    c.save()
    return ruta, pos


def crear_pdf_calibracion(cfg_hoja: dict, ruta: str | Path) -> Path:
    """Hoja de prueba: contorno de cada pegatina y valores de ejemplo en su sitio.

    Imprímela en papel normal, ponla encima de una hoja de pegatinas a contraluz y
    corrige ajuste_x_mm / ajuste_y_mm (o x, y de cada línea) en config.yaml.
    """
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    ejemplo = {"codigo": "26-0001", "deposito": "B1-59", "toneladas": "50,6", "variedad": "Arbequina",
               "almazara": "Almazara de ejemplo", "referencia": "26123456",
               "registrado": datetime.now().isoformat()}
    ruta = Path(ruta)
    c = canvas.Canvas(str(ruta), pagesize=(A4[0] * mm, A4[1] * mm))
    c.setTitle("Calibración de pegatinas")
    for pos in range(1, total_pegatinas(cfg_hoja) + 1):
        ox, oy = _origen_pegatina(cfg_hoja, pos)
        c.setStrokeGray(0.6)
        c.setLineWidth(0.3)
        c.rect(ox * mm, (A4[1] - oy - cfg_hoja["alto_mm"]) * mm, cfg_hoja["ancho_mm"] * mm, cfg_hoja["alto_mm"] * mm)
        c.setFont("Helvetica", 6)
        c.setFillGray(0.5)
        c.drawString((ox + 1.5) * mm, (A4[1] - oy - 4) * mm, f"pegatina {pos}")
        for linea in cfg_hoja["lineas"]:
            c.setFillGray(0.55)
            c.setFont("Helvetica", 7)
            c.drawString((ox + 3) * mm, (A4[1] - oy - linea["y"]) * mm, linea.get("texto", ""))
            c.setFillGray(0)
            _texto_ajustado(c, dato_de(ejemplo, linea["dato"]) or linea["dato"], ox + linea["x"], oy + linea["y"],
                            cfg_hoja["ancho_mm"] - linea["x"] - 2, "Helvetica", float(cfg_hoja.get("tamano_letra", 10)))
    c.showPage()
    c.save()
    return ruta


# =============================================================================== etiqueta completa
def _lineas(registro: dict, campos: list[Campo], mostrar: list[str]) -> list[tuple[str, str]]:
    por_nombre = {c.nombre: c for c in campos}
    out = []
    for n in mostrar:
        if n in por_nombre and registro.get(n):
            out.append((por_nombre[n].etiqueta, dato_de(registro, n)))
    return out


def crear_pdf_rollo(registro: dict, campos: list[Campo], cfg_rollo: dict, ruta: str | Path) -> Path:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import createBarcodeDrawing
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    ruta = Path(ruta)
    ancho, alto = cfg_rollo["ancho_mm"] * mm, cfg_rollo["alto_mm"] * mm
    c = canvas.Canvas(str(ruta), pagesize=(ancho, alto))
    c.setTitle(registro["codigo"])
    m = 2 * mm

    alto_barras = alto * 0.22
    barras = createBarcodeDrawing("Code128", value=registro["codigo"], barHeight=alto_barras,
                                  humanReadable=False, quiet=False)
    esc = min(1.0, (ancho - 2 * m) / barras.width)
    barras.scale(esc, 1)
    renderPDF.draw(barras, c, (ancho - barras.width * esc) / 2, alto - m - alto_barras)

    y = alto - m - alto_barras - 4.2 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(ancho / 2, y, registro["codigo"])

    lineas = _lineas(registro, campos, cfg_rollo["campos"])
    tam = max(5.0, min(8.5, (y - m) / max(1, len(lineas)) / mm * 2.6))
    for etiqueta, valor in lineas:
        y -= tam * 1.25
        if y < m:
            break
        texto_et = f"{etiqueta}: "
        c.setFont("Helvetica-Bold", tam)
        c.drawString(m, y, texto_et)
        x = m + stringWidth(texto_et, "Helvetica-Bold", tam)
        c.setFont("Helvetica", tam)
        while valor and stringWidth(valor, "Helvetica", tam) > ancho - m - x:
            valor = valor[:-2] + "…"
        c.drawString(x, y, valor)
    c.showPage()
    c.save()
    return ruta


def crear_zpl(registro: dict, campos: list[Campo], cfg_rollo: dict, cfg_zpl: dict) -> str:
    dpmm = int(cfg_zpl.get("dpmm", 8))
    ancho = int(cfg_rollo["ancho_mm"] * dpmm)
    alto = int(cfg_rollo["alto_mm"] * dpmm)
    m = 2 * dpmm

    def limpio(t: str) -> str:  # ^ y ~ son caracteres de control en ZPL
        return str(t).replace("^", " ").replace("~", " ")

    partes = ["^XA", "^CI28", f"^PW{ancho}", f"^LL{alto}"]
    alto_barras = int(alto * 0.22)
    partes += [f"^FO{m},{m}^BY2^BCN,{alto_barras},N,N,N^FD{limpio(registro['codigo'])}^FS"]
    y = m + alto_barras + dpmm
    partes += [f"^FO{m},{y}^A0N,{3 * dpmm},{3 * dpmm}^FD{limpio(registro['codigo'])}^FS"]
    y += 4 * dpmm
    tam = int(2.4 * dpmm)
    for etiqueta, valor in _lineas(registro, campos, cfg_rollo["campos"]):
        if y + tam > alto - m:
            break
        partes.append(f"^FO{m},{y}^A0N,{tam},{tam}^FB{ancho - 2 * m},1,0,L^FD{limpio(etiqueta)}: {limpio(valor)}^FS")
        y += int(tam * 1.2)
    partes.append("^XZ")
    return "\n".join(partes)


def enviar_zpl(zpl: str, ip: str, puerto: int = 9100, timeout: float = 5.0) -> None:
    with socket.create_connection((ip, int(puerto)), timeout=timeout) as s:
        s.sendall(zpl.encode("utf-8"))


# =============================================================================== impresión
def buscar_sumatra(configurado: str = "") -> str | None:
    candidatos = [configurado] if configurado else []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            candidatos.append(str(Path(base) / "SumatraPDF" / "SumatraPDF.exe"))
    candidatos.append(shutil.which("SumatraPDF") or "")
    return next((c for c in candidatos if c and Path(c).exists()), None)


def imprimir_pdf(ruta: Path, impresora: str = "", sumatra: str = "") -> None:
    ruta = Path(ruta).resolve()
    if platform.system() == "Windows":
        exe = buscar_sumatra(sumatra)
        if exe:  # a tamaño real y sin diálogos
            destino = ["-print-to", impresora] if impresora else ["-print-to-default"]
            subprocess.run([exe, *destino, "-print-settings", "noscale", "-silent", str(ruta)],
                           check=True, capture_output=True, timeout=60)
        else:  # programa de PDF predeterminado (revisa que imprima a "tamaño real")
            os.startfile(str(ruta), "print")  # type: ignore[attr-defined]
    else:  # macOS y Linux (CUPS)
        cmd = ["lp", "-o", "fit-to-page=false", "-o", "scaling=100"]
        cmd += (["-d", impresora] if impresora else []) + [str(ruta)]
        subprocess.run(cmd, check=True, capture_output=True)


def generar_e_imprimir(registros: list[dict], campos: list[Campo], cfg_et: dict, carpeta: Path,
                       imprimir: bool = True, posicion: int = 1) -> tuple[Path, int | None]:
    """Crea las pegatinas de uno o varios registros y, si se pide, las imprime.

    Devuelve la ruta del archivo creado y, en modo hoja, la siguiente pegatina libre.
    """
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    modo = cfg_et.get("modo", "hoja")
    nombre = registros[0]["codigo"] if len(registros) == 1 else f"{registros[0]['codigo']}_a_{registros[-1]['codigo']}"
    nombre = nombre.replace("/", "-")
    siguiente = None
    if modo == "hoja":
        ruta, siguiente = crear_pdf_hoja(registros, cfg_et["hoja"], posicion, carpeta / f"{nombre}.pdf")
    elif modo == "zpl":
        zpl = "\n".join(crear_zpl(r, campos, cfg_et["rollo"], cfg_et["zpl"]) for r in registros)
        ruta = carpeta / f"{nombre}.zpl"
        ruta.write_text(zpl, encoding="utf-8")
        if imprimir:
            enviar_zpl(zpl, cfg_et["zpl"]["ip"], cfg_et["zpl"].get("puerto", 9100))
        return ruta, None
    elif modo == "rollo":
        rutas = [crear_pdf_rollo(r, campos, cfg_et["rollo"], carpeta / f"{r['codigo']}.pdf") for r in registros]
        if imprimir:
            for r in rutas:
                imprimir_pdf(r, cfg_et.get("impresora", ""), cfg_et.get("sumatra", ""))
        return rutas[-1], None
    else:
        raise ValueError(f"etiqueta.modo desconocido: {modo!r} (usa hoja, rollo o zpl)")
    if imprimir:
        imprimir_pdf(ruta, cfg_et.get("impresora", ""), cfg_et.get("sumatra", ""))
    return ruta, siguiente
