"""Las bibliotecas de Python que usa el programa al funcionar (las de requirements.txt y lo que estas piden), con su licencia.

    .venv/bin/python scripts/licencias.py                 la lista
    .venv/bin/python scripts/licencias.py --comprobar     falla si alguna no tiene una licencia de las admitidas
    .venv/bin/python scripts/licencias.py --avisos F      escribe en F los avisos que hay que entregar con el programa

Se mira lo instalado (no se escribe a mano): versiones y licencias salen de los metadatos de cada paquete. Las herramientas de las
pruebas (pytest y lo suyo) no van con el programa y no salen. Los programas de fuera (poppler, tesseract, ImageMagick, openssl),
en `docs/licencias.md`."""

import re
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from packaging.requirements import Requirement

RAIZ = Path(__file__).resolve().parent.parent
# Permisivas: dejan vender el programa cerrado entregando su aviso y su texto. Una copyleft (GPL, LGPL, AGPL, MPL…) hay que mirarla antes.
ADMITIDAS = {
    "MIT",
    "BSD",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "PSF-2.0",
    "ISC",
}
CLASIFICADORES = {
    "MIT License": "MIT",
    "BSD License": "BSD",
    "Apache Software License": "Apache-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "ISC License (ISCL)": "ISC",
}
NOMBRES_LICENCIA = re.compile(r"(licen[cs]e|copying|notice|authors)", re.I)


def _nombre(n):
    return re.sub(r"[-_.]+", "-", n).lower()


def paquetes():
    """{nombre: distribución} de lo que pide requirements.txt, con lo que pide cada uno (sin extras ni lo de otras plataformas)."""
    pendientes = [
        Requirement(x).name
        for x in (RAIZ / "requirements.txt").read_text().splitlines()
        if x.strip() and not x.startswith("#")
    ]
    vistos = {}
    while pendientes:
        n = _nombre(pendientes.pop())
        if n in vistos:
            continue
        try:
            d = distribution(n)
        except PackageNotFoundError:
            sys.exit(
                f"{n} no está instalado: instala requirements.txt en este entorno antes."
            )
        vistos[n] = d
        for r in d.metadata.get_all("Requires-Dist") or []:
            req = Requirement(r)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                pendientes.append(req.name)
    return dict(sorted(vistos.items()))


def licencia(d):
    """La licencia en forma SPDX (o la más parecida), de la expresión del paquete o de sus clasificadores."""
    m = d.metadata
    if m.get("License-Expression"):
        return m["License-Expression"].strip()
    de_clasificadores = [
        CLASIFICADORES.get(c.rsplit(" :: ", 1)[-1], c.rsplit(" :: ", 1)[-1])
        for c in m.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if de_clasificadores:
        return " OR ".join(dict.fromkeys(de_clasificadores))
    texto = (m.get("License") or "").strip()
    return texto if texto and "\n" not in texto and len(texto) < 40 else "?"


def admitida(expresion):
    """Vale si alguna de las alternativas (OR) es admitida entera (todas sus partes AND lo son)."""
    for alternativa in re.split(r"\s+OR\s+", expresion.strip("() ")):
        partes = [p.strip("() ") for p in re.split(r"\s+AND\s+", alternativa)]
        if partes and all(p in ADMITIDAS for p in partes):
            return True
    return False


def web(d):
    m = d.metadata
    for u in m.get_all("Project-URL") or []:
        clave, _, url = u.partition(",")
        if clave.strip().lower() in (
            "source",
            "repository",
            "homepage",
            "home",
            "source code",
            "code",
        ):
            return url.strip()
    return (m.get("Home-page") or "").strip()


def textos(d):
    """[(nombre del fichero, texto)] de las licencias y avisos que lleva el paquete."""
    sale = []
    for f in d.files or []:
        if NOMBRES_LICENCIA.search(Path(str(f)).name) and not str(f).endswith(
            (".py", ".pyc")
        ):
            try:
                sale.append((str(f), Path(f.locate()).read_text(errors="replace")))
            except OSError:
                pass
    return sale


def main():
    lista = paquetes()
    if "--avisos" in sys.argv:
        destino = Path(sys.argv[sys.argv.index("--avisos") + 1])
        partes = [
            "AVISOS DE TERCEROS",
            "",
            "El programa usa estas bibliotecas de Python, cada una con su licencia, que se reproduce abajo.",
            "",
        ]
        for d in lista.values():
            partes += [
                "=" * 100,
                f"{d.metadata['Name']} {d.version} — {licencia(d)}",
                web(d),
                "",
            ]
            for nombre, texto in textos(d) or [
                ("", "(el paquete no trae el texto de su licencia: ver su web)")
            ]:
                partes += [f"--- {nombre}" if nombre else "", texto.rstrip(), ""]
        destino.write_text("\n".join(partes) + "\n")
        print(f"{len(lista)} bibliotecas en {destino}")
        return
    malas = []
    for d in lista.values():
        lic = licencia(d)
        bien = admitida(lic)
        malas += [] if bien else [d.metadata["Name"]]
        if "--comprobar" not in sys.argv:
            print(
                f"{'  ' if bien else '✗ '}{d.metadata['Name']:<22} {d.version:<10} {lic:<28} {web(d)}"
            )
    if malas:
        sys.exit(
            f"Con una licencia que hay que mirar antes de vender: {', '.join(malas)}"
        )
    if "--comprobar" in sys.argv:
        print(f"Las {len(lista)} bibliotecas tienen licencias permisivas.")


if __name__ == "__main__":
    main()
