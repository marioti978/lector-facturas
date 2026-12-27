"""Saca de los diseños de registro de la AEAT (los Excel de «Ayuda > Diseños de registro» de la sede) un JSON con cada campo de cada
página: número, posición, longitud, tipo, descripción, contenido fijo y casilla. Lo usa `facturas/ficheros_aeat.py`.

    python3 scripts/disenos_aeat.py DR303e26.xlsx 303 2026
    python3 scripts/disenos_aeat.py DR130e15v12.xlsx 130 2019   (los .xls, antes a .xlsx: soffice --headless --convert-to xlsx)

Comprueba que cada página es continua (cada campo empieza donde acaba el anterior) y que su longitud es la que dice el diseño. El JSON va a
`facturas/datos/aeat/<modelo>_<año desde el que vale>.json`. El diseño de un modelo vale para su año y los siguientes hasta que salga otro."""

import json
import re
import sys
from pathlib import Path

import openpyxl

RAIZ = Path(__file__).resolve().parent.parent


def _texto(v):
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _cabecera(fila):
    """{"n", "pos", "lon", "tipo", "desc", "contenido"} → índice de columna, de la fila de títulos («Nº | Posic. | Lon | Tipo | …»)."""
    t = [_texto(v).lower() for v in fila]
    if not t or not t[0].startswith("nº"):
        return None
    col = {"n": 0}
    for i, x in enumerate(t):
        if x.startswith("posic"):
            col["pos"] = i
        elif x.startswith("lon"):
            col["lon"] = i
        elif x == "tipo":
            col["tipo"] = i
        elif x.startswith("descrip"):
            col["desc"] = i
        elif x.startswith("contenido"):
            col["contenido"] = i
    return col if {"pos", "lon", "tipo", "desc"} <= set(col) else None


def _casilla(desc, casillas):
    """La casilla del campo. En el 130 va delante del texto («… Directa - [03] Rendimiento neto ([01] - [02])»); en el 303, al final
    («Total cuota devengada ( [152] + [167] … ) [27]»). Las que solo se nombran en medio («casilla [69] autoliquidación anterior») no son la suya."""
    if not casillas:
        return ""
    suya = re.search(r"-\s*\[\s*(\d+)\s*\]\s*\w", desc) or re.search(r"\[\s*(\d+)\s*\]\W*$", desc)
    return suya[1] if suya else ""


def leer(fichero):
    paginas = []
    for ws in openpyxl.load_workbook(
        fichero, read_only=True, data_only=True
    ).worksheets:
        filas = [list(r) for r in ws.iter_rows(values_only=True)]
        col, campos, total = None, [], None
        for f in filas:
            if col is None:
                col = _cabecera(f)
                continue
            n = _texto(f[0])
            if n.upper().startswith("TOTAL") or _texto(f[1]).upper() == "TOTAL":
                lon = next(
                    (_texto(v) for v in f[1:4] if re.fullmatch(r"\d+", _texto(v))), ""
                )
                total = int(lon) if lon else None
                break
            if not re.fullmatch(r"\d+", n):
                continue
            desc = _texto(f[col["desc"]])
            contenido = (
                _texto(f[col["contenido"]])
                if "contenido" in col and col["contenido"] < len(f)
                else ""
            )
            casillas = re.findall(r"\[\s*(\d+)\s*\]", desc)
            campos.append(
                {
                    "n": int(n),
                    "pos": _texto(f[col["pos"]]),
                    "lon": _texto(f[col["lon"]]),
                    "tipo": _texto(f[col["tipo"]]),
                    "desc": desc,
                    "contenido": contenido,
                    "casilla": _casilla(desc, casillas),
                }
            )
        if campos:
            paginas.append({"hoja": ws.title, "total": total, "campos": campos})
    return paginas


def comprobar(paginas):
    for p in paginas:
        fijos = [c for c in p["campos"] if c["pos"].isdigit() and c["lon"].isdigit()]
        if (
            len(fijos) != len(p["campos"])
        ):  # la página 0 lleva una parte variable (el contenido): solo se comprueba hasta ahí
            continue
        pos = 1
        for c in fijos:
            if int(c["pos"]) != pos:
                raise ValueError(
                    f"{p['hoja']}: el campo {c['n']} empieza en {c['pos']} y tocaba {pos}"
                )
            pos += int(c["lon"])
        if p["total"] and pos - 1 != p["total"]:
            raise ValueError(
                f"{p['hoja']}: suma {pos - 1} posiciones y el diseño dice {p['total']}"
            )


def main(fichero, modelo, año):
    paginas = leer(fichero)
    comprobar(paginas)
    salida = RAIZ / "facturas" / "datos" / "aeat" / f"{modelo}_{año}.json"
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(
        json.dumps(
            {
                "modelo": modelo,
                "desde": int(año),
                "fuente": Path(fichero).name,
                "paginas": paginas,
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(salida, ", ".join(f"{p['hoja']}: {len(p['campos'])} campos" for p in paginas))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
