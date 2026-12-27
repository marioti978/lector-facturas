"""Deja en una carpeta, fuera del repositorio, copias de las facturas de un trimestre registrado en Tugesto, para probar el programa entero.

  .venv/bin/python -m medicion.preparar 2026 3

Solo copia y cuenta: no lee ninguna con la API. Por pantalla, solo recuentos y lo que costaría."""
import hashlib
import json
import shutil
import sqlite3
import statistics
import sys
import warnings
from collections import Counter
from pathlib import Path

from facturas.bandeja import Bandeja

from .medir import FUERA, ORIGEN, SALIDA, texto_guardado
from .trimestres import trimestre


def main():
    warnings.filterwarnings("ignore", module="openpyxl")
    año, t = int(sys.argv[1]), int(sys.argv[2])
    destino = SALIDA.parent / f"{t}T-{año}"
    destino.mkdir(mode=0o700, exist_ok=True)
    ficheros = {f.stem.rsplit("_", 1)[-1].lstrip("Ii"): f for f in ORIGEN.glob(f"{año}/gastos/**/*.pdf") if "obsolet" not in str(f)}
    suyos = [d for d in json.loads((ORIGEN / f"listados/{año}_gastos.json").read_text()) if trimestre(d["fecha_asiento"]) == t]
    print(f"{len(suyos)} asientos en el {t}T de {año}:", dict(Counter(d["tipo"] for d in suyos)))
    facturas = [d for d in suyos if d["tipo"] == "Factura Recibida" and not FUERA.search(d["proveedor"])]
    con = [(d, ficheros[str(d["id_tugesto"])]) for d in facturas if str(d["id_tugesto"]) in ficheros and ficheros[str(d["id_tugesto"])].stat().st_size]
    print(f"{len(facturas)} son facturas de proveedores; {len(con)} tienen su documento")
    for _, f in con:
        if not (destino / f.name).exists():
            shutil.copy2(f, destino / f.name)
    nuevas = list(Bandeja(destino).nuevas())
    de = Counter(texto_guardado(f)[1] for _, f in nuevas)
    db = sqlite3.connect(f"file:{SALIDA.parent}/prueba-1/.facturas/facturas.db?mode=ro", uri=True)
    costes = {}
    for l, c in db.execute("SELECT lectura, coste FROM facturas"):
        costes.setdefault("escaneo" if json.loads(l).get("escaneo") else "texto", []).append(c)
    ya = {r[0] for r in db.execute("SELECT id FROM facturas")} & {hashlib.sha256(f.read_bytes()).hexdigest()[:24] for _, f in nuevas}
    print(f"{len(nuevas)} documentos distintos: {dict(de)}; {len(ya)} ya se leyeron en prueba-1")
    print(f"coste esperado {sum(n * statistics.mean(costes[k]) for k, n in de.items() if k in costes):.3f} $, "
          f"y con todas como la más cara {sum(n * max(costes[k]) for k, n in de.items() if k in costes):.3f} $")


if __name__ == "__main__":
    main()
