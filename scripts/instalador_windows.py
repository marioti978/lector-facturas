"""Hace el instalador de Asiento para Windows (64 bits) desde Linux, sin Windows ni Wine:

    .venv/bin/python scripts/instalador_windows.py [--salida CARPETA] [--con-productor]

Junta lo que se instala en una carpeta y la empaqueta con NSIS (`makensis`; en Debian, `sudo apt install nsis`):

- Python embebido para Windows (de python.org) con las bibliotecas de requirements.txt para Windows (de PyPI, en las mismas versiones
  que el entorno de aquí, para que los avisos de licencias casen).
- El programa (la carpeta `facturas`, sin cachés ni `productor.json` salvo `--con-productor`: sin él no se emite, ni en pruebas).
- poppler (texto y páginas de los PDF; solo las órdenes que usa el programa y las bibliotecas que ellas cargan, `solo_lo_que_usa`) y
  OpenSSL (firmar Facturae y TicketBAI), en `herramientas`. Tesseract no va: pesa mucho y es
  opcional; `comprobar` dice cómo instalarlo.
- `Asiento.cmd`, que abre el programa, su icono (`scripts/icono_windows.py`) y los avisos de licencias de todo lo que va dentro.

Lo que se descarga se comprueba con su huella SHA-256 (apuntada aquí; al cambiar de versión se apunta la nueva) y se guarda en
~/.cache/facturas/instalador. El instalador sale en `<salida>/Asiento-<versión>-instalar.exe` (por defecto, en esa misma caché).
Probarlo en un Windows de verdad antes de darlo a nadie."""

import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
import urllib.request
import zipfile
from importlib.metadata import version as instalada
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CACHE = Path.home() / ".cache/facturas/instalador"
PYTHON = "3.14.11"
DESCARGAS = {
    # nombre: (dirección, SHA-256). Python: python.org. poppler: compilación para Windows de github.com/oschwartz10612/poppler-windows
    # (la huella es la que publica GitHub). OpenSSL: FireDaemon, firmado por ellos (Authenticode).
    "python": (
        f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
        "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
    ),
    "poppler": (
        "https://github.com/oschwartz10612/poppler-windows/releases/download/v26.09.0-0/Release-26.09.0-0.zip",
        "7a6f256a0ddf7536182246a5733331bf4677cbcc34f4663774947ad34556c8d0",
    ),
    "openssl": (
        "https://download.firedaemon.com/FireDaemon-OpenSSL/openssl-3.5.10.zip",
        "4526dede16e734b270873920ff5c49b3902bdc00c63dd8fb140e76d225553c98",
    ),
}
# las órdenes de poppler que llama el programa (una prueba mira que estén todas)
POPPLER = ("pdfdetach", "pdfimages", "pdfinfo", "pdfseparate", "pdftoppm", "pdftotext", "pdfunite")
# los documentos a los que manda la ayuda: quien lo instala no tiene el repositorio (una prueba mira que estén todos)
DOCUMENTOS = ("agente-mcp.md", "datos-y-privacidad.md")
# lo que esas órdenes cargan y ya trae Windows: cualquier otra cosa que falte en la carpeta para el instalador
DE_WINDOWS = {
    f"{n}.dll"
    for n in "advapi32 bcrypt crypt32 gdi32 iphlpapi kernel32 ntdll ole32 secur32 shell32 user32 wldap32 ws2_32".split()
}
LEEME = """Asiento {version}

Se abre con el icono «Asiento» del escritorio o del menú Inicio: abre la puerta del programa en el navegador. Mientras está abierto
hay una ventana minimizada en la barra de tareas; al cerrarla se cierra el programa.

Los datos de cada cliente están en su carpeta, no aquí: desinstalar o actualizar no los toca. Haz copias fuera del ordenador.

Para leer escaneos y fotos hace falta Tesseract con el idioma español (opcional). Qué falta y cómo instalarlo: abre «Símbolo del
sistema» en esta carpeta y escribe: Asiento.cmd comprobar

Cada versión vale seis meses; antes de que caduque, el programa avisa. Las licencias de lo que va dentro, en la carpeta «licencias».
"""


def bajar(nombre):
    url, huella = DESCARGAS[nombre]
    f = CACHE / url.rsplit("/", 1)[1]
    if not f.exists():
        print(f"Descargando {url}")
        tmp = f.with_suffix(".parcial")
        with urllib.request.urlopen(url, timeout=300) as r, open(tmp, "wb") as s:
            shutil.copyfileobj(r, s)
        tmp.replace(f)
    real = hashlib.sha256(f.read_bytes()).hexdigest()
    if real != huella:
        f.unlink()
        sys.exit(
            f"{f.name}: la huella no es la apuntada ({real}). Se ha borrado: no se usa."
        )
    return f


def _sacar(zipf, prefijo, destino, solo=None):
    """Saca del ZIP lo que empieza por `prefijo` (sin él) en `destino`; `solo`: función que decide qué ficheros sí."""
    with zipfile.ZipFile(zipf) as z:
        for i in z.infolist():
            if i.is_dir() or not i.filename.startswith(prefijo):
                continue
            rel = i.filename[len(prefijo) :]
            if solo and not solo(rel):
                continue
            d = destino / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            d.write_bytes(z.read(i))


def que_carga(f):
    """Las DLL que un ejecutable o una DLL de Windows de 64 bits carga: las de su tabla de importación y las de la de carga retrasada."""
    b = f.read_bytes()
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    if b[pe : pe + 4] != b"PE\0\0" or b[pe + 24 : pe + 26] != b"\x0b\x02":
        sys.exit(f"{f.name}: no es un ejecutable de Windows de 64 bits")
    cuantas, opcional = struct.unpack_from("<H", b, pe + 6)[0], struct.unpack_from("<H", b, pe + 20)[0]
    secciones = [struct.unpack_from("<IIII", b, pe + 24 + opcional + 40 * i + 8) for i in range(cuantas)]

    def sitio(rva):  # de la dirección en memoria a la del fichero
        for _, en_memoria, largo, en_fichero in secciones:
            if en_memoria <= rva < en_memoria + largo:
                return rva - en_memoria + en_fichero
        sys.exit(f"{f.name}: una importación fuera de sus secciones")

    hay = set()
    for tabla, tamaño, nombre in ((1, 20, 12), (13, 32, 4)):
        rva = struct.unpack_from("<I", b, pe + 24 + 112 + 8 * tabla)[0]
        if not rva:
            continue
        p = sitio(rva)
        while donde := struct.unpack_from("<I", b, p + nombre)[0]:
            i = sitio(donde)
            hay.add(b[i : b.index(b"\0", i)].decode("ascii").lower())
            p += tamaño
    return hay


def solo_lo_que_usa(carpeta, ordenes):
    """Quita de `carpeta` lo que no hace falta para esas órdenes: poppler viene con cinco más y con las bibliotecas de todas, y con ellas
    era más de la mitad de lo instalado."""
    hay = {f.name.lower(): f for f in carpeta.iterdir()}
    usa, pendientes = set(), [f"{o}.exe" for o in ordenes]
    while pendientes:
        n = pendientes.pop()
        if n in usa or n in DE_WINDOWS:
            continue
        if n not in hay:
            sys.exit(f"Falta {n} en {carpeta.name}: ¿ha cambiado lo que trae?")
        usa.add(n)
        pendientes += que_carga(hay[n])
    for n, f in hay.items():
        if n not in usa:
            f.unlink()


def montar(origen, con_productor):
    from facturas.version import VERSION

    shutil.rmtree(origen, ignore_errors=True)
    py, sitio = origen / "python", origen / "python/Lib/site-packages"
    _sacar(bajar("python"), "", py)
    pth = py / f"python{PYTHON.split('.')[0]}{PYTHON.split('.')[1]}._pth"
    # dónde busca los módulos: lo suyo, las bibliotecas y el programa (sin site: no mira nada del Windows donde se instala)
    pth.write_text(
        "\r\n".join(
            [
                pth.read_text().splitlines()[0],
                ".",
                "Lib\\site-packages",
                "..\\programa",
                "",
            ]
        )
    )
    # las bibliotecas, para Windows y en las versiones de aquí
    fijas = CACHE / "versiones.txt"
    nombres = [
        l.split(">")[0].split("<")[0].split("=")[0].strip()
        for l in (RAIZ / "requirements.txt").read_text().splitlines()
        if l.strip()
    ]
    lista = subprocess.run(
        [sys.executable, str(RAIZ / "scripts/licencias.py")],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    paquetes = {}
    for linea in lista.splitlines():  # «nombre versión licencia»
        partes = linea.split()
        if len(partes) >= 2 and partes[1][:1].isdigit():
            paquetes[partes[0]] = partes[1]
    for n in nombres:
        paquetes.setdefault(n, instalada(n))
    fijas.write_text("".join(f"{n}=={v}\n" for n, v in sorted(paquetes.items())))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "--target",
            str(sitio),
            "--platform",
            "win_amd64",
            "--python-version",
            ".".join(PYTHON.split(".")[:2]),
            "--implementation",
            "cp",
            "--only-binary=:all:",
            "--no-compile",
            "-r",
            str(RAIZ / "requirements.txt"),
            "-c",
            str(fijas),
        ],
        check=True,
    )
    shutil.rmtree(sitio / "bin", ignore_errors=True)
    # el programa
    no = shutil.ignore_patterns(
        "__pycache__", "*.pyc", *([] if con_productor else ["productor.json"])
    )
    shutil.copytree(RAIZ / "facturas", origen / "programa/facturas", ignore=no)
    # las herramientas: de poppler, lo que usa el programa; de OpenSSL, sin los símbolos de depuración
    _sacar(
        bajar("poppler"),
        "poppler-26.09.0/Library/bin/",
        origen / "herramientas/poppler",
        lambda r: r.endswith((".exe", ".dll")),
    )
    solo_lo_que_usa(origen / "herramientas/poppler", POPPLER)
    _sacar(
        bajar("openssl"),
        "x64/bin/",
        origen / "herramientas/openssl",
        lambda r: r.endswith((".exe", ".dll")),
    )
    # con lo que abre los .pfx que exportaban Windows y los navegadores de hace años (`certificados._modulos`)
    _sacar(bajar("openssl"), "x64/lib/ossl-modules/", origen / "herramientas/openssl", lambda r: r == "legacy.dll")
    # licencias
    lic = origen / "licencias"
    lic.mkdir()
    subprocess.run(
        [
            sys.executable,
            str(RAIZ / "scripts/licencias.py"),
            "--avisos",
            str(lic / "bibliotecas.txt"),
        ],
        check=True,
    )
    shutil.copy(py / "LICENSE.txt", lic / "python.txt")
    _sacar(
        bajar("poppler"),
        "poppler-26.09.0/share/poppler/",
        lic / "poppler",
        lambda r: r.startswith(("COPYING", "README")),
    )
    (lic / "poppler/FUENTE.txt").write_text(
        "poppler (GPL): https://poppler.freedesktop.org/  Compilación para Windows: "
        f"{DESCARGAS['poppler'][0]}\r\n"
    )
    _sacar(bajar("openssl"), "", lic / "openssl", lambda r: r == "LICENSE.txt")
    # lo que abre el programa (en Windows, con finales de línea CRLF)
    (origen / "Asiento.cmd").write_bytes(
        (RAIZ / "scripts/windows/Asiento.cmd")
        .read_text()
        .replace("\n", "\r\n")
        .encode("cp850")  # la página de códigos de la consola en España
    )
    shutil.copyfile(RAIZ / "scripts/windows/asiento.ico", origen / "asiento.ico")
    (origen / "docs").mkdir()
    for n in DOCUMENTOS:
        shutil.copyfile(RAIZ / "docs" / n, origen / "docs" / n)
    (origen / "LEEME.txt").write_bytes(
        LEEME.format(version=VERSION).replace("\n", "\r\n").encode("utf-8-sig")
    )
    return VERSION


def main():
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--salida", type=Path, default=CACHE)
    a.add_argument(
        "--con-productor",
        action="store_true",
        help="incluir facturas/productor.json (para venderlo)",
    )
    a = a.parse_args()
    if not shutil.which("makensis"):
        sys.exit("Falta NSIS: sudo apt install nsis")
    CACHE.mkdir(parents=True, exist_ok=True)
    origen = CACHE / "origen"
    version = montar(origen, a.con_productor)
    a.salida.mkdir(parents=True, exist_ok=True)
    salida = (a.salida / f"Asiento-{version}-instalar.exe").resolve()
    subprocess.run(
        [
            "makensis",
            "-V2",
            f"-DVERSION={version}",
            f"-DORIGEN={origen}",
            f"-DDIBUJOS={RAIZ / 'scripts/windows'}",
            f"-DSALIDA={salida}",
            str(RAIZ / "scripts/windows/asiento.nsi"),
        ],
        check=True,
    )
    print(f"{salida} ({salida.stat().st_size / 1e6:.0f} MB)")
    print("SHA-256:", hashlib.sha256(salida.read_bytes()).hexdigest())


if __name__ == "__main__":
    sys.path.insert(0, str(RAIZ))
    main()
