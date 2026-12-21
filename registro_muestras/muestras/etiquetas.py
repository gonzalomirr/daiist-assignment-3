"""Etiquetas: PDF (cualquier impresora) o ZPL (impresoras Zebra por red)."""
from __future__ import annotations

import os
import platform
import socket
import subprocess
from pathlib import Path

from .config import Campo


def _lineas(registro: dict, campos: list[Campo], mostrar: list[str]) -> list[tuple[str, str]]:
    por_nombre = {c.nombre: c for c in campos}
    out = []
    for n in mostrar:
        if n in por_nombre and registro.get(n):
            out.append((por_nombre[n].etiqueta, str(registro[n])))
    return out


def crear_pdf(registro: dict, campos: list[Campo], cfg_etiqueta: dict, ruta: str | Path) -> Path:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import createBarcodeDrawing
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    ruta = Path(ruta)
    ancho, alto = cfg_etiqueta["ancho_mm"] * mm, cfg_etiqueta["alto_mm"] * mm
    c = canvas.Canvas(str(ruta), pagesize=(ancho, alto))
    c.setTitle(registro["codigo"])
    m = 2 * mm

    # Código de barras con el código interno (lo lee cualquier lector de mano)
    alto_barras = alto * 0.28
    barras = createBarcodeDrawing("Code128", value=registro["codigo"], barHeight=alto_barras,
                                  humanReadable=False, quiet=False)
    esc = min(1.0, (ancho - 2 * m) / barras.width)
    barras.scale(esc, 1)
    renderPDF.draw(barras, c, (ancho - barras.width * esc) / 2, alto - m - alto_barras)

    y = alto - m - alto_barras - 4.2 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(ancho / 2, y, registro["codigo"])

    lineas = _lineas(registro, campos, cfg_etiqueta["campos"])
    hueco = y - m
    tam = max(5.0, min(8.5, hueco / max(1, len(lineas)) / mm * 2.6))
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


def crear_zpl(registro: dict, campos: list[Campo], cfg_etiqueta: dict) -> str:
    dpmm = int(cfg_etiqueta.get("zpl_dpmm", 8))
    ancho = int(cfg_etiqueta["ancho_mm"] * dpmm)
    alto = int(cfg_etiqueta["alto_mm"] * dpmm)
    m = 2 * dpmm

    def limpio(t: str) -> str:  # ^ y ~ son caracteres de control en ZPL
        return str(t).replace("^", " ").replace("~", " ")

    partes = ["^XA", "^CI28", f"^PW{ancho}", f"^LL{alto}"]
    alto_barras = int(alto * 0.25)
    partes += [f"^FO{m},{m}^BY2^BCN,{alto_barras},N,N,N^FD{limpio(registro['codigo'])}^FS"]
    y = m + alto_barras + dpmm
    partes += [f"^FO{m},{y}^A0N,{3 * dpmm},{3 * dpmm}^FD{limpio(registro['codigo'])}^FS"]
    y += 4 * dpmm
    lineas = _lineas(registro, campos, cfg_etiqueta["campos"])
    tam = int(2.4 * dpmm)
    for etiqueta, valor in lineas:
        if y + tam > alto - m:
            break
        partes.append(f"^FO{m},{y}^A0N,{tam},{tam}^FB{ancho - 2 * m},1,0,L^FD{limpio(etiqueta)}: {limpio(valor)}^FS")
        y += int(tam * 1.2)
    partes.append("^XZ")
    return "\n".join(partes)


def enviar_zpl(zpl: str, ip: str, puerto: int = 9100, timeout: float = 5.0) -> None:
    with socket.create_connection((ip, int(puerto)), timeout=timeout) as s:
        s.sendall(zpl.encode("utf-8"))


def imprimir_pdf(ruta: Path, impresora: str = "") -> None:
    ruta = Path(ruta).resolve()
    sistema = platform.system()
    if sistema == "Windows":
        if impresora:
            # Requiere SumatraPDF o similar para elegir impresora; si no, usa la predeterminada.
            os.startfile(str(ruta), "printto", f'"{impresora}"')  # type: ignore[attr-defined]
        else:
            os.startfile(str(ruta), "print")  # type: ignore[attr-defined]
    else:  # macOS y Linux (CUPS)
        cmd = ["lp"] + (["-d", impresora] if impresora else []) + [str(ruta)]
        subprocess.run(cmd, check=True, capture_output=True)


def generar_e_imprimir(registro: dict, campos: list[Campo], cfg_etiqueta: dict, carpeta: Path,
                       imprimir: bool = True) -> Path:
    """Crea la etiqueta y, si se pide, la imprime. Devuelve la ruta del archivo creado."""
    carpeta = Path(carpeta)
    if cfg_etiqueta.get("formato", "pdf") == "zpl":
        zpl = crear_zpl(registro, campos, cfg_etiqueta)
        ruta = carpeta / f"{registro['codigo']}.zpl"
        ruta.write_text(zpl, encoding="utf-8")
        if imprimir:
            enviar_zpl(zpl, cfg_etiqueta["zpl_ip"], cfg_etiqueta.get("zpl_puerto", 9100))
        return ruta
    ruta = crear_pdf(registro, campos, cfg_etiqueta, carpeta / f"{registro['codigo']}.pdf")
    if imprimir:
        imprimir_pdf(ruta, cfg_etiqueta.get("impresora", ""))
    return ruta
