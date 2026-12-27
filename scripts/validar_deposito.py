"""Valida un depósito digital (el ZIP que hace `python -m facturas deposito`) como lo haría el Registro, antes de presentarlo:

- DEPOSITO.XBRL con Arelle contra la taxonomía del PGC 2007 del ICAC (esquema, tuplas y cálculos). La taxonomía se descarga una vez de
  la web del ICAC (zip v1.7.1) a ~/.cache/facturas/taxonomia y se usa en local.
- DEPOSITO.XML contra el esquema XSD del anexo II (facturas/datos/deposito.xsd).

No va en el programa (Arelle y lxml son grandes): se usa con un entorno aparte, por ejemplo
    python3 -m venv ~/.cache/facturas/arelle && ~/.cache/facturas/arelle/bin/pip install arelle-release lxml
    ~/.cache/facturas/arelle/bin/python scripts/validar_deposito.py CARPETA/RRRRRNNNNNNNNNaaaab.ZIP
Sale con 0 si todo vale."""

import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

URL = "https://www.icac.gob.es/sites/default/files/pgc2007/v171/taxonomiaPGC2007_v1.7.1_20250101_r2.zip"
REMOTA = "https://www.icac.gob.es/sites/default/files/pgc2007/v171/"
CACHE = Path.home() / ".cache" / "facturas" / "taxonomia"
XSD = Path(__file__).resolve().parent.parent / "facturas" / "datos" / "deposito.xsd"


def taxonomia():
    raiz = next(CACHE.glob("*/taxonomia"), None)
    if raiz is None:
        CACHE.mkdir(parents=True, exist_ok=True)
        z = CACHE / "taxonomia.zip"
        urllib.request.urlretrieve(URL, z)
        zipfile.ZipFile(z).extractall(CACHE)
        raiz = next(CACHE.glob("*/taxonomia"))
    return raiz


def main(fichero):
    from lxml import etree

    z = zipfile.ZipFile(fichero)
    nombres = set(z.namelist())
    bien = {"DEPOSITO.XBRL", "DEPOSITO.XML"} <= nombres and all(
        "/" not in n for n in nombres
    )
    print("ZIP:", "bien" if bien else f"mal ({sorted(nombres)})")
    esquema = etree.XMLSchema(etree.parse(str(XSD)))
    xml_bien = esquema.validate(etree.fromstring(z.read("DEPOSITO.XML")))
    print("DEPOSITO.XML:", "bien" if xml_bien else esquema.error_log)
    with tempfile.TemporaryDirectory() as t:
        local = Path(t) / "deposito.xbrl"
        local.write_bytes(
            z.read("DEPOSITO.XBRL").replace(
                REMOTA.encode(), (str(taxonomia()) + "/").encode()
            )
        )
        log = Path(t) / "arelle.log"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "arelle.CntlrCmdLine",
                "-f",
                str(local),
                "-v",
                "--calcDecimals",
                "--logFile",
                str(log),
            ],
            capture_output=True,
            check=False,
        )
        errores = [
            l for l in log.read_text().splitlines() if not l.startswith("[info]")
        ]
    print("DEPOSITO.XBRL:", "bien" if not errores else "\n".join(errores))
    return 0 if bien and xml_bien and not errores else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
