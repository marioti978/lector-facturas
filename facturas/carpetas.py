"""La carpeta de un negocio sin tener que saberse dónde está: la que se propone al empezar, elegir otra en una lista (la puerta), abrirla en el
explorador de ficheros y añadir en ella facturas desde la pantalla. Antes había que escribir la ruta entera y copiar los ficheros a mano."""

import hashlib
import os
import re
import stat
import subprocess
import sys
import unicodedata
from pathlib import Path

from . import privado
from .electronica import FORMATOS as ELECTRONICAS
from .extracto import es_xml
from .portal import OTROS, NoVale
from .texto import tipo_de

MUCHAS = 400  # carpetas que se enseñan de una vez
MAXIMO = 100_000_000  # bytes de un fichero: aquí no llega de fuera, pero hay que tenerlo entero en la memoria
COMILLAS = {'"': '"', "'": "'", "“": "”", "«": "»"}
RESERVADOS = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)  # nombres que Windows no deja poner


def ruta(texto):
    """La que escribe o pega una persona: sin los espacios ni las comillas que le pone Windows al copiarla («Copiar como ruta de acceso»)."""
    t = str(texto or "").replace("\0", "").strip()
    if len(t) > 1 and COMILLAS.get(t[0]) == t[-1]:
        t = t[1:-1].strip()
    try:
        return Path(t).expanduser()
    except RuntimeError:  # «~alguien», que no está en este ordenador
        return Path(t)


def limpio(nombre, largo=80):
    """Un nombre que vale para un fichero o una carpeta también en Windows: ni sus signos, ni los que se guarda, ni puntos o espacios en las puntas."""
    t = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", unicodedata.normalize("NFC", str(nombre))).split()).strip(" .")
    return ("_" * bool(RESERVADOS.fullmatch(t)) + t)[:largo].rstrip(" .")


def raiz():
    """Donde se proponen las nuevas. No es «Documentos»: en Windows suele estar en OneDrive, que manda a Internet lo que hay dentro y coge los ficheros
    mientras el programa los está cambiando."""
    return Path.home() / "Asiento"


def _se_ve(x):
    try:
        return (not x.name.startswith(".") and x.is_dir()
                and not getattr(x.stat(follow_symlinks=False), "st_file_attributes", 0) & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))
    except OSError:
        return False


def _sitios():
    """Por dónde empezar a buscar: la carpeta de la persona, las suyas de siempre y los discos."""
    casa = Path.home()
    sale = [("Tu carpeta", casa), *((n, f) for n, otro in (("Asiento", ""), ("Escritorio", "Desktop"), ("Documentos", "Documents"), ("Descargas", "Downloads"))
                                    for f in (casa / n, casa / (otro or n), casa / "OneDrive" / n, casa / "OneDrive" / (otro or n)))]
    if os.name == "nt":
        sale += [(f"Disco {d[0]}", Path(d)) for d in (os.listdrives() if hasattr(os, "listdrives") else ["C:\\"])]
    else:
        for sitio in ("/media/*/*", "/run/media/*/*", "/Volumes/*"):
            sale += [(f.name, f) for f in sorted(Path("/").glob(sitio[1:]))]
    vistos = {}
    for nombre, f in sale:
        if nombre not in vistos and f.is_dir():
            vistos[nombre] = {"nombre": nombre, "ruta": str(f)}
    return list(vistos.values())


def listar(en=""):
    """Las carpetas que hay dentro de `en` (o de la de la persona), y cuáles son ya de un negocio. Si `en` no existe todavía, las de la más cercana que sí."""
    c = Path(os.path.abspath(ruta(en))) if str(en or "").strip() else Path.home()
    while not c.is_dir() and c != c.parent:
        c = c.parent
    try:
        with os.scandir(c) as hay:
            dentro = sorted((x for x in hay if _se_ve(x)), key=lambda x: x.name.casefold())
    except OSError:
        raise ValueError(f"No se puede ver lo que hay en «{c}».") from None
    return {
        "en": str(c),
        "arriba": str(c.parent) if c != c.parent else "",
        "negocio": (c / ".facturas").is_dir(),
        "carpetas": [{"nombre": x.name, "ruta": x.path, "negocio": os.path.isdir(os.path.join(x.path, ".facturas"))} for x in dentro[:MUCHAS]],
        "de_mas": max(0, len(dentro) - MUCHAS),
        "sitios": _sitios(),
    }


def abrir(carpeta):
    """La enseña en el explorador de ficheros de este ordenador. ValueError si no se puede."""
    try:
        if os.name == "nt":
            os.startfile(carpeta)
        else:
            nada = subprocess.DEVNULL
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(carpeta)], stdin=nada, stdout=nada, stderr=nada, start_new_session=True)
    except OSError:
        raise ValueError(f"No se puede abrir desde aquí. Está en {carpeta}") from None


def dejar(b, nombre, contenido):
    """Una factura que se añade desde la pantalla: queda en la carpeta con su nombre, igual que si se hubiera copiado a mano (sin leer). Devuelve cómo se
    llama y si ya estaba, aunque fuera con otro nombre. `portal.NoVale`, con lo que hay que hacer, si no es una factura."""
    from .bandeja import FORMATOS

    nombre = limpio(nombre, 200) or "factura"
    base, punto, ext = nombre.rpartition(".")
    ext = f".{ext.lower()}" if punto else ""
    if ext in OTROS or es_xml(contenido):
        raise NoVale("no es una factura. El extracto del banco se añade en «Banco», y los libros de otro programa, en «Venir de otro programa» (desde «Inicio»).")
    if ext not in FORMATOS | ELECTRONICAS:
        raise NoVale("no se puede añadir: valen los PDF, las fotos (JPG, PNG, HEIC, WEBP, TIFF) y las facturas electrónicas (XML)."
                     + (" Si es un ZIP, sácalas antes de él." if ext in (".zip", ".rar", ".7z") else ""))
    if not contenido:
        raise NoVale("está vacío: vuelve a descargarlo.")
    if ext in ELECTRONICAS:
        bien = contenido.lstrip(b"\xef\xbb\xbf\xff\xfe \t\r\n\0")[:1] == b"<"
    else:
        bien = tipo_de(contenido[:1024])  # un PDF que en realidad es una foto se lee igual
    if not bien:
        raise NoVale("no se puede abrir: no es lo que dice su nombre, o se descargó a medias.")
    if esta := b.donde_ya(hashlib.sha256(contenido).hexdigest()[:24]):
        return {"fichero": esta.name, "estaba": True}
    base, n = base[:100].rstrip(" ."), 1
    while not privado.reservar(f := b.carpeta / f"{base}{f' ({n})' * (n > 1)}{ext}"):  # dos a la vez no se quedan con el mismo nombre
        n += 1
    try:
        privado.sustituir(f, contenido)  # entero o nada
    except BaseException:
        f.unlink(missing_ok=True)
        raise
    return {"fichero": f.name, "estaba": False}
