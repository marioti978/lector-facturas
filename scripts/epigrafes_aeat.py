"""Saca facturas/datos/epigrafes.json de la tabla de la AEAT «Epigrafes_x_EEDD.xlsx» (Libros registro del IVA y del IRPF): para cada
grupo o epígrafe del IAE, sin punto, el código y tipo de actividad que piden los libros (A03 empresarial, A05 profesional…) y su nombre.

    .venv/bin/python scripts/epigrafes_aeat.py Epigrafes_x_EEDD.xlsx

Fuente: https://sede.agenciatributaria.gob.es/static_files/Sede/Tema/IVA/Fact_registro/Libros_registro/Epigrafes_x_EEDD.xlsx
(enlazada desde la página de Libros registro del IVA; los códigos, en la nota 16 del diseño de registro LSI.xlsx)."""
import json
import re
import sys
from pathlib import Path

import openpyxl

wb = openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True)
tabla = {}
for fila in wb["Epígrafes"].iter_rows(values_only=True):
    celdas = [str(c).strip() for c in fila or () if c is not None]  # la tabla no empieza en la columna A
    codigo, epigrafe, nombre = celdas[:3] if len(celdas) >= 3 else ("", "", "")
    if re.fullmatch(r"[AB]\d\d", codigo) and re.fullmatch(r"[\d.]+", epigrafe):
        tabla.setdefault(epigrafe.replace(".", ""), []).append([codigo, " ".join(nombre.split())])
salida = Path(__file__).resolve().parent.parent / "facturas" / "datos" / "epigrafes.json"
salida.write_text(json.dumps(dict(sorted(tabla.items())), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
print(f"{len(tabla)} epígrafes en {salida}")
