# Registro de muestras con cámara + YOLO

Programa para registrar las muestras que llegan de las almazaras sin teclear los datos:

1. Pones la muestra delante de la cámara (o la escaneas).
2. **YOLO** detecta la etiqueta, espera a que esté quieta y nítida y hace la foto sola.
3. **Gemini** (o un OCR local) lee la etiqueta: almazara, depósito, nº de referencia, fecha…
4. Revisas los datos en pantalla (lo dudoso sale en **amarillo**) y pulsas **Intro**.
5. Se guarda en la base de datos con un código interno (`M-2026-00001`), se guarda la foto
   y se **imprime la etiqueta** con código de barras.
6. Cuando quieras, **Exportar a Excel**.

> **Siempre hay una persona que confirma.** El programa rellena el formulario, pero nada se
> registra hasta que alguien pulsa Intro. Así un error de lectura no acaba en la base de datos.

---

## Instalación (Windows, una sola vez)

1. Instala **Python 3.12** desde <https://www.python.org/downloads/> (marca *Add Python to PATH*).
2. Copia esta carpeta `registro_muestras` al ordenador, abre una terminal dentro y ejecuta:

   ```bash
   python -m venv .venv
   ```

   ```bash
   .venv\Scripts\activate
   ```

   ```bash
   pip install -r requirements.txt
   ```

3. Saca una clave gratuita de Gemini en <https://aistudio.google.com/apikey>, copia
   `.env.example` como `.env` y pégala: `GEMINI_API_KEY=tu_clave`.
4. Arranca:

   ```bash
   python escanear.py
   ```

   La primera vez descarga el modelo de YOLO (unos 6 MB).

En macOS/Linux es igual, cambiando la activación por `source .venv/bin/activate`.

## Uso diario

| Tecla | Acción |
|---|---|
| (automático) | Captura cuando la muestra está quieta y nítida (barra naranja = progreso) |
| **F5** | Capturar ahora (si no la detecta) |
| **Intro** | Guardar e imprimir etiqueta |
| **Ctrl+G** | Guardar sin imprimir |
| **Esc** | Descartar la captura |

- Tras registrar una muestra, **retírala** de delante de la cámara: así no se registra dos veces.
- Si ya existe una muestra con la **misma referencia y almazara**, avisa antes de guardar.
- *Reimprimir etiqueta*: selecciona la muestra en la lista de abajo.
- Todo se guarda en `datos/`: `muestras.db` (base de datos), `fotos/` y `etiquetas/`.
  **Haz copia de seguridad de esa carpeta.**

### Con un escáner en vez de cámara

Configura el escáner para que guarde las imágenes en una carpeta y arranca:

```bash
python escanear.py --carpeta C:\Escaneos\muestras
```

Cada imagen nueva se procesa sola; al guardarla o descartarla se mueve a `procesadas/`.

## Configuración (`config.yaml`)

Todo se cambia ahí, sin tocar código:

- **`campos`**: qué datos se registran. Puedes añadir (p. ej. `kilos`, `matricula`, `campaña`),
  quitar o renombrar. Al añadir uno, la base de datos crea la columna sola.
  El texto de `ayuda` le dice al lector qué buscar en la etiqueta.
- **`camara.indice`**: si hay varias cámaras (0, 1, 2…).
- **`deteccion.nitidez_minima`** / **`fotogramas_estables`**: si captura fotos movidas, súbelos;
  si tarda mucho en capturar, bájalos.
- **`lectura.motor`**: `gemini` (recomendado, lee letra a mano, ~3 s, necesita internet) u
  `ocr` (EasyOCR local, sin internet, peor con manuscrito; instala `pip install easyocr`).
- **`etiqueta`**: tamaño en mm, qué campos se imprimen y la impresora:
  - `formato: pdf` → cualquier impresora (usa la predeterminada de Windows; pon la de
    etiquetas como predeterminada, o su nombre en `impresora`).
  - `formato: zpl` → impresoras **Zebra** por red (`zpl_ip`), más rápido y sin diálogos.

## Mejorar la detección: entrenar YOLO con vuestras muestras

De serie el programa usa el YOLO genérico, que detecta **botellas** (clase *bottle*). Sirve para
empezar si las muestras vienen en botella, pero para que vaya fino hay que enseñarle cómo son
**vuestras etiquetas**. Se hace una vez y lleva una tarde:

1. **Fotos** (150–300, con distintas muestras, posiciones y luz; algunas sin muestra):

   ```bash
   python capturar_fotos.py
   ```

   Se guardan en `dataset/fotos/` (ESPACIO = foto, Q = salir).
2. **Etiquetar**: sube las fotos a [Roboflow](https://roboflow.com) (gratis) o
   [CVAT](https://www.cvat.ai), dibuja una caja alrededor de cada etiqueta con la clase
   `etiqueta` y exporta en formato **YOLOv8 / YOLO11**. Descomprime en `dataset/`
   (tiene que quedar `dataset/data.yaml`).
3. **Entrenar** (en CPU tarda 30–90 min; con tarjeta NVIDIA, minutos):

   ```bash
   python entrenar.py --datos dataset/data.yaml
   ```

   El modelo se guarda en `modelos/etiquetas.pt` y `escanear.py` lo usa automáticamente.
   Al final muestra el `mAP50`: por encima de 0,9 va bien.

## Qué hace cada archivo

| Archivo | Para qué |
|---|---|
| `escanear.py` | Programa principal |
| `config.yaml` | Configuración (campos, cámara, impresora…) |
| `muestras/detector.py` | YOLO + lógica de captura automática (quieta y nítida) |
| `muestras/extractor.py` | Lectura de la etiqueta con Gemini u OCR |
| `muestras/almacen.py` | Base de datos SQLite, códigos internos, duplicados, Excel/CSV |
| `muestras/etiquetas.py` | Etiqueta PDF o ZPL con código de barras e impresión |
| `muestras/interfaz.py` | Ventana (vídeo, formulario, lista) |
| `capturar_fotos.py`, `entrenar.py` | Entrenar YOLO con vuestras etiquetas |
| `tests/` | Pruebas (`pip install pytest` y `python -m pytest tests`) |

## Datos y privacidad

Con `motor: gemini`, la foto de cada etiqueta se envía a la API de Google para leerla.
Si eso no es aceptable para la empresa, usa `motor: ocr` (todo en local). La base de datos y
las fotos quedan siempre en el ordenador.

El campo *Corregido a mano* del Excel indica qué muestras hubo que corregir: sirve para ver
cuánto acierta la lectura automática con vuestras etiquetas reales.
