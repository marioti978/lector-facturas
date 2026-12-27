"""Lo que comparten las comprobaciones al azar: NIF que valen, una carpeta temporal para cada semilla, correr muchas a la vez y contar lo que sale."""

import json
import multiprocessing
import os
import re
import tempfile
import time
import traceback
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

LETRAS = "TRWAGMYFPDXBNJZSQVHLCKE"


def dni(n):
    return f"{n:08d}{LETRAS[n % 23]}"


def cif(letra, n):
    d = f"{n:07d}"
    return f"{letra}{d}{-(sum(map(int, d[1::2])) + sum(sum(map(int, str(int(x) * 2))) for x in d[::2])) % 10}"


@contextmanager
def aparte():
    """Una carpeta temporal en la que queda también lo que el programa guarda en el ordenador (fallos, nivel, productor, despacho)."""
    with tempfile.TemporaryDirectory(prefix="azar-") as d:
        d = Path(d).resolve()  # en Windows, la de los temporales puede venir con el nombre corto (J3E78~1.GAR)
        (d / "productor.json").write_text(json.dumps({"nombre": "Productor Inventado", "nif": dni(2)}))
        nuevas = {"FACTURAS_MAQUINA": str(d), "FACTURAS_PRODUCTOR": str(d / "productor.json"), "FACTURAS_DESPACHO": str(d / "despacho.json")}
        antes = {k: os.environ.get(k) for k in nuevas}
        os.environ.update(nuevas)
        try:
            yield d
        finally:
            for k, v in antes.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def fallo(e):
    """Un fallo en una línea, con los tres últimos sitios por los que pasó."""
    pasos = " < ".join(f"{Path(x.filename).name}:{x.lineno}" for x in reversed(traceback.extract_tb(e.__traceback__)[-3:]))
    return f"{type(e).__name__}: {str(e)[:200]} ({pasos})"


def uno(revisar, semilla, **opciones):
    """(clase, [(qué, texto)] que no cuadra, notas) de una semilla. Si falla al montarla, eso es lo que no cuadra."""
    with aparte() as d:
        try:
            return revisar(semilla, d, **opciones)
        except Exception as e:
            return "?", [("falla", fallo(e))], Counter()


def _tarea(x):
    revisar, semilla, opciones = x
    return semilla, *uno(revisar, semilla, **opciones)


def correr(revisar, desde, hasta, procesos=5, ver=False, **opciones):
    """Corre las semillas de `desde` a `hasta` (sin ella) y cuenta lo que no cuadra, junto lo que se parece. Devuelve cuántas cosas son y las notas."""
    t, por, clases, notas = time.time(), defaultdict(list), Counter(), Counter()
    with multiprocessing.Pool(procesos, maxtasksperchild=40) as p:
        for semilla, clase, mal, suyas in p.imap_unordered(_tarea, [(revisar, s, opciones) for s in range(desde, hasta)]):
            clases[clase] += 1
            notas.update(suyas)
            for que, texto in mal:
                por[que].append((semilla, clase, texto))
    print(f"{hasta - desde} semillas en {time.time() - t:.0f} s: {', '.join(f'{k} {v}' for k, v in clases.most_common())}")
    for que, xs in sorted(por.items()):
        print(f"\n## {que}: {len(xs)} en {len({s for s, *_ in xs})}")
        vistos = Counter()
        for semilla, clase, texto in sorted(xs):
            parecido = re.sub(r"[\d.,]+", "#", texto)[:60]
            vistos[parecido] += 1
            if ver or vistos[parecido] <= 2:
                print(f"  [{semilla} {clase}] {texto if ver else texto[:420]}")
    return sum(map(len, por.values())), notas
