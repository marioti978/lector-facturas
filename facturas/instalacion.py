"""Lo que necesita el programa en este ordenador, comprobado: Python, sus bibliotecas y los programas de fuera que usa, para qué sirve
cada uno y cómo se instala si falta. `python -m facturas comprobar`."""

import importlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import privado

# (orden, para qué, imprescindible, cómo se instala en Debian/Ubuntu, en macOS con Homebrew, en Windows)
PROGRAMAS = (
    (
        "pdftotext",
        "leer el texto de las facturas en PDF",
        True,
        "poppler-utils",
        "poppler",
        "poppler (por ejemplo, con winget o scoop)",
    ),
    (
        "pdftoppm",
        "ver las páginas de las facturas en la pantalla",
        True,
        "poppler-utils",
        "poppler",
        "poppler",
    ),
    (
        "pdfdetach",
        "sacar la factura electrónica que va dentro de un PDF (Factur-X)",
        False,
        "poppler-utils",
        "poppler",
        "poppler",
    ),
    (
        "pdfseparate",
        "separar un PDF que trae varias facturas",
        False,
        "poppler-utils",
        "poppler",
        "poppler",
    ),
    (
        "tesseract",
        "leer las facturas escaneadas o en foto (OCR en español)",
        False,
        "tesseract-ocr tesseract-ocr-spa",
        "tesseract tesseract-lang",
        "Tesseract de UB Mannheim, con el idioma español",
    ),
    (
        "magick" if os.name == "nt" else "convert",
        "preparar las fotos de las facturas para leerlas (y ver antes las páginas de los PDF)",
        False,
        "imagemagick",
        "imagemagick",
        "ImageMagick",
    ),
    (
        "openssl",
        "abrir el certificado del negocio (.p12 o .pfx) para mandar las facturas a la AEAT, y firmarlas en Facturae",
        False,
        "openssl",
        "openssl",
        "OpenSSL (por ejemplo, con winget)",
    ),
)
# En Windows, el instalador de Tesseract no se añade al PATH (y el de ImageMagick, solo si se marca): instalado como dice `comprobar`, el programa seguía
# sin encontrarlo. (variable de Windows, carpeta dentro de ella)
DONDE_SE_INSTALAN = (("ProgramFiles", "Tesseract-OCR"), ("LOCALAPPDATA", "Programs/Tesseract-OCR"), ("LOCALAPPDATA", "Tesseract-OCR"),
                     ("ProgramFiles(x86)", "Tesseract-OCR"), ("ProgramFiles", "ImageMagick-*"))
BIBLIOTECAS = (
    ("openpyxl", "los Excel"),
    ("xlrd", "leer libros .xls de otros programas"),
    ("segno", "el código QR de las facturas que se emiten"),
    ("anthropic", "leer facturas con la API de Claude"),
)


def al_path():
    """En Windows, pone al final del PATH de este programa dónde se instalan los que necesita y no se añaden solos."""
    if not privado.EN_WINDOWS:
        return
    hay = [str(c) for variable, nombre in DONDE_SE_INSTALAN if os.environ.get(variable) for c in sorted(Path(os.environ[variable]).glob(nombre)) if c.is_dir()]
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), *hay])


def _version(orden):
    try:
        r = subprocess.run(
            [
                orden,
                "-v"
                if orden.startswith("pdf")
                else "version" if orden == "openssl" else "--version",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        texto = (r.stdout or r.stderr).strip().splitlines()
        return texto[0][:60] if texto else "sí"
    except (OSError, subprocess.SubprocessError):
        return "sí"


def comprobar():
    """[(qué, bien, detalle)] y si falta algo imprescindible."""
    sale, falta = [], False
    ok = sys.version_info >= (3, 11)
    sale.append(
        (
            "Python",
            ok,
            platform.python_version()
            + ("" if ok else ": hace falta la 3.11 o más nueva"),
        )
    )
    falta |= not ok
    for nombre, para in BIBLIOTECAS:
        try:
            importlib.import_module(nombre)
            sale.append((f"biblioteca {nombre}", True, para))
        except ImportError:
            sale.append(
                (
                    f"biblioteca {nombre}",
                    False,
                    f"para {para}: pip install -r requirements.txt",
                )
            )
            falta |= nombre != "anthropic"
    so = platform.system()
    for orden, para, imprescindible, debian, mac, windows in PROGRAMAS:
        if shutil.which(orden):
            sale.append((orden, True, f"{para} ({_version(orden)})"))
            continue
        como = {
            "Linux": f"sudo apt install {debian}",
            "Darwin": f"brew install {mac}",
        }.get(so, f"instala {windows}")
        sale.append(
            (
                orden,
                False,
                f"para {para}{'' if imprescindible else ' (sin él, eso no se puede hacer)'}: {como}",
            )
        )
        falta |= imprescindible
    if shutil.which("tesseract"):
        try:
            idiomas = subprocess.run(
                ["tesseract", "--list-langs"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.split()
        except (OSError, subprocess.SubprocessError):
            idiomas = []
        sale.append(
            (
                "tesseract: español",
                "spa" in idiomas,
                "para leer escaneos en español"
                if "spa" in idiomas
                else "falta el idioma español: "
                + {
                    "Linux": "sudo apt install tesseract-ocr-spa",
                    "Darwin": "brew install tesseract-lang",
                }.get(so, "añádelo al instalar Tesseract"),
            )
        )
    maquina = Path(
        os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas"
    )
    try:
        maquina.mkdir(mode=0o700, parents=True, exist_ok=True)
        prueba = maquina / ".prueba"
        prueba.write_text("")
        prueba.unlink()
        sale.append(("carpeta del programa", True, str(maquina)))
    except OSError as e:
        sale.append(
            (
                "carpeta del programa",
                False,
                f"{maquina}: no se puede escribir ({type(e).__name__})",
            )
        )
        falta = True
    return sale, falta
