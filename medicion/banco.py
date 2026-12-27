"""Cuántos cargos reales del banco encuentran su factura, con las facturas registradas en Tugesto. Solo recuentos; no escribe nada real.

  .venv/bin/python -m medicion.banco"""
import sqlite3
import tempfile
import warnings
from collections import Counter
from pathlib import Path

from facturas.banco import Banco, emparejar
from facturas.bandeja import Bandeja
from facturas.importes import nif_extranjero, nif_valido, solo_codigo_nif

from .medir import ORIGEN
from .trimestres import filas, num

EXTRACTOS = Path.home() / "proyectos/contabilidad/documentos/casa/banco/caixabank-extractos/bar"


def facturas():
    hechas = {}
    for año in (2024, 2025, 2026):
        for r in filas(año, "registro-compras-gastos"):
            nif = solo_codigo_nif(r["NIF/CIF"])
            if nif_valido(nif) or nif_extranjero(nif):
                f = hechas.setdefault(f"{año}-{r['Número registro']}", {"nif": nif, "nombre": str(r["Nombre o razón social"]).strip(), "numero": str(r["Nú FRA."] or ""),
                                                                      "fecha": "-".join(reversed(str(r["Fecha documento"]).split("/"))), "total": 0})
                f["total"] = round(f["total"] + num(r["Importe total"]), 2)
    return [f | {"id": i} for i, f in hechas.items() if f["total"]]


def movimientos():
    with tempfile.TemporaryDirectory() as t:
        b = Banco(Bandeja(t))
        for f in sorted(EXTRACTOS.glob("*.csv")):
            print(f.name, b.meter(f.name, f.read_bytes(), misma=True))  # todos son de la misma cuenta
        with b.b._db() as db:
            db.row_factory = sqlite3.Row
            return [dict(r) | {"decision": None} for r in db.execute("SELECT * FROM movimientos")]


def main():
    warnings.filterwarnings("ignore", module="openpyxl")
    m, f = movimientos(), facturas()
    sale, falta = emparejar(m, f)
    cargos = [x for x in m if x["importe"] < 0]
    print(f"{len(f)} facturas, {len(cargos)} cargos")
    for que, cuantos in Counter("solo" if s["estado"] == "factura" else "propuesta" if s["opciones"] else "proveedor conocido, sin factura" if s["quien"]
                                else "nada" for i, s in sale.items() if s["estado"] in ("factura", "mirar")).most_common():
        print(f"  {que}: {cuantos}")
    entradas = [s for s in sale.values() if s["estado"] in ("entrada", "cobro")]
    print(f"{len(entradas)} entradas: {sum(s['estado'] == 'entrada' for s in entradas)} reconocidas solas, "
          + ", ".join(f"{c}: {n}" for c, n in Counter(s.get("clase") or "por mirar, propuesta " + (s["propuesta"] or "ninguna") for s in entradas).most_common()))
    desde, hasta = min(x["fecha"] for x in m), max(x["fecha"] for x in m)
    dentro = [x for x in f if desde <= x["fecha"] <= hasta]
    print(f"facturas dentro de las fechas del extracto: {len(dentro)}, con su pago: {sum(not falta[x['id']] for x in dentro)}")
    return m, f, sale, falta


if __name__ == "__main__":
    main()
