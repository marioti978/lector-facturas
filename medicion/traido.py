"""El camino entero de quien viene de Tugesto, con sus libros de verdad: se dejan en «Venir de otro programa» los de un año y los justificantes de lo presentado,
se traen, y se compara lo que sale aquí con lo que se presentó (cada casilla del 303, el 130 y el 390, y cada declarado del 347) y con la cuenta de pérdidas y
ganancias que daba Tugesto.

  .venv/bin/python -m medicion.traido [--ver]

`medicion.trimestres` hace la cuenta con las filas de los libros; esto, con el programa: lo que lee, en qué trimestre pone cada cosa y lo que deduce. Los bienes que
Tugesto amortiza y el IVA que quedaba del año anterior no van en sus libros: se escriben aparte, como haría una persona. Solo lee `contabilidad`; las carpetas son temporales. Sin `--ver`, solo qué
casillas no son iguales.

Lo que no sale igual tiene que tener su porqué (`PORQUES`: errores de lo presentado, o cosas que cada programa reparte a su manera) y ser lo mismo que la última vez, que queda en
`~/.local/share/facturas/medicion-traido.json`. Si no, acaba con 1; con `--guardar`, lo de ahora pasa a ser lo de siempre."""
import argparse
import csv
import json
import re
import sys
import tempfile
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import openpyxl

from facturas import cuentas, partidas, privado
from facturas.bandeja import Bandeja
from facturas.venir import Venida

from .anuales import CASILLAS as DEL_390, casillas_390, declarados_347, pdf
from .medir import ORIGEN, nif_propio
from .trimestres import CENTIMOS, filas, num, presentado, trimestre

# las que son un importe y salen en el justificante; las demás de esa lista son tipos de IVA o se calculan en el impreso
CASILLAS = {"303": ("04", "06", "07", "09", "12", "13", "27", "29", "41", "45", "46", "71", "78", "87", "110"), "130": ("01", "02", "03", "04", "05", "07", "12", "13", "14", "17", "19")}
# las partidas de la cuenta de resultados de Tugesto y las cuentas del plan que van a ellas. Las comisiones (754) y otros ingresos (759), que Tugesto pone aparte, aquí son ventas:
# para el IVA y el IRPF es lo mismo
RESULTADOS = {("1. Importe neto", "5. Otros ingresos"): ("70", "75"), ("4. Aprovisionamientos",): ("60", "61"), ("6. Gastos de personal",): ("64",),
              ("7. Otros gastos de explotación",): ("62", "63", "65"), ("8. Amortización",): ("68",), ("15. Gastos financieros",): ("66",)}


ULTIMA = Path.home() / ".local/share/facturas/medicion-traido.json"
# De lo que no sale igual, por qué: en qué (patrón), qué casillas (sin decirlas, todas) y la razón. Los importes no se escriben aquí
PORQUES = (
    (r"[123]T 2024 130", "", "se presentó con lo que se llevaba en el programa de antes, sin nada aún en Tugesto"),
    (r"4T 2024 130", "", "resta como pagado más de lo que se pagó, y los libros llevan gastos guardados después de presentarlo"),
    (r"4T 2024 303", "71 78 87 110", "se presentó sin restar el IVA a compensar que dejó el 3T"),
    (r"390 de 2024", "86 95", "da como ingresado lo que salía y no lo que se ingresó: sus 303 restaron lo que venía de antes"),
    (r"390 de 2024", "33 48 49 62 105 108 605 606 639", "unas ventas sin IVA puestas como «al 0 %» y fuera del volumen de operaciones, y un abono que no se separó"),
    (r"390 de 20\d\d", "230", "lo pagado sin IVA: ni la factura dice si es exento o no sujeto, ni Tugesto lo hace igual en todas"),
    (r"Cuenta de resultados de 202[45]", "4. 7.", "unas compras van como aprovisionamiento en uno y como otro gasto en el otro: la suma es la misma"),
    (r"Cuenta de resultados de 2024", "8.", "los bienes de ese año no van en los libros de Tugesto y aquí no se han dado de alta"),
    (r"Cuenta de resultados de 2026", "8.", "la del 4T, que Tugesto aún no había puesto"),
    (r"[1234]T 2026 (303|130)|Cuenta de resultados de 2026", "", "Tugesto dedujo más de una vez tres facturas: aquí cada una entra una vez"))


def porque(que, casilla):
    """Por qué esa cifra no sale igual, o «»."""
    return next((x for patron, cuales, x in PORQUES if re.fullmatch(patron, que) and (not cuales or any(casilla == c or c.endswith(".") and casilla.startswith(c) for c in cuales.split()))), "")


def _bienes(año):
    """Los que Tugesto amortiza ese año, con el porcentaje que sale de su primera cuota."""
    lista = []
    for _, dia, nombre, _, valor, *_ in list(csv.reader((ORIGEN / "libros/libro-bienes-inversion.csv").open(encoding="utf-8"), delimiter=";"))[1:]:
        desde, valor = "-".join(reversed(dia.split("/"))), float(valor.split()[0])
        suyas = [r for r in filas(año, "registro-compras-gastos") if str(r["Cuenta"]).startswith("681") and nombre[:20] in str(r["Nombre o razón social"])]
        if suyas and año > int(desde[:4]):
            dias = {1: 90, 2: 91, 3: 92, 4: 92}[trimestre(suyas[0]["Fecha contabilizado"])]
            lista.append({"nombre": nombre, "clase": "utiles", "fecha": desde, "valor": f"{valor}", "porcentaje": f"{num(suyas[0]['Base']) / valor / dias * 365 * 100:.0f}", "afecto": "100"})
    return lista


def uno(año):
    """(año, [(qué, [casillas iguales], [(casilla, lo presentado, lo que sale)])], lo que el programa dice que está dos veces en los libros)."""
    warnings.filterwarnings("ignore", module="openpyxl")
    with tempfile.TemporaryDirectory(prefix="traido-") as d:
        b = Bandeja(Path(d) / "carpeta")
        b.negocio = {"nombre": "De Tugesto", "nif": nif_propio()}
        v = Venida(b)
        for f in [f for f in sorted((ORIGEN / f"libros/{año}").glob("*.xlsx")) if "libro-registro" in f.name or "libro-iva" in f.name] + sorted((ORIGEN / f"modelos/{año}").glob("*_presentacion*.pdf")):
            v.dejar(f.name, f.read_bytes())
        dos = [x["texto"] for x in v.ver()["avisos"] if "dos veces" in x["texto"]]
        v.traer()
        cuentas.guardar_bienes(b, b.bienes["version"], _bienes(año))
        h = b.hoja(año)
        b.guardar_hoja(año, h | {"datos": h["datos"] | {"pendiente": f"{presentado(año, 1, '303')[0].get('110', 0):.2f}".replace(".", ",")}, "version": h["version"] + 1})
        p, sale = cuentas.preparar(b, año, 4), []
        distinto = {(x["t"], x["que"]): x["ahora"] for x in p["por_corregir"]}
        for t in sorted(p["hecho"]):
            for modelo, casillas in CASILLAS.items():
                real, aqui = presentado(año, t, modelo)[0], distinto.get((t, modelo))
                if modelo == "303":  # lo que se arrastra, en blanco es que no había nada
                    real = {"71": 0, "78": 0, "87": 0, "110": 0} | real
                iguales, no = [], []
                for c in casillas:
                    if c in real:
                        n = real[c] if aqui is None else aqui.get(c, 0)
                        (iguales.append(c) if abs(real[c] - n) <= CENTIMOS else no.append((c, real[c], n)))
                sale.append((f"{t}T {año} {modelo}", iguales, no))
        return año, sale + _del_año(b, año), dos


def _del_año(b, año):
    """El 390 y el 347 que se presentaron, y las partidas de la cuenta de resultados."""
    sale = []
    if pdf(año, "390")[1]:
        a, real = cuentas.anual(b, año), casillas_390(pdf(año, "390")[1])
        dos = [(c, real.get(c, 0), a["390"].get(c, 0)) for c in DEL_390 if c in real or a["390"].get(c)]
        sale.append((f"390 de {año}", *_partir(dos)))
        suyos = {(d["nif"], d["clave"] + ("L" if d["local"] else "")): d["trimestres"] for d in a["347"]}
        reales = {k: x["trimestres"] for k, x in declarados_347(pdf(año, "347")[0]).items()}
        dos = [(f"{k[0][:2]}…{k[0][-2:]} {k[1]} {q}T", x, y) for k in sorted({*suyos, *reales}) for q, (x, y) in enumerate(zip(reales.get(k, [0] * 4), suyos.get(k, [0] * 4)), 1)]
        sale.append((f"347 de {año}, {len(reales)} declarados por trimestres", *_partir(dos)))
    filas_ = openpyxl.load_workbook(ORIGEN / f"libros/{año}/{año}_cuenta-perdidas-y-ganancias.xlsx", data_only=True).worksheets[0].iter_rows(values_only=True)
    suyo = {str(f[0]).strip(): f[1] for f in filas_ if f[0] and isinstance(f[1], (int, float))}
    saldos = {}
    for x in (x for a in partidas.llevar(b, año)["asientos"] if a["orden"] < 9 for x in a["apuntes"]):  # sin la regularización ni el cierre
        saldos[x["cuenta"][:2]] = saldos.get(x["cuenta"][:2], 0) + x["haber"] - x["debe"]
    dos = [(" y ".join(ques), sum(n for k, n in suyo.items() if k.startswith(ques)), round(sum(n for c, n in saldos.items() if c in suyas), 2)) for ques, suyas in RESULTADOS.items()]
    return sale + [(f"Cuenta de resultados de {año}", *_partir(dos))]


def _partir(dos):
    """([lo que es igual], [(qué, lo suyo, lo de aquí) de lo que no])."""
    return [c for c, x, y in dos if abs(x - y) <= CENTIMOS], [x for x in dos if abs(x[1] - x[2]) > CENTIMOS]


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--ver", action="store_true")
    a.add_argument("--guardar", action="store_true", help="lo que sale distinto ahora, visto y dado por bueno")
    pide = a.parse_args()
    ver, bien, todos, hay = pide.ver, 0, 0, {}
    with ProcessPoolExecutor(3) as p:
        for año, sale, dos in p.map(uno, (2024, 2025, 2026)):
            for que, iguales, no in sale:
                bien, todos = bien + (not no), todos + 1
                hay |= {que: {c: round(n - real, 2) for c, real, n in no}} if no else {}
                print(f"{que}: " + (f"iguales las {len(iguales)} cifras" if not no else f"{len(iguales)} iguales; distinto en " + ", ".join(
                    f"{c} ({n - real:+.2f})" if ver else c for c, real, n in no)))
            for x in dos:
                print(f"  {año}: compras que el libro tiene dos veces y aquí entran una" + (f": {x}" if ver else ""))
    motivos = {}
    for que, casillas in hay.items():
        for c in casillas:
            motivos.setdefault(porque(que, c), []).append(f"{que}, {c}")
    sin = motivos.pop("", [])
    if ver:
        print("Por qué no son iguales:", *(f"  {x}: {'; '.join(dict.fromkeys(q.split(',')[0] for q in de))}" for x, de in motivos.items()), sep="\n")
    try:
        antes = json.loads(ULTIMA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        antes = None
    cambia = [] if antes is None or pide.guardar else [f"{que}, {c}" for que in sorted({*antes, *hay}) for c in sorted({*antes.get(que, {}), *hay.get(que, {})})
                                                   if abs(antes.get(que, {}).get(c, 0) - hay.get(que, {}).get(c, 0)) > CENTIMOS]
    if antes is None or pide.guardar:
        privado.sustituir(ULTIMA, json.dumps(hay, ensure_ascii=False, indent=1))
    if sin:
        print("SIN PORQUÉ:", "; ".join(sin))
    if cambia:
        print("HA CAMBIADO desde la última vez:", "; ".join(cambia))
    print(f"{bien} de {todos} iguales en todas sus cifras" + ("" if sin or bien == todos else f", y las otras {todos - bien}, cada una con su porqué"))
    return 1 if sin or cambia else 0


if __name__ == "__main__":
    sys.exit(main())
