"""Registro de muestras en SQLite (un único archivo) con exportación a Excel/CSV."""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .config import Campo

FIJAS = ["id", "codigo", "registrado"]
EXTRA = ["foto", "etiqueta", "corregido", "lectura_original"]


class Almacen:
    def __init__(self, carpeta: str | Path, campos: list[Campo], formato_codigo: str = "{aa}-{n:04d}",
                 numero_inicial: int = 1):
        self.carpeta = Path(carpeta)
        (self.carpeta / "fotos").mkdir(parents=True, exist_ok=True)
        (self.carpeta / "etiquetas").mkdir(parents=True, exist_ok=True)
        self.campos = campos
        self.formato_codigo = formato_codigo
        self.numero_inicial = int(numero_inicial)
        formato_codigo.format(aa="26", aaaa="2026", n=1)  # falla pronto si el formato está mal
        self.bd = sqlite3.connect(self.carpeta / "muestras.db", check_same_thread=False)
        self.bd.row_factory = sqlite3.Row
        self._preparar()

    # ------------------------------------------------------------------ esquema
    def _preparar(self) -> None:
        self.bd.execute(
            """CREATE TABLE IF NOT EXISTS muestras (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   codigo TEXT UNIQUE NOT NULL,
                   registrado TEXT NOT NULL,
                   foto TEXT, etiqueta TEXT,
                   corregido INTEGER DEFAULT 0,
                   lectura_original TEXT,
                   anio INTEGER, numero INTEGER)"""
        )
        self.bd.execute("CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT)")
        existentes = {r["name"] for r in self.bd.execute("PRAGMA table_info(muestras)")}
        for extra in ("anio", "numero"):
            if extra not in existentes:
                self.bd.execute(f"ALTER TABLE muestras ADD COLUMN {extra} INTEGER")
        for c in self.campos:  # si se añade un campo en config.yaml, se crea la columna
            if c.nombre not in existentes:
                self.bd.execute(f'ALTER TABLE muestras ADD COLUMN "{c.nombre}" TEXT')
        self.bd.commit()

    @property
    def columnas(self) -> list[str]:
        return [*FIJAS, *(c.nombre for c in self.campos), *EXTRA]

    # ------------------------------------------------------------------ escritura
    def _siguiente_codigo(self, ahora: datetime) -> tuple[str, int]:
        ultimo = self.bd.execute("SELECT MAX(numero) FROM muestras WHERE anio = ?", (ahora.year,)).fetchone()[0]
        n = max(self.numero_inicial, (ultimo or 0) + 1)
        codigo = self.formato_codigo.format(aa=f"{ahora.year % 100:02d}", aaaa=ahora.year, n=n)
        return codigo, n

    # ------------------------------------------------------------------ ajustes
    def ajuste(self, clave: str, defecto: str = "") -> str:
        fila = self.bd.execute("SELECT valor FROM ajustes WHERE clave = ?", (clave,)).fetchone()
        return fila["valor"] if fila else defecto

    def poner_ajuste(self, clave: str, valor) -> None:
        with self.bd:
            self.bd.execute("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?, ?)", (clave, str(valor)))

    def buscar_duplicado(self, valores: dict[str, str]) -> sqlite3.Row | None:
        claves = [n for n in ("almazara", "referencia") if any(c.nombre == n for c in self.campos)]
        if "referencia" not in claves or not valores.get("referencia", "").strip():
            return None
        cond = " AND ".join(f'LOWER(TRIM("{n}")) = LOWER(TRIM(?))' for n in claves)
        return self.bd.execute(
            f"SELECT * FROM muestras WHERE {cond} ORDER BY id DESC LIMIT 1",
            [valores.get(n, "") for n in claves],
        ).fetchone()

    def registrar(self, valores: dict[str, str], foto: np.ndarray | None = None,
                  lectura_original: dict[str, str] | None = None) -> dict:
        ahora = datetime.now()
        with self.bd:  # transacción: el código no se repite aunque haya dos registros seguidos
            codigo, numero = self._siguiente_codigo(ahora)
            ruta_foto = None
            if foto is not None:
                ruta_foto = self.carpeta / "fotos" / f"{codigo}.jpg"
                cv2.imwrite(str(ruta_foto), foto)
            corregido = int(lectura_original is not None and any(
                (valores.get(c.nombre) or "") != (lectura_original.get(c.nombre) or "") for c in self.campos))
            nombres = [c.nombre for c in self.campos]
            cols = ["codigo", "registrado", *nombres, "foto", "corregido", "lectura_original", "anio", "numero"]
            vals = [codigo, ahora.isoformat(timespec="seconds"),
                    *((valores.get(n) or "").strip() for n in nombres),
                    str(ruta_foto.relative_to(self.carpeta)) if ruta_foto else None,
                    corregido, json.dumps(lectura_original, ensure_ascii=False) if lectura_original else None,
                    ahora.year, numero]
            marcas = ", ".join("?" for _ in cols)
            lista = ", ".join(f'"{c}"' for c in cols)
            self.bd.execute(f"INSERT INTO muestras ({lista}) VALUES ({marcas})", vals)
        return self.obtener(codigo)

    def poner_etiqueta(self, codigo: str, ruta: Path) -> None:
        with self.bd:
            self.bd.execute("UPDATE muestras SET etiqueta = ? WHERE codigo = ?",
                            (str(Path(ruta).relative_to(self.carpeta)), codigo))

    # ------------------------------------------------------------------ lectura
    def obtener(self, codigo: str) -> dict:
        fila = self.bd.execute("SELECT * FROM muestras WHERE codigo = ?", (codigo,)).fetchone()
        return dict(fila) if fila else {}

    def ultimas(self, n: int = 50) -> list[dict]:
        return [dict(r) for r in self.bd.execute("SELECT * FROM muestras ORDER BY id DESC LIMIT ?", (n,))]

    def todas(self) -> list[dict]:
        return [dict(r) for r in self.bd.execute("SELECT * FROM muestras ORDER BY id")]

    # ------------------------------------------------------------------ exportación
    def _cabeceras(self) -> list[tuple[str, str]]:
        nombres = {"codigo": "Ref. interna", "registrado": "Fecha registro", "foto": "Foto",
                   "etiqueta": "Etiqueta", "corregido": "Corregido a mano"}
        nombres.update({c.nombre: c.etiqueta for c in self.campos})
        orden = ["codigo", "registrado", *(c.nombre for c in self.campos), "corregido", "foto"]
        return [(k, nombres[k]) for k in orden]

    def exportar_csv(self, ruta: str | Path) -> Path:
        ruta = Path(ruta)
        cab = self._cabeceras()
        with open(ruta, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel lee bien las tildes
            w = csv.writer(f, delimiter=";")
            w.writerow([t for _, t in cab])
            for fila in self.todas():
                w.writerow([_formato(k, fila.get(k)) for k, _ in cab])
        return ruta

    def exportar_excel(self, ruta: str | Path) -> Path:
        from openpyxl import Workbook
        from openpyxl.styles import Font

        ruta = Path(ruta)
        cab = self._cabeceras()
        wb = Workbook()
        hoja = wb.active
        hoja.title = "Muestras"
        hoja.append([t for _, t in cab])
        for celda in hoja[1]:
            celda.font = Font(bold=True)
        for fila in self.todas():
            hoja.append([_formato(k, fila.get(k)) for k, _ in cab])
        for col in hoja.columns:
            largo = max(len(str(c.value or "")) for c in col)
            hoja.column_dimensions[col[0].column_letter].width = min(50, max(10, largo + 2))
        hoja.freeze_panes = "A2"
        hoja.auto_filter.ref = hoja.dimensions
        wb.save(ruta)
        return ruta


def _formato(clave: str, valor):
    if clave == "corregido":
        return "Sí" if valor else "No"
    if clave == "registrado" and valor:
        return datetime.fromisoformat(valor).strftime("%d/%m/%Y %H:%M")
    return valor if valor is not None else ""
