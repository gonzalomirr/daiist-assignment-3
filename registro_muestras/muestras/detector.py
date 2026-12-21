"""Detección de la muestra/etiqueta con YOLO y lógica de captura automática."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .config import ruta_relativa


@dataclass
class Caja:
    x1: int
    y1: int
    x2: int
    y2: int
    confianza: float
    clase: str

    @property
    def area(self) -> int:
        return max(0, self.x2 - self.x1) * max(0, self.y2 - self.y1)


def iou(a: Caja, b: Caja) -> float:
    ix1, iy1 = max(a.x1, b.x1), max(a.y1, b.y1)
    ix2, iy2 = min(a.x2, b.x2), min(a.y2, b.y2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = a.area + b.area - inter
    return inter / union if union else 0.0


def puntuacion(c: Caja, ancho: int, alto: int) -> float:
    """Prefiere la botella grande, segura y centrada (la de primer plano) a las del fondo."""
    cx, cy = (c.x1 + c.x2) / 2 / ancho, (c.y1 + c.y2) / 2 / alto
    distancia = ((cx - 0.5) ** 2 + (cy - 0.5) ** 2) ** 0.5  # 0 = centro, ~0.7 = esquina
    return c.area * c.confianza * max(0.05, 1 - 1.3 * distancia)


def nitidez(imagen: np.ndarray) -> float:
    """Varianza del Laplaciano: valores bajos = foto movida o desenfocada."""
    gris = cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY) if imagen.ndim == 3 else imagen
    return float(cv2.Laplacian(gris, cv2.CV_64F).var())


def recortar(imagen: np.ndarray, caja: Caja | None, margen: float = 0.08) -> np.ndarray:
    if caja is None:
        return imagen.copy()
    h, w = imagen.shape[:2]
    mx = int((caja.x2 - caja.x1) * margen)
    my = int((caja.y2 - caja.y1) * margen)
    x1, y1 = max(0, caja.x1 - mx), max(0, caja.y1 - my)
    x2, y2 = min(w, caja.x2 + mx), min(h, caja.y2 + my)
    return imagen[y1:y2, x1:x2].copy()


class Detector:
    """Envuelve un modelo YOLO de Ultralytics.

    Si existe el modelo propio (entrenado con entrenar.py para detectar etiquetas)
    lo usa; si no, usa el modelo genérico y se queda con las clases indicadas
    (por defecto, botellas).
    """

    def __init__(self, cfg: dict):
        from ultralytics import YOLO  # import tardío: tarda en cargar

        d = cfg["deteccion"]
        propio = ruta_relativa(d["modelo"])
        if propio.exists():
            self.modelo = YOLO(str(propio))
            self.clases = None
            self.descripcion = f"modelo propio ({propio.name})"
        else:
            self.modelo = YOLO(d["modelo_generico"])  # se descarga la primera vez
            self.clases = list(d["clases_genericas"]) or None
            self.descripcion = f"modelo genérico ({d['modelo_generico']}), sin entrenar para etiquetas"
        self.confianza = float(d["confianza"])

    def detectar(self, imagen: np.ndarray) -> list[Caja]:
        res = self.modelo.predict(imagen, conf=self.confianza, classes=self.clases, verbose=False)[0]
        nombres = res.names
        cajas = []
        for xyxy, conf, cls in zip(res.boxes.xyxy.tolist(), res.boxes.conf.tolist(), res.boxes.cls.tolist()):
            x1, y1, x2, y2 = (int(v) for v in xyxy)
            cajas.append(Caja(x1, y1, x2, y2, float(conf), str(nombres[int(cls)])))
        h, w = imagen.shape[:2]
        cajas.sort(key=lambda c: puntuacion(c, w, h), reverse=True)
        return cajas


class Estabilizador:
    """Decide cuándo hacer la captura automática.

    Dispara cuando la caja principal lleva `n` fotogramas casi en la misma posición
    y la imagen es nítida. Después no vuelve a disparar hasta que la muestra se
    retira de delante de la cámara, para no registrar la misma muestra dos veces.
    """

    def __init__(self, n: int = 12, nitidez_minima: float = 60.0, iou_minimo: float = 0.85,
                 fotogramas_vacios_para_rearmar: int = 8):
        self.n = n
        self.nitidez_minima = nitidez_minima
        self.iou_minimo = iou_minimo
        self.vacios_rearme = fotogramas_vacios_para_rearmar
        self.reiniciar()

    def reiniciar(self) -> None:
        self.anterior: Caja | None = None
        self.cuenta = 0
        self.armado = True
        self.vacios = 0

    @property
    def progreso(self) -> float:
        return min(1.0, self.cuenta / self.n) if self.n else 1.0

    def actualizar(self, caja: Caja | None, nitidez_actual: float) -> bool:
        """Devuelve True en el fotograma en el que hay que capturar."""
        if caja is None:
            self.vacios += 1
            self.cuenta = 0
            self.anterior = None
            if self.vacios >= self.vacios_rearme:
                self.armado = True
            return False
        self.vacios = 0
        if not self.armado:
            return False
        quieta = self.anterior is not None and iou(caja, self.anterior) >= self.iou_minimo
        self.anterior = caja
        if quieta and nitidez_actual >= self.nitidez_minima:
            self.cuenta += 1
        else:
            self.cuenta = 0
        if self.cuenta >= self.n:
            self.armado = False
            self.cuenta = 0
            return True
        return False

    def desarmar(self) -> None:
        """Tras una captura manual: esperar a que se retire la muestra."""
        self.armado = False
        self.cuenta = 0


def dibujar(imagen: np.ndarray, cajas: list[Caja], progreso: float = 0.0) -> np.ndarray:
    out = imagen.copy()
    for i, c in enumerate(cajas):
        color = (0, 200, 0) if i == 0 else (160, 160, 160)
        grosor = max(2, out.shape[1] // 400)
        cv2.rectangle(out, (c.x1, c.y1), (c.x2, c.y2), color, grosor)
        cv2.putText(out, f"{c.clase} {c.confianza:.0%}", (c.x1, max(20, c.y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, max(0.6, out.shape[1] / 1600), color, grosor)
        if i == 0 and progreso > 0:
            ancho = int((c.x2 - c.x1) * progreso)
            cv2.rectangle(out, (c.x1, c.y2 + 4), (c.x1 + ancho, c.y2 + 14), (0, 200, 255), -1)
    return out
