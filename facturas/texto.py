"""Saca el texto de un PDF: el que lleva dentro o, si es un escaneo, por OCR. Todo en local."""
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MINIMO = 80  # menos letras que esto es un escaneo
ANCHO = 1000  # letras de un renglón de un PDF (`_del_pdf`)
MAXIMO = 180  # segundos por orden: un PDF estropeado puede dejarlas colgadas, y con ellas la lectura de todos los demás
# ImageMagick: en Windows su orden es «magick» («convert» es otra cosa de Windows, que convierte discos)
IMAGEMAGICK = "magick" if os.name == "nt" else "convert"
# Las imágenes que enseña un navegador (y abren Tesseract y los modelos) sin convertirlas; las HEIC de un iPhone y las TIFF, no
IMAGEN = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


def orden(*args):
    # un hilo por tesseract: varios a la vez con todos los núcleos cada uno van mucho más lentos
    entorno = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", env=entorno, timeout=MAXIMO).stdout
    except (OSError, subprocess.TimeoutExpired):
        # el programa no está instalado (lo dice `comprobar`) o se ha quedado colgado con ese fichero: sin texto, la mira una persona
        return ""


def hay_ocr():
    """Si este ordenador tiene con qué sacar el texto de una foto o de un escaneo."""
    return shutil.which("tesseract") is not None


def tipo(f):
    """'pdf', 'foto' o '' por el contenido: hay «facturas.pdf» que son fotos, o páginas web mal descargadas."""
    with open(f, "rb") as x:
        return tipo_de(x.read(1024))


def tipo_de(b):
    """Lo mismo, del principio del fichero."""
    if b"%PDF" in b:
        return "pdf"
    foto = b.startswith((b"\xff\xd8\xff", b"\x89PNG", b"II*\0", b"MM\0*")) or b[4:8] == b"ftyp" or b[8:12] == b"WEBP"
    return "foto" if foto else ""


def imagenes(f, carpeta, alto=3500, paginas=3, realzar=False, gris=True):
    """Páginas con `alto` píxeles. No por puntos: muchos escaneos declaran mal su tamaño."""
    if not shutil.which(IMAGEMAGICK):  # sin ImageMagick, el PNG lo hace pdftoppm (más lento, pero se ven), y una foto va tal cual
        if tipo(f) == "pdf":
            orden("pdftoppm", "-png", "-scale-to", str(alto), "-l", str(paginas), *["-gray"] * gris, str(f), f"{carpeta}/p")
        elif formato := _formato(f):
            shutil.copyfile(f, f"{carpeta}/p1{formato}")
        return hechas(carpeta)
    if tipo(f) == "pdf":
        orden("pdftoppm", "-scale-to", str(alto), "-l", str(paginas), *["-gray"] * gris, str(f), f"{carpeta}/p")
    else:
        # sobre blanco: un PNG con el fondo transparente (una factura exportada, un pantallazo) salía con la página negra
        orden(IMAGEMAGICK, f"{f}[0]", "-auto-orient", "-background", "white", "-alpha", "remove", "-alpha", "off",
               *["-colorspace", "Gray"] * gris, "-resize", f"{alto}x{alto}", f"{carpeta}/p1.ppm")
    # el PNG lo hace `convert` con poca compresión: el de pdftoppm tarda más de diez veces más
    for i in Path(carpeta).glob("p*.p[gp]m"):
        orden(IMAGEMAGICK, str(i), *["-normalize", "-despeckle"] * realzar, "-quality", "15", str(i.with_suffix(".png")))
        i.unlink()
    return hechas(carpeta)


def hechas(carpeta):
    """Las imágenes que `imagenes` dejó en esa carpeta, por orden."""
    return sorted(x for x in Path(carpeta).glob("p*") if x.suffix in IMAGEN)


def _formato(f):
    """Cómo termina el nombre de una imagen que se puede enseñar tal cual, por su contenido; «» si no se puede."""
    with open(f, "rb") as x:
        b = x.read(16)
    return ".jpg" if b.startswith(b"\xff\xd8\xff") else ".png" if b.startswith(b"\x89PNG") else ".webp" if b[8:12] == b"WEBP" else ""


def no_se_ve(f):
    """Por qué no hay ninguna imagen de ese fichero que enseñar, dicho para una persona."""
    que = tipo(f)
    if not que:
        return "Este fichero no es un PDF ni una foto, aunque lo parezca por el nombre. Suele ser una página web mal descargada: vuelve a bajar la factura o apártalo."
    if que == "foto" and not shutil.which(IMAGEMAGICK):
        return "Esta foto no se puede enseñar en este ordenador: le falta ImageMagick, un programa gratuito. O guárdala como JPG y añádela otra vez."
    if que == "pdf" and not shutil.which("pdftoppm"):
        return "Las páginas de los PDF no se pueden enseñar en este ordenador: le falta poppler, un programa gratuito."
    return "Este fichero está estropeado o se descargó a medias: no se puede enseñar. Vuelve a bajar la factura."


def paginas(f):
    """Cuántas páginas tiene un PDF o un TIFF; una foto, una. 0 si no se puede saber."""
    que = tipo(f)
    if que == "pdf":
        m = re.search(r"^Pages:\s+(\d+)", orden("pdfinfo", str(f)), re.M)
        return int(m[1]) if m else 0
    if que == "foto" and Path(f).suffix.lower() in (".tif", ".tiff"):  # `imagenes` solo enseña la primera
        m = re.match(r"\d+", orden(*(["magick", "identify"] if os.name == "nt" else ["identify"]), "-format", "%n ", str(f)))
        return int(m[0]) if m else 0
    return 1 if que else 0


def _del_pdf(f):
    """El texto de un PDF, sin renglones de más de `ANCHO` letras, que no los tiene ninguna factura: lo que se busca en cada uno tarda según su largo al cuadrado, y con uno de cien mil, en
    un PDF hecho para eso, leerlo no acababa nunca y paraba el programa."""
    renglones = orden("pdftotext", "-layout", str(f), "-").split("\n")
    return "\n".join(l[i:i + ANCHO] for l in renglones for i in range(0, len(l) or 1, ANCHO))


def capa(f):
    """El texto que lleva dentro un PDF, sin OCR; vacío si no es un PDF o si es un escaneo (o no está pdftotext)."""
    t = _del_pdf(f) if tipo(f) == "pdf" else ""
    return t if len(re.sub(r"\s", "", t)) > MINIMO else ""


def leer_texto(f):
    """(texto, origen) con origen 'texto', 'escaneo' o 'ilegible'."""
    que = tipo(f)
    if not que:
        return "", "ilegible"
    t = _del_pdf(f) if que == "pdf" else ""
    if len(re.sub(r"\s", "", t)) > MINIMO:
        return t, "texto"
    with tempfile.TemporaryDirectory() as c, ThreadPoolExecutor(3) as hilos:
        # tres formas de buscar el texto en la página: cada una encuentra cosas que las otras se dejan
        pasadas = [(str(i), p) for i in imagenes(f, c, realzar=True) for p in ("4", "6", "11")]
        salen = list(hilos.map(lambda x: orden("tesseract", x[0], "-", "-l", "spa", "--psm", x[1], "-c", "preserve_interword_spaces=1"), pasadas))
        # un salto de página entre las hojas, como en el texto de un PDF: por ahí se ve si lleva más de una factura (`separar`)
        return "\n\f\n".join("\n".join(salen[k:k + 3]) for k in range(0, len(salen), 3)), "escaneo"


def recortar(texto, inicio=3500, final=5500):
    """El emisor está al principio y los totales al final: de las facturas largas se quita el medio."""
    texto = re.sub(r" {3,}", "   ", re.sub(r"\n\s*\n+", "\n", texto))
    return texto if len(texto) <= inicio + final else texto[:inicio] + "\n[…]\n" + texto[-final:]
