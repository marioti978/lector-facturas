"""Saca facturas/datos/cuentas.json del cuadro de cuentas del Plan General de Contabilidad de pymes (cuarta parte del RD 1515/2007): el nombre de
cada cuenta de tres y cuatro cifras. El programa solo usa unas cuantas (`pgc.CUENTAS`); las demás llegan en la apertura que se trae de otro
programa o en un asiento de ajuste, y sin esto salían con su número por nombre.

    curl -o pymes.html 'https://www.boe.es/buscar/act.php?id=BOE-A-2007-19966'
    .venv/bin/python scripts/cuentas_boe.py pymes.html"""
import html
import json
import re
import sys
from pathlib import Path

s = Path(sys.argv[1]).read_text(encoding="utf-8")
s = html.unescape(re.sub(r"<[^>]+>", "\n", s)).replace("\u00ad", "")  # los guiones de partir palabras
s = s[re.search(r"CUARTA PARTE\s+CUADRO DE CUENTAS", s).end():]
s = s[:re.search(r"QUINTA PARTE", s).start()]
lineas = [" ".join(x.split()) for x in s.splitlines() if x.strip()]
tabla = {}
for numero, nombre in zip(lineas, lineas[1:]):
    # «477» también es la nota de una actualización: el nombre empieza por mayúscula y no es otro número. Los grupos 8 y 9 no están en el de pymes
    if re.fullmatch(r"\d{3,4}\.", numero) and re.match(r"[A-ZÁÉÍÓÚÑ«]", nombre) and numero[0] in "1234567":
        tabla.setdefault(numero[:-1], nombre.rstrip(". "))
salida = Path(__file__).resolve().parent.parent / "facturas" / "datos" / "cuentas.json"
salida.write_text(json.dumps(dict(sorted(tabla.items())), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
print(f"{len(tabla)} cuentas en {salida}")
