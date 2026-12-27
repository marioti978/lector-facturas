"""Repite con los libros exportados de Tugesto los trimestres ya presentados y compara casilla a casilla.

  .venv/bin/python -m medicion.trimestres [--ver]

Sin `--ver` solo dice qué casillas coinciden; con él, también la diferencia en euros. Solo lee `contabilidad`."""
import argparse
import re
import subprocess
import warnings

import openpyxl

from facturas.bienes import MINIMO_IVA
from facturas.importes import solo_codigo_nif
from facturas.retenciones import modelo_111
from facturas.trimestre import calcular

from .medir import ORIGEN

CENTIMOS = .05  # se redondea línea a línea; otros programas, al final
COMPARA = (("303", ("27", "45", "46")), ("130", ("01", "02", "03", "04", "05", "07", "19")))


def filas(año, libro):
    r = list(openpyxl.load_workbook(ORIGEN / f"libros/{año}/{año}_libro-{libro}.xlsx", data_only=True).worksheets[0].iter_rows(values_only=True))
    c = next(i for i, x in enumerate(r) if x[0] == "Orden")
    return [dict(zip(r[c], x)) for x in r[c + 1:] if str(x[0] or "").isdigit()]


def num(v):
    return float(v or 0) if str(v or "0").strip() != "-" else 0


def trimestre(fecha):
    return (int(fecha[3:5]) - 1) // 3 + 1


def _quien(r):
    return {"nif": solo_codigo_nif(r["NIF/CIF"] or ""), "nombre": (r["Nombre o razón social"] or "").strip(), "hasta": ""}


def apuntes(año):
    ingresos = [{"t": trimestre(r["Fecha"]), "base": num(r["Base"]), "tipo": num(r["% IVA"]), "cuota": num(r["Importe IVA"]),
                 "ingreso": num(r["Base"]), "retencion": num(r["Importe Retención"]), **_quien(r)} for r in filas(año, "registro-ventas-ingresos")]
    iva = filas(año, "iva-facturas-recibidas")
    isp = {r["Número registro"] for r in iva if num(r["ISP"])}
    libro = filas(año, "registro-compras-gastos")
    gastos = [{"t": trimestre(r["Fecha contabilizado"]), "base": num(r["Base"]), "tipo": num(r["% IVA"]), "cuota": num(r["Importe IVA"]),
               "deducible": num(r["Importe IVA"]), "gasto": num(r["Base"]), "clave": "ISP" if r["Número registro"] in isp else "",
               "guardado": r["Fecha guardado"], "recargo": num(r["Recargo Equivalencia"]), "retencion": num(r["Importe Retención"]),
               **_quien(r)} for r in libro]
    # los bienes de inversión están en el libro de IVA y no en el de gastos: se amortizan
    en_gastos, con_factura = {r["Número registro"] for r in libro}, {r["Número registro"] for r in iva}
    for g, r in zip(gastos, libro):
        g["sin_factura"] = r["Número registro"] not in con_factura
        g["concepto"] = {"640": "G04", "642": "G05"}.get(str(r["Cuenta"])[:3], "")
        g["nif_perceptor"] = g["nombre"].partition(":")[2].strip()[:12] or g["nif"] if g["sin_factura"] else ""  # «Nómina. ENERO: nombre», cortado a lo que cabe
    gastos += [{"t": trimestre(r["Fecha contabilizado"]), "base": num(r["Base"]), "tipo": num(r["% IVA/IGIC"]), "cuota": num(r["Cuota"]),
                "deducible": num(r["Cuota"]), "gasto": 0, "inversion": True, "registro": r["Número registro"], "retencion": num(r["Importe retención"]), **_quien(r)} for r in iva if r["Número registro"] not in en_gastos]
    por_registro = {}
    for g in gastos:
        if g.get("inversion"):
            por_registro.setdefault(g["registro"], []).append(g)
    for suyas in por_registro.values():  # como `apuntes.de_facturas`: por debajo de ese importe no son bienes de inversión para el IVA
        if abs(sum(g["base"] for g in suyas)) < MINIMO_IVA:
            for g in suyas:
                g["menor"] = True
    return ingresos, gastos


def presentado(año, t, modelo):
    """(casillas, origen). Vale el justificante de lo presentado; si no se guardó, el borrador, que Tugesto rehace si luego cambian los libros."""
    carpeta = ORIGEN / f"modelos/{año}"
    f = next(carpeta.glob(f"*_{t}T_{modelo}.{modelo}"), None)
    if not f:
        return None, ""
    n = f.name.split("_")[2]
    justificante = next((x for x in carpeta.glob(f"*_{n}_presentacion*.pdf")), None)
    pdf = justificante or next(carpeta.glob(f"*_{n}_borrador_{modelo}.pdf"))
    texto = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    todas = {c: float(v.replace(".", "").replace(",", ".")) for c, v in re.findall(r"(?<![\d.,])(\d{2,3})\s+(-?[\d.]+,\d\d)(?!\d)", texto)}
    if modelo == "111":  # el número de perceptores va sin decimales
        todas |= {c: float(n) for c, n in re.findall(r"(?<![\d.,])(01|07)\s+(\d+)\s+(?:02|08)\s", texto)}
    if modelo == "303":
        todas["27"] = round(todas["45"] + todas["46"], 2)  # en el PDF, el 27 está lejos de su importe
    return todas, "justificante" if justificante else "borrador"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ver", action="store_true")
    a = p.parse_args()
    warnings.filterwarnings("ignore", module="openpyxl")
    bien = todas = 0
    for año in (2024, 2025, 2026):
        hay = [t for t in range(1, 5) if presentado(año, t, "303")[0]]
        hechos = calcular(año, max(hay), *apuntes(año))
        for t in hay:
            for (modelo, casillas), m in zip(COMPARA, hechos[t - 1]):
                real, de = presentado(año, t, modelo)
                no = [f"{c} ({m.get(c, 0) - real.get(c, 0):+.2f})" if a.ver else c for c in casillas if abs(real.get(c, 0) - m.get(c, 0)) > CENTIMOS]
                todas, bien = todas + 1, bien + (not no)
                print(f"{t}T {año} {modelo} ({de}):", "igual" if not no else "distinto en " + ", ".join(no))
            # del 111 solo el trabajo: las retenciones de las nóminas no están en los libros exportados
            real, de = presentado(año, t, "111")
            if real:
                m = modelo_111(t, apuntes(año)[1])
                no = [c for c in ("01", "02") if abs(real.get(c, 0) - m.get(c, 0)) > CENTIMOS]
                todas, bien = todas + 1, bien + (not no)
                print(f"{t}T {año} 111 ({de}):", "igual en 01 y 02" if not no else "distinto en " + ", ".join(f"{c} ({m.get(c, 0) - real.get(c, 0):+.2f})" for c in no))
    print(f"{bien} de {todas} modelos iguales")


if __name__ == "__main__":
    main()
