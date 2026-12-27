"""Repite con los libros de Tugesto el 390 y el 347 ya hechos y los compara: casilla a casilla y declarado a declarado.

  .venv/bin/python -m medicion.anuales [--ver]

Vale el justificante; si no se guardó, el borrador. Solo lee `contabilidad`; los nombres no se imprimen, solo el NIF tapado."""

import argparse
import re
import subprocess
import warnings

from facturas.anual import fichero_347, modelo_347, modelo_390
from facturas.informativas import fichero_190
from facturas.retenciones import resumen_anual

from .medir import ORIGEN
from .trimestres import CENTIMOS, apuntes

# El NIF del negocio va en el nombre de los ficheros de Tugesto
NIF = next((x.name.split("_")[3] for x in (ORIGEN / "modelos").glob("*/*_0A_390.390")), "")

CASILLAS = (
    "03",
    "04",
    "05",
    "06",
    "33",
    "34",
    "47",
    "190",
    "191",
    "603",
    "604",
    "605",
    "606",
    "48",
    "49",
    "50",
    "51",
    "639",
    "62",
    "64",
    "65",
    "86",
    "95",
    "99",
    "105",
    "108",
    "230",
)


def pdf(año, modelo):
    carpeta = ORIGEN / f"modelos/{año}"
    f = next(carpeta.glob(f"*_0A_{modelo}.{modelo}"), None)
    if not f:
        return None, None, ""
    n = f.name.split("_")[2]
    justificante = next(carpeta.glob(f"*_{n}_presentacion*.pdf"), None)
    texto = subprocess.run(
        [
            "pdftotext",
            "-layout",
            str(justificante or next(carpeta.glob(f"*_{n}_borrador_{modelo}.pdf"))),
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return f, texto, "justificante" if justificante else "borrador"


def casillas_390(texto):
    """En cada línea, «casilla importe» y, en las de tipos, «casilla base tipo casilla cuota»."""
    todas = {}
    for linea in texto.splitlines():
        for c, v in re.findall(r"(?<![\d.,])(\d{2,3})\s+(-?[\d.]+,\d\d)(?!\d)", linea):
            todas.setdefault(c, float(v.replace(".", "").replace(",", ".")))
    return todas


def declarados_347(f):
    """Registros de tipo 2 del fichero en el formato de Hacienda (500 posiciones). El alquiler del local, aparte: clave «AL»."""
    d = f.read_bytes().decode("latin-1")
    hay = {}
    for r in (d[i : i + 500] for i in range(0, len(d), 500)):
        if r[0] != "2":
            continue

        def imp(p):
            return (-1 if r[p] == "N" else 1) * int(r[p + 1 : p + 16]) / 100

        hay[r[17:26].strip(), r[81] + ("L" if r[99] == "X" else "")] = {
            "total": imp(82),
            "trimestres": [imp(135 + 32 * i) for i in range(4)],
        }
    return hay


def perceptores_190(f):
    """Clave → [importe de cada perceptor] del fichero del 190 (registros de tipo 2)."""
    d = f.read_bytes().decode("latin-1")
    hay = {}
    for r in (d[i:i + 500] for i in range(0, len(d), 500)):
        if r[0] == "2":
            hay.setdefault(r[77], []).append(int(r[81:94]) / 100)
    return hay


def de_190(f, año):
    """(quién declara, [(fila, lo escrito de cada uno)]) de un fichero del 190, para rehacerlo con `informativas.fichero_190`. Del año de cada
    hijo el fichero solo dice si tiene menos de tres: vale uno cualquiera de su tramo."""
    d = f.read_bytes().decode("latin-1")
    cab, *filas = (d[i:i + 500] for i in range(0, len(d), 500))
    quien = {"nif": cab[8:17], "nombre": cab[17:57], "telefono": cab[58:67], "contacto": cab[67:107], "correo": cab[175:225].strip()}
    lista = []
    for r in filas:
        def imp(a, b):
            return int(r[a - 1:b]) / 100

        def hijos(pequeños, otros):
            return ", ".join([str(año - 1)] * pequeños + [str(año - 10)] * otros)
        n3, e3, n, e = int(r[222]), int(r[223]), int(r[224:226]), int(r[226:228])
        lista.append(({"modelo": "190", "clave": r[77], "subclave": r[78:80], "nif": r[17:26], "nombre": r[35:75], "importe": imp(82, 94) + imp(256, 268),
                       "retencion": imp(95, 107) + imp(269, 281)},
                      {"nombre": r[35:75], "provincia": r[75:77], "nace": r[152:156], "situacion": r[156], "conyuge": r[157:166].strip(),
                       "discapacidad": r[166].strip("0"), "contrato": r[167], "movilidad": r[169].strip("0"), "vivienda": r[253].strip("0"),
                       "gastos": f"{imp(184, 196):.2f}".replace(".", ","), "hijos_medias": hijos(n3 - e3, n - e), "hijos_enteros": hijos(e3, e)}))
    return quien, lista


def _igual_byte_a_byte(suyo, nuestro):
    """Todo salvo el número de la declaración (posiciones 108 a 120 del primer registro), que lo pone cada programa."""
    distintas = sorted({i % 500 + 1 for i in range(min(len(suyo), len(nuestro))) if suyo[i] != nuestro[i] and not 107 <= i < 120})
    return "igual byte a byte (salvo el número de la declaración)" if len(suyo) == len(nuestro) and not distintas else f"distinto en las posiciones {distintas[:12]}"


def tapado(nif):
    return nif[:2] + "…" + nif[-2:]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ver", action="store_true")
    a = p.parse_args()
    warnings.filterwarnings("ignore", module="openpyxl")
    for año in (2024, 2025):
        ingresos, gastos = apuntes(año)
        f, texto, de = pdf(año, "390")
        if texto:
            real, m = casillas_390(texto), modelo_390(año, ingresos, gastos)
            no = [
                f"{c} ({m.get(c, 0) - real.get(c, 0):+.2f})" if a.ver else c
                for c in CASILLAS
                if abs(real.get(c, 0) - m.get(c, 0)) > CENTIMOS
            ]
            print(
                f"390 de {año} ({de}):",
                "igual" if not no else "distinto en " + ", ".join(no),
            )
        f, _, de = pdf(año, "190")
        if f:  # las retenciones de las nóminas no están en los libros: solo lo pagado
            real = perceptores_190(f)
            nuestro = {}
            for x in resumen_anual(gastos):
                if x["modelo"] == "190":
                    nuestro.setdefault(x["clave"], []).append(x["importe"])
            igual = {k: sorted(v) for k, v in real.items()} == {k: sorted(v) for k, v in nuestro.items()}
            print(f"190 de {año} ({de}):", "igual en perceptores y lo pagado" if igual else
                  f"distinto: Tugesto {sorted((k, sorted(v)) for k, v in real.items())}, nosotros {sorted((k, sorted(v)) for k, v in nuestro.items())}")
            quien, suyos = de_190(f, año)
            print(f"fichero 190 de {año}:", _igual_byte_a_byte(f.read_bytes(), fichero_190(año, quien, suyos)))
        f, _, de = pdf(año, "347")
        if f:  # el fichero: rehecho con nuestro programa a partir de lo que declaró Tugesto, ¿sale igual byte a byte?
            d = f.read_bytes().decode("latin-1")
            rs = [d[i:i + 500] for i in range(0, len(d), 500)]
            suyos = [{"nif": r[17:26].strip(), "nombre": r[35:75].strip(), "clave": r[81], "local": r[99] == "X", "provincia": r[76:78], **x}
                     for r in rs[1:] for x in [declarados_347(f)[r[17:26].strip(), r[81] + ("L" if r[99] == "X" else "")]]]
            quien = {"nif": rs[0][8:17], "nombre": rs[0][17:57], "telefono": rs[0][58:67], "contacto": rs[0][67:107]}
            print(f"fichero 347 de {año}:", _igual_byte_a_byte(f.read_bytes(), fichero_347(año, quien, suyos)))

            real, nuestro = (
                declarados_347(f),
                {(d["nif"], d["clave"] + ("L" if d["local"] else "")): d for d in modelo_347(ingresos, gastos, NIF)},
            )
            sobran, faltan = (
                sorted(set(nuestro) - set(real)),
                sorted(set(real) - set(nuestro)),
            )
            distintos = [
                k
                for k in set(real) & set(nuestro)
                if any(
                    abs(x - y) > CENTIMOS
                    for x, y in zip(real[k]["trimestres"], nuestro[k]["trimestres"])
                )
            ]
            print(
                f"347 de {año} ({de}): {len(real)} declarados, {len(set(real) & set(nuestro)) - len(distintos)} iguales, "
                f"{len(distintos)} con otro importe, {len(faltan)} que no sacamos, {len(sobran)} de más"
            )
            if a.ver:
                for k in sorted(distintos):
                    print(
                        f"   distinto {tapado(k[0])} {k[1]}: Tugesto {real[k]['trimestres']} nosotros {nuestro[k]['trimestres']}"
                    )
                for k in faltan:
                    print(f"   falta {tapado(k[0])} {k[1]}: {real[k]['total']:.2f}")
                for k in sobran:
                    print(f"   de más {tapado(k[0])} {k[1]}: {nuestro[k]['total']:.2f}")


if __name__ == "__main__":
    main()
