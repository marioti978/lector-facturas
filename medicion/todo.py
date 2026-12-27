"""¿Funciona? Todas las comprobaciones de una vez, cada una con lo que mira y lo que ha salido. Tarda unos minutos.

  .venv/bin/python -m medicion.todo [--sin-pruebas] [--a-la-vez 4] [--semilla N]

- Las pruebas del programa (`tests`).
- Los negocios calculados a mano, uno por tipo de cliente (`medicion.casos`).
- Lo que se presentó con Tugesto, traído por la pantalla «Venir de otro programa»: 303, 130, 390, 347 y cuenta de resultados (`medicion.traido`). Lo que no sale igual tiene que
  tener su porqué escrito y ser lo mismo que la última vez.
- Las facturas de verdad, leídas sin modelo: ninguna mal leída puede pasar sola (`medicion.medir reglas`).
- Negocios inventados al azar, otros cada día (`medicion.azar`): todo lo que sale del programa tiene que decir lo mismo.

Las dos que comparan con datos de verdad solo salen donde están esos datos. Acaba con 1 si algo no está bien, y dice con qué orden se ve entero."""
import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from .medir import ORIGEN

RAIZ = Path(__file__).resolve().parent.parent
AL_AZAR = {"negocios": 18, "dos": 12, "cierres": 18, "corregir": 12, "lecturas": 60, "banco": 12, "emitir": 18, "copias": 8, "estropear": 8, "entradas": 8}  # de cada una, cuántos: en un minuto o menos
LARGAS = ("test_azar.py",)  # la que más tarda, la primera: si no, se la espera al final


def _pruebas():
    fs = sorted((RAIZ / "tests").glob("test_*.py"), key=lambda f: (f.name not in LARGAS, -f.stat().st_size))
    return [("Las pruebas del programa", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(f.relative_to(RAIZ))], _de_pytest) for f in fs]


def _de_pytest(codigo, salida):
    n = sum(int(x) for x in re.findall(r"(\d+) passed", salida))
    return codigo in (0, 5), n, "bien", re.findall(r"^(?:FAILED|ERROR) .*", salida, re.M)


def _de_casos(codigo, salida):
    return codigo == 0, sum(int(x) for x in re.findall(r"(\d+) iguales", salida)), "cifras iguales a las calculadas a mano", re.findall(r"^  DISTINTA.*", salida, re.M)


def _de_traido(codigo, salida):
    ultima = salida.strip().splitlines()[-1] if salida.strip() else ""
    return codigo == 0, ultima, "", re.findall(r"^SIN PORQUÉ.*|^HA CAMBIADO.*", salida, re.M)


def _de_medir(codigo, salida):
    solas, total, numero = (sum(int(x) for x in re.findall(patron, salida)) for patron in (r"pasan solas=(\d+)", r"total distinto al asiento=(\d+)", r"número distinto=(\d+)"))
    return codigo == 0 and not total + numero, solas, "pasan solas, y ninguna mal", [f"{total} con otro total y {numero} con otro número"] * bool(total + numero)


def _de_azar(codigo, salida):
    lineas = salida.strip().splitlines()
    return codigo == 0, sum(int(x) for x in re.findall(r"^(\d+) semillas", salida, re.M)), "sin nada que no cuadre", lineas[1:6] if codigo else []


def comprobaciones(semilla, con_pruebas=True):
    """[(nombre, orden, cómo se juzga lo que dice)]. Las del mismo nombre se dan juntas."""
    mide = [sys.executable, "-m"]
    lista = _pruebas() if con_pruebas else []
    lista.insert(1, ("Los negocios calculados a mano", [*mide, "medicion.casos"], _de_casos))
    if ORIGEN.is_dir():
        lista.insert(2, ("Lo presentado con Tugesto", [*mide, "medicion.traido"], _de_traido))
        lista.insert(3, ("Facturas de verdad, leídas sin modelo", [*mide, "medicion.medir", "reglas", "--modelo", "reglas"], _de_medir))
    for n, (que, cuantos) in enumerate(AL_AZAR.items()):
        lista.insert(4 + 2 * n, (f"Al azar: {que}", [*mide, "medicion.azar", que, str(semilla), str(semilla + cuantos), "--procesos", "2"], _de_azar))
    return lista


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--sin-pruebas", action="store_true", help="sin las de `tests`, que son las que más tardan")
    a.add_argument("--a-la-vez", type=int, default=max(2, (os.cpu_count() or 4) // 3))
    a.add_argument("--semilla", type=int, default=(date.today() - date(2020, 1, 1)).days * 100, help="desde qué negocio al azar; sin decirlo, cada día otros")
    x, empieza, hechas = a.parse_args(), time.time(), {}
    lista = comprobaciones(x.semilla, not x.sin_pruebas)

    def corre(c):
        r = subprocess.run(c[1], cwd=RAIZ, capture_output=True, text=True)
        return c, *c[2](r.returncode, r.stdout), r.stderr
    mal = 0
    with ThreadPoolExecutor(x.a_la_vez) as p:
        for (nombre, orden, _), bien, cuanto, que, fallos, error in p.map(corre, lista):
            y = hechas.setdefault(nombre, {"quedan": sum(c[0] == nombre for c in lista), "bien": True, "cuanto": 0, "fallos": []})
            y["quedan"], y["bien"] = y["quedan"] - 1, y["bien"] and bien
            y["cuanto"] = cuanto if isinstance(cuanto, str) else y["cuanto"] + cuanto
            if not bien:
                y["fallos"] += [*(fallos or [(error.strip().splitlines() or ["no ha dicho nada"])[-1]]), "para verlo: " + " ".join(orden).replace(sys.executable, ".venv/bin/python")]
            if not y["quedan"]:
                mal += not y["bien"]
                n = f"{y['cuanto']:,}".replace(",", ".") if isinstance(y["cuanto"], int) else y["cuanto"]
                print(f"{'bien' if y['bien'] else 'MAL '}  {nombre}: {n} {que}".rstrip(), *(f"      {f}" for f in y["fallos"]), sep="\n", flush=True)
    print(f"{'Todo bien' if not mal else f'{mal} de {len(hechas)} con algo mal'}, en {time.time() - empieza:.0f} s. Al azar, desde la semilla {x.semilla}.")
    return 1 if mal else 0


if __name__ == "__main__":
    sys.exit(main())
