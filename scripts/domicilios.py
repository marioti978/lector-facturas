"""Saca facturas/datos/domicilios.json, para la dirección del local en el fichero del 180: los municipios de cada provincia con su código
del INE y los tipos de vía con el suyo, como los pide el diseño de registro.

    .venv/bin/python scripts/domicilios.py diccionario26.xlsx Tabla_Tipos_de_Vias.zip

Fuentes: INE, «Relación de municipios y códigos por comunidades autónomas y provincias a 1 de enero de 2026»
(https://www.ine.es/daco/daco42/codmun/diccionario26.xlsx); AEAT, «Tablas auxiliares de domicilios», tipos de vía
(https://www3.agenciatributaria.gob.es/static_files/Sede/tablas_auxiliares/tipo_via/Tabla_Tipos_de_Vias.zip; en cada renglón, el código
del INE en las posiciones 1 a 5 y el nombre desde la 10)."""
import json
import re
import sys
import zipfile
from pathlib import Path

import openpyxl



def natural(nombre):
    """«Campello, el» → «El Campello»; «Alfàs del Pi, l'» → «L'Alfàs del Pi». En los que llevan dos nombres, cada uno."""
    partes = []
    for x in nombre.split("/"):
        n, _, articulo = x.partition(", ")
        articulo = articulo[:1].upper() + articulo[1:]
        partes.append(f"{articulo}{'' if articulo.endswith(chr(39)) else ' '}{n}" if articulo else n)
    return "/".join(partes)


municipios, vias = {}, {}
for fila in openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True).active.iter_rows(values_only=True):
    prov, mun, nombre = (str(c or "").strip() for c in (fila[1], fila[2], fila[4]))
    if re.fullmatch(r"\d\d", prov) and re.fullmatch(r"\d{3}", mun):
        municipios.setdefault(prov, {})[mun] = natural(nombre)
with zipfile.ZipFile(sys.argv[2]) as z:
    for linea in z.read(z.namelist()[0]).decode("latin-1").splitlines():
        codigo, nombre = linea[:5].strip(), linea[9:34].strip()
        if codigo and len(nombre) > 2 and "/" not in nombre:  # sin las abreviaturas sueltas («C/», «AV», «PL») ni los plurales («NAVE/S»)
            vias.setdefault(nombre, codigo)
salida = Path(__file__).resolve().parent.parent / "facturas" / "datos" / "domicilios.json"
salida.write_text(json.dumps({"vias": dict(sorted(vias.items())), "municipios": dict(sorted(municipios.items()))}, ensure_ascii=False, separators=(",", ":")) + "\n",
                  encoding="utf-8")
print(f"{sum(map(len, municipios.values()))} municipios de {len(municipios)} provincias y {len(vias)} tipos de vía en {salida} ({salida.stat().st_size // 1024} KB)")
