"""Qué gastos mensuales faltan en los libros de Tugesto, según el programa. Salen nombres reales: no copiar a ningún sitio.

  .venv/bin/python -m medicion.mensuales"""
import warnings
from collections import defaultdict
from datetime import date

from facturas.mensuales import MESES, faltan

from .trimestres import filas, num


def main():
    warnings.filterwarnings("ignore", module="openpyxl")
    pagos, nombres = defaultdict(list), {}
    for año, fin in ((2024, date(2024, 12, 31)), (2025, date(2025, 12, 31)), (2026, date(2026, 10, 31))):  # el negocio cerró el 2-nov-2026
        for r in filas(año, "registro-compras-gastos"):
            nombre = str(r["Nombre o razón social"] or "").strip()
            quien = r["NIF/CIF"] if str(r["Nú FRA."] or "").strip(" -") else nombre[:6] or str(r["Cuenta"])[:2]
            pagos[quien].append(("-".join(reversed(r["Fecha documento"].split("/"))), num(r["Importe total"])))
            nombres[quien] = nombre[:40] or f"cuenta {r['Cuenta']}"
        for quien, p in pagos.items():
            dos = [x for x in p if x[0] >= f"{año - 1}-01-01"]
            if m := faltan(dos, año, fin):
                print(año, nombres[quien], ", ".join(MESES[x - 1] for x in m), "" if any(x[0][:4] == str(año) for x in dos) else "(nada en todo el año)")


if __name__ == "__main__":
    main()
