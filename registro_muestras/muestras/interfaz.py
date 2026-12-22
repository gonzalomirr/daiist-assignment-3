"""Ventana principal: vídeo en vivo, formulario de revisión y lista de muestras registradas."""
from __future__ import annotations

import os
import platform
import queue
import shutil
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

from . import etiquetas
from .almacen import Almacen
from .config import ruta_relativa
from .detector import Caja, Detector, Estabilizador, dibujar, nitidez, recortar
from .extractor import Lectura, crear_lector

EXTENSIONES = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}
AMARILLO = "#fff4b3"
ROJO = "#ffd0d0"
BLANCO = "white"
MAX_FOTOS = 4
MAX_CAMARAS = 6


def _a_tk(imagen: np.ndarray, ancho: int, alto: int) -> ImageTk.PhotoImage:
    h, w = imagen.shape[:2]
    esc = min(ancho / w, alto / h)
    imagen = cv2.resize(imagen, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA)
    return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(imagen, cv2.COLOR_BGR2RGB)))


def mosaico(imagenes: list[np.ndarray], alto: int = 900) -> np.ndarray:
    """Une varias fotos en una sola, una al lado de otra (para guardar y mostrar)."""
    piezas = [cv2.resize(im, (max(1, int(im.shape[1] * alto / im.shape[0])), alto), interpolation=cv2.INTER_AREA)
              for im in imagenes]
    return np.hstack(piezas) if len(piezas) > 1 else piezas[0]


def abrir_carpeta(ruta: Path) -> None:
    if platform.system() == "Windows":
        os.startfile(str(ruta))  # type: ignore[attr-defined]
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", str(ruta)])
    else:
        subprocess.Popen(["xdg-open", str(ruta)])


class App:
    def __init__(self, cfg: dict, carpeta_entrada: Path | None = None, lector=None, detector=None,
                 camara: int | None = None):
        self.cfg = cfg
        self.campos = cfg["campos"]
        self.carpeta_entrada = carpeta_entrada
        self.cola: queue.Queue = queue.Queue()
        self.parar = threading.Event()
        self.bloqueo = threading.Lock()
        self.bloqueo_detector = threading.Lock()  # YOLO no es seguro entre hilos

        a = cfg["almacen"]
        self.almacen = Almacen(ruta_relativa(a["carpeta"]), self.campos, a["formato_codigo"], a["numero_inicial"])
        self.modo_hoja = cfg["etiqueta"].get("modo", "hoja") == "hoja"
        self.total_hoja = etiquetas.total_pegatinas(cfg["etiqueta"]["hoja"])
        # Cámara: la pedida al arrancar, si no la última usada, si no la de config.yaml
        guardada = self.almacen.ajuste("camara", "")
        self.indice_camara = camara if camara is not None else (
            int(guardada) if guardada.isdigit() else int(cfg["camara"]["indice"]))

        # Estado de la muestra que se está revisando
        self.ocupado = False
        self.fotos: list[np.ndarray] = []
        self.lectura: Lectura | None = None
        self.lectura_id = 0
        self.archivo_actual: Path | None = None
        self.fotograma: np.ndarray | None = None
        self.fotograma_dibujado: np.ndarray | None = None
        self.caja_principal: Caja | None = None
        self.pendientes: list[Path] = []
        self.aviso_camara = ""
        self.parar_camara: threading.Event | None = None
        self.hilo_camara: threading.Thread | None = None

        d = cfg["deteccion"]
        self.estab = Estabilizador(int(d["fotogramas_estables"]), float(d["nitidez_minima"]))

        self.root = tk.Tk()
        self.root.title("Registro de muestras")
        self.root.geometry("1400x860")
        self.root.minsize(1100, 700)
        self._construir()

        self.detector, self.lector = detector, lector
        self._estado("Cargando modelos…")
        threading.Thread(target=self._cargar_modelos, daemon=True).start()

    # ================================================================== interfaz
    def _construir(self) -> None:
        estilo = ttk.Style(self.root)
        estilo.configure("Grande.TButton", font=("Segoe UI", 11, "bold"), padding=8)
        estilo.configure("Treeview", rowheight=24)

        principal = ttk.Frame(self.root, padding=8)
        principal.pack(fill="both", expand=True)
        principal.columnconfigure(0, weight=3)
        principal.columnconfigure(1, weight=2)
        principal.rowconfigure(0, weight=4)
        principal.rowconfigure(1, weight=1)

        # --- vídeo
        izq = ttk.Frame(principal)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        # Lo de abajo se empaqueta primero para que el vídeo no lo empuje fuera.
        if not self.carpeta_entrada:
            self.boton_camara = ttk.Button(izq, text=f"Cámara {self.indice_camara}  ·  Cambiar de cámara ▸",
                                           command=self.cambiar_camara)
            self.boton_camara.pack(side="bottom", anchor="w", pady=(4, 0))
        self.info = ttk.Label(izq, text="", foreground="#666", anchor="w")
        self.info.pack(side="bottom", fill="x")
        self.estado = ttk.Label(izq, text="", font=("Segoe UI", 12, "bold"), anchor="w")
        self.estado.pack(side="bottom", fill="x", pady=(6, 0))
        self.video = tk.Label(izq, bg="#222", fg="white", text="Iniciando…", font=("Segoe UI", 14))
        self.video.pack(side="top", fill="both", expand=True)

        # --- formulario
        der = ttk.LabelFrame(principal, text=" Datos de la muestra ", padding=10)
        der.grid(row=0, column=1, rowspan=2, sticky="nsew")
        der.columnconfigure(1, weight=1)
        self.miniatura = tk.Label(der, bg="#eee", height=12, text="(sin captura)")
        self.miniatura.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 2))
        self.n_fotos = ttk.Label(der, text="", foreground="#666")
        self.n_fotos.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.entradas: dict[str, tk.Entry] = {}
        for i, c in enumerate(self.campos, start=2):
            texto = c.etiqueta + (" *" if c.obligatorio else "")
            ttk.Label(der, text=texto, font=("Segoe UI", 11)).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 8))
            e = tk.Entry(der, font=("Segoe UI", 12), relief="solid", bd=1, bg=BLANCO)
            e.grid(row=i, column=1, sticky="ew", pady=3)
            self.entradas[c.nombre] = e
        fila = len(self.campos) + 2
        ttk.Label(der, text="Amarillo = revisar · * = obligatorio", foreground="#666").grid(
            row=fila, column=0, columnspan=2, sticky="w", pady=(4, 8))
        botones = ttk.Frame(der)
        botones.grid(row=fila + 1, column=0, columnspan=2, sticky="ew")
        for j in range(2):
            botones.columnconfigure(j, weight=1)
        ttk.Button(botones, text="Guardar e imprimir  [Intro]", style="Grande.TButton",
                   command=lambda: self.guardar(True)).grid(row=0, column=0, columnspan=2, sticky="ew", pady=2)
        self.boton_foto = ttk.Button(botones, text="Hacer foto  [F5]", command=self.capturar_manual)
        self.boton_foto.grid(row=1, column=0, columnspan=2, sticky="ew", pady=2)
        ttk.Button(botones, text="Solo guardar  [Ctrl+G]", command=lambda: self.guardar(False)).grid(
            row=2, column=0, sticky="ew", padx=(0, 2), pady=2)
        ttk.Button(botones, text="Descartar  [Esc]", command=self.descartar).grid(
            row=2, column=1, sticky="ew", padx=(2, 0), pady=2)
        ttk.Button(botones, text="Abrir imagen…", command=self.abrir_imagen).grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=2)

        # --- pegatina que toca en la hoja
        if self.modo_hoja:
            hoja = ttk.LabelFrame(der, text=" Hoja de pegatinas ", padding=8)
            hoja.grid(row=fila + 2, column=0, columnspan=2, sticky="ew", pady=(12, 0))
            ttk.Label(hoja, text="Siguiente pegatina:").pack(side="left")
            self.var_pegatina = tk.IntVar(value=self._pegatina_guardada())
            sp = ttk.Spinbox(hoja, from_=1, to=self.total_hoja, width=4, textvariable=self.var_pegatina,
                             command=self._pegatina_cambiada)
            sp.pack(side="left", padx=4)
            sp.bind("<FocusOut>", lambda e: self._pegatina_cambiada())
            ttk.Label(hoja, text=f"de {self.total_hoja}").pack(side="left")
            ttk.Button(hoja, text="Hoja nueva", command=lambda: self._poner_pegatina(1)).pack(side="right")

        # --- registro
        abajo = ttk.LabelFrame(principal, text=" Últimas muestras registradas ", padding=6)
        abajo.grid(row=1, column=0, sticky="nsew", pady=(8, 0), padx=(0, 8))
        abajo.columnconfigure(0, weight=1)
        abajo.rowconfigure(0, weight=1)
        cols = ["codigo", "registrado", *(c.nombre for c in self.campos)]
        self.tabla = ttk.Treeview(abajo, columns=cols, show="headings", height=6, selectmode="extended")
        titulos = {"codigo": "Ref. interna", "registrado": "Registrada", **{c.nombre: c.etiqueta for c in self.campos}}
        for col in cols:
            self.tabla.heading(col, text=titulos[col])
            self.tabla.column(col, width=200 if col == "almazara" else 95, anchor="w")
        barra = ttk.Scrollbar(abajo, orient="vertical", command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=barra.set)
        self.tabla.grid(row=0, column=0, sticky="nsew")
        barra.grid(row=0, column=1, sticky="ns")
        acciones = ttk.Frame(abajo)
        acciones.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Button(acciones, text="Imprimir seleccionadas", command=self.imprimir_seleccionadas).pack(side="left")
        ttk.Button(acciones, text="Exportar a Excel", command=self.exportar).pack(side="left", padx=6)
        ttk.Button(acciones, text="Abrir carpeta de datos",
                   command=lambda: abrir_carpeta(self.almacen.carpeta)).pack(side="left")
        self.contador = ttk.Label(acciones, text="", foreground="#666")
        self.contador.pack(side="right")

        self.root.bind("<Return>", lambda e: self.guardar(True))
        self.root.bind("<KP_Enter>", lambda e: self.guardar(True))
        self.root.bind("<Control-g>", lambda e: self.guardar(False))
        self.root.bind("<Escape>", lambda e: self.descartar())
        self.root.bind("<F5>", lambda e: self.capturar_manual())
        self.root.protocol("WM_DELETE_WINDOW", self.cerrar)
        self._refrescar_tabla()

    def _estado(self, texto: str, color: str = "black") -> None:
        self.estado.configure(text=texto, foreground=color)

    # ------------------------------------------------------------------ pegatinas
    def _pegatina_guardada(self) -> int:
        try:
            n = int(self.almacen.ajuste("siguiente_pegatina", "1"))
        except ValueError:
            n = 1
        return n if 1 <= n <= self.total_hoja else 1

    def _poner_pegatina(self, n: int) -> None:
        self.var_pegatina.set(n)
        self.almacen.poner_ajuste("siguiente_pegatina", n)

    def _pegatina_cambiada(self) -> None:
        try:
            n = int(self.var_pegatina.get())
        except (tk.TclError, ValueError):
            n = self._pegatina_guardada()
        self._poner_pegatina(min(max(1, n), self.total_hoja))

    # ================================================================== arranque
    def _cargar_modelos(self) -> None:
        avisos = []
        if self.detector is None:
            try:
                self.detector = Detector(self.cfg)
            except Exception as e:  # noqa: BLE001 - se informa al usuario y se sigue en modo manual
                avisos.append(f"Detección YOLO desactivada ({e}). Usa F5 para hacer la foto.")
        if self.lector is None:
            try:
                self.lector = crear_lector(self.cfg)
            except Exception as e:  # noqa: BLE001
                avisos.append(f"Lectura automática desactivada ({e}). Rellena los datos a mano.")
        self.cola.put(("listo", avisos))

    def iniciar(self) -> None:
        if self.carpeta_entrada:
            threading.Thread(target=self._vigilar_carpeta, daemon=True).start()
        else:
            # La cámara se abre aquí, en el hilo principal: en macOS el permiso de cámara
            # solo se puede pedir desde él. Luego los fotogramas se leen en otro hilo.
            self._iniciar_camara(self.indice_camara)
        self.root.after(30, self._tick)
        self.root.after(200, self._traer_al_frente)
        self.root.mainloop()

    def _traer_al_frente(self) -> None:
        """Al abrir desde Terminal (sobre todo en Mac), la ventana puede quedar detrás."""
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.focus_force()
        self.root.after(800, lambda: self.root.attributes("-topmost", False))

    def _iniciar_camara(self, idx: int, avisar: bool = True) -> bool:
        """Cierra la cámara actual (si hay) y abre la nº idx. Siempre en el hilo principal."""
        if self.parar_camara is not None:
            self.parar_camara.set()
            if self.hilo_camara is not None:
                self.hilo_camara.join(timeout=2)
        cam = self._abrir_camara(idx, avisar)
        if cam is None:
            return False
        self.indice_camara = idx
        self.aviso_camara = ""
        self.almacen.poner_ajuste("camara", idx)
        self.parar_camara = threading.Event()
        self.hilo_camara = threading.Thread(target=self._bucle_camara, args=(cam, self.parar_camara), daemon=True)
        self.hilo_camara.start()
        if hasattr(self, "boton_camara"):
            self.boton_camara.configure(text=f"Cámara {idx}  ·  Cambiar de cámara ▸")
        return True

    def cambiar_camara(self) -> None:
        """Prueba las siguientes cámaras (0-5) hasta encontrar otra que funcione."""
        if self.carpeta_entrada:
            return
        self._estado("Buscando otra cámara…", "#0055aa")
        self.root.update_idletasks()
        actual = self.indice_camara
        for paso in range(1, MAX_CAMARAS):
            idx = (actual + paso) % MAX_CAMARAS
            if self._iniciar_camara(idx, avisar=False):
                self._estado(f"Usando la cámara {idx}. Si no es la que quieres, pulsa otra vez.", "green")
                return
        if not self._iniciar_camara(actual, avisar=False):
            self.video.configure(text="Sin cámara: usa «Abrir imagen…»")
        self._estado("No hay más cámaras. ¿Está el móvil conectado como cámara? (ver README)", "#b36b00")

    def _abrir_camara(self, idx: int, avisar: bool = True):
        c = self.cfg["camara"]
        sistema = platform.system()
        if sistema == "Windows":
            cam = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        elif sistema == "Darwin":
            cam = cv2.VideoCapture(idx, cv2.CAP_AVFOUNDATION)
        else:
            cam = cv2.VideoCapture(idx)
        cam.set(cv2.CAP_PROP_FRAME_WIDTH, int(c["ancho"]))
        cam.set(cv2.CAP_PROP_FRAME_HEIGHT, int(c["alto"]))
        if cam.isOpened():
            ok, _ = cam.read()  # algunas "cámaras" se abren pero no dan imagen
            if ok:
                return cam
        cam.release()
        if not avisar:
            return None
        texto = f"No se puede abrir la cámara {idx}. Pulsa «Cambiar de cámara» para probar otra."
        if sistema == "Darwin":
            texto = (f"No se puede abrir la cámara {idx}. Da permiso en Ajustes del Sistema > Privacidad y "
                     "seguridad > Cámara (a Terminal o Visual Studio Code) y vuelve a abrir el programa.")
        self.aviso_camara = texto
        self._estado(texto, "red")
        self.video.configure(text="Sin cámara: usa «Abrir imagen…»")
        return None

    # ================================================================== hilos de trabajo
    def _bucle_camara(self, cam, parar_esta: threading.Event) -> None:
        fallos = 0
        while not self.parar.is_set() and not parar_esta.is_set():
            ok, frame = cam.read()
            if not ok:
                fallos += 1
                if fallos > 50:
                    self.cola.put(("aviso", "La cámara ha dejado de enviar imagen."))
                    break
                time.sleep(0.05)
                continue
            fallos = 0
            cajas: list[Caja] = []
            if self.detector is not None:
                try:
                    cajas = self._detectar(frame)
                except Exception as e:  # noqa: BLE001
                    self.cola.put(("aviso", f"Error en la detección: {e}"))
                    self.detector = None
            principal = cajas[0] if cajas else None
            disparar = False
            if not self.ocupado and self.detector is not None:
                nit = nitidez(recortar(frame, principal, 0)) if principal else 0.0
                disparar = self.estab.actualizar(principal, nit)
            with self.bloqueo:
                self.fotograma = frame
                self.caja_principal = principal
                self.fotograma_dibujado = dibujar(frame, cajas, 0 if self.ocupado else self.estab.progreso)
            if disparar:
                self.cola.put(("capturar", frame.copy(), principal))
        cam.release()

    def _vigilar_carpeta(self) -> None:
        """Modo escáner: procesa cada imagen nueva que aparezca en la carpeta."""
        vistos: set[Path] = set()
        while not self.parar.is_set():
            for p in sorted(self.carpeta_entrada.iterdir()):
                if p.suffix.lower() in EXTENSIONES and p not in vistos and p.is_file():
                    # esperar a que el escáner termine de escribir el archivo
                    t1 = p.stat().st_size
                    time.sleep(0.5)
                    if p.exists() and p.stat().st_size == t1 and t1 > 0:
                        vistos.add(p)
                        self.cola.put(("archivo", p))
            time.sleep(1.0)

    def _detectar(self, imagen: np.ndarray) -> list[Caja]:
        detector = self.detector
        if detector is None:
            return []
        with self.bloqueo_detector:
            return detector.detectar(imagen)

    def _leer_en_segundo_plano(self) -> None:
        self.lectura_id += 1
        mi_id, fotos = self.lectura_id, list(self.fotos)

        def trabajo():
            try:
                lectura = self.lector.leer(fotos)
            except Exception as e:  # noqa: BLE001
                lectura = Lectura(valores={c.nombre: "" for c in self.campos}, error=str(e))
            self.cola.put(("lectura", mi_id, lectura))

        threading.Thread(target=trabajo, daemon=True).start()

    # ================================================================== bucle de la interfaz
    def _tick(self) -> None:
        try:
            while True:
                self._atender(*self.cola.get_nowait())
        except queue.Empty:
            pass
        with self.bloqueo:
            img = self.fotograma_dibujado
        if img is not None and not self.carpeta_entrada:
            w, h = max(50, self.video.winfo_width()), max(50, self.video.winfo_height())
            foto = _a_tk(img, w, h)
            self.video.configure(image=foto, text="")
            self.video.imagen = foto
            if not self.ocupado and self.detector is not None:
                if self.caja_principal is None:
                    self._estado("Pon la botella delante de la cámara…", "#555")
                elif self.estab.armado:
                    self._estado("Botella detectada: mantenla quieta…", "#b36b00")
                else:
                    self._estado("Retira la botella para registrar la siguiente.", "#555")
        if not self.parar.is_set():
            self.root.after(30, self._tick)

    def _atender(self, tipo: str, *datos) -> None:
        if tipo == "listo":
            avisos = datos[0]
            desc = self.detector.descripcion if self.detector is not None else "sin detección"
            motor = self.cfg["lectura"]["motor"] if self.lector is not None else "manual"
            self.info.configure(text=f"Detección: {desc} · Lectura: {motor}")
            self._estado("Listo." if not avisos else "Listo (con avisos).", "green" if not avisos else "#b36b00")
            if avisos:
                messagebox.showwarning("Avisos", "\n\n".join(avisos))
            if self.carpeta_entrada:
                self._estado(f"Esperando imágenes en {self.carpeta_entrada}…", "#555")
            elif self.aviso_camara:
                self._estado(self.aviso_camara, "red")
        elif tipo == "aviso":
            self._estado(datos[0], "red")
        elif tipo == "capturar":
            frame, caja = datos
            self._nueva_foto(frame, caja)
        elif tipo == "archivo":
            self.pendientes.append(datos[0])
            if not self.ocupado:
                self._siguiente_archivo()
        elif tipo == "lectura":
            mi_id, lectura = datos
            if mi_id == self.lectura_id:  # ignorar lecturas antiguas
                self._mostrar_lectura(lectura)
        elif tipo == "impreso":
            codigos, error = datos
            if error:
                messagebox.showerror("Impresión", f"{', '.join(codigos)}: guardada(s), pero no se pudo imprimir:\n{error}")
            self._refrescar_tabla()

    # ================================================================== flujo de una muestra
    def _nueva_foto(self, frame: np.ndarray, caja: Caja | None, archivo: Path | None = None) -> None:
        """Primera foto de una muestra nueva, o una cara más de la muestra en curso."""
        if self.ocupado and len(self.fotos) >= MAX_FOTOS:
            self._estado(f"Máximo {MAX_FOTOS} fotos por muestra.", "#b36b00")
            return
        if not self.ocupado:
            self.ocupado = True
            self.archivo_actual = archivo
            self.fotos = []
            self.lectura = None
            self._limpiar_formulario()
        d = self.cfg["deteccion"]
        foto = recortar(frame, caja, float(d["margen_recorte"])) if d.get("recortar") else frame.copy()
        self.fotos.append(foto)
        vista = _a_tk(mosaico(self.fotos, 400), 520, 220)
        self.miniatura.configure(image=vista, text="", height=0)
        self.miniatura.imagen = vista
        self.n_fotos.configure(text=f"{len(self.fotos)} foto(s) · gira la botella y pulsa F5 para añadir otra cara")
        self.boton_foto.configure(text="Añadir otra cara de la botella  [F5]")
        if self.lector is not None:
            self._estado("Leyendo la etiqueta…", "#0055aa")
            self._leer_en_segundo_plano()
        else:
            self._estado("Escribe los datos y pulsa Intro.", "#0055aa")
            next(iter(self.entradas.values())).focus_set()

    def _mostrar_lectura(self, lectura: Lectura) -> None:
        if not self.ocupado:
            return  # se descartó mientras se leía
        anterior = self.lectura.valores if self.lectura else {}
        for c in self.campos:
            e = self.entradas[c.nombre]
            actual = e.get().strip()
            editado = actual and actual != anterior.get(c.nombre, "")
            if not editado:  # no pisar lo que la persona ya ha corregido
                e.delete(0, "end")
                e.insert(0, lectura.valores.get(c.nombre, ""))
            vacio = not e.get().strip() and (c.obligatorio or c.avisar_vacio)
            e.configure(bg=AMARILLO if (not editado and c.nombre in lectura.dudosos) or vacio else BLANCO)
        self.lectura = lectura
        faltan = [c.etiqueta for c in self.campos if (c.obligatorio or c.avisar_vacio) and not self.entradas[c.nombre].get()]
        if lectura.error:
            self._estado(f"No se pudo leer ({lectura.error}). Rellena a mano.", "red")
        elif faltan:
            self._estado(f"Falta: {', '.join(faltan)}. Gira la botella y pulsa F5, o escríbelo.", "#b36b00")
        else:
            self._estado("Revisa los datos y pulsa Intro para guardar e imprimir.", "green")
        primero = next((self.entradas[c.nombre] for c in self.campos
                        if self.entradas[c.nombre].cget("bg") == AMARILLO), next(iter(self.entradas.values())))
        primero.focus_set()
        primero.icursor("end")

    def _limpiar_formulario(self) -> None:
        for e in self.entradas.values():
            e.delete(0, "end")
            e.configure(bg=BLANCO)

    def _terminar_muestra(self) -> None:
        if self.archivo_actual is not None:  # modo carpeta: mover la imagen a procesadas/
            destino = self.carpeta_entrada / "procesadas"
            destino.mkdir(exist_ok=True)
            try:
                shutil.move(str(self.archivo_actual), destino / self.archivo_actual.name)
            except OSError:
                pass
        self.ocupado = False
        self.fotos = []
        self.lectura = None
        self.lectura_id += 1  # invalida lecturas en curso
        self.archivo_actual = None
        self._limpiar_formulario()
        self.miniatura.configure(image="", text="(sin captura)", height=12)
        self.miniatura.imagen = None
        self.n_fotos.configure(text="")
        self.boton_foto.configure(text="Hacer foto  [F5]")
        self.estab.desarmar()  # no repetir hasta que se retire la botella
        self.root.focus_set()
        if self.carpeta_entrada:
            self._siguiente_archivo()

    def _siguiente_archivo(self) -> None:
        while self.pendientes:
            p = self.pendientes.pop(0)
            if not p.exists():
                continue
            img = cv2.imread(str(p))
            if img is None:
                continue
            caja = self._caja_de(img)
            foto = _a_tk(dibujar(img, [caja] if caja else []), max(50, self.video.winfo_width()),
                         max(50, self.video.winfo_height()))
            self.video.configure(image=foto, text="")
            self.video.imagen = foto
            self.info.configure(text=f"Archivo: {p.name} · quedan {len(self.pendientes)}")
            self._nueva_foto(img, caja, archivo=p)
            return
        if self.carpeta_entrada:
            self._estado(f"Esperando imágenes en {self.carpeta_entrada}…", "#555")

    def _caja_de(self, img: np.ndarray) -> Caja | None:
        try:
            cajas = self._detectar(img)
        except Exception:  # noqa: BLE001
            return None
        return cajas[0] if cajas else None

    # ================================================================== acciones
    def capturar_manual(self) -> None:
        with self.bloqueo:
            frame = None if self.fotograma is None else self.fotograma.copy()
            caja = self.caja_principal
        if frame is None:
            if self.carpeta_entrada:
                self.abrir_imagen()
            else:
                self._estado("No hay imagen de la cámara.", "red")
            return
        self._nueva_foto(frame, caja)

    def abrir_imagen(self) -> None:
        rutas = filedialog.askopenfilenames(filetypes=[("Imágenes", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff")])
        for ruta in rutas[:MAX_FOTOS]:  # varias imágenes = varias caras de la misma botella
            img = cv2.imread(ruta)
            if img is None:
                messagebox.showerror("Imagen", f"No se pudo abrir {ruta}.")
                continue
            self._nueva_foto(img, self._caja_de(img))

    def guardar(self, imprimir: bool) -> None:
        if not self.ocupado:
            return
        valores = {n: e.get().strip() for n, e in self.entradas.items()}
        faltan = [c for c in self.campos if c.obligatorio and not valores[c.nombre]]
        if faltan:
            for c in faltan:
                self.entradas[c.nombre].configure(bg=ROJO)
            self.entradas[faltan[0].nombre].focus_set()
            self._estado("Faltan campos obligatorios: " + ", ".join(c.etiqueta for c in faltan), "red")
            return
        if self.cfg["almacen"]["avisar_duplicados"]:
            dup = self.almacen.buscar_duplicado(valores)
            if dup is not None and not messagebox.askyesno(
                "Posible duplicado",
                f"Ya existe la muestra {dup['codigo']} de la misma almazara con la misma referencia "
                f"(registrada el {datetime.fromisoformat(dup['registrado']):%d/%m/%Y %H:%M}).\n\n"
                "¿Registrar de todas formas?"):
                return
        original = self.lectura.valores if self.lectura and not self.lectura.error else None
        registro = self.almacen.registrar(valores, mosaico(self.fotos) if self.fotos else None, original)
        self._refrescar_tabla()
        texto = f"Registrada {registro['codigo']}"
        if imprimir:
            texto += self._imprimir([registro])
        self._estado(texto, "green")
        self._terminar_muestra()

    def _imprimir(self, registros: list[dict]) -> str:
        """Reserva las pegatinas y lanza la impresión en segundo plano. Devuelve un texto de estado."""
        cfg_et = self.cfg["etiqueta"]
        imprimir = cfg_et.get("imprimir_automaticamente", True)
        posicion, texto = 1, ""
        if self.modo_hoja:
            posicion = self._pegatina_guardada()
            ultima = (posicion - 1 + len(registros) - 1) % self.total_hoja + 1
            siguiente = ultima % self.total_hoja + 1
            self._poner_pegatina(siguiente)
            texto = f" · pegatina {posicion}" if len(registros) == 1 else f" · pegatinas {posicion} a {ultima}"
            if siguiente == 1 or siguiente <= posicion:
                texto += " · ¡hoja terminada, pon una nueva!"
        codigos = [r["codigo"] for r in registros]

        def trabajo():
            error = ""
            try:
                ruta, _ = etiquetas.generar_e_imprimir(registros, self.campos, cfg_et,
                                                       self.almacen.carpeta / "etiquetas", imprimir, posicion)
                for c in codigos:
                    self.almacen.poner_etiqueta(c, ruta)
            except Exception as e:  # noqa: BLE001
                error = str(e)
            self.cola.put(("impreso", codigos, error))

        threading.Thread(target=trabajo, daemon=True).start()
        return texto

    def descartar(self) -> None:
        if self.ocupado:
            self._estado("Muestra descartada.", "#555")
            self._terminar_muestra()

    def imprimir_seleccionadas(self) -> None:
        sel = self.tabla.selection()
        if not sel:
            messagebox.showinfo("Imprimir", "Selecciona una o varias muestras de la lista (Ctrl+clic).")
            return
        registros = [self.almacen.obtener(self.tabla.item(i, "values")[0]) for i in sel]
        registros.sort(key=lambda r: r["id"])
        texto = self._imprimir(registros)
        self._estado(f"Imprimiendo {len(registros)} pegatina(s){texto}", "#0055aa")

    def exportar(self) -> None:
        ruta = filedialog.asksaveasfilename(
            defaultextension=".xlsx", initialfile=f"muestras_{datetime.now():%Y%m%d}.xlsx",
            filetypes=[("Excel", "*.xlsx"), ("CSV (separado por ;)", "*.csv")])
        if not ruta:
            return
        try:
            if ruta.lower().endswith(".csv"):
                self.almacen.exportar_csv(ruta)
            else:
                self.almacen.exportar_excel(ruta)
            self._estado(f"Exportado a {ruta}", "green")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Exportar", str(e))

    def _refrescar_tabla(self) -> None:
        self.tabla.delete(*self.tabla.get_children())
        for r in self.almacen.ultimas(200):
            fecha = datetime.fromisoformat(r["registrado"]).strftime("%d/%m %H:%M")
            self.tabla.insert("", "end", values=[r["codigo"], fecha, *(r.get(c.nombre) or "" for c in self.campos)])
        hoy = datetime.now().date().isoformat()
        n_hoy = self.almacen.bd.execute("SELECT COUNT(*) FROM muestras WHERE registrado >= ?", (hoy,)).fetchone()[0]
        self.contador.configure(text=f"Hoy: {n_hoy} muestras")

    def cerrar(self) -> None:
        if self.ocupado and not messagebox.askyesno("Salir", "Hay una muestra sin guardar. ¿Salir igualmente?"):
            return
        self.parar.set()
        self.root.after(150, self.root.destroy)
