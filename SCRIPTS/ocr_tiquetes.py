# -*- coding: utf-8 -*-
"""
OCR de tiquetes de báscula - Relleno Sanitario Doña Juana (100 % local)

Mejoras frente a la versión anterior:
  1. Extrae por ETIQUETA (FECHA ENTRADA, HORA ENTRADA, ...) y no por posición
     en el texto, así CONSECUTIVO / MICRORUTA / NO VEHICULO ya no se confunden
     con los pesos.
  2. Agrupa las cajas de texto por línea usando sus coordenadas.
  3. Prueba rotaciones (0/90/180/270 y pequeñas inclinaciones) y preprocesamientos
     (CLAHE + ampliación) y se queda con el mejor resultado.
  4. Corrige confusiones típicas de OCR (O->0, l->1, S->5...) solo en campos numéricos.
  5. Valida (formatos, rangos, salida >= entrada) y marca en la columna REVISAR
     lo que no cuadra, en vez de dejar celdas vacías en silencio.

Uso:
    python ocr_tiquetes.py                      # usa la carpeta por defecto
    python ocr_tiquetes.py "C:\\ruta\\carpeta"   # o una carpeta distinta
    python ocr_tiquetes.py --debug              # guarda el texto leído por imagen

Instalación (una sola vez):
    pip install easyocr opencv-python pandas openpyxl
"""
import argparse
import difflib
import os
import re
import json
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
# CONFIGURACIÓN
# ----------------------------------------------------------------------------
CARPETA_POR_DEFECTO = r"C:\Users\LINA\Downloads\ZONA 2"
NOMBRE_EXCEL = "Reporte_Tiquetes_Consolidado.xlsx"
EXTENSIONES = (".jpg", ".jpeg", ".png", ".bmp", ".webp")

PESO_MIN, PESO_MAX = 1000, 60000          # rango válido (kg) para validar
PESO_MIN_FALLBACK = 10000                 # para inferir por posición (evita 9699, 4450...)
LADO_OBJETIVO = 1600                      # px del lado mayor (más pequeño = más rápido)
BATCH_RECONOCIMIENTO = 8                  # textos reconocidos en bloque
UMBRAL_ETIQUETA = 0.75                    # similitud mínima (0-1) para reconocer una etiqueta

CAMPOS = ["FECHA ENTRADA", "HORA ENTRADA", "PESO ENTRADA",
          "FECHA SALIDA", "HORA SALIDA", "PESO SALIDA"]
COLUMNAS = ["IMAGEN"] + CAMPOS + ["REVISAR"]

ETIQUETAS_COMPACTAS = {c: c.replace(" ", "") for c in CAMPOS}  # "FECHAENTRADA", ...

# Confusiones frecuentes del OCR cuando se espera un número
TABLA_NUM = str.maketrans({
    "O": "0", "o": "0", "D": "0", "Q": "0",
    "I": "1", "l": "1", "|": "1", "i": "1", "!": "1",
    "Z": "2", "z": "2",
    "S": "5", "s": "5",
    "G": "6", "b": "6",
    "B": "8",
    "g": "9", "q": "9",
})


# ----------------------------------------------------------------------------
# 1. UTILIDADES DE TEXTO
# ----------------------------------------------------------------------------
def normalizar(txt):
    """Mayúsculas, sin tildes, solo letras/números/separadores útiles."""
    txt = txt.upper()
    for a, b in (("Á", "A"), ("É", "E"), ("Í", "I"), ("Ó", "O"), ("Ú", "U"), ("Ñ", "N")):
        txt = txt.replace(a, b)
    return txt


def similitud(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def a_numerico(txt):
    return txt.translate(TABLA_NUM)


# ----------------------------------------------------------------------------
# 2. INTERPRETACIÓN DEL OCR (independiente del motor: recibe cajas + texto)
# ----------------------------------------------------------------------------
def agrupar_lineas(resultados):
    """
    resultados: lista de (caja, texto, confianza) como la devuelve EasyOCR.
    Devuelve lista de líneas; cada línea es una lista de (x, texto) ordenada por x.
    """
    items = []
    for caja, texto, _conf in resultados:
        xs = [p[0] for p in caja]
        ys = [p[1] for p in caja]
        items.append({
            "x": min(xs), "cy": (min(ys) + max(ys)) / 2.0,
            "h": max(ys) - min(ys), "t": texto.strip(),
        })
    items = [i for i in items if i["t"]]
    if not items:
        return []

    alto_med = statistics.median(i["h"] for i in items) or 10
    items.sort(key=lambda i: i["cy"])

    lineas, actual = [], [items[0]]
    for it in items[1:]:
        cy_linea = sum(i["cy"] for i in actual) / len(actual)
        if abs(it["cy"] - cy_linea) <= 0.6 * alto_med:
            actual.append(it)
        else:
            lineas.append(actual)
            actual = [it]
    lineas.append(actual)

    return [[(i["x"], i["t"]) for i in sorted(l, key=lambda i: i["x"])] for l in lineas]


def detectar_etiqueta(palabras):
    """
    Busca una etiqueta (FECHA ENTRADA, ...) al inicio de la lista de palabras de una línea.
    Devuelve (campo, palabras_restantes) o None. Tolera errores de OCR y palabras pegadas.
    """
    palabras_n = [re.sub(r"[^A-Z]", "", normalizar(p)) for p in palabras]
    mejor = (0.0, None, 0)
    for i in range(min(len(palabras_n), 4)):         # la etiqueta está al inicio de la línea
        for n in (1, 2):
            cand = "".join(palabras_n[i:i + n])
            if len(cand) < 8:
                continue
            for campo, comp in ETIQUETAS_COMPACTAS.items():
                s = similitud(cand, comp)
                if s > mejor[0]:
                    mejor = (s, campo, i + n)
    if mejor[0] >= UMBRAL_ETIQUETA:
        return mejor[1], palabras[mejor[2]:]
    return None


def limpiar_fecha(valor):
    """Devuelve 'YYYY-MM-DD' o None."""
    v = a_numerico(valor)
    m = re.search(r"(20\d{2})\D{0,2}(\d{2})\D{0,2}(\d{2})", v)
    if not m:
        d = re.sub(r"\D", "", v)
        m = re.fullmatch(r"(20\d{2})(\d{2})(\d{2})", d)
        if not m:
            return None
    anio, mes, dia = m.groups()
    try:
        datetime(int(anio), int(mes), int(dia))
    except ValueError:
        return None
    return f"{anio}-{mes}-{dia}"


def limpiar_hora(valor):
    """Devuelve 'HH:MM:SS' o None (acepta separadores ruidosos: . ; ,)."""
    v = a_numerico(valor)
    m = re.search(r"(\d{1,2})\s*[:.;,]\s*(\d{2})\s*[:.;,]\s*(\d{2})", v)
    if not m:
        d = re.sub(r"\D", "", v)
        if len(d) == 6:
            m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})", d)
        elif len(d) == 4:
            m = re.fullmatch(r"(\d{2})(\d{2})", d)
            if m:
                h, mi = m.groups()
                return f"{h}:{mi}:00" if int(h) < 24 and int(mi) < 60 else None
        if not m:
            return None
    h, mi, s = (int(g) for g in m.groups())
    if h > 23 or mi > 59 or s > 59:
        return None
    return f"{h:02d}:{mi:02d}:{s:02d}"


def limpiar_peso(valor):
    """Devuelve int o None."""
    d = re.sub(r"\D", "", a_numerico(valor))
    if not d or len(d) > 6:
        return None
    n = int(d)
    return n if PESO_MIN <= n <= PESO_MAX else None


LIMPIADORES = {"FECHA": limpiar_fecha, "HORA": limpiar_hora, "PESO": limpiar_peso}


def interpretar(resultados):
    """
    Convierte las cajas de OCR en el diccionario de campos.
    Devuelve (datos, etiquetas_vistas, notas, lineas_texto).
    """
    lineas = agrupar_lineas(resultados)
    texto_lineas = [" ".join(t for _x, t in l) for l in lineas]

    datos = {c: None for c in CAMPOS}
    vistas = set()
    notas = []

    # ---- Paso 1: anclaje por etiqueta (misma línea) ----
    for l in lineas:
        palabras = [w for _x, t in l for w in t.split()]
        det = detectar_etiqueta(palabras)
        if not det:
            continue
        campo, resto = det
        vistas.add(campo)
        valor = LIMPIADORES[campo.split()[0]](" ".join(resto))
        if valor is not None and datos[campo] is None:
            datos[campo] = valor

    # ---- Paso 2: respaldo por orden de aparición (solo para lo que falte) ----
    todo = "\n".join(texto_lineas)
    candidatos = {
        "FECHA": [limpiar_fecha(m) for m in re.findall(r"20\d{2}[-/.\s]?\d{2}[-/.\s]?\d{2}", todo)],
        "HORA": [limpiar_hora(m) for m in re.findall(r"\d{1,2}\s*[:.;]\s*\d{2}\s*[:.;]\s*\d{2}", todo)],
        "PESO": [int(m) for m in re.findall(r"(?<!\d)(\d{5})(?!\d)", todo)
                 if PESO_MIN_FALLBACK <= int(m) <= PESO_MAX],
    }
    for tipo, lista in candidatos.items():
        lista = [x for x in lista if x is not None]
        c_ent, c_sal = f"{tipo} ENTRADA", f"{tipo} SALIDA"
        if len(lista) >= 2:
            if datos[c_ent] is None and datos[c_sal] is None:
                datos[c_ent], datos[c_sal] = lista[0], lista[1]
                notas.append(f"{tipo} inferida por posición")
            elif datos[c_ent] is None:
                datos[c_ent] = lista[0]
                notas.append(f"{c_ent} inferida por posición")
            elif datos[c_sal] is None:
                datos[c_sal] = lista[1]
                notas.append(f"{c_sal} inferida por posición")
    return datos, vistas, notas, texto_lineas


def validar(datos):
    """Lista de problemas encontrados en los datos extraídos."""
    problemas = [f"{c} vacío" for c in CAMPOS if datos[c] is None]
    try:
        ent = datetime.strptime(f"{datos['FECHA ENTRADA']} {datos['HORA ENTRADA']}", "%Y-%m-%d %H:%M:%S")
        sal = datetime.strptime(f"{datos['FECHA SALIDA']} {datos['HORA SALIDA']}", "%Y-%m-%d %H:%M:%S")
        if sal < ent:
            problemas.append("salida anterior a entrada")
        elif (sal - ent).total_seconds() > 12 * 3600:
            problemas.append("más de 12 h entre entrada y salida")
    except (TypeError, ValueError):
        pass
    pe, ps = datos["PESO ENTRADA"], datos["PESO SALIDA"]
    if pe is not None and ps is not None and pe <= ps:
        problemas.append("peso entrada <= peso salida")
    return problemas


def puntaje(datos, vistas):
    """Qué tan buena es una lectura: etiquetas reconocidas + valores válidos."""
    return len(vistas) + sum(v is not None for v in datos.values()) - 2 * len(validar_graves(datos))


def validar_graves(datos):
    return [p for p in validar(datos) if "vacío" not in p]


# ----------------------------------------------------------------------------
# 3. IMAGEN: lectura, orientación y OCR (optimizado)
# ----------------------------------------------------------------------------
def leer_imagen(ruta):
    import cv2
    # np.fromfile soporta rutas con tildes/ñ en Windows (cv2.imread no)
    data = np.fromfile(ruta, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("no se pudo abrir la imagen")
    return img


def escalar(img):
    """Normaliza el tamaño: las fotos de celular son enormes y el OCR se vuelve lento."""
    import cv2
    lado = max(img.shape[:2])
    factor = min(LADO_OBJETIVO / lado, 2.0)
    if abs(factor - 1) < 0.05:
        return img
    interp = cv2.INTER_CUBIC if factor > 1 else cv2.INTER_AREA
    return cv2.resize(img, None, fx=factor, fy=factor, interpolation=interp)


def _gris(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def variante_clahe(img):
    import cv2
    return cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(_gris(img))


def variante_rojo(img):
    """Tinta azul/morada sobre papel blanco: el canal ROJO tiene el mejor contraste."""
    import cv2
    return cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(img[:, :, 2])


# Se prueban en este orden y solo si la anterior no dio una lectura completa
VARIANTES = [("clahe", variante_clahe), ("rojo", variante_rojo), ("gris", _gris)]


def rotar(img, angulo):
    import cv2
    angulo = angulo % 360
    if angulo == 0:
        return img
    if angulo == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if angulo == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if angulo == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angulo, 1.0)
    cos, sin = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(img, M, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=255)


def _es_horizontal(horizontal, libre):
    """Estima si el texto está en horizontal sumando anchos vs altos de las cajas detectadas."""
    ancho = alto = 0.0
    for x0, x1, y0, y1 in horizontal:
        ancho += x1 - x0
        alto += y1 - y0
    for poly in libre:
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        ancho += max(xs) - min(xs)
        alto += max(ys) - min(ys)
    return ancho >= alto


def ocr(reader, img, con_orientacion=False):
    """
    Detecta + reconoce en 2 pasos (más rápido que readtext y permite saber la orientación
    sin leer dos veces). Devuelve resultados [(caja, texto, conf)] y, si se pide,
    si el texto parece horizontal.
    """
    try:
        h, f = reader.detect(img, canvas_size=LADO_OBJETIVO)
        h, f = h[0], f[0]
        res = reader.recognize(img, horizontal_list=h, free_list=f, batch_size=BATCH_RECONOCIMIENTO)
        horizontal = _es_horizontal(h, f) if con_orientacion else True
    except Exception:  # noqa: BLE001  (respaldo: API estándar, más lenta)
        res = reader.readtext(img, canvas_size=LADO_OBJETIVO, batch_size=BATCH_RECONOCIMIENTO)
        horizontal = True
    return (res, horizontal) if con_orientacion else res


def procesar_imagen(reader, ruta, debug_dir=None):
    """
    Estrategia de menor a mayor costo (casi todas las fotos terminan en la 1.ª lectura):
      1) imagen tal cual + CLAHE; la detección indica si el texto está horizontal o girado
      2) si está girado, prueba 90/270; si falló estando horizontal, prueba 180
      3) otros preprocesamientos en la orientación ganadora
      4) pequeñas inclinaciones
    """
    base = escalar(leer_imagen(ruta))
    mejor = [None]  # (puntaje, datos, notas, texto, descripcion)

    def evaluar(resultados, angulo, nombre):
        datos, vistas, notas, texto = interpretar(resultados)
        p = puntaje(datos, vistas)
        if mejor[0] is None or p > mejor[0][0]:
            mejor[0] = (p, datos, notas, texto, f"rot={angulo} prep={nombre}")
        return (all(datos[c] is not None for c in CAMPOS)
                and not validar_graves(datos) and len(vistas) >= 5)

    nombre0, fn0 = VARIANTES[0]
    img0 = fn0(base)

    # Paso 1: orientación original
    res, horizontal = ocr(reader, img0, con_orientacion=True)
    if horizontal and evaluar(res, 0, nombre0):
        return _cerrar(mejor[0], ruta, debug_dir)
    if not horizontal:
        evaluar(res, 0, nombre0)

    # Paso 2: otras orientaciones (solo la familia que corresponde)
    angulos = (0, 180) if horizontal else (90, 270)
    for angulo in angulos:
        if angulo == 0:
            continue
        if evaluar(ocr(reader, rotar(img0, angulo)), angulo, nombre0):
            return _cerrar(mejor[0], ruta, debug_dir)

    angulo_base = int(re.search(r"rot=(-?\d+)", mejor[0][4]).group(1))

    # Paso 3: otros preprocesamientos en la mejor orientación
    for nombre, fn in VARIANTES[1:]:
        if evaluar(ocr(reader, rotar(fn(base), angulo_base)), angulo_base, nombre):
            return _cerrar(mejor[0], ruta, debug_dir)

    # Paso 4: pequeñas inclinaciones
    for delta in (-8, 8, -15, 15):
        if evaluar(ocr(reader, rotar(img0, angulo_base + delta)), angulo_base + delta, nombre0):
            return _cerrar(mejor[0], ruta, debug_dir)

    return _cerrar(mejor[0], ruta, debug_dir)


def _cerrar(mejor, ruta, debug_dir):
    _p, datos, notas, texto, desc = mejor
    if debug_dir:
        os.makedirs(debug_dir, exist_ok=True)
        nombre = os.path.splitext(os.path.basename(ruta))[0] + ".txt"
        with open(os.path.join(debug_dir, nombre), "w", encoding="utf-8") as f:
            f.write(f"# {desc}\n" + "\n".join(texto))
    return datos, notas


# ----------------------------------------------------------------------------
# 4. EXCEL
# ----------------------------------------------------------------------------
def guardar_excel(df, ruta):
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    with pd.ExcelWriter(ruta, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="Tiquetes")
        ws = xw.sheets["Tiquetes"]
        encabezado = PatternFill("solid", fgColor="1F4E78")
        amarillo = PatternFill("solid", fgColor="FFF2CC")
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = encabezado
            c.alignment = Alignment(horizontal="center")
        col_revisar = COLUMNAS.index("REVISAR") + 1
        for fila in range(2, ws.max_row + 1):
            if ws.cell(fila, col_revisar).value:
                for col in range(1, len(COLUMNAS) + 1):
                    ws.cell(fila, col).fill = amarillo
        for i, col in enumerate(COLUMNAS, start=1):
            ancho = max(len(str(col)), *(len(str(v)) for v in df[col].fillna(""))) + 3
            ws.column_dimensions[get_column_letter(i)].width = min(ancho, 60)
        ws.freeze_panes = "B2"


# ----------------------------------------------------------------------------
# 5. PROGRAMA PRINCIPAL (en paralelo, con caché y progreso)
# ----------------------------------------------------------------------------
_READER = None
_DEBUG_DIR = None


def _iniciar_worker(usar_gpu, hilos, debug_dir):
    """Se ejecuta una vez por proceso: carga el modelo y limita los hilos de torch."""
    global _READER, _DEBUG_DIR
    import easyocr
    import torch
    torch.set_num_threads(hilos)
    _READER = easyocr.Reader(["es"], gpu=usar_gpu, verbose=False)
    _DEBUG_DIR = debug_dir


def _trabajo(ruta):
    archivo = os.path.basename(ruta)
    try:
        datos, notas = procesar_imagen(_READER, ruta, _DEBUG_DIR)
        problemas = validar(datos) + notas
    except Exception as e:  # noqa: BLE001
        datos = {c: None for c in CAMPOS}
        problemas = [f"error: {e}"]
    return {"IMAGEN": archivo, **datos, "REVISAR": "; ".join(problemas)}


def _firma(ruta):
    st = os.stat(ruta)
    return f"{st.st_size}-{int(st.st_mtime)}"


def _cargar_cache(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _guardar_cache(ruta, cache):
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)


def _fmt(seg):
    seg = int(seg)
    return f"{seg // 60}m{seg % 60:02d}s"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("carpeta", nargs="?", default=CARPETA_POR_DEFECTO)
    ap.add_argument("--debug", action="store_true", help="guarda el texto OCR de cada imagen")
    ap.add_argument("--workers", type=int, default=0, help="procesos en paralelo (0 = automático)")
    ap.add_argument("--rehacer", action="store_true", help="ignora la caché y reprocesa todo")
    args = ap.parse_args()

    carpeta = args.carpeta
    if not os.path.isdir(carpeta):
        print(f"❌ La ruta '{carpeta}' no existe o no es accesible.")
        sys.exit(1)

    try:
        import torch
        usar_gpu = torch.cuda.is_available()
    except ImportError:
        usar_gpu = False

    nucleos = os.cpu_count() or 2
    if usar_gpu:
        workers = 1
    else:
        workers = args.workers or max(1, min(4, nucleos // 2))   # ~1 GB de RAM por proceso
    hilos = max(1, nucleos // workers)

    archivos = sorted(f for f in os.listdir(carpeta) if f.lower().endswith(EXTENSIONES))
    ruta_cache = os.path.join(carpeta, "cache_ocr.json")
    cache = {} if args.rehacer else _cargar_cache(ruta_cache)

    resultados, pendientes = {}, []
    for a in archivos:
        ruta = os.path.join(carpeta, a)
        c = cache.get(a)
        if c and c.get("firma") == _firma(ruta) and not args.debug:
            resultados[a] = c["fila"]
        else:
            pendientes.append(ruta)

    print(f"{len(archivos)} imágenes: {len(resultados)} ya en caché, {len(pendientes)} por procesar")
    print(f"GPU={'sí' if usar_gpu else 'no'} | procesos={workers} | hilos por proceso={hilos}\n")
    debug_dir = os.path.join(carpeta, "debug_ocr") if args.debug else None

    t0 = time.time()
    try:
        if pendientes:
            with ProcessPoolExecutor(max_workers=workers, initializer=_iniciar_worker,
                                     initargs=(usar_gpu, hilos, debug_dir)) as ex:
                futuros = {ex.submit(_trabajo, r): r for r in pendientes}
                for n, fut in enumerate(as_completed(futuros), 1):
                    ruta = futuros[fut]
                    fila = fut.result()
                    resultados[fila["IMAGEN"]] = fila
                    cache[fila["IMAGEN"]] = {"firma": _firma(ruta), "fila": fila}
                    if n % 10 == 0 or n == len(pendientes):
                        _guardar_cache(ruta_cache, cache)
                    seg = time.time() - t0
                    eta = seg / n * (len(pendientes) - n)
                    marca = "⚠️" if fila["REVISAR"] else "✅"
                    print(f"[{n}/{len(pendientes)}] {marca} {fila['IMAGEN']}  "
                          f"(transcurrido {_fmt(seg)}, faltan ~{_fmt(eta)})", flush=True)
    except KeyboardInterrupt:
        print("\nInterrumpido: se guarda lo procesado hasta ahora (al volver a ejecutar continúa donde quedó).")
    finally:
        _guardar_cache(ruta_cache, cache)

    filas = [resultados[a] for a in archivos if a in resultados]
    if not filas:
        print("No hay resultados para guardar.")
        return

    df = pd.DataFrame(filas)[COLUMNAS]
    salida = os.path.join(carpeta, NOMBRE_EXCEL)
    guardar_excel(df, salida)
    print(f"\nArchivo guardado en: {salida}  (tiempo total {_fmt(time.time() - t0)})")

    por_revisar = [(f["IMAGEN"], f["REVISAR"]) for f in filas if f["REVISAR"]]
    if por_revisar:
        print(f"\n⚠️ {len(por_revisar)} imagen(es) para revisar manualmente (filas en amarillo):")
        for archivo, probs in por_revisar:
            print(f" - {archivo}: {probs}")
    else:
        print("\n✅ Todas las imágenes se procesaron y validaron correctamente.")


if __name__ == "__main__":
    main()
