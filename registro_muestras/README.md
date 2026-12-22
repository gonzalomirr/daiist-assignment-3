# Registro de muestras con cámara + YOLO

Programa para registrar las muestras de aceite que llegan de las almazaras sin teclear los datos
y escribir sus pegatinas:

1. Pones la botella delante de la cámara.
2. **YOLO** detecta la botella, espera a que esté quieta y nítida y hace la foto sola.
3. **Gemini** lee lo que pone, ya sea una etiqueta impresa, una rellenada a mano o rotulador en
   el cristal: **almazara, depósito, toneladas, referencia y variedad** (las dos últimas, si aparecen).
4. Si la etiqueta da la vuelta a la botella, la giras y pulsas **F5**: añade esa cara y vuelve a
   leer todo junto.
5. Revisas los datos (lo dudoso o lo que falta sale en **amarillo**) y pulsas **Intro**.
6. Se guarda con una referencia interna (`26-0001`, `26-0002`…) y la foto, y se imprimen los
   datos **en la siguiente pegatina libre de la hoja**.
7. Cuando quieras, **Exportar a Excel**.

> **Siempre hay una persona que confirma.** El programa rellena el formulario, pero nada se
> registra hasta que alguien pulsa Intro. Así un error de lectura no acaba en el registro.

### Probado con etiquetas reales (nombres y referencias cambiados)

| Botella | Almazara | Depósito | Toneladas | Referencia | Variedad |
|---|---|---|---|---|---|
| Etiqueta impresa rellenada a mano (2 caras) | SAT 1234 Almazara Ejemplo (pueblo, provincia) | 15 | 189 | 261001 | — |
| Pegatina a mano, texto en vertical | (nombre a mano) | 9 | 28 | L2001E | — |
| Etiqueta impresa con QR (3 caras) | Oleos Ejemplo | B1-59 | 50,6 | 26123456 | Diferentes variedades |
| Rotulador sobre el cristal | (nombre a rotulador) | 10 | 50 | — | Arbequina |

Unos 2 segundos por muestra. La conversión a toneladas la hace el programa a partir de lo que
pone en la botella ("189.000" kg → 189; "50600.00" kg → 50,6; "28 TN" → 28; "2 cisternas" se deja
así). Si no cuadra con lo que propone Gemini, lo marca en amarillo.

---

## Instalación (Windows, una sola vez)

1. Descomprime la carpeta `registro_muestras` donde quieras (por ejemplo, en Documentos).
2. Doble clic en **`INSTALAR.bat`**. Hace todo solo: instala Python si no está, las librerías,
   el modelo de YOLO y SumatraPDF (para imprimir las pegatinas a tamaño real). También te pide
   la clave de Gemini (abre la página de Google para sacarla gratis) y crea el acceso directo
   **"Registro de muestras"** en el escritorio. La primera vez tarda entre 5 y 10 minutos.
3. A partir de ahí, se abre desde el acceso directo del escritorio (o `ABRIR.bat`).

Si Windows muestra "Windows protegió su PC", pulsa *Más información* → *Ejecutar de todas formas*
(pasa con cualquier `.bat` descargado de internet).

## Instalación en Mac (una sola vez)

1. Abre la app **Terminal**. Escribe `cd ` (con un espacio al final), arrastra la carpeta
   `registro_muestras` a la ventana y pulsa Intro.
2. Ejecuta:

   ```bash
   bash INSTALAR_MAC.command
   ```

   Instala Python y las librerías, te pide la clave de Gemini (abre la página de Google) y crea
   **"Registro de muestras"** en el Escritorio. La primera vez tarda entre 5 y 10 minutos.
3. Ábrelo con doble clic en **"Registro de muestras"** del Escritorio. La primera vez macOS
   pregunta si dejas usar la cámara: pulsa **Permitir**. Si sale "desarrollador no identificado",
   haz clic derecho → **Abrir**, o en Terminal ejecuta `bash ABRIR_MAC.command`.
4. En los teclados de Mac, F5 es **fn + F5**; también puedes pulsar el botón en pantalla.
5. Para **actualizar** a la última versión: `bash ACTUALIZAR_MAC.command` (conserva la clave,
   las muestras y la configuración de Python).

**Usar el móvil como cámara:** con iPhone y Mac con la misma cuenta de Apple funciona la
*Cámara de Continuidad* (en el iPhone: Ajustes → General → AirPlay y Continuidad). Con Android,
instala Camo o Iriun en el móvil y en el Mac. Después, en el programa pulsa
**«Cambiar de cámara ▸»** hasta ver la imagen del móvil; se recuerda para la próxima vez.

<details><summary>Instalación manual (Linux o si el instalador falla)</summary>

```bash
python -m venv .venv
```

```bash
.venv\Scripts\activate
```

```bash
pip install -r requirements.txt
```

Crea un archivo `.env` con `GEMINI_API_KEY=tu_clave` y arranca con `python escanear.py`.
En macOS/Linux, activa con `source .venv/bin/activate`.
</details>

## Uso diario

| Tecla | Acción |
|---|---|
| (automático) | Foto cuando la botella está quieta y nítida (barra naranja = progreso) |
| **F5** | Hacer la foto ahora / **añadir otra cara** de la misma botella (hasta 4) |
| **Intro** | Guardar e imprimir la pegatina |
| **Ctrl+G** | Guardar sin imprimir |
| **Esc** | Descartar |

- Tras registrar una muestra, **retira la botella**: así no se registra dos veces.
- Si llega otra muestra de la **misma almazara con la misma referencia**, avisa antes de guardar.
- **Imprimir seleccionadas**: selecciona una o varias muestras de la lista (Ctrl+clic) y se
  imprimen seguidas en la hoja. Sirve para reimprimir o para guardar varias con Ctrl+G e
  imprimirlas todas juntas.
- Todo se guarda en `datos/`: `muestras.db` (base de datos), `fotos/` y `etiquetas/` (PDF de cada
  impresión). **Haz copia de seguridad de esa carpeta.**

### Hoja de pegatinas

Las pegatinas ya vienen impresas con el logo y los textos (Ref., Depósito, Calidad, Toneladas,
Fecha). El programa solo escribe los valores, en este orden:

| En la pegatina | Se imprime |
|---|---|
| Ref. | referencia interna (`26-0001`) |
| Depósito | depósito |
| Calidad | variedad |
| Toneladas | toneladas |
| Fecha | fecha de registro |

El cuadro **"Siguiente pegatina: N de 18"** indica dónde va la próxima (1 = arriba a la izquierda,
de izquierda a derecha y de arriba abajo). Avanza sola cada vez que imprime. Si metes una hoja
empezada, pon el número a mano; con una hoja nueva, pulsa **Hoja nueva**.

**Calibración (una vez):** las medidas de la hoja (3 × 6 pegatinas de 70 × 49,5 mm) y la posición
de cada dato están estimadas a partir de una foto. Para afinarlas:

```bash
python calibrar.py
```

Imprime `datos/calibracion.pdf` en papel normal, ponlo encima de una hoja de pegatinas a contraluz
y corrige en `config.yaml` (`etiqueta.hoja`) `ajuste_x_mm` / `ajuste_y_mm` (mueve todo) o `x`, `y`
de cada línea. Repite hasta que cuadre.

### Numeración

`almacen.formato_codigo` en `config.yaml` define la referencia interna (`{aa}-{n:04d}` →
`26-0001`). Si ya lleváis una numeración, pon en `numero_inicial` el siguiente número libre
(p. ej. `6060` → `26-6060`). Cada año vuelve a empezar.

### Con un escáner o con fotos del móvil

```bash
python escanear.py --carpeta C:\Escaneos\muestras
```

Cada imagen nueva que aparezca en esa carpeta se procesa sola y, al guardarla o descartarla, se
mueve a `procesadas/`. Con **Abrir imagen…** también puedes cargar fotos sueltas (si seleccionas
varias, se toman como caras de la misma botella).

## Configuración (`config.yaml`)

- **`campos`**: qué se registra. El texto de `ayuda` le explica al lector qué buscar en la botella;
  si alguna almazara pone sus datos de forma rara, se puede añadir ahí un ejemplo.
- **`camara.indice`**: si hay varias cámaras (0, 1, 2…).
- **`deteccion`**: `nitidez_minima` / `fotogramas_estables` (súbelos si hace fotos movidas,
  bájalos si tarda en disparar).
- **`lectura.lecturas`**: cada muestra se lee 2 veces a la vez; si las lecturas no coinciden en
  un campo (letra dudosa, p. ej. "L2001E" frente a "L207GE"), sale en amarillo. Con `1` se hace
  la mitad de llamadas, pero no se detectan esas dudas.
- **`lectura.motor`**: `gemini` (recomendado) u `ocr` (EasyOCR local, sin internet, mucho peor
  con lo escrito a mano; instala `pip install easyocr`).
- **`etiqueta.modo`**: `hoja` (vuestras pegatinas A4), `rollo` (etiqueta completa con código de
  barras para una impresora de etiquetas) o `zpl` (impresora Zebra por red).

## Mejorar la detección: entrenar YOLO con vuestras botellas

De serie se usa el YOLO genérico, que reconoce **botellas**. En las fotos de prueba encontró la
botella principal en unas 4 de cada 7 veces: falla con la botella muy cerca de la cámara o en
la mano. Si no la detecta, **F5** hace la foto igualmente, y a la lectura siempre se le manda la
foto entera, así que no se pierde información. Para que la captura automática sea fiable,
entrénalo con vuestras botellas (una tarde):

1. **Fotos**, entre 150 y 300, del puesto real: con distintas botellas, posiciones y luz, y algunas sin botella.

   ```bash
   python capturar_fotos.py
   ```

   ESPACIO = foto, Q = salir. Se guardan en `dataset/fotos/`.
2. **Etiquetar**: súbelas a [Roboflow](https://roboflow.com) (gratis) o [CVAT](https://www.cvat.ai),
   dibuja una caja alrededor de la botella de primer plano y exporta en formato **YOLOv8 / YOLO11**
   en `dataset/` (tiene que quedar `dataset/data.yaml`).
3. **Entrenar** (en CPU tarda entre 30 y 90 minutos):

   ```bash
   python entrenar.py --datos dataset/data.yaml
   ```

   Se guarda en `modelos/etiquetas.pt` y `escanear.py` lo usa solo. Si el `mAP50` final supera 0,9, va bien.

## Qué hace cada archivo

| Archivo | Para qué |
|---|---|
| `escanear.py` | Programa principal |
| `config.yaml` | Configuración (campos, cámara, pegatinas…) |
| `calibrar.py` | Hoja de prueba para cuadrar la impresión en las pegatinas |
| `muestras/detector.py` | YOLO + captura automática (quieta y nítida) |
| `muestras/extractor.py` | Lectura con Gemini u OCR, conversión a toneladas |
| `muestras/almacen.py` | Base de datos SQLite, numeración, duplicados, Excel/CSV |
| `muestras/etiquetas.py` | Impresión en la hoja de pegatinas, etiqueta de rollo o ZPL |
| `muestras/interfaz.py` | Ventana (vídeo, formulario, lista) |
| `capturar_fotos.py`, `entrenar.py` | Entrenar YOLO con vuestras botellas |
| `tests/` | Pruebas (`pip install pytest pypdf` y `python -m pytest tests`) |

## Datos y privacidad

Con `motor: gemini`, las fotos de cada muestra se envían a la API de Google para leerlas. Si eso
no es aceptable para la empresa, usa `motor: ocr` (todo en local, pero lee peor). La base de datos
y las fotos se quedan siempre en el ordenador.

La columna *Corregido a mano* del Excel indica qué muestras hubo que corregir: sirve para ver
cuánto acierta la lectura con vuestras botellas.
